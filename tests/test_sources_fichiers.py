"""Fichiers CSV et Excel de l'utilisateur (sources/fichiers.py) : lecture, types, garde-fous, et de bout en bout
dans une étude (catalogue, tableau de bord à la demande, dossier de faits)."""
import json
import logging
from datetime import datetime

import pytest

from sources import fichiers as F

CSV_FR = ("Date;Produit;Catégorie;Prix;Quantité;En promo;Contact\n"
          "03/01/2026;HP 250 G9;Bureautique;4 999,00 DH;12;oui;ventes@exemple.ma\n"
          "15/01/2026;Asus Zen 14;Ultrabook;7 999,50 DH;5;non;06 12 34 56 78\n"
          "02/02/2026;Lenovo IdeaPad;Bureautique;5 499 DH;8;non;\n"
          "20/02/2026;MSI Cyborg;Gamer;10 999 DH;n/a;oui;\n")


# --------------------------------------------------------------------------- valeurs et types
@pytest.mark.parametrize("texte, attendu", [
    ("1 234,50 DH", 1234.5), ("1,234.50", 1234.5), ("12 %", 12.0), ("4 999 MAD", 4999.0), ("-45", -45.0),
    ("3.5", 3.5), ("1.234.567", 1234567.0), ("06 12 34 56 78", None), ("2025-03", None), ("abc", None),
])
def test_nombres_a_la_francaise(texte, attendu):
    assert F.nombre(texte) == attendu


@pytest.mark.parametrize("texte, attendu", [
    ("12/03/2025", "2025-03-12"), ("2025-03-12", "2025-03-12"), ("03/2025", "2025-03-01"),
    ("13/13/2025", None), ("abc", None), (datetime(2026, 1, 5, 10, 30), "2026-01-05"),
])
def test_dates_jour_en_premier(texte, attendu):
    assert F.date_iso(texte) == attendu


@pytest.mark.parametrize("valeurs, attendu", [
    (["oui", "non", ""], "booleen"), ([True, False], "booleen"), ([1, 0, 1], "nombre"),
    (["12,5", "13", "n/a", "-"], "nombre"), (["06 12 34 56 78"] * 3, "texte"), (["01/02/2026", None], "date"),
    (["Rabat", "Casablanca"], "texte"), ([], "texte"),
])
def test_type_des_colonnes(valeurs, attendu):
    assert F.deviner_type(valeurs) == attendu


def test_noms_de_jeux_et_de_colonnes():
    pris = set()
    assert F.nom_de_jeu("Ventes Été 2026.xlsx", "Feuil 1", pris) == "fichier_ventes_ete_2026_feuil_1"
    assert F.nom_de_jeu("ventes-été-2026.xlsx", "feuil-1", pris) == "fichier_ventes_ete_2026_feuil_1_2"
    assert F.noms_de_colonnes(["Prix", " prix ", None, "Unnamed: 3", "Date  de vente"]) == \
        ["Prix", "prix_2", "colonne_3", "colonne_4", "Date de vente"]


# --------------------------------------------------------------------------- lecture
def test_csv_a_la_francaise_types_valeurs_et_masquage():
    (t,) = F.lire(CSV_FR.encode("cp1252"), "ventes.csv")         # encodage Windows : accents gardés
    assert t.jeu == "fichier_ventes" and t.feuille == ""
    assert {c["nom"]: c["type"] for c in t.colonnes} == {
        "Date": "date", "Produit": "texte", "Catégorie": "texte", "Prix": "nombre", "Quantité": "nombre",
        "En promo": "booleen", "Contact": "texte"}
    premiere = t.lignes[0]
    assert premiere["Date"] == "2026-01-03" and premiere["Prix"] == 4999.0 and premiere["En promo"] is True
    assert premiere["Contact"] == "[e-mail masqué]" and t.lignes[1]["Contact"] == "[téléphone masqué]"
    assert t.lignes[3]["Quantité"] is None                       # « n/a » : valeur manquante


