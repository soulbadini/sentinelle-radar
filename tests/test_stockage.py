"""Tests du stockage.  python -m pytest tests/test_stockage.py -v"""
import os
import uuid
from datetime import datetime

import pytest

from radar.config import PageScrapee
from radar.stockage import plateforme
from radar.stockage.hdfs import StockageHDFS
from radar.stockage.qualite import analyser

SCHEMA = {"entite": "livre", "criteres": "tous",
          "colonnes": [{"nom": "titre", "type": "texte"}, {"nom": "prix", "type": "nombre"}]}


def page():
    return PageScrapee(url_source="https://exemple.test/a", url_racine="https://exemple.test",
                       domaine="exemple.test", profondeur=0, date_scraping=datetime.now(),
                       titre="Essai", contenu_markdown="# Contenu accentué é", nb_mots=2)


def collecter(base):
    p = page()
    sid = base.creer_session("objectif de test", ["livre"], [p.url_racine], sujet="TEST")
    base.enregistrer_schema(sid, SCHEMA, "test")
    base.inserer_pages(sid, [p])
    base.inserer_lignes(sid, p, [{"titre": "A", "prix": 10.0}, {"titre": "B", "prix": None}])
    base.cloturer_session(sid, 1)
    return sid, p


# ---------- Qualité ----------
def test_doublon_detecte():
    l = ("u", {"titre": "A", "prix": 1.0})
    assert analyser([l, l], SCHEMA)["doublons"] == 1


def test_ligne_vide_et_incomplete():
    r = analyser([("u", {"titre": "", "prix": None}), ("u", {"titre": "A", "prix": None})], SCHEMA)
    assert (r["vides"], r["incompletes"], r["manquants_par_colonne"]) == (1, 1, {"prix": 1})


def test_valeur_mal_formee_et_provenance():
    r = analyser([("", {"titre": "A", "prix": "dix"})], SCHEMA)
    assert (r["mal_formees"], r["sans_provenance"]) == (1, 1)


def test_prix_zero_n_est_pas_vide():
    assert analyser([("u", {"titre": "A", "prix": 0})], SCHEMA)["incompletes"] == 0


# ---------- Pannes et chemins ----------
def test_non_regression_duckdb_sans_les_bases(tmp_path, monkeypatch):
    for v in ("PG_DSN", "MONGO_URI", "HDFS_URL"):
        monkeypatch.delenv(v, raising=False)
    with plateforme.BasePlateforme(str(tmp_path / "t.duckdb")) as base:
        sid, _ = collecter(base)
        assert len(base.top_pages(sid)) == 1
        assert base.con.execute("SELECT COUNT(*) FROM donnees_extraites").fetchone()[0] == 2


def test_bases_en_panne_sans_arret(tmp_path, monkeypatch):
    monkeypatch.setenv("PG_DSN", "postgresql://x:x@127.0.0.1:1/x")
    monkeypatch.setenv("HDFS_URL", "http://127.0.0.1:1")
    monkeypatch.delenv("MONGO_URI", raising=False)
    with plateforme.BasePlateforme(str(tmp_path / "t.duckdb")) as base:
        collecter(base)
        assert base.pg is None and "HDFS" in base.erreurs


def test_chemin_hdfs_range_par_session_et_site():
    h = StockageHDFS("http://x", "root", "/racine/")
    assert h.chemin("abc", "site.ma:80", "p.md") == "/racine/abc/site.ma_80/p.md"


def test_mot_de_passe_avec_caracteres_speciaux():
    url = plateforme.encoder_url("postgresql://moi:a@b:c/d#e%f@postgres:5432/base")
    assert url == "postgresql://moi:a%40b%3Ac%2Fd%23e%25f@postgres:5432/base"


# ---------- Intégration (dans le conteneur, avec les vraies bases) ----------
@pytest.mark.integration
@pytest.mark.skipif(not all(os.getenv(v) for v in ("PG_DSN", "MONGO_URI", "HDFS_URL")),
                    reason="PostgreSQL, MongoDB et HDFS requis (lancer dans le conteneur radar)")
def test_integration_trois_bases(tmp_path):
    with plateforme.BasePlateforme(str(tmp_path / "t.duckdb")) as base:
        _, p = collecter(base)
        uid = base.uid
        try:
            assert not base.erreurs
            assert base.pg.con.execute("SELECT COUNT(*) FROM crawl_pages WHERE uid=%s", [uid]).fetchone()[0] == 1
            assert base.mongo.db.lignes.count_documents({"uid": uid}) == 2
            chemin = base.hdfs.chemin(uid, p.domaine, f"page_{p.id}.md")
            assert base.hdfs.lire(chemin) == p.contenu_markdown
        finally:   # ne laisse pas de données de test
            base.pg.con.execute("DELETE FROM sessions WHERE uid=%s", [uid])
            for c in ("lignes", "schemas", "rapports_qualite"):
                base.mongo.db[c].delete_many({"uid": uid})
            base.hdfs.http.delete(f"{base.hdfs.url}/webhdfs/v1{base.hdfs.racine}/{uid}", timeout=15,
                                  params={"op": "DELETE", "recursive": "true", "user.name": "root"})
