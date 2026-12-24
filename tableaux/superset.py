"""Tables d'indicateurs pour Superset : les jeux de données de chaque étude, copiés de DuckDB vers PostgreSQL.

Superset lit PostgreSQL (connexion « Sentinelle Radar », infra/superset/demarrer.sh) ; les données de l'étude sont
dans DuckDB. Ce module recopie, pour TOUTES les études, les jeux du catalogue (tableaux/catalogue.py) :

- sr_etudes        : une ligne par étude (nom, objectif, dates, nombre de pages et de lignes) ;
- sr_pages, sr_sentiment, sr_concurrents, sr_mots_cles, sr_series : colonnes fixes, comme dans le catalogue,
  plus session_id et etude (nom de l'étude) pour filtrer dans Superset ;
- sr_valeurs       : tableau extrait par l'IA et tableaux importés (CSV, Excel), dont les colonnes changent d'une
  étude à l'autre, en format long : une cellule par ligne (jeu, ligne, domaine, colonne, valeur texte, nombre
  ou date). Dans Superset : filtre « colonne = prix », moyenne de valeur_nombre par domaine.

Toutes les tables sr_ sont recréées à chaque synchronisation, dans une seule transaction : Superset ne voit jamais
une copie à moitié faite. Les tables de Doua (sessions, crawl_pages) ne sont pas touchées.

    docker compose exec radar python -m tableaux.superset
"""
from __future__ import annotations

import argparse
import logging
import math
import os
import sys
from datetime import date, datetime

log = logging.getLogger(__name__)

PREFIXE = "sr_"
JEUX_FIXES = ("pages", "sentiment", "concurrents", "mots_cles", "series")
TYPES_PG = {"texte": "text", "nombre": "double precision", "date": "timestamp", "booleen": "boolean"}
COLONNES_VALEURS = [("session_id", "integer"), ("etude", "text"), ("jeu", "text"), ("ligne", "integer"),
                    ("domaine", "text"), ("colonne", "text"), ("type", "text"), ("valeur_texte", "text"),
                    ("valeur_nombre", "double precision"), ("valeur_date", "timestamp")]
COLONNES_ETUDES = [("session_id", "integer"), ("etude", "text"), ("objectif", "text"), ("entite", "text"),
                   ("date_debut", "timestamp"), ("date_fin", "timestamp"), ("nb_pages", "integer"),
                   ("nb_lignes", "integer"), ("nb_tableaux_importes", "integer")]
MAX_TEXTE = 2000                     # une cellule de texte trop longue n'aide pas un graphique


def python(v):
    """Valeur pandas / numpy -> valeur Python simple pour PostgreSQL (NaN, NaT -> None)."""
    if v is None:
        return None
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):       # numpy.float64, numpy.bool_…
        try:
            v = v.item()
        except (ValueError, AttributeError):
            pass
    if isinstance(v, float) and math.isnan(v):
        return None
    if hasattr(v, "to_pydatetime"):                                  # pandas.Timestamp
        try:
            return None if str(v) == "NaT" else v.to_pydatetime()
        except ValueError:
            return None
    if str(v) == "NaT":
        return None
    return v


def nombre(v):
    v = python(v)
    if isinstance(v, bool) or v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def date_valeur(v):
    v = python(v)
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    return None


def en_format_long(df, colonnes, session_id: int, etude: str, jeu: str) -> list[list]:
    """Une ligne par cellule non vide : [session_id, etude, jeu, ligne, domaine, colonne, type, texte, nombre, date]."""
    types = {c.nom: c.type for c in colonnes}
    domaine_col = "domaine" if "domaine" in df.columns else ("site_source" if "site_source" in df.columns else None)
    lignes = []
    for i, rangee in enumerate(df.to_dict("records"), 1):
        domaine = python(rangee.get(domaine_col)) if domaine_col else None
        for nom, v in rangee.items():
            v = python(v)
            if v is None or nom in ("url_source", "adresse_source") or nom == domaine_col:
                continue
            type_ = types.get(nom, "texte")
            texte = str(v)[:MAX_TEXTE]
            lignes.append([session_id, etude, jeu, i, domaine, nom, type_, texte,
                           nombre(v) if type_ == "nombre" else None,
                           date_valeur(v) if type_ == "date" else None])
    return lignes


def _creer(cur, sql_mod, table: str, colonnes: list[tuple[str, str]]) -> None:
    cur.execute(sql_mod.SQL("DROP TABLE IF EXISTS {}").format(sql_mod.Identifier(table)))
    cur.execute(sql_mod.SQL("CREATE TABLE {} ({})").format(
        sql_mod.Identifier(table),
        sql_mod.SQL(", ").join(sql_mod.SQL("{} {}").format(sql_mod.Identifier(n), sql_mod.SQL(t))
                               for n, t in colonnes)))


