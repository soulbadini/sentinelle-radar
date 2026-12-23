"""Tests de radar/ia/tableaux.py avec une IA simulée (aucun appel à Gemini)."""
from radar.ia.tableaux import classer_demande, planifier_tableau, rediger_synthese
from tableaux.catalogue import Catalogue, JeuDeDonnees, colonnes_lignes
from tableaux.faits import Faits

SCHEMA = {"entite": "produit", "criteres": "PC portables",
          "colonnes": [{"nom": "modele", "type": "texte"}, {"nom": "marque", "type": "texte"},
                       {"nom": "prix", "type": "nombre"}]}


class FauxClient:
    """Renvoie les réponses prévues, dans l'ordre ; une exception est levée telle quelle."""
    nom = "faux"

    def __init__(self, *reponses):
        self.reponses = list(reponses)
        self.appels = 0

    def generer_json(self, prompt):
        self.appels += 1
        reponse = self.reponses.pop(0)
        if isinstance(reponse, Exception):
            raise reponse
        return reponse


def catalogue_test():
    lignes = JeuDeDonnees("lignes", "produits", colonnes_lignes(SCHEMA), nb_lignes=5)
    return Catalogue(1, "Comparer les PC", "produit", {"lignes": lignes})


def test_classer_demande_par_l_ia():
    assert classer_demande(FauxClient({"type": "synthese"}), "résume tout") == "synthese"
    assert classer_demande(FauxClient({"type": "Synthèse"}), "résume tout") == "synthese"


def test_classer_demande_repli_sans_ia():
    assert classer_demande(FauxClient({"type": "n'importe quoi"}), "analyse SWOT de Jumia") == "synthese"
    assert classer_demande(FauxClient(RuntimeError("quota")), "analyse SWOT de Jumia") == "synthese"
    assert classer_demande(FauxClient(), "prix des PC", etude_existante=False) == "etude"


def test_planifier_tableau_corrige_au_2e_essai():
    mauvais = {"graphiques": [{"type": "radar", "donnees": "lignes", "x": "marque"}]}
    bon = {"graphiques": [{"type": "barres", "donnees": "lignes", "x": "marque", "y": "prix",
                           "calcul": "moyenne"}]}
    client = FauxClient(mauvais, bon)
    assert planifier_tableau(client, "prix moyen par marque", catalogue_test()) == bon
    assert client.appels == 2


def test_planifier_tableau_un_seul_appel_si_le_plan_est_bon():
    bon = {"graphiques": [{"type": "chiffre", "donnees": "lignes"}]}
    client = FauxClient(bon)
    assert planifier_tableau(client, "combien de produits", catalogue_test()) == bon
    assert client.appels == 1


def test_rediger_synthese_signale_les_chiffres_inconnus():
    faits = Faits(session_id=1, objectif="Comparer les PC", entite="produit",
                  sections={"Vue d'ensemble": ["Prix moyen : 10590 MAD"]}, nombres={10590.0})
    client = FauxClient({"titre": "Bilan", "texte": "Le prix moyen est 10590 MAD, soit 99999 MAD au maximum.",
                         "sources": [1]})
    synthese = rediger_synthese(client, "résume", faits)
    assert synthese["titre"] == "Bilan"
    assert synthese["a_verifier"] == ["99999"]

def test_rediger_synthese_accepte_les_chiffres_ecrits_dans_le_dossier():
    faits = Faits(session_id=1, objectif="Comparer les PC", entite="produit",
                  sections={"Extraits": ["[1] HP ProBook 650 G2 à 2 199,00 MAD"]}, nombres=set())
    client = FauxClient({"titre": "Bilan", "texte": "Le HP ProBook 650 coûte 2 199,00 MAD [1].", "sources": [1]})
    assert rediger_synthese(client, "résume", faits)["a_verifier"] == []