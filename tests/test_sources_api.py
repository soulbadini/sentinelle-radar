"""Tests de YouTube, Wikipédia et de leur ajout au pipeline (sources/). Aucun appel réseau réel."""
import json
from datetime import datetime, timezone

import pytest

from sources import complements, wikipedia, youtube
from sources.http import SourceIndisponible

MAINTENANT = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
CLE = "CLE-SECRETE-DE-TEST"


class Reponse:
    def __init__(self, donnees):
        self.text = json.dumps(donnees)


class FauxClient:
    """get(url, params) : la première règle dont la fonction répond (url, params) -> réponse est utilisée."""

    def __init__(self, regles):
        self.regles = regles
        self.appels = []

    def get(self, url, params=None, **_):
        self.appels.append((url, dict(params or {})))
        for test, rep in self.regles:
            if test(url, params or {}):
                if isinstance(rep, Exception):
                    raise rep
                return Reponse(rep(url, params or {}) if callable(rep) else rep)
        raise SourceIndisponible("HTTP 404", statut=404)


# ------------------------------------------------------------------------------------------------ YouTube
def video(vid, titre, desc=""):
    return {"id": {"videoId": vid}, "snippet": {"title": titre, "description": desc, "channelTitle": "Tech Maroc",
                                               "publishedAt": "2026-12-01T10:00:00Z"}}


def client_youtube(recherche_en=None):
    def recherche(url, p):
        if p["relevanceLanguage"] == "fr":
            return {"items": [video("v1", "Test du Vivobook 15 &amp; prix", "Contact : vendeur@exemple.ma"),
                              video("v2", "Meilleurs PC portables 2026")]}
        return recherche_en or {"items": [video("v1", "doublon")]}

    stats = {"items": [{"id": "v1", "statistics": {"viewCount": "1200", "likeCount": "40", "commentCount": "2"}},
                       {"id": "v2", "statistics": {"viewCount": "300", "likeCount": "5", "commentCount": "0"}}]}
    comms = {"items": [{"id": "c1", "snippet": {"topLevelComment": {"snippet": {
        "textOriginal": "Trop cher chez eux, appelez le 06 12 34 56 78", "likeCount": 3,
        "authorDisplayName": "Karim B.", "authorChannelId": {"value": "UC123"},
        "publishedAt": "2026-12-02T08:00:00Z"}}}}]}
    return FauxClient([
        (lambda u, p: u.endswith("/search"), recherche),
        (lambda u, p: u.endswith("/videos"), stats),
        (lambda u, p: u.endswith("/commentThreads"), comms),
    ])


