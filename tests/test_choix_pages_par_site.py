"""Choix des pages envoyées à l'IA quand l'étude mélange des sites très différents (cas « EV Morocco »)."""
from types import SimpleNamespace

from radar.traitement.relevance import choisir_pages


def page(domaine, n, score, profondeur=1):
    return SimpleNamespace(domaine=domaine, url_source=f"https://{domaine}/{n}", bloque=False, profondeur=profondeur,
                           contenu_markdown=f"contenu {domaine} {n}", score_pertinence_objectif=score)


def test_un_site_bavard_ne_prend_pas_toutes_les_places():
    pages = [page("arxiv.org", i, 90 - i) for i in range(20)] + [page("dacia.ma", i, 20 - i) for i in range(3)]
    choisies = choisir_pages(pages, 5.0, 15)
    assert len(choisies) == 15
    assert sum(p.domaine == "dacia.ma" for p in choisies) == 3


def test_page_fournie_gardee_meme_sans_mot_cle():
    pages = [page("arxiv.org", 1, 90), page("kia.ma", "accueil", 0.7, profondeur=0), page("kia.ma", "blog", 0.7)]
    assert [p.url_source for p in choisir_pages(pages, 5.0, 15, urls_fournies=True)] == [
        "https://arxiv.org/1", "https://kia.ma/accueil"]
    assert [p.domaine for p in choisir_pages(pages, 5.0, 15)] == ["arxiv.org"]


def test_un_seul_site_les_plus_pertinentes_d_abord():
    pages = [page("ultrapc.ma", i, s) for i, s in enumerate((10, 50, 30, 2))]
    assert [p.score_pertinence_objectif for p in choisir_pages(pages, 5.0, 2)] == [50, 30]
