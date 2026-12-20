"""Filtre de liens du crawler : quelles pages sont explorées à partir de l'adresse fournie.
Sans réseau ni navigateur : un petit site est simulé en mémoire."""
import asyncio

import pytest

from radar.config import ScraperConfig
from radar.crawler import scraper
from radar.crawler.extractor import Lien
from radar.crawler.scraper import Crawler, ResultatPage, est_lien_inutile, est_pagination
from radar.traitement.notions import Elargissement
from radar.traitement.relevance import ScoreurPertinence


class FauxContexte:
    async def close(self):
        pass


class FauxSite:
    """Navigateur simulé : renvoie la page HTML de chaque adresse, 404 sinon."""
    nom_moteur = "simulé"

    def __init__(self, pages):
        self.pages, self.visitees = pages, []

    async def nouveau_contexte(self):
        return FauxContexte()

    async def charger(self, contexte, url):
        self.visitees.append(url)
        if url not in self.pages:
            return ResultatPage(url, url, 404, "", False, "HTTP 404")
        return ResultatPage(url, url, 200, self.pages[url], False)


@pytest.fixture(autouse=True)
def sans_attente(monkeypatch):
    async def dormir(_):
        pass

    monkeypatch.setattr(scraper.asyncio, "sleep", dormir)


def page_html(titre, texte, liens=(), menu=()):
    a = "".join(f'<a href="{href}">{nom}</a> ' for href, nom in liens)
    m = "".join(f'<a href="{href}">{nom}</a> ' for href, nom in menu)
    return (f"<html><head><title>{titre}</title></head><body><nav>{m}</nav><main><h1>{titre}</h1>"
            f"<p>{texte}</p><div>{a}</div></main><aside>{m}</aside></body></html>")


def explorer(pages, depart, objectif, mots_cles, elargissement=None, **options):
    reglages = dict(delai_min=0, delai_max=0, respecter_robots=False, tentatives=1)
    reglages.update(options)
    crawler = Crawler(ScraperConfig(**reglages), ScoreurPertinence(objectif, mots_cles, elargissement=elargissement))
    site = FauxSite(pages)
    resultat = asyncio.run(crawler._crawler_site(site, depart))
    return {p.url_source for p in resultat if not p.erreur}, site.visitees


# --------------------------------------------------------------------------- #
# Une boutique : la page fournie est une liste de PC portables
# --------------------------------------------------------------------------- #
S = "https://shop.test"
PRODUITS = [f"{S}/ordinateurs-portables/hp-250-g9-{i}.html" for i in range(10)]
PRODUITS_2 = [f"{S}/ordinateurs-portables/lenovo-ideapad-{i}.html" for i in range(5)]
LISTE = f"{S}/ordinateurs-portables"
LISTE_2 = f"{S}/ordinateurs-portables?page=2"


def boutique():
    liens = [(u, f"HP 250 G9 Core i5 8Go modèle {i}") for i, u in enumerate(PRODUITS)]
    inutiles = [("/panier", "Mon panier"), ("/connexion", "Se connecter"),
                ("/ordinateurs-portables?sort=price", "Prix croissant"), ("/cgv", "CGV")]
    pages = {
        LISTE: page_html("PC portables", "Tous nos PC portables au meilleur prix au Maroc. " * 10,
                         liens + inutiles + [("?page=2", "2"), ("?page=2", "Suivant")]),
        LISTE_2: page_html("PC portables - page 2", "Encore des PC portables en stock. " * 10,
                           [(u, f"Lenovo IdeaPad {i}") for i, u in enumerate(PRODUITS_2)]),
    }
    for i, u in enumerate(PRODUITS + PRODUITS_2):
        pages[u] = page_html(f"PC portable {i}", f"PC portable numéro {i}, prix {4000 + i} DH, garantie 1 an. " * 5)
    return pages


def test_liste_de_produits_les_produits_et_la_page_2_sont_explores():
    """Avant la correction : une seule page (aucun lien ne contient « PC portable »)."""
    lues, _ = explorer(boutique(), LISTE, "Comparer les prix des PC portables au Maroc", ["pc portable"],
                       profondeur_max=2, max_pages_par_site=25)
    assert LISTE_2 in lues
    assert set(PRODUITS) <= lues and set(PRODUITS_2) <= lues
    assert len(lues) == 1 + 1 + len(PRODUITS) + len(PRODUITS_2)