@pytest.fixture
def cle(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", CLE)
    monkeypatch.delenv("YOUTUBE_QUOTA_ETUDE", raising=False)
    monkeypatch.delenv("YOUTUBE_REGION", raising=False)


def test_youtube_sans_cle_ignore_sans_appel(monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    client = client_youtube()
    res = youtube.chercher(["pc portable"], client=client, maintenant=MAINTENANT)
    assert res.videos == [] and client.appels == [] and "YOUTUBE_API_KEY" in res.erreurs[0]


def test_youtube_videos_statistiques_commentaires(cle):
    client = client_youtube()
    res = youtube.chercher(["pc portable", "laptop"], client=client, maintenant=MAINTENANT)
    assert [v["video_id"] for v in res.videos] == ["v1", "v2"]          # doublon en anglais ignoré
    v1 = res.videos[0]
    assert v1["titre"] == "Test du Vivobook 15 & prix" and v1["vues"] == 1200 and v1["likes"] == 40
    assert v1["description"] == "Contact : [e-mail masqué]"
    assert v1["commentaires"] == [{"texte": "Trop cher chez eux, appelez le [téléphone masqué]", "likes": 3,
                                   "date": "2026-12-02T08:00:00Z"}]           # ni nom ni identifiant d'auteur
    assert res.videos[1]["commentaires"] == []                                # 0 commentaire : pas d'appel
    # 2 recherches (200) + 1 statistiques (1) + 1 commentaires (1)
    assert res.unites == 202 and res.appels == 4 and res.erreurs == []
    recherche = client.appels[0][1]
    assert recherche["q"] == '"pc portable"|laptop' and recherche["publishedAfter"] == "2025-12-16T12:00:00Z"


def test_youtube_region(cle):
    client = client_youtube()
    youtube.chercher(["pc portable"], region="ma", client=client, maintenant=MAINTENANT)
    assert client.appels[0][1]["regionCode"] == "MA"
    client = client_youtube()
    youtube.chercher(["pc portable"], region="Maroc", client=client, maintenant=MAINTENANT)    # invalide : ignoré
    assert "regionCode" not in client.appels[0][1]


def test_youtube_budget_de_quota_respecte(cle, monkeypatch):
    monkeypatch.setenv("YOUTUBE_QUOTA_ETUDE", "150")
    res = youtube.chercher(["pc portable"], client=client_youtube(), maintenant=MAINTENANT)
    assert res.unites <= 150
    assert any("budget de quota" in e for e in res.erreurs)
    assert [v["video_id"] for v in res.videos] == ["v1", "v2"]     # ce qui a été trouvé avant est gardé


def test_youtube_quota_quotidien_epuise(cle):
    client = FauxClient([(lambda u, p: True,
                          SourceIndisponible("HTTP 403", statut=403, corps='{"reason": "quotaExceeded"}'))])
    res = youtube.chercher(["pc"], client=client, maintenant=MAINTENANT)
    assert res.videos == [] and res.erreurs == ["quota quotidien YouTube épuisé"]
    assert len(client.appels) == 1                                    # on n'insiste pas


def test_youtube_requete_sans_mot_cle_utilise_l_objectif():
    assert youtube.construire_requete([], "Comparer les prix") == "Comparer les prix"
    assert youtube.construire_requete(["BYD", "byd", 'voiture "électrique"']) == 'BYD|"voiture électrique"'


def test_masquage_ne_touche_ni_dates_ni_prix():
    assert youtube.masquer("sorti le 2026-12-16 à 7 490 DH, 1 234 567 vues") == \
        "sorti le 2026-12-16 à 7 490 DH, 1 234 567 vues"
    assert youtube.masquer("+212 6 12 34 56 78 ou a.b@x.ma") == "[téléphone masqué] ou [e-mail masqué]"


# ------------------------------------------------------------------------------------------------ Wikipédia
def client_wikipedia(vues_en_erreur=False):
    def api(url, p):
        langue = url.split("//")[1][:2]
        if p.get("list") == "search":
            if p["srsearch"] == "Inconnu":
                return {"query": {"search": []}}
            return {"query": {"search": [{"title": "Jumia Mall"}, {"title": "Jumia"}]}}
        if p.get("prop") == "langlinks":
            return {"query": {"pages": [{"langlinks": [{"lang": "en", "title": "Jumia (company)"},
                                                       {"lang": "de", "title": "Jumia"}]}]}}
        if p.get("prop") == "extracts":
            return {"query": {"pages": [{"extract": f"Jumia est une entreprise ({langue})."}]}}
        raise AssertionError(p)

    vues = SourceIndisponible("HTTP 503", statut=503) if vues_en_erreur else {"items": [
        {"timestamp": "2026121400", "views": 120}, {"timestamp": "2026121500", "views": 80}]}
    return FauxClient([
        (lambda u, p: "/w/api.php" in u, api),
        (lambda u, p: "pageviews" in u, vues),
    ])


def test_wikipedia_article_dans_chaque_langue_avec_pages_vues():
    client = client_wikipedia()
    res = wikipedia.chercher(["Jumia", "Inconnu"], client=client, maintenant=MAINTENANT)
    assert [(a["langue"], a["titre"]) for a in res.articles] == [("fr", "Jumia Mall"), ("en", "Jumia (company)")]
    fr = res.articles[0]
    assert fr["url"] == "https://fr.wikipedia.org/wiki/Jumia_Mall"
    assert fr["extrait"] == "Jumia est une entreprise (fr)." and fr["vues_total"] == 200
    assert fr["vues_par_jour"] == {"2026-12-14": 120, "2026-12-15": 80}
    assert res.erreurs == []                                      # « Inconnu » sans article : ignoré
    url_vues = next(u for u, _ in client.appels if "pageviews" in u and "en.wikipedia" in u)
    assert "/Jumia_%28company%29/daily/20261116/20261215" in url_vues     # 30 jours, sans le jour en cours


def test_wikipedia_pages_vues_indisponibles_article_garde():
    res = wikipedia.chercher(["Jumia"], langues=("fr",), client=client_wikipedia(vues_en_erreur=True),
                             maintenant=MAINTENANT)
    assert len(res.articles) == 1 and res.articles[0]["vues_total"] is None
    assert "pages vues" in res.erreurs[0]


# ------------------------------------------------------------------------------------------------ Ajout au pipeline
def test_vers_pages_et_series(cle, tmp_path):
    res = complements.collecter("Comparer les prix", ["pc portable"], noms_wikipedia=["Jumia"],
                                client_youtube=client_youtube(), client_wikipedia=client_wikipedia())
    pages = complements.vers_pages(res, maintenant=datetime(2026, 12, 16, 12, 0))
    assert [p.domaine for p in pages] == ["youtube.com", "youtube.com", "fr.wikipedia.org", "en.wikipedia.org"]
    v1 = pages[0]
    assert v1.moteur == "api-youtube" and v1.statut_http == 200 and v1.profondeur == 0
    assert v1.url_source == v1.url_racine == "https://www.youtube.com/watch?v=v1"
    assert "Vues : 1 200" in v1.contenu_markdown and "## Commentaires les plus pertinents (1)" in v1.contenu_markdown
    assert "Karim" not in v1.contenu_markdown and "06 12" not in v1.contenu_markdown
    assert "pages vues sur 30 jours : 200" in pages[2].contenu_markdown

    lignes = complements.series(res)
    assert {"source": "wikipedia", "nom": "Jumia", "langue": "fr", "indicateur": "pages_vues",
            "date": "2026-12-14", "valeur": 120} in lignes
    assert any(l["source"] == "youtube" and l["indicateur"] == "vues" and l["valeur"] == 1200 for l in lignes)

    trace = complements.enregistrer(res, tmp_path)
    contenu = trace.read_text(encoding="utf-8")
    assert CLE not in contenu and "Karim" not in contenu and "UC123" not in contenu


def test_collecter_sans_noms_utilise_les_mots_cles(monkeypatch):
    vus = {}
    monkeypatch.setattr(complements.wikipedia, "chercher", lambda noms, *a, **k: vus.setdefault("noms", noms)
                        and wikipedia.ResultatWikipedia())
    complements.collecter("", ["Tesla", "BYD"], avec_youtube=False)
    assert vus["noms"] == ["Tesla", "BYD"]


def test_pipeline_options_et_desactivation():
    import logging
    from radar.main import appliquer_consigne, construire_parser, pages_complementaires
    args = construire_parser().parse_args(["--objectif", "o", "--mots-cles", "a",
                                           "--sans-youtube", "--sans-wikipedia"])
    assert args.max_videos == 10 and args.jours_wikipedia is None and args.jours_youtube is None
    appliquer_consigne(args, logging.getLogger("test"))
    assert (args.jours_wikipedia, args.jours_youtube) == (30, 365)       # défauts si la consigne n'en dit rien
    assert pages_complementaires(args, None, None) == []


def test_pages_api_exclues_de_l_extraction_par_defaut():
    from types import SimpleNamespace as P
    from radar.main import pages_pour_extraction
    pages = [P(moteur="patchright"), P(moteur="api-youtube"), P(moteur="api-wikipedia"), P(moteur="")]
    assert [p.moteur for p in pages_pour_extraction(pages)] == ["patchright", ""]
    assert len(pages_pour_extraction(pages, inclure_api=True)) == 4
