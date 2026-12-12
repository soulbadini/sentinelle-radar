"""Tests de la solution de secours sans URL (sources/). Aucun appel réseau ni appel à l'IA réel."""
from datetime import datetime, timezone

import pytest

from sources import decouverte, gdelt, gemini_sites, rss
from sources.http import SourceIndisponible


# --------------------------------------------------------------------------- faux clients
class Reponse:
    def __init__(self, texte="", json_=None):
        self.text = texte
        self.content = texte.encode("utf-8")
        self._json = json_

    def json(self):
        return self._json


class FauxHttp:
    """get(url) : renvoie la réponse prévue, ou lève SourceIndisponible avec le statut prévu."""

    def __init__(self, reponses):
        self.reponses = reponses
        self.appels = []

        class _S:
            headers = {"User-Agent": "SentinelleRadar/0.1 (test)"}
        self.session = _S()

    def get(self, url, params=None, timeout=None, reprises=None, delai_min=None):
        self.appels.append(url)
        for debut, rep in self.reponses.items():
            if url.startswith(debut):
                if isinstance(rep, int):
                    raise SourceIndisponible(f"HTTP {rep}", statut=rep)
                if rep is None:
                    raise SourceIndisponible("ConnectionError")
                return rep
        raise SourceIndisponible("HTTP 404", statut=404)


class FausseIA:
    """reponse : réponse à la proposition de sites ; tri : réponse au tri des articles (None = tout garder)."""

    def __init__(self, reponse=None, erreur=None, tri=None):
        self.reponse, self.erreur, self.tri, self.consignes = reponse, erreur, tri, []

    def generer_json(self, prompt):
        self.consignes.append(prompt)
        if self.erreur:
            raise self.erreur
        if "trier des articles" in prompt:
            if self.tri is not None:
                return self.tri
            return {"pertinents": list(range(1, prompt.count("\n") + 1))}
        return self.reponse


# --------------------------------------------------------------------------- sites proposés par l'IA
@pytest.mark.parametrize("entree,attendu", [
    ("ultrapc.ma", "https://ultrapc.ma/"),
    ("https://www.Duga.ma/pc-portables", "https://www.duga.ma/pc-portables"),
    ("http://exemple.com/a?b=1#ancre", "http://exemple.com/a?b=1"),
    ("pas une url", None),
    ("", None),
    ("https://localhost/", None),
])
def test_normaliser_url(entree, attendu):
    assert gemini_sites.normaliser_url(entree) == attendu


def test_lire_reponse_un_site_par_domaine_sans_reseaux_sociaux():
    reponse = {"mots_cles": ["PC portable", "laptop", "pc portable", ""],
               "sites": [{"nom": "UltraPC", "url": "https://www.ultrapc.ma/"},
                         {"nom": "UltraPC bis", "url": "https://ultrapc.ma/portables"},
                         {"nom": "Facebook", "url": "https://facebook.com/ultrapc"},
                         {"nom": "Invalide", "url": "pas une url"},
                         {"nom": "Duga", "url": "duga.ma"}]}
    sites, mots = gemini_sites.lire_reponse(reponse, max_sites=5)
    assert [s["domaine"] for s in sites] == ["ultrapc.ma", "duga.ma"]
    assert mots == ["PC portable", "laptop"]
    assert all(s["origine"] == "ia" and s["type"] == "site" for s in sites)


def test_lire_reponse_respecte_le_maximum_et_ignore_un_format_inattendu():
    reponse = {"sites": [{"url": f"https://site{i}.com"} for i in range(10)]}
    assert len(gemini_sites.lire_reponse(reponse, max_sites=3)[0]) == 3
    assert gemini_sites.lire_reponse(["pas", "un", "objet"], 3) == ([], [])