def test_liens_inutiles_jamais_visites():
    _, visitees = explorer(boutique(), LISTE, "prix des PC portables", ["pc portable"], profondeur_max=2)
    assert not [u for u in visitees if "panier" in u or "connexion" in u or "sort=" in u or "cgv" in u]


def test_la_pagination_passe_avant_les_produits():
    """Avec peu de pages autorisées, la page 2 de la liste est lue tôt."""
    lues, visitees = explorer(boutique(), LISTE, "prix des PC portables", ["pc portable"],
                              profondeur_max=2, max_pages_par_site=3)
    assert visitees[1] == LISTE_2 and len(lues) == 3


def test_le_plafond_de_pages_est_respecte():
    lues, _ = explorer(boutique(), LISTE, "prix des PC portables", ["pc portable"],
                       profondeur_max=2, max_pages_par_site=5)
    assert len(lues) == 5


def test_les_menus_d_une_page_pertinente_ne_sont_pas_suivis():
    """Barre latérale « autres catégories » de books.toscrape : seuls les liens du contenu héritent."""
    menu = [("/romance", "Romance"), ("/voyage", "Voyage"), ("/tarifs", "Tarifs"), ("/pc-portables-gamer", "PC portables gamer")]
    pages = boutique()
    pages[LISTE] = pages[LISTE].replace("<nav></nav>", "<nav>" + "".join(f'<a href="{h}">{n}</a>' for h, n in menu) + "</nav>")
    for chemin, titre in menu:
        pages[S + chemin] = page_html(titre, f"Rayon {titre}. " * 30)
    lues, _ = explorer(pages, LISTE, "prix des PC portables", ["pc portable"], profondeur_max=2)
    assert f"{S}/romance" not in lues and f"{S}/voyage" not in lues and f"{S}/tarifs" not in lues
    assert f"{S}/pc-portables-gamer" in lues               # menu qui cite le mot-clé : suivi
    assert set(PRODUITS) <= lues


# --------------------------------------------------------------------------- #
# Une librairie : toutes les catégories sont dans le menu, avec « books » dans chaque adresse
# --------------------------------------------------------------------------- #
B = "https://librairie.test"
CATEGORIES = ["Travel", "Mystery", "Historical Fiction", "Fiction", "Novels", "Crime", "Poetry", "Music"]
POLICIERS = [f"{B}/catalogue/titre-{i}/index.html" for i in range(6)]
VEDETTES = [f"{B}/catalogue/vedette-{i}/index.html" for i in range(8)]
IA = Elargissement(formes={"livre": (("novel",), ("book",)), "mystery": (("crime",), ()),
                           "romans": ((), ("novels", "fiction"))})


def categorie(nom):
    return f"{B}/catalogue/category/books/{nom.lower().replace(' ', '-')}/index.html"


def librairie():
    menu = [(categorie(c), c) for c in CATEGORIES]
    livre = "Un livre en stock, prix 20 livres sterling. " * 10
    pages = {f"{B}/": page_html("Accueil", livre, [(u, f"Vedette {i}") for i, u in enumerate(VEDETTES)], menu)}
    for c in CATEGORIES:
        pages[categorie(c)] = page_html(c, livre, menu=menu)
    pages[categorie("Mystery")] = page_html("Mystery", livre, [(u, f"Titre {i}") for i, u in enumerate(POLICIERS)], menu)
    for u in POLICIERS + VEDETTES:
        pages[u] = page_html("Titre", livre, menu=menu)
    return pages


def test_depart_categorie_les_livres_avant_les_categories_voisines():
    """Cas réel : 5 pages sur 10 partaient dans Fiction, Novels, Crime... avant les livres policiers."""
    _, visitees = explorer(librairie(), categorie("Mystery"), "Comparer les romans policiers", ["mystery", "livre"],
                           IA, profondeur_max=2, max_pages_par_site=25)
    assert set(visitees[1:7]) == set(POLICIERS)
    assert {categorie("Fiction"), categorie("Novels"), categorie("Crime")} <= set(visitees[7:])    # suivies ensuite
    assert categorie("Travel") not in visitees             # « books » dans l'adresse ne suffit pas


