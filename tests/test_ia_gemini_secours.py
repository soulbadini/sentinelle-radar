"""Secours entre modèles Gemini : délai d'attente, modèle qui a répondu retenu d'une commande à l'autre."""
import json

import pytest
import requests

from radar.ia import llm


class Reponse:
    status_code = 200

    def json(self):
        return {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}


@pytest.fixture
def memoire(tmp_path, monkeypatch):
    monkeypatch.setattr(llm.ClientGemini, "MEMOIRE", tmp_path / "ia" / "modele_gemini.json")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    return tmp_path / "ia" / "modele_gemini.json"


def test_modele_lent_puis_modele_suivant_retenu(memoire, monkeypatch):
    appels = []

    def post(url, json, timeout, headers):
        modele = url.split("/models/")[1].split(":")[0]
        appels.append((modele, timeout))
        if modele == "gemini-3.5-flash":
            raise requests.ReadTimeout("trop long")
        return Reponse()

    monkeypatch.setattr(llm.requests, "post", post)
    client = llm.ClientGemini("k", "gemini-3.5-flash", intervalle_min_s=0)
    client.timeout_s = 30
    assert client.generer_json("x") == {"ok": True}
    assert [m for m, _ in appels] == ["gemini-3.5-flash", "gemini-flash-latest"] and appels[0][1] == (10, 30)
    assert json.loads(memoire.read_text())["modele"] == "gemini-flash-latest"

    appels.clear()                                    # nouvelle commande : le modèle qui a répondu passe en tête
    assert llm.ClientGemini("k", "gemini-3.5-flash", intervalle_min_s=0).generer_json("x") == {"ok": True}
    assert [m for m, _ in appels] == ["gemini-flash-latest"]


def test_memoire_ancienne_ignoree(memoire):
    memoire.parent.mkdir(parents=True)
    memoire.write_text(json.dumps({"modele": "gemini-flash-lite-latest", "instant": 0}))
    assert llm.ClientGemini("k", "gemini-3.5-flash").modeles[0] == "gemini-3.5-flash"


def test_delai_par_defaut_et_demandes(monkeypatch, memoire):
    monkeypatch.delenv("GEMINI_TIMEOUT", raising=False)
    assert llm.ClientGemini("k").timeout_s == 75                       # collecte : longues pages
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_TIMEOUT_DEMANDES", "25")
    monkeypatch.setattr(llm, "charger_env", lambda *a, **k: None)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash")
    monkeypatch.delenv("GEMINI_MODEL_DEMANDES", raising=False)
    monkeypatch.chdir(memoire.parent.parent)
    from tableaux import client_pour_demandes
    client = client_pour_demandes()
    assert isinstance(client, llm.ClientGemini) and client.timeout_s == 25
    assert client.modeles[:2] == ["gemini-flash-lite-latest", "gemini-3.5-flash"]     # le rapide d'abord
    assert str(client.memoire).endswith("modele_gemini_demandes.json")                 # mémoire séparée
