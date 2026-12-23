"""Tests de la bibliothèque de sources de l'utilisateur (sources/bibliotheque.py) et de son usage.
Aucun appel réseau réel."""
import json

import pytest

from sources import bibliotheque as bib
from sources import complements, wikipedia, youtube
from sources.bibliotheque import Bibliotheque, detecter_type, nettoyer_url, selection
from sources.http import SourceIndisponible

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Prix des PC portables en hausse</title><link>https://presse.ma/a1</link>
<description>Le marché des pc portable</description></item>
</channel></rss>"""


class Reponse:
    def __init__(self, texte):
        self.text = texte
        self.content = texte.encode("utf-8")


class FauxHttp:
    """get(url) : la réponse du premier préfixe qui correspond ; un entier = erreur HTTP."""

    def __init__(self, reponses):
        self.reponses, self.appels = reponses, []

        class _S:
            headers = {"User-Agent": "SentinelleRadar/0.1 (test)"}
        self.session = _S()

    def get(self, url, params=None, **_):
        self.appels.append(url)
        for debut, rep in self.reponses.items():
            if url.startswith(debut):
                if isinstance(rep, int):
                    raise SourceIndisponible(f"HTTP {rep}", statut=rep)
                return Reponse(rep if isinstance(rep, str) else json.dumps(rep))
        raise SourceIndisponible("HTTP 404", statut=404)


# ------------------------------------------------------------------------------------- reconnaissance
@pytest.mark.parametrize("url,attendu", [
    ("https://www.ultrapc.ma/ordinateurs-portables", "site"),
    ("https://www.hespress.com/economie/feed", "rss"),
    ("https://exemple.ma/actus.xml", "rss"),
    ("https://www.youtube.com/@ChaineTechMaroc", "youtube_chaine"),
    ("https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv", "youtube_chaine"),
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube_video"),
    ("https://youtu.be/dQw4w9WgXcQ", "youtube_video"),
    ("https://www.exemple.ma/catalogue-2026.PDF", "pdf"),
    ("https://fr.wikipedia.org/wiki/Jumia", "wikipedia"),
])
def test_detecter_type(url, attendu):
    assert detecter_type(url) == attendu


def test_nettoyer_url():
    assert nettoyer_url("ultrapc.ma") == "https://ultrapc.ma/"
    assert nettoyer_url("  https://WWW.Site.ma/a?b=1#haut ") == "https://www.site.ma/a?b=1"
    assert nettoyer_url("pas une adresse") is None


# ------------------------------------------------------------------------------------- bibliothèque
def http_ok():
    return FauxHttp({"https://www.hespress.com/robots.txt": 404, "https://www.hespress.com/economie/feed": RSS,
                     "https://www.ultrapc.ma/": "<html>ok</html>", "https://mort.ma/": 404})


def test_ajouter_tester_enregistrer_recharger(tmp_path):
    chemin = tmp_path / "biblio.json"
    b = Bibliotheque(chemin)
    ajoutees, erreurs = b.ajouter(
        ["https://www.ultrapc.ma/ordinateurs-portables", "https://www.hespress.com/economie/feed",
         "https://www.youtube.com/@ChaineTechMaroc", "https://mort.ma/", "n'importe quoi"],
        etiquettes=["Informatique", " presse "], client=http_ok())
    assert erreurs == ["lien inutilisable : \"n'importe quoi\""]
    etats = {s.url: (s.type, s.etat) for s in ajoutees}
    assert etats == {
        "https://www.ultrapc.ma/ordinateurs-portables": ("site", "accessible"),
        "https://www.hespress.com/economie/feed": ("rss", "accessible"),
        "https://www.youtube.com/@ChaineTechMaroc": ("youtube_chaine", "non testée"),
        "https://mort.ma/": ("site", "inaccessible"),
    }
    assert ajoutees[0].etiquettes == ["informatique", "presse"]
    b.enregistrer()
    assert not chemin.with_suffix(".tmp").exists()

    relue = Bibliotheque(chemin)
    assert [s.url for s in relue.sources] == [s.url for s in ajoutees]
    assert relue.trouver("www.hespress.com/economie/feed").message == "flux valide, 1 entrée(s)"


def test_doublon_complete_les_etiquettes(tmp_path):
    b = Bibliotheque(tmp_path / "b.json")
    b.ajouter(["https://www.ultrapc.ma/"], ["informatique"], avec_test=False)
    b.ajouter(["ultrapc.ma"], ["maroc"], avec_test=False)
    assert len(b.sources) == 1 and b.sources[0].etiquettes == ["informatique", "maroc"]


def test_perimetre_et_lister_par_etiquette(tmp_path):
    b = Bibliotheque(tmp_path / "b.json")
    b.ajouter(["https://www.ultrapc.ma/"], ["informatique"], perimetre="motif", motif="/ordinateurs-portables",
              avec_test=False)
    b.ajouter(["https://www.hespress.com/feed"], ["presse"], avec_test=False)
    with pytest.raises(ValueError):
        b.ajouter(["https://x.ma/"], perimetre="motif")                   # motif obligatoire
    assert [s.url for s in b.lister(["PRESSE"])] == ["https://www.hespress.com/feed"]
    assert len(b.lister()) == 2 and b.etiquettes() == ["informatique", "presse"]
    assert b.sources[0].perimetre == "motif" and b.sources[0].motif == "/ordinateurs-portables"
    assert b.retirer("ultrapc.ma/") and not b.retirer("absent.ma")


def test_selection_range_par_usage(tmp_path):
    b = Bibliotheque(tmp_path / "b.json")
    b.ajouter(["https://www.ultrapc.ma/", "https://x.ma/catalogue.pdf", "https://www.hespress.com/feed",
               "https://www.youtube.com/@Tech", "https://youtu.be/dQw4w9WgXcQ", "https://fr.wikipedia.org/wiki/Jumia"],
              avec_test=False)
    b.ajouter(["https://mort.ma/"], avec_test=False)
    b.sources[-1].etat = "inaccessible"
    sel = selection(b.sources)
    assert sel.urls_crawl == ["https://www.ultrapc.ma/"]                     # inaccessible écarté
    assert sel.pdfs == ["https://x.ma/catalogue.pdf"]                        # lu sans navigateur
    assert sel.perimetres["https://www.ultrapc.ma/"] == {"perimetre": "site", "motif": ""}
    assert sel.flux == [{"nom": "www.hespress.com", "url": "https://www.hespress.com/feed", "langue": None,
                         "origine": "utilisateur"}]
    assert sel.liens_youtube == ["https://www.youtube.com/@Tech", "https://youtu.be/dQw4w9WgXcQ"]
    assert sel.liens_wikipedia == ["https://fr.wikipedia.org/wiki/Jumia"]


def test_ligne_de_commande(tmp_path, capsys):
    fichier = str(tmp_path / "b.json")
    liste = tmp_path / "liens.csv"
    liste.write_text("url;commentaire\nhttps://www.ultrapc.ma/;boutique\n# ignoré\nhttps://www.jumia.ma/\n",
                     encoding="utf-8")
    assert bib.main(["--fichier", fichier, "ajouter", "--depuis", str(liste), "--etiquettes", "info",
                     "--sans-test"]) == 0
    assert bib.main(["--fichier", fichier, "lister", "--etiquettes", "info"]) == 0
    sortie = capsys.readouterr().out
    assert "2 source(s)" in sortie and "https://www.jumia.ma/" in sortie


# ------------------------------------------------------------------------------------- YouTube et Wikipédia depuis des liens
def test_youtube_depuis_liens(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "CLE")
    monkeypatch.delenv("YOUTUBE_QUOTA_ETUDE", raising=False)
    sn = lambda t, vid=None: {"title": t, "channelTitle": "Tech", "publishedAt": "2026-12-01T00:00:00Z",
                              **({"resourceId": {"videoId": vid}} if vid else {})}
    http = FauxHttp({
        "https://www.googleapis.com/youtube/v3/channels": {"items": [{"contentDetails": {"relatedPlaylists":
                                                                     {"uploads": "UUtech"}}}]},
        "https://www.googleapis.com/youtube/v3/playlistItems": {"items": [{"snippet": sn("Test PC", "aaaaaaaaaaa")}]},
        "https://www.googleapis.com/youtube/v3/videos": {"items": [
            {"id": "aaaaaaaaaaa", "statistics": {"viewCount": "10", "commentCount": "0"}},
            {"id": "dQw4w9WgXcQ", "snippet": sn("Vidéo donnée"), "statistics": {"viewCount": "5", "commentCount": "0"}}]},
    })
    res = youtube.depuis_liens(["https://www.youtube.com/@Tech", "https://youtu.be/dQw4w9WgXcQ"], client=http)
    assert [v["video_id"] for v in res.videos] == ["aaaaaaaaaaa", "dQw4w9WgXcQ"]
    assert res.videos[0]["vues"] == 10 and res.videos[1]["titre"] == "Vidéo donnée"
    assert not any("search" in u for u in http.appels)                  # aucune recherche (100 unités)
    assert res.unites == 5 and res.erreurs == []      # chaîne 1 + liste 1 + stats 1 ; vidéo 1 + stats 1


def test_wikipedia_depuis_liens():
    http = FauxHttp({"https://fr.wikipedia.org/w/api.php": {"query": {"pages": [{"extract": "Jumia est…"}]}},
                     "https://wikimedia.org/": {"items": [{"timestamp": "2026121500", "views": 7}]}})
    res = wikipedia.depuis_liens(["https://fr.wikipedia.org/wiki/Jumia", "https://exemple.ma/"], client=http)
    assert [(a["langue"], a["titre"], a["vues_total"]) for a in res.articles] == [("fr", "Jumia", 7)]


def test_uniquement_mes_sources_sans_recherche(monkeypatch):
    appels = []
    monkeypatch.setattr(complements.youtube, "chercher", lambda *a, **k: appels.append("recherche"))
    monkeypatch.setattr(complements.youtube, "depuis_liens",
                        lambda liens, **k: appels.append(("liens", tuple(liens))) or youtube.ResultatYouTube())
    monkeypatch.setattr(complements.wikipedia, "chercher", lambda *a, **k: appels.append("noms"))
    monkeypatch.setattr(complements.wikipedia, "depuis_liens",
                        lambda liens, **k: appels.append(("articles", tuple(liens))) or wikipedia.ResultatWikipedia())
    complements.collecter("o", ["pc"], liens_youtube=["https://www.youtube.com/@Tech"],
                          liens_wikipedia=["https://fr.wikipedia.org/wiki/Jumia"], recherche=False)
    assert appels == [("liens", ("https://www.youtube.com/@Tech",)),
                      ("articles", ("https://fr.wikipedia.org/wiki/Jumia",))]


def test_pipeline_options_bibliotheque(tmp_path):
    from radar.main import construire_parser, sources_de_la_bibliotheque
    b = Bibliotheque(tmp_path / "sources_utilisateur.json")
    b.ajouter(["https://www.ultrapc.ma/"], ["info"], avec_test=False)
    b.ajouter(["https://fr.wikipedia.org/wiki/Jumia"], ["presse"], avec_test=False)
    b.enregistrer()
    base = ["--objectif", "o", "--mots-cles", "pc", "--db", str(tmp_path / "t.duckdb")]
    log = __import__("logging").getLogger("test")
    p = construire_parser()
    assert sources_de_la_bibliotheque(p.parse_args(base), log) is None                # non demandé
    toutes = sources_de_la_bibliotheque(p.parse_args(base + ["--mes-sources"]), log)
    assert toutes.urls_crawl == ["https://www.ultrapc.ma/"] and toutes.liens_wikipedia
    info = sources_de_la_bibliotheque(p.parse_args(base + ["--mes-sources", "info"]), log)
    assert info.urls_crawl == ["https://www.ultrapc.ma/"] and not info.liens_wikipedia
    seules = p.parse_args(base + ["--uniquement-mes-sources"])
    assert sources_de_la_bibliotheque(seules, log).urls_crawl == ["https://www.ultrapc.ma/"]
