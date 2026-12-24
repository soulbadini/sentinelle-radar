"""PDF trouvés pendant le crawl (radar/crawler/pdf.py). Sans réseau ni navigateur ni IA : site et PDF simulés."""
import asyncio
import logging
from datetime import datetime
from types import SimpleNamespace

import pytest
from test_crawler_liens import FauxSite, page_html

from radar.config import PageScrapee, ScraperConfig
from radar.crawler import pdf as P
from radar.crawler import scraper
from radar.crawler.extractor import html_vers_markdown
from radar.crawler.scraper import Crawler
from radar.traitement.relevance import ScoreurPertinence

M = "https://www.ministere.test"
RAPPORT, REGLEMENT = f"{M}/docs/rapport-chomage-2025.pdf", f"{M}/docs/reglement-interieur.pdf"
FICHIER, AILLEURS = f"{M}/file/249410/", "https://autre-site.test/chomage.pdf"
ACCUEIL = page_html("Emploi", "Le chômage au Maroc. " * 20, [
    ("/docs/reglement-interieur.pdf", "Règlement intérieur"), ("/docs/rapport-chomage-2025.pdf", "Télécharger"),
    ("/file/249410/", "Enquête sur le chômage"), (AILLEURS, "Chômage ailleurs"), ("/regions", "Chômage par région")])


@pytest.fixture(autouse=True)
def sans_attente(monkeypatch):
    async def dormir(_):
        pass

    monkeypatch.setattr(scraper.asyncio, "sleep", dormir)


def scoreur():
    return ScoreurPertinence("taux de chômage", ["chômage"])


def explorer(**options):
    crawler = Crawler(ScraperConfig(delai_min=0, delai_max=0, respecter_robots=False, tentatives=1, **options), scoreur())
    site = FauxSite({f"{M}/": ACCUEIL, f"{M}/regions": page_html("Régions", "Chômage par région. " * 30)})
    asyncio.run(crawler._crawler_site(site, f"{M}/"))
    return crawler.urls_pdf, site.visitees


# --------------------------------------------------------------------------- #
# Repérer et choisir
# --------------------------------------------------------------------------- #
def test_desactive_par_defaut():
    urls, visitees = explorer()
    assert urls == [] and RAPPORT not in visitees


def test_pdf_du_site_les_plus_proches_du_sujet():
    urls, visitees = explorer(max_pdf_par_site=2)
    assert set(urls) == {RAPPORT, FICHIER}                      # fichier sans « .pdf » compris
    assert visitees == [f"{M}/", f"{M}/regions"]                # le navigateur n'ouvre aucun PDF


def test_tous_les_pdf_du_site_mais_pas_des_autres_sites():
    urls, _ = explorer(max_pdf_par_site=P.TOUS)
    assert set(urls) == {RAPPORT, FICHIER, REGLEMENT} and urls[-1] == REGLEMENT


def test_pdf_repere_meme_sur_les_pages_les_plus_profondes():
    assert RAPPORT in explorer(max_pdf_par_site=5, profondeur_max=0)[0]


def test_robots_et_doublons_http_https():
    c = P.CollectePdf(scoreur(), "ministere.test")
    c.noter('<a href="http://ministere.test/a-chomage.pdf">x</a><a href="https://www.ministere.test/a-chomage.pdf">y</a>'
            '<a href="/b-chomage.pdf">z</a>', f"{M}/", True)
    assert len(c.liens) == 2
    assert c.choisir(5, autorise=lambda u: "b-chomage" not in u) == ["http://ministere.test/a-chomage.pdf"]


def test_texte_autour_du_lien():
    """« Télécharger » ne dit rien : c'est la ligne du tableau qui donne le sujet."""
    ligne = "<tr><td>{}</td><td><a href='/f/{}.pdf'>Télécharger</a></td></tr>"
    html = ("<table>" + ligne.format("Règlement " + "x " * 100, "1")
            + ligne.format("Taux de chômage " + "y " * 100, "2") + "</table>")
    c = P.CollectePdf(scoreur(), "ministere.test")
    c.noter(html, f"{M}/", False)
    assert c.choisir(5) == [f"{M}/f/2.pdf"]


@pytest.mark.parametrize("url, attendu", [
    (f"{M}/r.PDF", True), (f"{M}/file/123", True), (f"{M}/voir?doc=r.pdf", True),
    (f"{M}/downloads/Emploi_t22439.html", False), (f"{M}/profile/12", False), (f"{M}/pdf-gratuits", False)])
def test_est_lien_pdf(url, attendu):
    assert P.est_lien_pdf(url) is attendu


# --------------------------------------------------------------------------- #
# Lire
# --------------------------------------------------------------------------- #
LONG = [f"Texte administratif numero {i} sans rapport avec la question posee." for i in range(1, 80)] + \
       ["Le taux de chomage est de 13 pour cent en 2025."]


