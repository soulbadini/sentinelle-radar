"""PostgreSQL : sessions, pages explorées et indicateurs (lus par Superset)."""
from __future__ import annotations

from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    uid            text PRIMARY KEY,
    sujet          text,
    objectif       text,
    mots_cles      text[],
    urls           text[],
    date_debut     timestamp NOT NULL,
    date_fin       timestamp,
    nb_pages       integer DEFAULT 0,
    statut         text,
    fournisseur_ia text,
    qualite        jsonb
);
CREATE TABLE IF NOT EXISTS crawl_pages (
    uid           text NOT NULL REFERENCES sessions(uid) ON DELETE CASCADE,
    page_id       bigint NOT NULL,
    url_source    text NOT NULL,
    domaine       text,
    profondeur    integer,
    date_scraping timestamp,
    titre         text,
    score         double precision,
    nb_mots       integer,
    statut_http   integer,
    bloque        boolean,
    erreur        text,
    hash_contenu  text,
    PRIMARY KEY (uid, page_id)
);
CREATE OR REPLACE VIEW v_indicateurs_domaines AS
SELECT uid, domaine,
       COUNT(*) AS nb_pages,
       COUNT(*) FILTER (WHERE bloque OR erreur IS NOT NULL) AS nb_echecs,
       ROUND(AVG(score)::numeric, 2) AS score_moyen,
       SUM(nb_mots) AS total_mots
FROM crawl_pages GROUP BY uid, domaine;
"""


def _texte(v):
    return v.replace("\x00", "") if isinstance(v, str) else v


class StockagePostgres:
    def __init__(self, dsn: str):
        self.con = psycopg.connect(dsn, autocommit=True, connect_timeout=5, client_encoding="utf8")
        self.con.execute(SCHEMA)

    def creer_session(self, uid, sujet, objectif, mots_cles, urls):
        self.con.execute(
            "INSERT INTO sessions (uid, sujet, objectif, mots_cles, urls, date_debut, statut) "
            "VALUES (%s, %s, %s, %s, %s, %s, 'en cours')",
            [uid, sujet, objectif, list(mots_cles), list(urls), datetime.now()])

    def fournisseur(self, uid, nom):
        self.con.execute("UPDATE sessions SET fournisseur_ia = %s WHERE uid = %s", [nom, uid])

    def inserer_pages(self, uid, pages):
        with self.con.transaction(), self.con.cursor() as cur:
            cur.executemany(
                "INSERT INTO crawl_pages VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (uid, page_id) DO NOTHING",
                [[uid, p.id, p.url_source, p.domaine, p.profondeur, p.date_scraping, _texte(p.titre),
                  p.score_pertinence_objectif, p.nb_mots, p.statut_http, p.bloque,
                  _texte(p.erreur), p.hash_contenu] for p in pages])

    def cloturer(self, uid, nb_pages, statut, qualite):
        self.con.execute(
            "UPDATE sessions SET date_fin = %s, nb_pages = %s, statut = %s, qualite = %s WHERE uid = %s",
            [datetime.now(), nb_pages, statut, Jsonb(qualite), uid])

    def fermer(self):
        self.con.close()
