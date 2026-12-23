"""RAG : découpage en passages, BM25, embeddings Gemini (simulés), index FAISS, fusion et repli sur BM25."""
import json

import pytest

from tableaux.rag import (EmbeddeurGemini, Passage, RechercheBM25, decouper, fusion_rrf, passages_en_texte)


def passage(cle, texte):
    return Passage(cle, int(cle.split(":")[0]), f"Page {cle}", f"https://a.ma/{cle}", "a.ma", 50.0, texte)


TEXTES = {
    "1:0": "La livraison de Jumia est rapide : commande reçue en deux jours à Casablanca.",
    "2:0": "Les prix des ordinateurs portables Asus baissent cette semaine chez Electroplanet.",
    "3:0": "Le service client répond lentement et la livraison arrive parfois en retard.",
    "4:0": "Marjane ouvre un nouveau magasin à Rabat avec un rayon informatique.",
}


# --------------------------------------------------------------------------- passages et BM25
def test_decoupage_avec_chevauchement():
    mots = " ".join(f"m{i}" for i in range(300))
    morceaux = decouper(mots, taille=150, chevauchement=30)
    assert [len(m.split()) for m in morceaux] == [150, 150, 60]
    assert morceaux[1].split()[0] == "m120"                     # 30 mots repris du passage précédent
    assert decouper("court texte") == ["court texte"] and decouper("") == []


def test_bm25_classe_les_passages_qui_parlent_de_la_demande():
    passages = [passage(c, t) for c, t in TEXTES.items()]
    resultats = RechercheBM25(passages).chercher("livraison en retard", k=3)
    cles = [passages[i].cle for i, _ in resultats]
    assert cles[:2] == ["3:0", "1:0"]                           # « livraison » et « retard » avant « livraison » seul
    assert "2:0" not in cles and "4:0" not in cles              # aucun mot commun : pas de score


def test_fusion_rrf():
    fusion = fusion_rrf(["a", "b", "c"], ["c", "a", "d"])
    assert [c for c, _ in fusion][:2] == ["a", "c"]             # bien classés des deux côtés
    assert {c for c, _ in fusion} == {"a", "b", "c", "d"}


def test_passages_en_texte_numerotes():
    texte = passages_en_texte([passage("1:0", "abc"), passage("2:0", "def")])
    assert texte.splitlines() == ["[1] Page 1:0 (https://a.ma/1:0) : abc", "[2] Page 2:0 (https://a.ma/2:0) : def"]


# --------------------------------------------------------------------------- embeddings Gemini (HTTP simulé)
class FausseReponse:
    def __init__(self, code, donnees=None):
        self.status_code, self.donnees, self.text = code, donnees, "quota"

    def json(self):
        return self.donnees


def refus(par_jour=False, delai="7s"):
    return FausseReponse(429, {"error": {"code": 429, "message": "Quota exceeded for metric embed tokens", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
            {"quotaId": "EmbedContentRequestsPerDayPerProject" if par_jour else "EmbedTokensPerMinutePerProject"}]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delai}]}})


class FauxHTTP:
    def __init__(self, codes=()):
        self.codes, self.corps = list(codes), []

    def post(self, url, json, timeout, headers):
        self.corps.append((url, json, headers))
        if self.codes:
            code = self.codes.pop(0)
            return code if isinstance(code, FausseReponse) else FausseReponse(code)
        return FausseReponse(200, {"embeddings": [{"values": [3.0, 4.0] + [0.0] * 6} for _ in json["requests"]]})


def test_embeddings_gemini_requete_et_normalisation(monkeypatch):
    pytest.importorskip("numpy")
    monkeypatch.setattr("tableaux.rag.time.sleep", lambda s: None)
    http = FauxHTTP(codes=[429])                                  # quota dépassé une fois, puis réussite
    e = EmbeddeurGemini("cle-test", "gemini-embedding-001", dimension=8, session=http)
    v = e.vecteurs(["un passage", "un autre"], "RETRIEVAL_DOCUMENT", ["Titre 1", ""])
    assert v.shape == (2, 8) and abs(float(v[0][0]) - 0.6) < 1e-6 and abs(float(v[0][1]) - 0.8) < 1e-6
    url, corps, entetes = http.corps[-1]
    assert url.endswith("/models/gemini-embedding-001:batchEmbedContents") and len(http.corps) == 2
    assert entetes == {"x-goog-api-key": "cle-test"}
    r0, r1 = corps["requests"]
    assert r0 == {"model": "models/gemini-embedding-001", "content": {"parts": [{"text": "un passage"}]},
                  "taskType": "RETRIEVAL_DOCUMENT", "outputDimensionality": 8, "title": "Titre 1"}
    assert "title" not in r1
    with pytest.raises(RuntimeError, match="HTTP 400"):
        EmbeddeurGemini("k", dimension=8, session=FauxHTTP(codes=[400])).vecteurs(["x"], "RETRIEVAL_QUERY")


