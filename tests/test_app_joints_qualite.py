"""Interface : fichiers joints à une nouvelle étude (--documents) et alerte « 0 ligne extraite » (onglet Qualité)."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import outils  # noqa: E402
from radar.main import construire_parser  # noqa: E402

ETAT = {"f_prof": 1, "f_pages": 10, "f_ia": "auto", "f_visible": False, "f_robots": True,
        "f_youtube": True, "f_wikipedia": True, "f_finance": False, "f_finance_noms": "", "f_mes_sources": []}
P = {"objectif": "Comparer les forfaits mobiles au Maroc", "mots": ["forfait"], "articles": [], "uniquement": False}


# --------------------------------------------------------------------------- fichiers joints
def test_commande_avec_fichiers_joints_acceptee_par_radar_main():
    joints = ["/app/data/joints/a1__tarifs.pdf", "/app/data/joints/b2__ventes.xlsx"]
    cmd = outils.commande_collecte({**ETAT, "f_documents": joints}, "Étude", P, ["https://www.inwi.ma"],
                                   Path("data/sources_utilisateur.json"), "Toutes mes sources")
    args = construire_parser().parse_args(cmd)
    assert args.documents == joints
    assert args.urls == "https://www.inwi.ma"


@pytest.mark.parametrize("etat", [ETAT, {**ETAT, "f_documents": []}])
def test_sans_fichier_joint_pas_d_option_documents(etat):
    cmd = outils.commande_collecte(etat, "Étude", P, [], Path("b.json"), "Toutes mes sources")
    assert "--documents" not in cmd
    assert construire_parser().parse_args(cmd).documents is None


def test_enregistrer_joint_nettoie_le_nom(tmp_path):
    chemin = outils.enregistrer_joint("C:\\fakepath\\Étude prix (2025).PDF", b"%PDF-1.4", "abc-123", tmp_path)
    assert chemin.parent == tmp_path
    assert chemin.name == "abc-123__Etude_prix_2025_.PDF"
    assert chemin.read_bytes() == b"%PDF-1.4"
    assert outils.nom_joint(chemin) == chemin.name.split("__", 1)[1]


def test_enregistrer_joint_refuse_un_format_non_lu(tmp_path):
    with pytest.raises(ValueError):
        outils.enregistrer_joint("virus.exe", b"MZ", "x", tmp_path)
    assert not any(tmp_path.iterdir())


def test_deux_fichiers_de_meme_nom_ne_s_ecrasent_pas(tmp_path):
    a = outils.enregistrer_joint("ventes.csv", b"a;b\n1;2\n", "id1", tmp_path)
    b = outils.enregistrer_joint("ventes.csv", b"a;b\n3;4\n", "id2", tmp_path)
    assert a != b and a.read_bytes() != b.read_bytes()


def test_pas_de_sortie_du_dossier(tmp_path):
    chemin = outils.enregistrer_joint("../../etc/ventes.csv", b"x", "id", tmp_path)
    assert chemin.parent == tmp_path


# --------------------------------------------------------------------------- alerte 0 ligne extraite
SCHEMA = {"colonnes": [{"nom": "forfait"}, {"nom": "prix"}]}


def collecte(pages_bloquees: list[bool], lignes: int = 0, fin=pd.Timestamp("2026-12-23 20:00"), schema=SCHEMA):
    pages = pd.DataFrame({"domaine": ["www.inwi.ma"] * len(pages_bloquees),
                          "url_source": [f"https://www.inwi.ma/p{i}" for i in range(len(pages_bloquees))],
                          "bloque": pages_bloquees, "erreur": [None] * len(pages_bloquees),
                          "contenu_markdown": ["forfait internet"] * len(pages_bloquees)})
    donnees = pd.DataFrame({"forfait": ["Forfait 99"] * lignes, "prix": [99.0] * lignes})
    s = pd.Series({"date_fin": fin, "mots_cles": ["forfait"]})
    return {"s": s, "schema": schema, "pages": pages, "donnees": donnees}


def alerte(c):
    return [p for p in outils.problemes_qualite(c) if p["titre"] == "0 ligne extraite"]


def test_alerte_quand_aucune_ligne_extraite():
    al = alerte(collecte([False, False, False]))
    assert len(al) == 1
    assert al[0]["gravite"] == "erreur" and al[0]["action"] == "options"
    assert "page de catégorie" in al[0]["texte"]


def test_cause_toutes_les_pages_bloquees():
    assert "anti-robot" in alerte(collecte([True, True]))[0]["texte"]


def test_cause_aucune_page():
    assert "Aucune page" in alerte(collecte([]))[0]["texte"]


def test_pas_d_alerte_quand_des_lignes_sont_extraites():
    assert alerte(collecte([False, False], lignes=5)) == []


def test_pas_d_alerte_pendant_la_collecte():
    assert alerte(collecte([False, False], fin=pd.NaT)) == []


def test_pas_de_doublon_avec_l_erreur_ia():
    pbs = outils.problemes_qualite(collecte([False, False], schema={}))
    assert [p["titre"] for p in pbs if p["gravite"] == "erreur"] == ["L'IA n'a pas répondu"]