def test_csv_virgule_lignes_et_colonnes_vides():
    texte = "\n\nModele,Prix,,Note\nA,100,,4.5\n,,,\nB,200,,3\n"
    (t,) = F.lire(texte.encode(), "prix.csv")
    assert [c["nom"] for c in t.colonnes] == ["Modele", "Prix", "Note"] and len(t.lignes) == 2


def classeur(feuilles: dict) -> bytes:
    import io
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for nom, lignes in feuilles.items():
        ws = wb.create_sheet(nom)
        for l in lignes:
            ws.append(l)
    sortie = io.BytesIO()
    wb.save(sortie)
    return sortie.getvalue()


def test_excel_plusieurs_feuilles_cellules_typees():
    contenu = classeur({
        "Ventes": [["Mois", "CA", "Région"], [datetime(2026, 1, 1), 120000, "Rabat"],
                   [datetime(2026, 2, 1), 98000.5, "Casablanca"]],
        "Vide": [],
        "Stocks": [["Réf", "Stock", "Actif"], [20000, 15, True], [20001, 0, False]],
    })
    tableaux = F.lire(contenu, "Suivi 2026.xlsx")
    assert [t.jeu for t in tableaux] == ["fichier_suivi_2026_ventes", "fichier_suivi_2026_stocks"]
    ventes, stocks = tableaux
    assert [c["type"] for c in ventes.colonnes] == ["date", "nombre", "texte"]
    assert ventes.lignes[1] == {"Mois": "2026-02-01", "CA": 98000.5, "Région": "Casablanca"}
    assert [c["type"] for c in stocks.colonnes] == ["nombre", "nombre", "booleen"]


def test_excel_une_seule_feuille_sans_suffixe():
    (t,) = F.lire(classeur({"Feuil1": [["a", "b"], [1, 2]]}), "notes.xlsx")
    assert t.jeu == "fichier_notes"


@pytest.mark.parametrize("contenu, nom, motif", [
    (b"a;b\n", "vide.csv", "aucune ligne"),
    (b"x", "ancien.xls", "xlsx"),
    (b"x", "image.png", "non pris en charge"),
    (b"pas un zip", "abime.xlsx", "illisible"),
])
def test_fichiers_refuses(contenu, nom, motif):
    with pytest.raises(F.FichierIllisible, match=motif):
        F.lire(contenu, nom)


def test_limites(monkeypatch):
    monkeypatch.setattr(F, "MAX_LIGNES", 2)
    (t,) = F.lire(b"a\n1\n2\n3\n", "long.csv")
    assert t.tronque and len(t.lignes) == 2 and t.remarques
    monkeypatch.setattr(F, "MAX_MO", 0.000001)
    with pytest.raises(F.FichierIllisible, match="plus de"):
        F.lire(b"a\n1\n", "gros.csv")


def test_importer_un_dossier(tmp_path):
    (tmp_path / "ventes.csv").write_text(CSV_FR, encoding="utf-8")
    (tmp_path / "rapport.pdf").write_bytes(b"%PDF")                  # lu par sources/documents.py
    (tmp_path / "~$ventes.xlsx").write_bytes(b"verrou")              # fichier de verrou d'Excel ouvert
    (tmp_path / "vide.csv").write_text("a;b\n", encoding="utf-8")
    res = F.importer([tmp_path])
    assert [t.jeu for t in res.tableaux] == ["fichier_ventes"]
    assert len(res.erreurs) == 1 and res.erreurs[0].startswith("vide.csv")
    assert str(tmp_path) not in " ".join(res.erreurs)


# --------------------------------------------------------------------------- dans une étude (DuckDB)
@pytest.fixture
def etude(tmp_path):
    pytest.importorskip("duckdb")
    from radar.stockage.database import BaseDeDonnees
    chemin = str(tmp_path / "f.duckdb")
    with BaseDeDonnees(chemin) as db:
        sid = db.creer_session("Analyser mes ventes de PC portables", ["pc portable"], [])
        (t,) = F.lire(CSV_FR.encode(), "ventes.csv")
        assert F.enregistrer(db.con, sid, [t]) == 4
        assert F.enregistrer(db.con, sid, [t]) == 4                  # réimport : remplacé, pas doublé
    return chemin, sid