def test_refus_de_quota_attente_indiquee_et_lots_reduits(monkeypatch):
    pytest.importorskip("numpy")
    attentes = []
    monkeypatch.setattr("tableaux.rag.time.sleep", attentes.append)
    http = FauxHTTP(codes=[refus(delai="7s")])
    v = EmbeddeurGemini("k", dimension=8, par_lot=20, session=http).vecteurs([f"passage {i}" for i in range(30)])
    assert v.shape == (30, 8) and attentes[0] == 7.0                 # délai donné par Google
    assert [len(c["requests"]) for _, c, _ in http.corps] == [20, 10, 10, 10]   # lots réduits de moitié


def test_quota_du_jour_epuise_arret_immediat(monkeypatch):
    from tableaux.rag import QuotaEpuise
    monkeypatch.setattr("tableaux.rag.time.sleep", lambda s: pytest.fail("pas d'attente"))
    with pytest.raises(QuotaEpuise, match="du jour"):
        EmbeddeurGemini("k", dimension=8, session=FauxHTTP(codes=[refus(par_jour=True)])).vecteurs(["x"])


def test_texte_nettoye_avant_vectorisation():
    from tableaux.rag import texte_pour_vecteur
    t = "## Prix ![logo](https://a.ma/l.png) voir [la fiche](https://a.ma/p/1) ou https://b.ma/x | **51,77 €**"
    assert texte_pour_vecteur(t) == "Prix voir la fiche ou 51,77 €"
    assert len(texte_pour_vecteur("mot " * 1000)) == 1200


# --------------------------------------------------------------------------- de bout en bout (DuckDB + FAISS)
class FauxEmbeddeur:
    """Vecteurs par sac de mots haché : deux textes qui partagent des mots sont proches."""
    modele = "faux"

    def __init__(self, panne=False):
        self.panne, self.appels = panne, 0

    def vecteurs(self, textes, tache="RETRIEVAL_DOCUMENT", titres=None):
        import numpy as np
        if self.panne:
            raise RuntimeError("quota dépassé")
        self.appels += 1
        m = np.zeros((len(textes), 64), dtype="float32")
        for i, t in enumerate(textes):
            for mot in t.lower().replace(":", " ").split():
                m[i, sum(map(ord, mot.strip(".,"))) % 64] += 1
        return m / np.clip(np.linalg.norm(m, axis=1, keepdims=True), 1e-12, None)


@pytest.fixture
def etude(tmp_path):
    pytest.importorskip("duckdb")
    from radar.stockage.database import BaseDeDonnees
    chemin = str(tmp_path / "rag.duckdb")
    with BaseDeDonnees(chemin) as db:
        sid = db.creer_session("Réputation de Jumia", ["jumia"], ["https://a.ma"])
        for i, texte in enumerate(TEXTES.values()):
            db.con.execute("INSERT INTO pages (session_id, url_source, domaine, date_scraping, moteur, bloque, "
                           "score_pertinence_objectif, titre, contenu_markdown) VALUES (?, ?, 'a.ma', now(), "
                           "'patchright', false, ?, ?, ?)", [sid, f"https://a.ma/{i}", 90 - i, f"Page {i}", texte])
        db.con.execute("INSERT INTO pages (session_id, url_source, domaine, date_scraping, moteur, bloque, "
                       "contenu_markdown) VALUES (?, 'https://b.ma', 'b.ma', now(), 'patchright', true, "
                       "'livraison bloquée')", [sid])
        db.con.execute("INSERT INTO pages (session_id, url_source, domaine, date_scraping, moteur, bloque, "   # en double
                       "score_pertinence_objectif, titre, contenu_markdown) VALUES (?, 'https://www.a.ma/2/', 'a.ma', "
                       "now(), 'rss', false, 10, 'Copie', 'La livraison arrive en retard, copie.')", [sid])
        db.con.execute("INSERT INTO pages (session_id, url_source, domaine, date_scraping, moteur, bloque, "   # même texte
                       "score_pertinence_objectif, titre, contenu_markdown) VALUES (?, 'https://a.ma/3?page=2', 'a.ma', "
                       "now(), 'patchright', false, 5, 'Page 3 triée', ?)", [sid, TEXTES["4:0"]])
    return chemin, sid, tmp_path / "rag"