def test_proposer_ecarte_les_sites_inexistants_et_garde_ceux_qui_refusent_les_robots():
    ia = FausseIA({"mots_cles": ["laptop"], "sites": [
        {"nom": "Existe", "url": "https://existe.ma"},
        {"nom": "Bloque", "url": "https://bloque.ma"},
        {"nom": "Invente", "url": "https://invente.ma"}]})
    http = FauxHttp({"https://existe.ma": Reponse("ok"), "https://bloque.ma": 403, "https://invente.ma": None})
    sites, mots, flux, erreurs = gemini_sites.proposer(ia, "Comparer les PC portables au Maroc", ["pc portable"],
                                                        http=http)
    assert [s["domaine"] for s in sites] == ["existe.ma", "bloque.ma"]
    assert sites[1]["etat"] == "existe (HTTP 403)"
    assert len(erreurs) == 1 and "invente.ma" in erreurs[0]
    assert "Comparer les PC portables au Maroc" in ia.consignes[0]


def test_proposer_continue_si_l_ia_echoue():
    sites, mots, flux, erreurs = gemini_sites.proposer(FausseIA(erreur=RuntimeError("quota")), "objectif", [])
    assert sites == [] and mots == [] and flux == [] and "quota" in erreurs[0]


def test_flux_proposes_par_l_ia():
    reponse = {"flux_rss": [{"nom": "Auto Plus", "url": "https://autoplus.fr/feed", "langue": "fr"},
                            {"nom": "Doublon", "url": "https://autoplus.fr/feed"},
                            {"nom": "Sans langue", "url": "electrek.co/feed", "langue": "english"},
                            {"nom": "Invalide", "url": "rien"}]}
    flux = gemini_sites.lire_flux_proposes(reponse, max_flux=4)
    assert [(f["url"], f["langue"]) for f in flux] == [("https://autoplus.fr/feed", "fr"),
                                                        ("https://electrek.co/feed", "en")]
    assert flux[0]["nom"] == "ia:Auto Plus" and flux[0]["origine"] == "ia"


def test_trier_articles_ecarte_les_hors_sujet():
    articles = [{"url": "https://a.com/1", "titre": "Apple lance un iPhone"},
                {"url": "https://a.com/2", "titre": "La récolte des pommes Apple"},
                {"url": "https://a.com/3", "titre": "Ventes de smartphones au Maroc"}]
    ia = FausseIA(tri={"pertinents": [1, 3]})
    gardes, erreurs = gemini_sites.trier_articles(ia, "Comparer les smartphones", ["Apple"], articles)
    assert [a["url"] for a in gardes] == ["https://a.com/1", "https://a.com/3"]
    assert "1 article(s) écarté(s)" in erreurs[0]
    assert "2. La récolte des pommes Apple" in ia.consignes[0]


def test_trier_articles_garde_tout_si_l_ia_echoue_ou_sans_objectif():
    articles = [{"url": "https://a.com/1", "titre": "x"}]
    gardes, erreurs = gemini_sites.trier_articles(FausseIA(erreur=RuntimeError("503")), "objectif", [], articles)
    assert gardes == articles and "tous les articles sont gardés" in erreurs[0]
    assert gemini_sites.trier_articles(FausseIA(), "", [], articles) == (articles, [])


# --------------------------------------------------------------------------- GDELT
def test_gdelt_requete_et_mots_inutilisables():
    assert gdelt.construire_requete(["BYD", "voiture électrique", "EV", "byd"]) == '(BYD OR "voiture électrique")'
    assert gdelt.construire_requete(["EV"]) is None


def test_gdelt_lire_articles_filtre_les_langues():
    donnees = {"articles": [
        {"url": "https://a.fr/1", "title": "Article FR", "language": "French", "seendate": "20261210T080000Z"},
        {"url": "https://b.es/2", "title": "Articulo", "language": "Spanish"},
        {"url": "https://a.fr/1", "title": "Doublon", "language": "French"},
        {"url": "https://c.com/3", "title": "Article EN", "language": "English"}]}
    articles = gdelt.lire_articles(donnees, ("fr", "en"), 10)
    assert [a["url"] for a in articles] == ["https://a.fr/1", "https://c.com/3"]
    assert articles[0]["date"].startswith("2026-12-10T08:00")