def lire(textes, **options):
    pytest.importorskip("pypdf")
    from test_sources_documents import pdf
    client = SimpleNamespace(get=lambda url, timeout=None: SimpleNamespace(content=pdf(textes)))
    return P.lire_pdf_du_site([RAPPORT], ScoreurPertinence("taux de chomage", ["chomage"]), client=client, **options)


def test_la_bonne_page_est_trouvee_meme_a_la_fin():
    from sources import documents
    from tableaux.rag import morceaux
    limite = documents.MAX_PAGES
    page, = lire(LONG, pages_max=5)
    numeros = [n for n, _ in morceaux(page.contenu_markdown, page.url_source)]
    assert numeros == [1, 2, 3, 4, 80]                          # le RAG citera « p. 80 »
    assert page.domaine == "ministere.test"
    assert documents.MAX_PAGES == limite                        # réglage de sources/ remis en place


def test_toutes_les_pages():
    page, = lire(LONG, pages_max=None)
    assert page.contenu_markdown.count("## Page ") == 80


def test_fichier_qui_n_est_pas_un_pdf(caplog):
    client = SimpleNamespace(get=lambda url, timeout=None: SimpleNamespace(content=b"<html>erreur</html>"))
    with caplog.at_level(logging.WARNING):
        assert P.lire_pdf_du_site([FICHIER], scoreur(), client=client) == []
    assert "PDF 1/1" in caplog.text


# --------------------------------------------------------------------------- #
# Tableau, nettoyage, options
# --------------------------------------------------------------------------- #
def fausse(moteur, texte, nom="a"):
    return PageScrapee(url_source=f"{M}/{nom}", url_racine=M, domaine="ministere.test", profondeur=0,
                       date_scraping=datetime(2025, 1, 1), contenu_markdown=texte, moteur=moteur)


def test_long_pdf_envoye_en_plusieurs_parties_sans_depasser_le_quota():
    texte = "# R\n\n" + "\n\n".join(f"## Page {i}\n\n" + "mot " * 2500 for i in range(1, 11))
    long, web = fausse(P.MOTEUR_PDF, texte), fausse("patchright", texte, "b")
    morceaux = P.parties(long)
    assert len(morceaux) > 1 and "".join(morceaux) == texte
    assert all(len(m) <= P.CARACTERES_PAR_APPEL for m in morceaux)
    assert P.parties(web) == [texte]                            # pages web : comme avant
    appels = P.appels_extraction([long, web], 3)
    assert [p.moteur for p, _ in appels] == [P.MOTEUR_PDF, "patchright", P.MOTEUR_PDF]


def test_nettoyage_garde_les_numeros_de_page():
    from radar.main import nettoyer_toutes
    pages = [fausse(P.MOTEUR_PDF, f"# Doc {i}\n\n## Page 1\n\nChômage {i} en hausse cette année.\n\n"
                                  f"## Page 2\n\nFin du document {i}.", str(i)) for i in range(8)]
    nettoyer_toutes(pages)
    assert all("## Page 1" in p.contenu_markdown and "## Page 2" in p.contenu_markdown for p in pages)


def test_options(monkeypatch):
    from radar import main
    base = ["--objectif", "o", "--mots-cles", "m"]
    lire_args = main.construire_parser().parse_args
    log = logging.getLogger("test")
    monkeypatch.setattr(main, "charger_env", lambda: None)
    monkeypatch.delenv("PDF_SITE", raising=False)
    assert main.pdf_par_site(lire_args(base), log) == 0
    assert main.pdf_par_site(lire_args(base + ["--pdf-site"]), log) == 5
    assert main.pdf_par_site(lire_args(base + ["--pdf-site", "tous"]), log) == P.TOUS
    monkeypatch.setenv("PDF_SITE", "3")
    assert main.pdf_par_site(lire_args(base), log) == 3
    assert main.pdf_par_site(lire_args(base + ["--pdf-site", "0"]), log) == 0
    monkeypatch.setenv("PDF_SITE", "beaucoup")
    assert main.pdf_par_site(lire_args(base), log) == 0


# --------------------------------------------------------------------------- #
# Page entière dans un <form> (finances.gov.ma)
# --------------------------------------------------------------------------- #
def test_page_entiere_dans_un_formulaire():
    corps = "<h1>Loi de finances</h1><p>" + "Budget de l'État. " * 60 + "</p>"
    recherche = "<form><label>Rechercher</label></form>"
    assert "Budget de l'État" in html_vers_markdown(f"<body><form>{corps}</form></body>", M)[1]
    md = html_vers_markdown(f"<body>{recherche}{corps}</body>", M)[1]
    assert "Budget" in md and "Rechercher" not in md            # petit formulaire : retiré comme avant