def test_depart_accueil_la_categorie_demandee_passe_en_premier():
    """Le lien important est dans le menu : il passe avant les livres mis en vedette."""
    _, visitees = explorer(librairie(), f"{B}/", "Comparer les romans policiers", ["mystery", "livre"],
                           IA, profondeur_max=2, max_pages_par_site=25)
    assert visitees[1] == categorie("Mystery")
    assert set(POLICIERS) <= set(visitees)


def test_menu_qui_cite_un_mot_de_l_objectif_reste_prioritaire():
    """« Tarifs » écrit dans l'objectif, sans être un mot-clé."""
    pages = {f"{B}/": page_html("Accueil", "Hébergement web. " * 20, [(f"/article-{i}", f"Article {i}") for i in range(8)],
                                [("/tarifs", "Tarifs")])}
    _, visitees = explorer(pages, f"{B}/", "Comparer les tarifs", ["hébergement"], profondeur_max=1)
    assert visitees[1] == f"{B}/tarifs"


# --------------------------------------------------------------------------- #
# Une page qui ne parle pas du sujet ne transmet rien
# --------------------------------------------------------------------------- #
def test_page_hors_sujet_ne_fait_pas_suivre_ses_liens():
    accueil, recettes = f"{S}/", f"{S}/recettes"
    pages = {
        accueil: page_html("Accueil", "Bienvenue. " * 40, [("/recettes", "Nos recettes"), ("/pc", "PC portables")]),
        recettes: page_html("Recettes", "Tajine, couscous et pastilla. " * 20, [("/tajine", "Tajine aux olives")]),
        f"{S}/pc": page_html("PC portables", "PC portable pas cher. " * 20),
        f"{S}/tajine": page_html("Tajine", "Recette du tajine. " * 20),
    }
    lues, _ = explorer(pages, accueil, "prix des PC portables", ["pc portable"], profondeur_max=2)
    assert f"{S}/pc" in lues and recettes in lues          # liens de l'adresse fournie : tous suivis
    assert f"{S}/tajine" not in lues                       # « Recettes » ne cite pas le sujet


# --------------------------------------------------------------------------- #
# Règles élémentaires
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("url, texte", [
    (f"{S}/panier", "Panier"), (f"{S}/fr/mon-compte", "Compte"), (f"{S}/connexion", "x"),
    (f"{S}/liste?sort=price", "Prix"), (f"{S}/liste?orderby=date", "Date"), (f"{S}/cgv", "Conditions"),
    (f"{S}/produit-12", "Se connecter"),
])
def test_liens_inutiles(url, texte):
    assert est_lien_inutile(url, texte)


@pytest.mark.parametrize("url, texte", [
    (f"{S}/imprimantes/hp-laserjet", "Imprimante HP LaserJet Print+"),     # « print » dans le nom : gardé
    (f"{S}/cartes-graphiques/rtx-4060", "Carte graphique"),
    (f"{S}/liste?page=2", "2"),
])
def test_liens_utiles(url, texte):
    assert not est_lien_inutile(url, texte)


@pytest.mark.parametrize("url, texte, attendu", [
    (f"{S}/liste?page=3", "3", True), (f"{S}/blog/page/2", "Articles plus anciens", True),
    (f"{S}/catalogue/page-2.html", "next", True), (f"{S}/liste", "Suivant", True),
    (f"{S}/hp-250-g9", "HP 250 G9", False),
])
def test_pagination(url, texte, attendu):
    assert est_pagination(url, texte) is attendu


def test_les_mots_du_sujet_ne_sont_jamais_ignores():
    """« portable » est dans tous les liens d'une liste de PC portables : il reste compté."""
    crawler = Crawler(ScraperConfig(), ScoreurPertinence("prix des PC portables", ["pc portable"]))
    liens = [Lien(f"{S}/catalogue/pc-portable-{i}.html", f"PC portable modèle {i}") for i in range(8)]
    ignores = {r for j in crawler._jetons_trop_frequents(liens) for r in j}
    assert not any("portabl" in r for r in ignores)
    assert any("catalogu" in r for r in ignores)            # mot de structure : ignoré comme avant
