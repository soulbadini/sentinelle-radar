"""Tests du cache et du plafond d'appels de l'IA (radar/ia/cache.py), sans appel à Gemini."""
import pytest

from radar.ia import cache
from radar.ia.cache import PlafondAppelsIA, avec_cache_et_plafond


class FauxClient:
    def __init__(self):
        self.appels = 0

    @avec_cache_et_plafond
    def generer_json(self, consigne):
        self.appels += 1
        return {"echo": consigne, "n": self.appels}


class Capricieux:
    def __init__(self):
        self.appels = 0

    @avec_cache_et_plafond
    def generer_json(self, consigne):
        self.appels += 1
        if self.appels == 1:
            raise RuntimeError("503")
        return {"ok": True}


@pytest.fixture(autouse=True)
def cache_isole(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "DOSSIER_CACHE", tmp_path / "cache")
    monkeypatch.setenv("IA_CACHE", "1")
    monkeypatch.setenv("IA_MAX_APPELS", "100")


def test_meme_consigne_un_seul_appel():
    client = FauxClient()
    premiere = client.generer_json("question")
    seconde = client.generer_json("question")
    assert premiere == seconde
    assert client.appels == 1
    assert client.reponses_en_cache == 1


def test_cache_partage_entre_deux_clients():
    FauxClient().generer_json("question")
    autre = FauxClient()
    autre.generer_json("question")
    assert autre.appels == 0


def test_consignes_differentes_deux_appels():
    client = FauxClient()
    client.generer_json("a")
    client.generer_json("b")
    assert client.appels == 2


def test_cache_desactive(monkeypatch):
    monkeypatch.setenv("IA_CACHE", "0")
    client = FauxClient()
    client.generer_json("question")
    client.generer_json("question")
    assert client.appels == 2


def test_plafond_d_appels(monkeypatch):
    monkeypatch.setenv("IA_MAX_APPELS", "2")
    client = FauxClient()
    client.generer_json("a")
    client.generer_json("b")
    with pytest.raises(PlafondAppelsIA):
        client.generer_json("c")
    assert client.generer_json("a")["echo"] == "a"      # une réponse en cache reste disponible
    assert client.appels == 2


def test_un_echec_n_est_pas_memorise():
    client = Capricieux()
    with pytest.raises(RuntimeError):
        client.generer_json("question")
    assert client.generer_json("question") == {"ok": True}
    assert client.appels == 2


def test_les_vrais_clients_sont_enveloppes():
    from radar.ia.llm import ClientGemini, ClientOllama
    assert hasattr(ClientGemini.generer_json, "__wrapped__")
    assert hasattr(ClientOllama.generer_json, "__wrapped__")