def test_recherche_bm25_sur_une_etude(etude):
    from tableaux.base import SourceDuckDB
    from tableaux.rag import passages_etude, retrouver
    chemin, sid, racine = etude
    with SourceDuckDB(chemin) as source:
        assert len(passages_etude(source, sid)) == 4                # page bloquée, page en double et passage répété ignorés
        rech = retrouver(source, sid, "livraison en retard", k=2, mode="bm25", racine=racine)
    assert rech.mode == "bm25" and [p.url for p in rech.passages] == ["https://a.ma/2", "https://a.ma/0"]
    assert rech.passages[0].score > rech.passages[1].score > 0
    assert not racine.exists()                                       # BM25 n'a besoin d'aucun index


def test_index_faiss_et_recherche_hybride(etude):
    pytest.importorskip("faiss")
    from tableaux.base import SourceDuckDB
    from tableaux.rag import IndexFAISS, retrouver
    chemin, sid, racine = etude
    emb = FauxEmbeddeur()
    with SourceDuckDB(chemin) as source:
        rech = retrouver(source, sid, "livraison retard", k=3, mode="faiss", embeddeur=emb, racine=racine)
        assert rech.mode == "faiss" and rech.passages[0].url in ("https://a.ma/2", "https://a.ma/0")
        assert (racine / f"session_{sid}" / "index.faiss").exists()
        meta = json.loads((racine / f"session_{sid}" / "passages.json").read_text())
        assert meta["modele"] == "faux" and len(meta["cles"]) == 4
        appels = emb.appels
        rech = retrouver(source, sid, "livraison retard", k=3, mode="hybride", embeddeur=emb, racine=racine)
        assert emb.appels == appels + 1                              # index réutilisé : seule la demande est vectorisée
        assert rech.mode == "hybride" and rech.passages[0].url == "https://a.ma/2"
    assert IndexFAISS.charger(sid, racine).index.ntotal == 4


def test_au_plus_deux_passages_par_page(etude, monkeypatch):
    from tableaux import rag
    from tableaux.base import SourceDuckDB
    chemin, sid, racine = etude
    with SourceDuckDB(chemin) as source:
        passages = rag.passages_etude(source, sid)
    suites = ["colis suivi transporteur", "magasin retrait Casablanca", "facture paiement virement",
              "garantie échange atelier", "commande express Rabat"]      # textes différents : pas des quasi-doublons
    longs = [rag.Passage(f"9:{i}", 9, "Longue", "https://c.ma", "c.ma", 99.0, f"livraison retard {t}")
             for i, t in enumerate(suites)]
    monkeypatch.setattr(rag, "passages_etude", lambda s, i: longs + passages)
    rech = rag.retrouver(None, sid, "livraison retard", k=4, mode="bm25", racine=racine)
    assert sum(p.page_id == 9 for p in rech.passages) == 2 and len(rech.passages) == 4


def test_quasi_doublons_ecartes(etude, monkeypatch):
    from tableaux import rag
    base = "Garantie paiement et livraison partout au Maroc en 24 à 48 heures avec suivi du colis et retrait en magasin"
    variantes = [rag.Passage(f"{20 + i}:0", 20 + i, "UltraPC", f"https://u.ma/pc?page={i}", "u.ma", 80.0,
                             f"{base} produit {i} {i * 3}") for i in range(3)]
    autre = rag.Passage("30:0", 30, "Iris", "https://i.ma", "i.ma", 70.0, "Délais de livraison : 3 jours ouvrés")
    monkeypatch.setattr(rag, "passages_etude", lambda s, i: variantes + [autre])
    rech = rag.retrouver(None, 1, "livraison au Maroc", k=4, mode="bm25", racine=etude[2])
    assert [p.titre for p in rech.passages] == ["UltraPC", "Iris"]    # une seule des trois pages triées


