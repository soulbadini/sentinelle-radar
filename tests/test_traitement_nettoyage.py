"""Nettoyage du Markdown (radar/traitement/nettoyage.py) : sans réseau."""
import time
from datetime import datetime

import pytest

from radar.config import PageScrapee
from radar.crawler.extractor import html_vers_markdown
from radar.traitement.nettoyage import masquer_contacts, nettoyer_pages

MENU = "- Accueil\n- Ordinateurs\n- Écrans\n- Contact"
PIED = "Livraison partout au Maroc\n\nService client\n\n© 2026 Boutique"


def page(texte, domaine="site.ma", titre="", **champs):
    return PageScrapee(url_source="https://site.ma/x", url_racine="https://site.ma", domaine=domaine, profondeur=1,
                       date_scraping=datetime(2026, 12, 13), titre=titre, contenu_markdown=texte, **champs)


def nettoyer(*textes):
    pages = [page(t) for t in textes]
    nettoyer_pages(pages)
    return [p.contenu_markdown for p in pages]


def produit(i):
    return f"# PC {i}\n\nProcesseur modèle {i}, {i}6 Go de mémoire.\n\nEn stock\n\n{i} 999 DH"


def test_menu_et_pied_de_page_repetes():
    propres = nettoyer(*(f"{MENU}\n\n{produit(i)}\n\n{PIED}" for i in range(1, 6)))
    assert propres == [produit(i) for i in range(1, 6)]


def test_prix_et_stock_identiques_partout_sont_gardes():
    """« En stock » et « 999 DH » reviennent sur chaque fiche, même en fin de page : ce sont des données."""
    textes = [f"# PC {i}\n\nModèle {i}\n\nEn stock\n\n999 DH" for i in range(5)]
    assert nettoyer(*textes) == textes


def test_produit_mis_en_avant_partout_garde_son_nom():
    vente = "Meilleures ventes\n\nPC Zen 14\n\n4 999 DH"
    propres = nettoyer(*(f"# PC {i}\n\nModèle {i}\n\n{vente}" for i in range(5)))
    assert all("PC Zen 14\n\n4 999 DH" in t for t in propres)


def test_tableau_jamais_coupe():
    textes = [f"# PC {i}\n\n| Modèle | Prix |\n| --- | --- |\n| PC {i} | {i}00 DH |" for i in range(1, 6)]
    assert nettoyer(*textes) == textes


def test_ligne_isolee_repetee_au_milieu_gardee():
    textes = [f"# PC {i}\n\nCaractéristiques\n\nModèle {i}" for i in range(5)]
    assert nettoyer(*textes) == textes


def test_repetition_jugee_par_site():
    pages = [page(f"{MENU}\n\nTexte {i}", domaine=f"site{i}.ma") for i in range(4)]
    nettoyer_pages(pages)
    assert all("Ordinateurs" in p.contenu_markdown for p in pages)


def test_meme_page_a_plusieurs_adresses_non_videe():
    texte = "# Article\n\nPremier paragraphe de l'article.\n\nSecond paragraphe de l'article."
    assert nettoyer(texte, texte, texte, texte) == [texte] * 4


def test_page_isolee_menu_avant_le_titre_et_liens_de_service():
    texte = ("- Politique\n- Économie\n- Sport\n- Culture\n- Vidéos\n\n# Titre\n\nLe texte de l'article.\n\n"
             "Partager sur Facebook\n\n- Publicité\n- Emploi\n- Archives\n- Contact\n- Mentions légales")
    assert nettoyer(texte) == ["# Titre\n\nLe texte de l'article."]


def test_page_isolee_liste_utile_gardee():
    texte = "# Marques\n\nNous vendons :\n\n- Dell\n- Lenovo\n- Asus\n- Acer\n- Apple\n- Samsung"
    assert nettoyer(texte) == [texte]


def test_texte_qui_parle_de_cookies_garde():
    texte = "# Loi\n\nLa politique de confidentialité des géants du web est contestée devant les tribunaux européens cette semaine."
    assert nettoyer(texte) == [texte]


def test_bloc_en_double_dans_la_page():
    avis = "Très bon ordinateur, silencieux et rapide, je le recommande."
    assert nettoyer(f"# PC\n\n{avis}\n\nAutre\n\n{avis}") == [f"# PC\n\n{avis}\n\nAutre"]


def test_contacts_masques_mais_pas_les_prix_ni_les_references():
    assert masquer_contacts("Écrire à a.b@site.ma ou 06 12 34 56 78, +212 6 12 34 56 78") == \
        "Écrire à [email] ou [téléphone], [téléphone]"
    for texte in ("12 999,00 DH", "Réf. 1234567890123", "2026-12-13", "ISBN 978-2-07-036822-8", "1 299 000"):
        assert masquer_contacts(texte) == texte


def test_relancer_ne_change_rien_et_pages_vides():
    pages = [page(f"{MENU}\n\n{produit(i)}\n\n{PIED}") for i in range(5)] + [page(""), page("x", bloque=True)]
    nettoyer_pages(pages)
    une_fois = [p.contenu_markdown for p in pages]
    nettoyer_pages(pages)
    assert [p.contenu_markdown for p in pages] == une_fois
    assert nettoyer_pages([]) == 0


def test_avec_le_vrai_convertisseur_html():
    html = """<html><head><title>PC {i}</title></head><body>
      <div class="haut"><a href="/">Accueil</a><br><a href="/pc">Ordinateurs</a><br><a href="/c">Contact</a></div>
      <div><h1>PC {i}</h1><p>Modèle numéro {i}, garantie un an.</p><table><tr><th>Prix</th></tr><tr><td>{i}999 DH</td></tr></table></div>
      <div class="bas"><p>Paiement à la livraison</p><p>Tous droits réservés</p></div></body></html>"""
    pages = [page(html_vers_markdown(html.replace("{i}", str(i)), "https://site.ma")[1]) for i in range(1, 6)]
    nettoyer_pages(pages)
    for i, p in enumerate(pages, 1):
        assert "Ordinateurs" not in p.contenu_markdown and "Paiement" not in p.contenu_markdown
        assert f"# PC {i}" in p.contenu_markdown and f"{i}999 DH" in p.contenu_markdown and "garantie" in p.contenu_markdown


@pytest.mark.parametrize("piege", ["a." * 60_000, "0 " * 60_000, "1 " * 60_000, "a@" * 60_000, "| " * 60_000, "+1" * 60_000])
def test_texte_piege_traite_rapidement(piege):
    debut = time.perf_counter()
    nettoyer(piege)
    assert time.perf_counter() - debut < 3
