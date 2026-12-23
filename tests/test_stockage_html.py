"""HTML brut et Markdown brut dans HDFS.  python -m pytest tests/test_stockage_html.py -v"""
from datetime import datetime

import pytest

from radar.config import PageScrapee
from radar.stockage.hdfs import StockageHDFS


class FauxHDFS(StockageHDFS):
    """Mémorise les écritures au lieu de parler au réseau."""

    def __init__(self, en_panne=()):
        super().__init__("http://x", "root", "/racine")
        self.fichiers, self.en_panne = {}, en_panne

    def ecrire(self, chemin, contenu):
        if any(chemin.endswith(f) for f in self.en_panne):
            raise RuntimeError("panne simulée")
        self.fichiers[chemin] = contenu


def page(**champs):
    base = dict(url_source="https://exemple.test/a", url_racine="https://exemple.test",
                domaine="exemple.test", profondeur=0, date_scraping=datetime.now(), id=7,
                contenu_markdown="# Texte nettoyé", markdown_brut="# Texte brut",
                html_brut='<html><p class="star-rating Three">é</p></html>')
    base.update(champs)
    return PageScrapee(**base)


def test_trois_fichiers_par_page():
    h = FauxHDFS()
    h.ecrire_page("abc", page())
    assert sorted(c.rsplit("/", 1)[1] for c in h.fichiers) == ["page_7.html", "page_7.md", "page_7_brut.md"]
    assert "star-rating Three" in h.fichiers["/racine/abc/exemple.test/page_7.html"]


def test_page_bloquee_gardee_pour_preuve():
    h = FauxHDFS()
    h.ecrire_page("abc", page(contenu_markdown="", markdown_brut="", bloque=True, html_brut="<html>Accès refusé</html>"))
    assert list(h.fichiers) == ["/racine/abc/exemple.test/page_7.html"]


def test_page_sans_rien_n_ecrit_rien():
    h = FauxHDFS()
    h.ecrire_page("abc", page(contenu_markdown="", markdown_brut="", html_brut=""))
    assert h.fichiers == {}


def test_un_echec_n_empeche_pas_les_autres_fichiers():
    h = FauxHDFS(en_panne=("page_7.html",))
    with pytest.raises(RuntimeError, match="page_7.html"):
        h.ecrire_page("abc", page())
    assert len(h.fichiers) == 2
