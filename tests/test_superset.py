"""Tables d'indicateurs pour Superset (tableaux/superset.py) : DuckDB -> PostgreSQL, sans vrai PostgreSQL."""
import logging
import math
from datetime import date, datetime

import pandas as pd
import pytest

from tableaux import superset as S
from tableaux.catalogue import Colonne


def test_valeurs_python():
    import numpy as np
    assert S.python(np.float64(2.5)) == 2.5 and S.python(np.bool_(True)) is True
    assert S.python(float("nan")) is None and S.python(pd.NaT) is None and S.python(None) is None
    assert S.python(pd.Timestamp("2026-01-03 10:00")) == datetime(2026, 1, 3, 10, 0)
    assert S.nombre("12.5") == 12.5 and S.nombre("abc") is None and S.nombre(True) is None
    assert S.date_valeur(date(2026, 2, 1)) == datetime(2026, 2, 1) and S.date_valeur("x") is None


def test_format_long_une_cellule_par_ligne():
    df = pd.DataFrame([{"modele": "HP 250", "prix": 4999.0, "date": pd.Timestamp("2026-01-03"),
                        "domaine": "ultrapc.ma", "url_source": "https://u.ma/1"},
                       {"modele": "Asus", "prix": float("nan"), "date": pd.NaT,
                        "domaine": "iris.ma", "url_source": "https://i.ma/2"}])
    cols = [Colonne("modele", "texte"), Colonne("prix", "nombre"), Colonne("date", "date"),
            Colonne("domaine", "texte"), Colonne("url_source", "texte")]
    lignes = S.en_format_long(df, cols, 7, "PC", "lignes")
    assert [(l[3], l[4], l[5]) for l in lignes] == [(1, "ultrapc.ma", "modele"), (1, "ultrapc.ma", "prix"),
                                                    (1, "ultrapc.ma", "date"), (2, "iris.ma", "modele")]
    prix = lignes[1]
    assert prix[:3] == [7, "PC", "lignes"] and prix[6] == "nombre" and prix[8] == 4999.0 and prix[9] is None
    assert lignes[2][9] == datetime(2026, 1, 3) and lignes[0][8] is None


class FauxCurseur:
    def __init__(self):
        self.ordres, self.lignes = [], {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def execute(self, requete):
        self.ordres.append(requete)

    def executemany(self, requete, lignes):
        self.ordres.append(requete)
        self.lignes.setdefault(len(self.lignes), list(lignes))


class FauxPostgres:
    def __init__(self):
        self.curseur, self.transactions = FauxCurseur(), 0

    def transaction(self):
        self.transactions += 1
        return self.curseur                       # même protocole de contexte

    def cursor(self):
        return self.curseur


def test_synchronisation_de_bout_en_bout(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("psycopg")
    from radar.config import PageScrapee
    from radar.stockage.database import BaseDeDonnees
    from sources import fichiers
    from tableaux.base import SourceDuckDB

    chemin = str(tmp_path / "s.duckdb")
    with BaseDeDonnees(chemin) as db:
        sid = db.creer_session("Comparer les prix des PC portables", ["pc portable"], [], sujet="PC portables")
        page = PageScrapee(url_source="https://u.ma/pc", url_racine="https://u.ma/", domaine="u.ma", profondeur=0,
                           date_scraping=datetime(2026, 12, 1), titre="PC portables", statut_http=200,
                           contenu_markdown="PC portable HP 250 à 4999 DH", moteur="patchright")
        db.inserer_pages(sid, [page])
        (t,) = fichiers.lire(b"Produit;Prix\nHP 250;4 999 DH\nAsus;7 999 DH\n", "ventes.csv")
        fichiers.enregistrer(db.con, sid, [t])
        db.cloturer_session(sid, 1)

    pg = FauxPostgres()
    with SourceDuckDB(chemin) as source:
        comptes = S.synchroniser(source, pg)
    assert pg.transactions == 1                                   # tout ou rien pour Superset
    assert comptes["sr_etudes"] == 1 and comptes["sr_pages"] == 1
    assert comptes["sr_valeurs"] == 4                             # 2 lignes x (Produit, Prix)
    assert set(comptes) == {"sr_etudes", "sr_valeurs", "sr_pages", "sr_sentiment", "sr_concurrents",
                            "sr_mots_cles", "sr_series"}
    toutes = [l for lot in pg.curseur.lignes.values() for l in lot]
    etude = next(l for l in toutes if len(l) == len(S.COLONNES_ETUDES))
    assert etude[:2] == [sid, "PC portables"] and etude[6] == 1 and etude[8] == 1
    prix = [l for l in toutes if len(l) == len(S.COLONNES_VALEURS) and l[5] == "Prix"]
    assert sorted(l[8] for l in prix) == [4999.0, 7999.0] and prix[0][2] == "fichier_ventes"


def test_sans_postgres_la_collecte_continue(monkeypatch, caplog):
    pytest.importorskip("duckdb")
    from radar.main import synchroniser_superset
    monkeypatch.delenv("PG_DSN", raising=False)
    synchroniser_superset(object(), logging.getLogger("t"))       # rien, sans erreur
    monkeypatch.setenv("PG_DSN", "postgresql://x:y@hote-inexistant:5432/z")
    with caplog.at_level(logging.WARNING):
        synchroniser_superset(object(), logging.getLogger("t"))
    assert "Tables Superset non mises à jour" in caplog.text