def test_repli_sur_bm25_si_les_embeddings_echouent(etude):
    from tableaux.base import SourceDuckDB
    from tableaux.rag import retrouver
    chemin, sid, racine = etude
    with SourceDuckDB(chemin) as source:
        rech = retrouver(source, sid, "livraison retard", k=2, mode="hybride", embeddeur=FauxEmbeddeur(panne=True),
                         racine=racine)
    assert rech.mode == "bm25" and rech.passages[0].url == "https://a.ma/2"
    assert "recherche par le sens indisponible" in rech.remarques[0]


def test_dossier_de_faits_avec_passages_de_la_demande(etude):
    from tableaux.base import SourceDuckDB
    from tableaux.faits import rassembler
    from tableaux.reponses import consigne_reponse
    chemin, sid, racine = etude
    with SourceDuckDB(chemin) as source:
        faits = rassembler(source, sid, demande="que disent les clients de la livraison ?", mode="bm25")
    texte = faits.en_texte()
    assert faits.recherche == "bm25" and "Passages retrouvés pour la demande (recherche bm25" in texte
    assert "[1] Page" in texte and "livraison" in texte and faits.sources[0]["numero"] == 1
    assert "PASSAGES DES PAGES COLLECTÉES" in consigne_reponse("q", "r", "[1] x") and \
        "PASSAGES" not in consigne_reponse("q", "r")


# --------------------------------------------------------------------------- sources et chiffres des passages
def test_pages_de_tri_comptent_comme_une_seule_page(monkeypatch, tmp_path):
    from tableaux import rag
    variantes = [rag.Passage(f"{40 + i}:{j}", 40 + i, "UltraPC", f"https://www.ultrapc.ma/15-pc?{q}", "ultrapc.ma",
                             80.0, f"livraison {mot} {j}")
                 for i, q in enumerate(["order=asc&page=3", "page=3", "order=desc&page=3"])
                 for j, mot in enumerate(["colis suivi", "retrait magasin", "crédit mois"])]
    autre = rag.Passage("50:0", 50, "Iris", "https://iris.ma", "iris.ma", 70.0, "livraison en trois jours ouvrés")
    monkeypatch.setattr(rag, "passages_etude", lambda s, i: variantes + [autre])
    rech = rag.retrouver(None, 1, "livraison", k=6, mode="bm25", racine=tmp_path)
    assert sum(p.titre == "UltraPC" for p in rech.passages) == 2 and rech.passages[-1].titre == "Iris"


def test_sources_regroupees_par_page():
    from tableaux.rag import page_de_base, regrouper_sources
    assert page_de_base("https://www.ultrapc.ma/15-pc?order=asc&page=3") == "ultrapc.ma/15-pc"
    sources = [{"numero": 1, "titre": "UltraPC", "url": "https://ultrapc.ma/15-pc?page=3"},
               {"numero": 2, "titre": "UltraPC", "url": "https://www.ultrapc.ma/15-pc?order=desc"},
               {"numero": 3, "titre": "Accueil", "url": "https://ultrapc.ma/"},
               {"numero": 4, "titre": "Iris", "url": "https://iris.ma/x"}]
    assert regrouper_sources(sources, [1, 2, 4]) == [([1, 2], "UltraPC", "https://ultrapc.ma/15-pc?page=3"),
                                                     ([4], "Iris", "https://iris.ma/x")]
    assert len(regrouper_sources(sources)) == 3                       # sans liste : toutes les sources


def test_chiffres_repris_des_passages_ne_sont_pas_suspects():
    from tableaux.reponses import chiffres_non_verifies, nombres_des_passages
    passages = [passage("1:0", "Livraison partout au Maroc en 24 à 48 h, crédit à 0 % sur 12, 18 ou 24 mois."),
                passage("2:0", "Prix de 3 899,00 MAD à 40 429,00 MAD.")]
    connus = nombres_des_passages(passages)
    reponse = "UltraPC livre en 24 à 48 h, crédit sur 12, 18 ou 24 mois, de 3 899 à 40 429,00 MAD ; 72 h ailleurs."
    assert chiffres_non_verifies(reponse, connus) == ["72"]           # seul le chiffre absent des pages reste
