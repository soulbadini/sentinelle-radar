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
<p>Contact : <a href="mailto:libraire@exemple.ma">libraire@exemple.ma</a>,
<a href="tel:+212612345678">06 12 34 56 78</a></p></main></body></html>"""


def test_html_et_markdown_bruts_gardes():
    page = lire("https://livres.test/livre", LIVRE)[0]
    assert 'class="star-rating Three"' in page.html_brut   # la note n'existe que dans le HTML
    assert "<h1>Un livre</h1>" in page.html_brut and "51,77" in page.markdown_brut


@pytest.mark.parametrize("champ", ["html_brut", "markdown_brut"])
def test_copies_brutes_sans_email_ni_telephone(champ):
    copie = getattr(lire("https://livres.test/livre", LIVRE)[0], champ)
    for contact in ("libraire@exemple.ma", "612345678", "06 12 34 56 78"):
        assert contact not in copie
    assert "[email]" in copie and "[téléphone]" in copie
    assert "51,77" in copie                              # le prix n'est pas pris pour un téléphone


def test_le_nettoyage_ne_touche_pas_les_copies_brutes():
    page = lire("https://livres.test/livre", LIVRE)[0]
    brut = page.markdown_brut
    nettoyer_pages([page])
    assert "libraire@exemple.ma" not in page.contenu_markdown     # masqué par le traitement
    assert page.markdown_brut == brut                             # la copie brute n'est pas retouchée


def test_page_bloquee_garde_son_html_pour_le_diagnostic():
    html = "<html><head><title>Just a moment...</title></head><body>support@protege.test</body></html>"
    page = lire("https://protege.test/", html, bloque=True)[0]
    assert page.bloque and "Just a moment" in page.html_brut and page.markdown_brut == ""
    assert "support@protege.test" not in page.html_brut


def test_html_brut_limite_en_taille():
    enorme = "<html><body><p>livre</p>" + "x" * (HTML_BRUT_MAX + 1000) + "</body></html>"
    page = lire("https://gros.test/", enorme)[0]
    assert len(page.html_brut) == HTML_BRUT_MAX
