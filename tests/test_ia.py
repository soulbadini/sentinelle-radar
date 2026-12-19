"""Tests de radar/ia/llm.py avec des réponses d'IA simulées (aucun appel à Gemini)."""
from radar.ia.llm import (concurrent_de, convertir_nombre, definir_schema, est_colonne_personnelle,
                          extraire_lignes, normaliser_devise)


class FauxClient:
    nom = "faux"

    def __init__(self, reponse):
        self.reponse = reponse

    def generer_json(self, prompt):
        return self.reponse


def test_convertir_nombre():
    assert convertir_nombre("185 000 DH") == 185000.0
    assert convertir_nombre("1.299,00") == 1299.0
    assert convertir_nombre("4,5/5") == 4.5
    assert convertir_nombre("abc") is None


def test_normaliser_devise():
    assert normaliser_devise("DH") == "MAD"
    assert normaliser_devise("€") == "EUR"
    assert normaliser_devise(None) is None


def test_concurrent_de():
    assert concurrent_de("https://www.ultrapc.ma/150-pc") == "ultrapc.ma"
    assert concurrent_de("https://duga.ma/x") == "duga.ma"


def test_colonne_personnelle():
    assert est_colonne_personnelle("email_client")
    assert est_colonne_personnelle("adresse_livraison")
    assert not est_colonne_personnelle("prix")


def test_schema_sans_donnee_personnelle():
    reponse = {"entite": "pc", "criteres": "x", "colonnes": [
        {"nom": "modele", "type": "texte", "description": ""},
        {"nom": "Telephone", "type": "texte", "description": ""},
        {"nom": "prix", "type": "nombre", "description": ""}]}
    schema = definir_schema(FauxClient(reponse), "sujet", "objectif", ["mot"])
    assert [c["nom"] for c in schema["colonnes"]] == ["modele", "prix"]


def test_extraire_lignes():
    schema = {"entite": "pc", "criteres": "x", "colonnes": [
        {"nom": "modele", "type": "texte", "description": ""},
        {"nom": "prix", "type": "nombre", "description": ""},
        {"nom": "devise", "type": "texte", "description": ""}]}
    reponse = {"elements": [
        {"modele": "MSI A", "prix": "10 590 DH", "devise": "DH"},
        {"modele": "MSI B", "prix": -5, "devise": "€"},
        {"modele": None, "prix": None, "devise": None}]}
    lignes = extraire_lignes(FauxClient(reponse), schema, "obj", "titre",
                             "https://www.ultrapc.ma/p", "contenu")
    assert len(lignes) == 2
    assert lignes[0]["prix"] == 10590.0
    assert lignes[0]["devise"] == "MAD"
    assert lignes[0]["concurrent"] == "ultrapc.ma"
    assert lignes[1]["prix"] is None
    assert lignes[1]["devise"] == "EUR"