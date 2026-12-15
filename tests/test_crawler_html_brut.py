"""Copies brutes du crawler (html_brut, markdown_brut) pour HDFS.
Sans réseau ni navigateur : les réponses des sites sont simulées."""
import asyncio

import pytest

from radar.config import HTML_BRUT_MAX, ScraperConfig
from radar.crawler import scraper
from radar.crawler.scraper import Crawler, ResultatPage
from radar.traitement.nettoyage import nettoyer_pages
from radar.traitement.relevance import ScoreurPertinence


class FauxContexte:
    async def close(self):
        pass


class FauxNavigateur:
    nom_moteur = "simulé"

    def __init__(self, reponses):
        self.reponses = reponses

    async def nouveau_contexte(self):
        return FauxContexte()

    async def charger(self, contexte, url):
        return self.reponses[url]


@pytest.fixture(autouse=True)
def sans_attente(monkeypatch):
    async def dormir(_):
        pass

    monkeypatch.setattr(scraper.asyncio, "sleep", dormir)


def crawler():
    cfg = ScraperConfig(profondeur_max=0, delai_min=0, delai_max=0, respecter_robots=False)
    return Crawler(cfg, ScoreurPertinence("trouver les livres", ["livre"]))


def lire(url, html, bloque=False):
    res = ResultatPage(url, url, 403 if bloque else 200, html, bloque)
    return asyncio.run(crawler()._crawler_site(FauxNavigateur({url: res}), url))


LIVRE = """<html><head><title>Un livre</title></head><body><main>
<h1>Un livre</h1><p class="star-rating Three">Prix : 51,77 £</p>
<p>Contact : libraire@exemple.ma</p></main></body></html>"""


def test_html_et_markdown_bruts_gardes():
    page = lire("https://livres.test/livre", LIVRE)[0]
    assert page.html_brut == LIVRE                       # la note n'existe que dans le HTML
    assert 'class="star-rating Three"' in page.html_brut
    assert "51,77" in page.markdown_brut and page.markdown_brut == page.contenu_markdown


def test_le_nettoyage_ne_touche_pas_les_copies_brutes():
    page = lire("https://livres.test/livre", LIVRE)[0]
    nettoyer_pages([page])
    assert "libraire@exemple.ma" not in page.contenu_markdown     # masqué par le traitement
    assert "libraire@exemple.ma" in page.markdown_brut            # la copie brute reste intacte
    assert "libraire@exemple.ma" in page.html_brut


def test_page_bloquee_garde_son_html_pour_le_diagnostic():
    html = "<html><head><title>Just a moment...</title></head><body></body></html>"
    page = lire("https://protege.test/", html, bloque=True)[0]
    assert page.bloque and page.html_brut == html and page.markdown_brut == ""


def test_html_brut_limite_en_taille():
    enorme = "<html><body><p>livre</p>" + "x" * (HTML_BRUT_MAX + 1000) + "</body></html>"
    page = lire("https://gros.test/", enorme)[0]
    assert len(page.html_brut) == HTML_BRUT_MAX
