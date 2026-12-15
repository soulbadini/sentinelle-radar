"""Langue, sentiment et concurrents cités (radar/traitement/textes.py) : IA simulée, aucun réseau."""
from datetime import datetime

import pytest

from radar.config import PageScrapee
from radar.traitement.textes import analyser_textes, compter_nom, detecter_langue, est_un_texte, etiquette, note_lexique

ARTICLE = ("Le constructeur BYD a présenté hier à Casablanca sa nouvelle voiture électrique. Selon l'entreprise, "
           "les ventes ont doublé en un an et Tesla reste son principal rival. Les clients interrogés se disent "
           "satisfaits de l'autonomie, mais les bornes de recharge manquent encore dans plusieurs régions.")
FICHE = "# PC Zen 14\n\nProcesseur récent.\n\nEn stock\n\n4 999 DH\n\nAjouter au panier"


class FausseIA:
    nom = "simulée"

    def __init__(self, *reponses):
        self.reponses, self.consignes = list(reponses), []

    def generer_json(self, prompt):
        self.consignes.append(prompt)
        r = self.reponses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def page(texte, titre="", **champs):
    return PageScrapee(url_source="https://site.ma/x", url_racine="https://site.ma", domaine="site.ma", profondeur=1,
                       date_scraping=datetime(2026, 12, 13), titre=titre, contenu_markdown=texte, **champs)


def reponse(*notes, type_="article", noms=()):
    return {"textes": [{"id": i, "type": type_, "note": n, "noms": list(noms)} for i, n in enumerate(notes, 1)]}


@pytest.mark.parametrize("texte, langue", [
    (ARTICLE, "fr"), ("The company opened its first store in Casablanca this week.", "en"),
    ("افتتحت الشركة أول متجر لها في الدار البيضاء هذا الأسبوع", "ar"), ("", None), ("12 999 DH", None)])
def test_langue(texte, langue):
    assert detecter_langue(texte) == langue


def test_article_avis_et_fiche_produit():
    assert est_un_texte(ARTICLE)
    assert est_un_texte("\n\n".join(["Très bon ordinateur, je le recommande vraiment.", "Livraison en retard de deux semaines."] * 5))
    assert not est_un_texte(FICHE)
    assert not est_un_texte("| PC | Prix |\n| --- | --- |\n" + "| PC Zen | 4 999 DH |\n" * 50)


def test_analyse_par_l_ia():
    pages = [page(ARTICLE), page(FICHE)]
    ia = FausseIA(reponse(0.6, noms=["BYD", "Tesla", "Renault"]))
    assert analyser_textes(pages, "Voitures électriques", client=ia) == ["BYD", "Tesla"]      # Renault n'est pas dans le texte
    assert (pages[0].langue, pages[0].sentiment, pages[0].note_sentiment, pages[0].methode_sentiment) == ("fr", "positif", 0.6, "ia")
    assert pages[0].concurrents_cites == {"BYD": 1, "Tesla": 1}
    assert pages[1].sentiment is None and pages[1].langue == "fr"      # une fiche produit n'a pas d'opinion
    assert len(ia.consignes) == 1


def test_nom_trouve_dans_un_article_compte_sur_toutes_les_pages():
    pages = [page(ARTICLE), page("# Catalogue\n\nBYD Dolphin : 250 000 DH\n\nBYD Seal : 400 000 DH")]
    analyser_textes(pages, "", client=FausseIA(reponse(0, noms=["BYD", "byd"])))
    assert pages[1].concurrents_cites == {"BYD": 2}


def test_appels_groupes_et_plafonnes():
    ia = FausseIA(reponse(*[0] * 6), reponse(*[0] * 6))
    pages = [page(ARTICLE + f" Page {i}.", score_pertinence_objectif=i) for i in range(20)]
    analyser_textes(pages, "", client=ia, max_textes_ia=12)
    assert len(ia.consignes) == 2
    assert [p.methode_sentiment for p in pages] == ["lexique"] * 8 + ["ia"] * 12      # les plus pertinents d'abord


@pytest.mark.parametrize("mauvaise", [RuntimeError("quota"), None, "texte", {"textes": None}, reponse(None), reponse("haut"),
                                      reponse(0.5, type_="poème"), {"textes": [{"id": 9, "type": "avis", "note": 1}, 3]}])
def test_reponse_inutilisable_le_lexique_prend_le_relais(mauvaise):
    p = page(ARTICLE)
    analyser_textes([p], "", client=FausseIA(mauvaise))
    assert p.methode_sentiment == "lexique" and p.sentiment == "neutre"


def test_type_autre_sans_sentiment_et_note_bornee():
    a, b = page(ARTICLE, score_pertinence_objectif=2), page(ARTICLE + " Fin.", score_pertinence_objectif=1)
    analyser_textes([a, b], "", client=FausseIA({"textes": [{"id": "1", "type": "autre", "note": 1}, {"id": 2, "type": "avis", "note": -7}]}))
    assert (a.sentiment, a.note_sentiment, a.methode_sentiment) == (None, None, "ia")
    assert (b.sentiment, b.note_sentiment) == ("negatif", -1)


def test_sans_ia():
    p = page(ARTICLE)
    assert analyser_textes([p], "", mots_cles=["Tesla", "voiture électrique", "Ventes"]) == ["Tesla"]
    assert p.methode_sentiment == "lexique"


def test_langue_inconnue_du_lexique_sans_note_inventee():
    p = page("افتتحت الشركة أول متجر لها في الدار البيضاء هذا الأسبوع. " * 8)
    analyser_textes([p], "")
    assert (p.langue, p.sentiment, p.methode_sentiment) == ("ar", None, None)


def test_concurrents_connus_seulement_s_ils_sont_cites():
    p = page(ARTICLE)
    assert analyser_textes([p], "", concurrents=["Tesla", "Volvo"]) == ["Tesla"]


@pytest.mark.parametrize("nom, texte, n", [
    ("Orange", "Orange lance une offre. Une orange. ORANGE !", 2), ("iPhone", "un iphone et un iPhone", 2),
    ("Coca-Cola", "Coca Cola et Coca-Cola", 2), ("HP", "HP, HPE et php", 1), ("C++", "C'est", 0), ("", "x", 0)])
def test_compter_nom(nom, texte, n):
    assert compter_nom(nom, texte) == n


def test_lexique():
    assert etiquette(note_lexique("Excellent produit, rapide et fiable, je recommande")) == "positif"
    assert etiquette(note_lexique("Arnaque, en panne après deux jours, très déçu")) == "negatif"
    assert etiquette(note_lexique("Pas rapide, pas fiable, jamais satisfait")) == "negatif"
    assert etiquette(note_lexique("Le magasin ouvre lundi")) == etiquette(note_lexique("un bon magasin")) == "neutre"


def test_pages_vides():
    assert analyser_textes([page(""), page("x", bloque=True)], "") == [] == analyser_textes([], "")