def test_gdelt_indisponible_ne_bloque_pas():
    articles, erreurs = gdelt.chercher(["Tesla"], client=FauxHttp({"https://api.gdeltproject.org": None}))
    assert articles == [] and "indisponible" in erreurs[0]


# --------------------------------------------------------------------------- RSS
FLUX_RSS = """<?xml version="1.0"?><rss><channel>
<item><title>BYD ouvre une usine</title><link>https://journal.fr/byd</link>
<description>Le constructeur chinois...</description><pubDate>Thu, 10 Dec 2026 08:00:00 GMT</pubDate></item>
<item><title>Visite à Abydos</title><link>https://journal.fr/abydos</link>
<pubDate>Thu, 10 Dec 2026 09:00:00 GMT</pubDate></item>
<item><title>Les véhicules électriques</title><link>https://journal.fr/ve</link>
<pubDate>Wed, 09 Dec 2026 09:00:00 GMT</pubDate></item>
<item><title>BYD, vieil article</title><link>https://journal.fr/ancien</link>
<pubDate>Mon, 01 Jan 2024 09:00:00 GMT</pubDate></item>
</channel></rss>"""

FLUX_ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Tesla cuts prices</title><link href="https://news.com/tesla"/>
<updated>2026-12-11T10:00:00Z</updated></entry></feed>"""


def test_lire_flux_rss_et_atom():
    assert [e["url"] for e in rss.lire_flux(FLUX_RSS)][:2] == ["https://journal.fr/byd", "https://journal.fr/abydos"]
    atom = rss.lire_flux(FLUX_ATOM)
    assert atom[0]["url"] == "https://news.com/tesla" and atom[0]["date"].year == 2026


def test_mots_entiers_et_sans_accents():
    motifs = rss.motifs(["BYD", "vehicules electriques"])
    assert rss.mots_cites("BYD ouvre une usine", motifs)
    assert not rss.mots_cites("Visite à Abydos", motifs)
    assert rss.mots_cites("Les véhicules électriques", motifs)


def test_rss_chercher_garde_les_articles_recents_qui_citent_les_mots_cles():
    registre = [{"nom": "journal", "langue": "fr", "url": "https://journal.fr/feed"},
                {"nom": "news", "langue": "en", "url": "https://news.com/feed"},
                {"nom": "interdit", "langue": "en", "url": "https://interdit.com/feed"},
                {"nom": "arabe", "langue": "ar", "url": "https://ar.com/feed"}]
    http = FauxHttp({"https://journal.fr/robots.txt": 404, "https://journal.fr/feed": Reponse(FLUX_RSS),
                     "https://news.com/robots.txt": Reponse("User-agent: *\nAllow: /"),
                     "https://news.com/feed": Reponse(FLUX_ATOM),
                     "https://interdit.com/robots.txt": Reponse("User-agent: *\nDisallow: /")})
    articles, erreurs = rss.chercher(["BYD", "Tesla"], maximum=10, client=http, registre=registre,
                                     maintenant=datetime(2026, 12, 12, tzinfo=timezone.utc))
    assert [a["url"] for a in articles] == ["https://news.com/tesla", "https://journal.fr/byd"]
    assert any("interdit" in e for e in erreurs)
    assert not any(u.startswith("https://ar.com") for u in http.appels)      # langue hors étude : non lu


def test_valider_flux_proposes():
    proposes = [{"nom": "ia:ok", "url": "https://ok.com/feed", "langue": "fr"},
                {"nom": "ia:html", "url": "https://html.com/feed", "langue": "fr"},
                {"nom": "ia:absent", "url": "https://absent.com/feed", "langue": "en"},
                {"nom": "ia:vide", "url": "https://vide.com/feed", "langue": "en"}]
    http = FauxHttp({"https://ok.com/feed": Reponse(FLUX_ATOM), "https://html.com/feed": Reponse("<html><p>non"),
                     "https://vide.com/feed": Reponse("<rss><channel></channel></rss>")})
    valides, erreurs = rss.valider_flux(proposes, http)
    assert [f["nom"] for f in valides] == ["ia:ok"]
    assert len(erreurs) == 3


def test_rss_lit_aussi_les_flux_specialises_sans_langue():
    http = FauxHttp({"https://special.com/feed": Reponse(FLUX_ATOM)})
    articles, _ = rss.chercher(["Tesla"], client=http, registre=[],
                               flux_en_plus=[{"nom": "ia:special", "url": "https://special.com/feed", "langue": None,
                                              "origine": "ia"}],
                               maintenant=datetime(2026, 12, 12, tzinfo=timezone.utc))
    assert articles[0]["url"] == "https://news.com/tesla" and articles[0]["flux_propose_par_ia"] is True


# --------------------------------------------------------------------------- orchestration
@pytest.fixture
def presse(monkeypatch):
    appels = {}

    def faux_rss(mots, maximum, langues, client=None, flux_en_plus=None):
        appels["rss"] = mots
        appels["flux_en_plus"] = flux_en_plus
        return [{"url": "https://journal.fr/byd", "titre": "BYD", "origine": "rss", "type": "article"}], []

    def faux_gdelt(mots, maximum, langues):
        appels["gdelt"] = (mots, maximum)
        return [{"url": "https://journal.fr/byd", "titre": "doublon", "origine": "gdelt", "type": "article"},
                {"url": "https://news.com/ev", "titre": "EV", "origine": "gdelt", "type": "article"}], []

    monkeypatch.setattr(decouverte.rss, "chercher", faux_rss)
    monkeypatch.setattr(decouverte.gdelt, "chercher", faux_gdelt)
    return appels


def test_decouvrir_sites_puis_articles_sans_doublon(presse):
    ia = FausseIA({"mots_cles": ["electric car", "BYD"], "sites": [{"nom": "BYD Maroc", "url": "https://byd.ma"}]})
    res = decouverte.decouvrir("Comparer les voitures électriques au Maroc", ["voiture électrique"],
                               client_ia=ia, verifier_sites=False)
    assert res.urls() == ["https://byd.ma/", "https://journal.fr/byd", "https://news.com/ev"]
    assert presse["rss"] == ["voiture électrique", "electric car", "BYD"]       # mots fournis + mots de l'IA
    assert "3 URL de départ" in res.resume()


def test_decouvrir_transmet_les_flux_specialises_et_trie_les_articles(presse):
    ia = FausseIA({"sites": [], "flux_rss": [{"nom": "Electrek", "url": "https://electrek.co/feed", "langue": "en"}]},
                  tri={"pertinents": [2]})
    res = decouverte.decouvrir("Voitures électriques", ["BYD"], client_ia=ia, verifier_sites=False)
    assert presse["flux_en_plus"][0]["url"] == "https://electrek.co/feed"
    assert res.urls() == ["https://news.com/ev"]                     # l'article 1 a été écarté par le tri
    assert [x["url"] for x in res.articles_ecartes] == ["https://journal.fr/byd"]
    assert any("écarté(s) car hors sujet" in e for e in res.erreurs)


def test_decouvrir_sans_ia_utilise_quand_meme_la_presse(presse):
    res = decouverte.decouvrir("", ["Tesla"], client_ia=None)
    assert res.sites == [] and len(res.articles) == 2
    assert any("IA indisponible" in e for e in res.erreurs)


def test_decouvrir_objectif_seul_avec_ia(presse):
    ia = FausseIA({"mots_cles": ["laptop"], "sites": []})
    res = decouverte.decouvrir("Comparer les PC portables", [], client_ia=ia, verifier_sites=False)
    assert presse["rss"] == ["laptop"] and res.urls()


def test_decouvrir_sans_rien():
    res = decouverte.decouvrir("", [])
    assert res.urls() == [] and "Ni objectif ni mot-clé" in res.erreurs[0]


def test_enregistrer_trace(tmp_path, presse):
    res = decouverte.decouvrir("", ["Tesla"])
    chemin = decouverte.enregistrer(res, tmp_path)
    assert chemin.exists() and '"origine": "gdelt"' in chemin.read_text(encoding="utf-8")