def _inserer(cur, sql_mod, table: str, noms: list[str], lignes: list[list]) -> None:
    if not lignes:
        return
    requete = sql_mod.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql_mod.Identifier(table), sql_mod.SQL(", ").join(sql_mod.Identifier(n) for n in noms),
        sql_mod.SQL(", ").join(sql_mod.Placeholder() for _ in noms))
    cur.executemany(requete, lignes)


def rassembler(source) -> dict:
    """Lit toutes les études dans DuckDB : {table: (colonnes, lignes)} prêtes pour PostgreSQL."""
    from tableaux.catalogue import FIXES, construire

    etudes = source.executer("""SELECT session_id, COALESCE(NULLIF(sujet, ''), objectif) AS etude, objectif,
                                       date_debut, date_fin FROM sessions_scraping ORDER BY session_id""")
    fixes = {nom: [("session_id", "integer"), ("etude", "text")]
             + [(c.nom, TYPES_PG.get(c.type, "text")) for c in FIXES[nom][1]] for nom in JEUX_FIXES}
    sortie = {PREFIXE + "etudes": (COLONNES_ETUDES, []), PREFIXE + "valeurs": (COLONNES_VALEURS, [])}
    for nom in JEUX_FIXES:
        sortie[PREFIXE + nom] = (fixes[nom], [])

    for e in etudes.itertuples():
        sid, nom_etude = int(e.session_id), str(e.etude or f"Étude {e.session_id}")
        try:
            catalogue, requetes = construire(source, sid)
        except Exception as exc:                       # une étude abîmée ne bloque pas les autres
            log.warning("Étude %s ignorée : %s", sid, exc)
            continue
        importes = 0
        for jeu_nom, sql in requetes.items():
            jeu = catalogue.jeux.get(jeu_nom)
            if jeu is None or not jeu.nb_lignes:
                continue
            df = source.executer(sql, [sid])
            if jeu_nom in JEUX_FIXES:
                cols = [n for n, _ in fixes[jeu_nom]][2:]
                sortie[PREFIXE + jeu_nom][1].extend(
                    [sid, nom_etude] + [python(r.get(c)) for c in cols] for r in df.to_dict("records"))
            else:                                      # lignes (IA) et fichier_… (importés)
                importes += jeu_nom.startswith("fichier_")
                sortie[PREFIXE + "valeurs"][1].extend(en_format_long(df, jeu.colonnes, sid, nom_etude, jeu_nom))
        pages = catalogue.jeux.get("pages")
        lignes = catalogue.jeux.get("lignes")
        sortie[PREFIXE + "etudes"][1].append(
            [sid, nom_etude, python(e.objectif), catalogue.entite, python(e.date_debut), python(e.date_fin),
             pages.nb_lignes if pages else 0, lignes.nb_lignes if lignes else 0, importes])
    return sortie


def ecrire(connexion, tables: dict) -> dict:
    """Recrée les tables sr_ dans PostgreSQL (une transaction). Retourne {table: nombre de lignes}."""
    from psycopg import sql as sql_mod
    with connexion.transaction(), connexion.cursor() as cur:
        for table, (colonnes, lignes) in tables.items():
            _creer(cur, sql_mod, table, colonnes)
            _inserer(cur, sql_mod, table, [n for n, _ in colonnes], lignes)
    return {t: len(l) for t, (_, l) in tables.items()}


def synchroniser(source=None, connexion=None, chemin_db: str = "data/scraping.duckdb") -> dict:
    """DuckDB -> PostgreSQL pour toutes les études. Ouvre ce qui n'est pas fourni (base en lecture seule, PG_DSN)."""
    fermer_source = fermer_pg = False
    if source is None:
        from tableaux.base import SourceDuckDB
        source, fermer_source = SourceDuckDB(chemin_db), True
    if connexion is None:
        import psycopg
        from radar.stockage.plateforme import encoder_url
        dsn = os.environ.get("PG_DSN")
        if not dsn:
            raise RuntimeError("PG_DSN absent : la synchronisation se lance dans le conteneur radar")
        connexion = psycopg.connect(encoder_url(dsn), autocommit=True, connect_timeout=5, client_encoding="utf8")
        fermer_pg = True
    try:
        return ecrire(connexion, rassembler(source))
    finally:
        if fermer_source:
            source.fermer()
        if fermer_pg:
            connexion.close()


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    p = argparse.ArgumentParser(prog="python -m tableaux.superset",
                                description="Copie les jeux de données des études vers PostgreSQL (Superset)")
    p.add_argument("--db", default="data/scraping.duckdb")
    a = p.parse_args(argv)
    try:
        comptes = synchroniser(chemin_db=a.db)
    except Exception as exc:
        texte = str(exc)
        if "lock" in texte.lower():
            texte = "une collecte écrit dans la base : relancez quand elle sera terminée"
        print(f"Synchronisation impossible : {texte}")
        return 1
    for table, n in comptes.items():
        print(f"{table:20s} {n:6d} ligne(s)")
    print("Tables prêtes pour Superset (connexion « Sentinelle Radar », schéma public).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
