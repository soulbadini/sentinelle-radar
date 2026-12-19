"""Règle de sélection du nettoyage : jamais une vraie collecte.  python -m pytest tests/test_nettoyer.py -v"""
from radar.stockage.nettoyer import choisir_collectes_de_test, supprimer_hdfs


def test_collecte_de_test_selectionnee():
    assert choisir_collectes_de_test({"a": {"site.ma"}}, "site.ma") == ["a"]


def test_collecte_melangee_jamais_supprimee():
    # une vraie collecte qui contient une seule ligne « site.ma » doit être conservée
    assert choisir_collectes_de_test({"b": {"site.ma", "books.toscrape.com"}}, "site.ma") == []


def test_vraie_collecte_conservee():
    assert choisir_collectes_de_test({"c": {"books.toscrape.com"}}, "site.ma") == []


def test_domaine_inconnu_conserve():
    assert choisir_collectes_de_test({"d": {None}, "e": set()}, "site.ma") == []


def test_plusieurs_collectes_de_test():
    d = {"a": {"site.ma"}, "b": {"site.ma", "x.com"}, "c": {"site.ma"}}
    assert choisir_collectes_de_test(d, "site.ma") == ["a", "c"]


class FauxHDFS:
    url, racine, utilisateur = "http://x", "/racine", "root"

    def __init__(self, reponse=None, erreur=None):
        self.http, self._reponse, self._erreur = self, reponse, erreur

    def delete(self, *args, **kwargs):
        if self._erreur:
            raise self._erreur
        return self._reponse


class Reponse:
    def __init__(self, code=200, corps=None, illisible=False):
        self.status_code, self._corps, self._illisible = code, corps, illisible

    def json(self):
        if self._illisible:
            raise ValueError
        return self._corps


def test_hdfs_suppression_confirmee():
    assert supprimer_hdfs(FauxHDFS(Reponse(corps={"boolean": True})), "a") == "supprimé"


def test_hdfs_dossier_absent_signale():
    assert "absent" in supprimer_hdfs(FauxHDFS(Reponse(corps={"boolean": False})), "a")


def test_hdfs_echecs_affiches():
    assert supprimer_hdfs(FauxHDFS(Reponse(code=500)), "a").startswith("ECHEC (HTTP 500")
    assert supprimer_hdfs(FauxHDFS(erreur=ConnectionError("coupé")), "a").startswith("ECHEC")
    assert "illisible" in supprimer_hdfs(FauxHDFS(Reponse(illisible=True)), "a")
