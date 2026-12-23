"""La commande construite par l'interface (app/outils.commande_collecte) doit être acceptée par radar.main.

Régression : l'interface passait « --langue fr », option qui n'existe pas dans radar/main.py,
et toute collecte lancée depuis « Nouvelle étude » échouait au démarrage. Ici, une option
inconnue fait échouer parse_args (SystemExit) et donc le test.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import outils  # noqa: E402
from radar.main import construire_parser  # noqa: E402

TOUTES = "Toutes mes sources"
BIBLIOTHEQUE = Path("data/sources_utilisateur.json")

ETAT_DEFAUT = {"f_prof": 1, "f_pages": 10, "f_ia": "auto", "f_visible": False, "f_robots": True,
               "f_youtube": True, "f_wikipedia": True, "f_finance": False, "f_finance_noms": "",
               "f_mes_sources": []}
P_DEFAUT = {"objectif": "Comparer les prix des smartphones au Maroc", "mots": ["smartphone", "prix"],
            "articles": [], "uniquement": False}


@pytest.mark.parametrize("changements, p_changements, urls", [
    ({}, {}, []),
    ({}, {}, ["https://www.jumia.ma", "https://www.electroplanet.ma"]),
    ({"f_visible": True, "f_robots": False, "f_ia": "aucune", "f_prof": 0, "f_pages": 50}, {}, []),
    ({"f_youtube": False, "f_wikipedia": False}, {}, []),
    ({"f_finance": True, "f_finance_noms": "Jumia, Label'Vie"}, {}, []),
    ({"f_mes_sources": [TOUTES]}, {"uniquement": True}, []),
    ({"f_mes_sources": ["presse", "concurrents"]}, {}, ["https://www.jumia.ma"]),
])
def test_radar_main_accepte_la_commande_de_l_interface(changements, p_changements, urls):
    etat = {**ETAT_DEFAUT, **changements}
    p = {**P_DEFAUT, **p_changements}
    cmd = outils.commande_collecte(etat, "Étude test", p, urls, BIBLIOTHEQUE, TOUTES)

    args = construire_parser().parse_args(cmd)  # option inconnue → SystemExit → test en échec

    assert args.objectif == p["objectif"]
    assert args.mots_cles == p["mots"]
    assert args.max_pages == etat["f_pages"]
    assert args.profondeur == etat["f_prof"]


def test_plus_d_option_langue():
    cmd = outils.commande_collecte(ETAT_DEFAUT, "Étude", P_DEFAUT, [], BIBLIOTHEQUE, TOUTES)
    assert "--langue" not in cmd