def test_catalogue_et_tableau_de_bord_sur_un_fichier(etude):
    from tableaux import generer
    from tableaux.base import SourceDuckDB
    from tableaux.catalogue import construire
    chemin, sid = etude
    with SourceDuckDB(chemin) as source:
        cat, _ = construire(source, sid)
        jeu = cat.jeux["fichier_ventes"]
        assert jeu.nb_lignes == 4 and "ventes.csv" in jeu.description
        assert jeu.colonne("Catégorie").valeurs == ["Bureautique", "Gamer", "Ultrabook"]
        assert 'Jeu de données "fichier_ventes"' in cat.decrire()
        tdb = generer({"titre": "Mes ventes", "graphiques": [
            {"type": "barres", "donnees": "fichier_ventes", "x": "Catégorie", "y": "Prix", "calcul": "moyenne"},
            {"type": "courbe", "donnees": "fichier_ventes", "x": "Date", "y": "Quantité", "calcul": "somme",
             "periode": "mois"},
            {"type": "chiffre", "donnees": "fichier_ventes", "y": "Prix", "calcul": "max",
             "filtres": [{"colonne": "En promo", "operateur": "=", "valeur": "oui"}]},
        ]}, source, sid)
    assert not tdb.erreurs
    barres, courbe, chiffre = (r.donnees for r in tdb.resultats)
    assert dict(zip(barres.iloc[:, 0], barres.iloc[:, -1]))["Bureautique"] == pytest.approx(5249.0)
    assert list(courbe.iloc[:, -1]) == [17.0, 8.0]                   # janvier 12 + 5, février 8 (+ n/a)
    assert chiffre.iloc[0, -1] == pytest.approx(10999.0)


def test_plan_par_defaut_et_dossier_de_faits(etude):
    from tableaux.base import SourceDuckDB
    from tableaux.catalogue import construire
    from tableaux.faits import rassembler
    from tableaux.plan import plan_par_defaut
    chemin, sid = etude
    with SourceDuckDB(chemin) as source:
        cat, _ = construire(source, sid)
        plan = plan_par_defaut(cat)
        faits = rassembler(source, sid)
    assert any(g["donnees"] == "fichier_ventes" and g["type"] == "courbe" for g in plan["graphiques"])
    texte = faits.en_texte()
    assert "Tableau importé « fichier_ventes »" in texte and "« ventes.csv »" in texte
    assert "Prix" in texte and 10999.0 in faits.nombres and "2026-01" in texte
    assert "ventes@exemple.ma" not in texte


def test_nom_de_jeu_dangereux_ignore(etude):
    import duckdb
    from tableaux.base import SourceDuckDB
    from tableaux.catalogue import construire
    chemin, sid = etude
    con = duckdb.connect(chemin)
    con.execute("INSERT INTO fichiers_importes VALUES (?, ?, 'x.csv', '', ?, 1, now())",
                [sid, "fichier_x' OR 1=1 --", json.dumps([{"nom": "a", "type": "texte"}])])
    con.close()
    with SourceDuckDB(chemin) as source:
        cat, _ = construire(source, sid)
    assert [n for n in cat.jeux if n.startswith("fichier_")] == ["fichier_ventes"]


def test_option_documents_importe_les_tableaux(etude, tmp_path):
    from radar.main import construire_parser, importer_fichiers
    from radar.stockage.database import BaseDeDonnees
    chemin, sid = etude
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "stocks.csv").write_text("Ref;Stock\nA;3\nB;0\n", encoding="utf-8")
    args = construire_parser().parse_args(["--objectif", "o", "--mots-cles", "pc", "--documents",
                                           str(tmp_path / "docs")])
    with BaseDeDonnees(chemin) as db:
        assert importer_fichiers(args, logging.getLogger("t"), db, sid) == 2
        assert importer_fichiers(construire_parser().parse_args(["--objectif", "o", "--mots-cles", "pc"]),
                                 logging.getLogger("t"), db, sid) == 0              # option absente : rien
        jeux = {r[0] for r in db.con.execute("SELECT jeu FROM fichiers_importes WHERE session_id = ?", [sid]).fetchall()}
    assert jeux == {"fichier_ventes", "fichier_stocks"}
