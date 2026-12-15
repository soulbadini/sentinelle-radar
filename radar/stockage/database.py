"""
database.py
===========
Stockage analytique dans DuckDB (fichier local, aucun serveur).

Modèle en étoile simplifié, prêt pour la BI :

* `sessions_scraping`        : une ligne par exécution (objectif, mots-clés, URLs).
* `pages`                    : table de faits principale (1 ligne = 1 page scrapée)
                               avec les colonnes demandées : id, url_source,
                               date_scraping, titre, contenu_markdown,
                               mots_cles_trouves, score_pertinence_objectif.
* `occurrences_mots_cles`    : table "longue" (page, mot-clé, nb) idéale pour les
                               graphiques (pas besoin d'UNNEST côté outil BI).
* vues `v_synthese_domaines` et `v_mots_cles_par_domaine` pour les tableaux de bord.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import List, Sequence

import duckdb

from radar.config import PageScrapee

log = logging.getLogger(__name__)

SCHEMA = """
CREATE SEQUENCE IF NOT EXISTS seq_sessions START 1;
CREATE SEQUENCE IF NOT EXISTS seq_pages START 1;

CREATE TABLE IF NOT EXISTS sessions_scraping (
    session_id   BIGINT PRIMARY KEY DEFAULT nextval('seq_sessions'),
    date_debut   TIMESTAMP NOT NULL,
    date_fin     TIMESTAMP,
    objectif     VARCHAR,
    mots_cles    VARCHAR[],
    urls         VARCHAR[],
    nb_pages     INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pages (
    id                         BIGINT PRIMARY KEY DEFAULT nextval('seq_pages'),
    session_id                 BIGINT,
    url_source                 VARCHAR NOT NULL,
    url_racine                 VARCHAR,
    domaine                    VARCHAR,
    profondeur                 INTEGER,
    date_scraping              TIMESTAMP NOT NULL,
    titre                      VARCHAR,
    contenu_markdown           VARCHAR,
    mots_cles_trouves          VARCHAR[],
    score_pertinence_objectif  DOUBLE,
    score_bm25                 DOUBLE,
    score_llm                  DOUBLE,
    nb_mots                    INTEGER,
    statut_http                INTEGER,
    moteur                     VARCHAR,
    bloque                     BOOLEAN,
    erreur                     VARCHAR,
    hash_contenu               VARCHAR
);

CREATE TABLE IF NOT EXISTS occurrences_mots_cles (
    page_id      BIGINT,
    session_id   BIGINT,
    domaine      VARCHAR,
    mot_cle      VARCHAR,
    occurrences  INTEGER
);

-- Enrichissement des pages par radar/traitement/textes.py
CREATE TABLE IF NOT EXISTS analyse_textes (
    page_id            BIGINT,
    session_id         BIGINT,
    domaine            VARCHAR,
    langue             VARCHAR,       -- code ISO 639-1
    sentiment          VARCHAR,       -- positif | neutre | negatif, NULL si la page n'est pas un texte
    note_sentiment     DOUBLE,        -- de -1 à 1
    methode_sentiment  VARCHAR        -- ia | lexique
);
CREATE TABLE IF NOT EXISTS concurrents_cites (
    page_id      BIGINT,
    session_id   BIGINT,
    domaine      VARCHAR,
    concurrent   VARCHAR,
    occurrences  INTEGER
);

CREATE SEQUENCE IF NOT EXISTS seq_donnees START 1;
CREATE TABLE IF NOT EXISTS donnees_extraites (
    id               BIGINT PRIMARY KEY DEFAULT nextval('seq_donnees'),
    session_id       BIGINT,
    page_id          BIGINT,
    url_source       VARCHAR,
    domaine          VARCHAR,
    donnees          JSON,          -- une ligne du tableau, colonnes définies par l'IA
    date_extraction  TIMESTAMP
);

ALTER TABLE sessions_scraping ADD COLUMN IF NOT EXISTS sujet VARCHAR;
ALTER TABLE sessions_scraping ADD COLUMN IF NOT EXISTS schema_json JSON;
ALTER TABLE sessions_scraping ADD COLUMN IF NOT EXISTS fournisseur_ia VARCHAR;
ALTER TABLE sessions_scraping ADD COLUMN IF NOT EXISTS statut VARCHAR;

CREATE OR REPLACE VIEW v_synthese_domaines AS
SELECT session_id, domaine,
       COUNT(*)                                        AS nb_pages,
       COUNT(*) FILTER (WHERE bloque OR erreur IS NOT NULL) AS nb_echecs,
       ROUND(AVG(score_pertinence_objectif), 2)        AS score_moyen,
       ROUND(MAX(score_pertinence_objectif), 2)        AS score_max,
       SUM(nb_mots)                                    AS total_mots
FROM pages
GROUP BY session_id, domaine;

CREATE OR REPLACE VIEW v_mots_cles_par_domaine AS
SELECT session_id, domaine, mot_cle,
       SUM(occurrences)          AS total_occurrences,
       COUNT(DISTINCT page_id)   AS nb_pages
FROM occurrences_mots_cles
GROUP BY session_id, domaine, mot_cle;
"""


class BaseDeDonnees:
    """Fine surcouche DuckDB (utilisable comme context manager)."""

    def __init__(self, chemin: str = "data/scraping.duckdb"):
        Path(chemin).parent.mkdir(parents=True, exist_ok=True)
        self.chemin = chemin
        self.con = duckdb.connect(chemin)
        self.con.execute(SCHEMA)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.fermer()

    def fermer(self):
        self.con.close()

    # ------------------------------------------------------------------ #
    def creer_session(self, objectif: str, mots_cles: Sequence[str], urls: Sequence[str],
                      sujet: str = "") -> int:
        return self.con.execute(
            "INSERT INTO sessions_scraping (date_debut, objectif, mots_cles, urls, sujet, statut) "
            "VALUES (?, ?, ?, ?, ?, 'en cours') RETURNING session_id",
            [datetime.now(), objectif, list(mots_cles), list(urls), sujet],
        ).fetchone()[0]

    def cloturer_session(self, session_id: int, nb_pages: int, statut: str = "terminé"):
        self.con.execute(
            "UPDATE sessions_scraping SET date_fin = ?, nb_pages = ?, statut = ? WHERE session_id = ?",
            [datetime.now(), nb_pages, statut, session_id],
        )

    def enregistrer_schema(self, session_id: int, schema: dict, fournisseur: str):
        self.con.execute(
            "UPDATE sessions_scraping SET schema_json = ?, fournisseur_ia = ? WHERE session_id = ?",
            [json.dumps(schema, ensure_ascii=False), fournisseur, session_id],
        )

    def inserer_lignes(self, session_id: int, page: PageScrapee, lignes: List[dict]) -> int:
        """Insère les lignes extraites par l'IA pour une page."""
        if lignes:
            maintenant = datetime.now()
            self.con.executemany(
                "INSERT INTO donnees_extraites (session_id, page_id, url_source, domaine, donnees, "
                "date_extraction) VALUES (?, ?, ?, ?, ?, ?)",
                [[session_id, page.id, page.url_source, page.domaine,
                  json.dumps(l, ensure_ascii=False), maintenant] for l in lignes],
            )
        return len(lignes)

    def inserer_pages(self, session_id: int, pages: List[PageScrapee]) -> int:
        """Insère les pages + leurs occurrences de mots-clés (transaction unique).
        L'identifiant attribué est recopié dans `page.id`."""
        self.con.execute("BEGIN TRANSACTION")
        try:
            for p in pages:
                page_id = self.con.execute(
                    """
                    INSERT INTO pages (session_id, url_source, url_racine, domaine, profondeur,
                        date_scraping, titre, contenu_markdown, mots_cles_trouves,
                        score_pertinence_objectif, score_bm25, score_llm, nb_mots,
                        statut_http, moteur, bloque, erreur, hash_contenu)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    RETURNING id
                    """,
                    [session_id, p.url_source, p.url_racine, p.domaine, p.profondeur,
                     p.date_scraping, p.titre, p.contenu_markdown, p.mots_cles_trouves,
                     p.score_pertinence_objectif, p.score_bm25, p.score_llm, p.nb_mots,
                     p.statut_http, p.moteur, p.bloque, p.erreur, p.hash_contenu],
                ).fetchone()[0]
                p.id = page_id
                if p.occurrences:
                    self.con.executemany(
                        "INSERT INTO occurrences_mots_cles VALUES (?, ?, ?, ?, ?)",
                        [[page_id, session_id, p.domaine, mot, n] for mot, n in p.occurrences.items()],
                    )
            self.con.execute("COMMIT")
        except Exception:
            self.con.execute("ROLLBACK")
            raise
        log.info("%d page(s) enregistrée(s) dans %s (session %s)", len(pages), self.chemin, session_id)
        return len(pages)

    def enregistrer_analyses(self, session_id: int, pages: List[PageScrapee]) -> None:
        """Langue, sentiment et concurrents cités des pages déjà insérées."""
        analyses = [[p.id, session_id, p.domaine, p.langue, p.sentiment, p.note_sentiment, p.methode_sentiment]
                    for p in pages if p.langue or p.sentiment]
        cites = [[p.id, session_id, p.domaine, nom, n] for p in pages for nom, n in p.concurrents_cites.items()]
        if analyses:
            self.con.executemany("INSERT INTO analyse_textes VALUES (?, ?, ?, ?, ?, ?, ?)", analyses)
        if cites:
            self.con.executemany("INSERT INTO concurrents_cites VALUES (?, ?, ?, ?, ?)", cites)

    # ------------------------------------------------------------------ #
    def top_pages(self, session_id: int, n: int = 10):
        return self.con.execute(
            """
            SELECT id, domaine, score_pertinence_objectif, titre, url_source, mots_cles_trouves
            FROM pages WHERE session_id = ?
            ORDER BY score_pertinence_objectif DESC NULLS LAST LIMIT ?
            """,
            [session_id, n],
        ).fetchall()

    def exporter_csv(self, session_id: int, dossier: str = "exports") -> List[str]:
        """Exporte les tables de la session en CSV (Power BI, Tableau, Excel...)."""
        Path(dossier).mkdir(parents=True, exist_ok=True)
        sid = int(session_id)  # entier validé -> pas d'injection possible
        fichiers = []
        for nom, requete in {
            "pages": f"SELECT * EXCLUDE (contenu_markdown) FROM pages WHERE session_id = {sid}",
            "occurrences_mots_cles": f"SELECT * FROM occurrences_mots_cles WHERE session_id = {sid}",
            "synthese_domaines": f"SELECT * FROM v_synthese_domaines WHERE session_id = {sid}",
            "analyse_textes": f"SELECT * FROM analyse_textes WHERE session_id = {sid}",
            "concurrents_cites": f"SELECT * FROM concurrents_cites WHERE session_id = {sid}",
            "donnees_extraites": f"SELECT * FROM donnees_extraites WHERE session_id = {sid}",
        }.items():
            chemin = (Path(dossier) / f"session_{sid}_{nom}.csv").as_posix()
            self.con.execute(f"COPY ({requete}) TO '{chemin}' (HEADER, DELIMITER ';')")
            fichiers.append(chemin)
        return fichiers
