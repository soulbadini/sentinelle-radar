"""Tableaux de bord à la demande (tableaux/) : vérification du plan, requêtes, calcul sur DuckDB et affichage."""
import json

import pytest

from tableaux.base import SourceDuckDB
from tableaux.catalogue import Catalogue, Colonne, JeuDeDonnees, colonnes_lignes, requete_lignes
from tableaux.execution import construire_sql
from tableaux.plan import verifier

SCHEMA = {"entite": "produit", "criteres": "PC portables",
          "colonnes": [{"nom": "modele", "type": "texte"}, {"nom": "marque", "type": "texte"},
                       {"nom": "prix", "type": "nombre"}, {"nom": "devise", "type": "texte"},
                       {"nom": "en_stock", "type": "booleen"}, {"nom": "date_sortie", "type": "date"}]}


def catalogue_test():
    lignes = JeuDeDonnees("lignes", "produits", colonnes_lignes(SCHEMA), nb_lignes=5)
    lignes.colonne("devise").valeurs = ["MAD"]
    series = JeuDeDonnees("series", "séries", [Colonne("nom", "texte"), Colonne("indicateur", "texte"),
                                               Colonne("date", "date"), Colonne("valeur", "nombre")], 10)
    vide = JeuDeDonnees("concurrents", "concurrents", [Colonne("concurrent", "texte")], 0)
    return Catalogue(1, "Comparer les PC", "produit", {"lignes": lignes, "series": series, "concurrents": vide})


SOURCE = SourceDuckDB(connexion=object())          # dialecte SQL seulement, sans base


# --------------------------------------------------------------------------- vérification du plan
def test_plan_correct_et_normalise():
    plan = {"titre": "PC", "graphiques": [
        {"type": "bar", "donnees": "Lignes", "x": "Marque", "y": "prix", "calcul": "avg",
         "filtres": [{"colonne": "devise", "operateur": "==", "valeur": "MAD"}]},
        {"type": "kpi", "donnees": "lignes"},
        {"type": "line", "donnees": "series", "x": "date", "y": "valeur", "calcul": "sum", "couleur": "nom",
         "periode": "month", "filtres": [{"colonne": "indicateur", "valeur": "pages_vues"}]}]}
    v = verifier(plan, catalogue_test())
    assert v.valide and not v.erreurs
    barres, chiffre, courbe = v.plan["graphiques"]
    assert (barres["type"], barres["x"], barres["calcul"], barres["filtres"][0]["operateur"]) == \
        ("barres", "marque", "moyenne", "=")
    assert barres["titre"] == "Moyenne de prix par marque"
    assert (chiffre["type"], chiffre["calcul"], chiffre["titre"]) == ("chiffre", "compte", "Nombre")
    assert (courbe["type"], courbe["periode"], courbe["tri"]) == ("courbe", "mois", "croissant")


@pytest.mark.parametrize("graphique, message", [
    ({"type": "radar", "donnees": "lignes", "x": "marque"}, "type « radar » inconnu"),
    ({"type": "barres", "donnees": "ventes", "x": "marque"}, "jeu de données « ventes » inconnu"),
    ({"type": "barres", "donnees": "concurrents", "x": "concurrent"}, "est vide"),
    ({"type": "barres", "donnees": "lignes", "x": "couleur_ecran"}, "colonne « couleur_ecran » absente"),
    ({"type": "barres", "donnees": "lignes", "x": "marque", "y": "modele", "calcul": "moyenne"},
     "demande une colonne nombre"),
    ({"type": "barres", "donnees": "lignes"}, "« x » est obligatoire"),
    ({"type": "courbe", "donnees": "lignes", "x": "marque", "y": "prix"}, "il faut : date ou nombre"),
    ({"type": "barres", "donnees": "lignes", "x": "marque",
      "filtres": [{"colonne": "prix", "operateur": ">", "valeur": "cher"}]}, "n'est pas un nombre"),
    ({"type": "barres", "donnees": "lignes", "x": "marque",
      "filtres": [{"colonne": "marque", "operateur": ">", "valeur": "A"}]}, "n'a pas de sens"),
    ({"type": "barres", "donnees": "lignes", "x": "marque",
      "filtres": [{"colonne": "date_sortie", "operateur": ">", "valeur": "hier"}]}, "AAAA-MM-JJ"),
])
def test_graphiques_ecartes_avec_explication(graphique, message):
    v = verifier({"graphiques": [graphique, {"type": "chiffre", "donnees": "lignes"}]}, catalogue_test())
    assert len(v.plan["graphiques"]) == 1                     # l'autre graphique est gardé
    assert message in v.erreurs[0]


def test_plan_illisible_ou_vide():
    assert not verifier("pas un plan", catalogue_test()).valide
    v = verifier({"graphiques": []}, catalogue_test())
    assert not v.valide and v.erreurs == ["Le plan ne contient aucun graphique."]
    v = verifier({"graphiques": [{"type": "chiffre", "donnees": "lignes"}] * 10, "remarque": "pas de ventes"},
                 catalogue_test())
    assert len(v.plan["graphiques"]) == 8 and v.avertissements and v.plan["remarque"] == "pas de ventes"


def test_plan_par_defaut_valide():
    from tableaux.plan import plan_par_defaut
    cat = catalogue_test()
    cat.jeux["series"].colonnes[1].valeurs = ["pages_vues"]
    plan = plan_par_defaut(cat)
    v = verifier(plan, cat)
    assert not v.erreurs and [g["type"] for g in v.plan["graphiques"]] == ["chiffre", "barres", "courbe"]


def test_catalogue_decrit_les_valeurs_et_les_jeux_vides():
    texte = catalogue_test().decrire()
    assert '"prix" (nombre)' in texte and 'valeurs : "MAD"' in texte
    assert "vides pour cette étude (ne pas les utiliser) : concurrents" in texte


# --------------------------------------------------------------------------- requêtes
def _sql(graphique):
    g = verifier({"graphiques": [graphique]}, catalogue_test()).plan["graphiques"][0]
    return construire_sql(g, "SELECT 1 WHERE ? = 1", 1, SOURCE)


def test_requetes_parametrees():
    sql, params = _sql({"type": "barres", "donnees": "lignes", "x": "marque", "y": "prix", "calcul": "moyenne",
                        "filtres": [{"colonne": "devise", "operateur": "=", "valeur": "MAD'; DROP TABLE pages;--"}],
                        "limite": 5})
    assert 'AVG("prix")' in sql and '"devise" = ?' in sql and "LIMIT 5" in sql and "DROP" not in sql
    assert params == [1, "MAD'; DROP TABLE pages;--"]
    sql, params = _sql({"type": "courbe", "donnees": "series", "x": "date", "y": "valeur", "calcul": "somme",
                        "couleur": "nom", "periode": "semaine",
                        "filtres": [{"colonne": "indicateur", "operateur": "dans", "valeur": ["a", "b"]}]})
    assert "date_trunc('week'" in sql and "haut AS" in sql and '"indicateur" IN (?, ?)' in sql
    assert params == [1, "a", "b", "a", "b"]                   # filtres de la sélection puis du calcul
    sql, _ = _sql({"type": "tableau", "donnees": "lignes", "colonnes": ["modele", "prix"], "y": "prix"})
    assert sql.endswith('SELECT "modele", "prix" FROM jeu ORDER BY "prix" DESC NULLS LAST LIMIT 50')


def test_colonnes_du_tableau_extrait_lues_dans_le_json():
    sql = requete_lignes(colonnes_lignes(SCHEMA), SOURCE)
    assert "TRY_CAST(json_extract_string(d.donnees, '$.\"prix\"') AS DOUBLE) AS \"prix\"" in sql
    assert "TRY_CAST(json_extract_string(d.donnees, '$.\"en_stock\"') AS BOOLEAN)" in sql
    assert 'd.domaine AS "domaine"' in sql


# --------------------------------------------------------------------------- de bout en bout sur DuckDB
@pytest.fixture
def base(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    from radar.stockage.database import BaseDeDonnees
    from sources.complements import SQL_SERIES
    chemin = str(tmp_path / "t.duckdb")
    with BaseDeDonnees(chemin) as db:
        sid = db.creer_session("Comparer les PC portables", ["pc"], ["https://a.ma"])
        db.enregistrer_schema(sid, SCHEMA, "test")
        produits = [("Zen 14", "Asus", 7999, True), ("Swift 3", "Acer", 6499, True),
                    ("Zen 16", "Asus", 9999, False), ("IdeaPad", "Lenovo", 5999, True)]
        for i, (modele, marque, prix, stock) in enumerate(produits):
            db.con.execute("INSERT INTO donnees_extraites (session_id, page_id, url_source, domaine, donnees, "
                           "date_extraction) VALUES (?, ?, ?, ?, ?, now())",
                           [sid, i, f"https://a.ma/{i}", "a.ma" if i % 2 else "b.ma",
                            json.dumps({"modele": modele, "marque": marque, "prix": prix, "devise": "MAD",
                                        "en_stock": stock, "date_sortie": "2026-0%d-01" % (i + 1)})])
        db.con.execute("INSERT INTO pages (session_id, url_source, domaine, date_scraping, moteur, bloque, "
                       "score_pertinence_objectif, titre, contenu_markdown) VALUES "
                       "(?, 'https://a.ma', 'a.ma', now(), 'patchright', false, 80, 'PC Asus', 'Les PC Asus.'), "
                       "(?, 'https://youtube.com/v', 'youtube.com', now(), 'api-youtube', false, 40, 'Test', 'Vidéo')",
                       [sid, sid])
        db.con.execute("INSERT INTO analyse_textes VALUES (1, ?, 'a.ma', 'fr', 'positif', 0.6, 'ia'), "
                       "(2, ?, 'youtube.com', 'fr', 'negatif', -0.4, 'ia')", [sid, sid])
        db.con.execute(SQL_SERIES)
        db.con.execute("INSERT INTO series_indicateurs VALUES (?, 'wikipedia', 'Jumia', 'fr', 'pages_vues', "
                       "'2026-12-01', 120), (?, 'wikipedia', 'Jumia', 'fr', 'pages_vues', '2026-12-02', 80)",
                       [sid, sid])
    return chemin, sid


def test_catalogue_d_une_etude(base):
    from tableaux import catalogue_etude
    chemin, sid = base
    with SourceDuckDB(chemin) as source:
        cat = catalogue_etude(source)                          # dernière étude
    assert cat.session_id == sid and cat.entite == "produit"
    assert cat.jeux["lignes"].nb_lignes == 4 and cat.jeux["concurrents"].nb_lignes == 0
    assert cat.jeux["lignes"].colonne("marque").valeurs == ["Acer", "Asus", "Lenovo"]
    assert cat.jeux["pages"].colonne("source").valeurs == ["site", "youtube"]
    assert cat.jeux["series"].colonne("indicateur").valeurs == ["pages_vues"]


def test_tableau_de_bord_complet(base):
    from tableaux import generer
    chemin, sid = base
    plan = {"titre": "PC portables", "graphiques": [
        {"type": "barres", "donnees": "lignes", "x": "marque", "y": "prix", "calcul": "moyenne"},
        {"type": "camembert", "donnees": "sentiment", "x": "sentiment"},
        {"type": "courbe", "donnees": "series", "x": "date", "y": "valeur", "calcul": "somme",
         "filtres": [{"colonne": "indicateur", "operateur": "=", "valeur": "pages_vues"}]},
        {"type": "chiffre", "donnees": "lignes", "y": "prix", "calcul": "max",
         "filtres": [{"colonne": "en_stock", "operateur": "=", "valeur": "oui"}]},
        {"type": "barres", "donnees": "lignes", "x": "domaine", "couleur": "marque"},
        {"type": "nuage", "donnees": "lignes", "x": "date_sortie", "y": "prix", "couleur": "marque"},
        {"type": "tableau", "donnees": "lignes", "colonnes": ["modele", "prix"], "y": "prix", "limite": 2},
        {"type": "barres", "donnees": "lignes", "x": "marque",
         "filtres": [{"colonne": "marque", "operateur": "=", "valeur": "Dell"}]},
        {"type": "barres", "donnees": "concurrents", "x": "concurrent"}]}
    with SourceDuckDB(chemin) as source:
        tdb = generer(plan, source, sid)
    assert len(tdb.resultats) == 8 and "seuls les 8 premiers" in tdb.avertissements[0]   # 9e graphique non lu
    barres, camembert, courbe, chiffre, empilees, nuage, tableau, vide = tdb.resultats
    assert barres.donnees.to_dict("list") == {"marque": ["Asus", "Acer", "Lenovo"],
                                              "moyenne de prix": [8999.0, 6499.0, 5999.0]}
    assert dict(zip(camembert.donnees["sentiment"], camembert.donnees["nombre"])) == {"positif": 1, "negatif": 1}
    assert list(courbe.donnees["total de valeur"]) == [120.0, 80.0]
    assert chiffre.donnees.iloc[0, 0] == 7999.0                # le plus cher en stock
    assert set(empilees.donnees.columns) == {"domaine", "marque", "nombre"}
    assert len(nuage.donnees) == 4
    assert list(tableau.donnees["modele"]) == ["Zen 16", "Zen 14"]
    assert vide.message.startswith("Aucune donnée")


def test_vue_d_ensemble_sans_ia(base, tmp_path, capsys):
    from tableaux.__main__ import main
    chemin, sid = base
    pytest.importorskip("altair")
    sortie = tmp_path / "tdb.html"
    assert main(["--db", chemin, "--exemple", "--sortie", str(sortie)]) == 0
    texte = capsys.readouterr().out
    assert "Moyenne de prix par marque : 3 ligne(s)" in texte and "Pages vues Wikipédia par jour" in texte
    assert sortie.exists()


def test_affichage_html(base):
    pytest.importorskip("altair")
    from tableaux import generer
    from tableaux.figures import en_html, figure
    chemin, sid = base
    plan = {"titre": "PC <portables>", "graphiques": [
        {"type": t, "donnees": "lignes", "x": "marque", "y": "prix", "calcul": "moyenne"}
        for t in ("barres", "barres_horizontales", "camembert", "tableau")] + [
        {"type": "courbe", "donnees": "series", "x": "date", "y": "valeur", "calcul": "somme", "couleur": "nom"},
        {"type": "nuage", "donnees": "lignes", "x": "date_sortie", "y": "prix", "couleur": "marque"},
        {"type": "barres", "donnees": "lignes", "x": "domaine", "couleur": "marque"},
        {"type": "chiffre", "donnees": "lignes"}]}
    with SourceDuckDB(chemin) as source:
        tdb = generer(plan, source, sid)
    for r in tdb.resultats:
        assert r.message is None, r.message
        if r.graphique["type"] not in ("tableau", "chiffre"):
            assert figure(r).to_dict()["title"] == r.titre
    page = en_html(tdb)
    assert "PC &lt;portables&gt;" in page and page.count("vegaEmbed(") == 6 and ">4</p>" in page


def test_series_enregistrees_depuis_les_complements(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    from sources.complements import Complements, enregistrer_series
    from sources.wikipedia import ResultatWikipedia
    res = Complements(objectif="o", mots_cles=["x"], noms_wikipedia=["Jumia"])
    res.wikipedia = ResultatWikipedia()
    res.wikipedia.articles = [{"nom": "Jumia", "langue": "fr", "vues_par_jour": {"2026-12-01": 5, "2026-12-02": 7}}]
    con = duckdb.connect(str(tmp_path / "s.duckdb"))
    assert enregistrer_series(con, 3, res) == 2
    assert enregistrer_series(con, 3, res) == 2                # relancer remplace, sans doublon
    assert con.execute("SELECT COUNT(*), SUM(valeur), MIN(date) FROM series_indicateurs").fetchone()[:2] == (2, 12.0)


# --------------------------------------------------------------------------- questions et synthèses
@pytest.mark.parametrize("texte, attendu", [
    ("Fais-moi un tableau de bord du prix moyen par marque", "tableau"),
    ("Montre-moi l'évolution des pages vues", "tableau"),
    ("Quel concurrent est le moins cher ?", "question"),
    ("combien d'avis négatifs", "question"),
    ("Résume la position de Jumia", "synthese"),
    ("Fais une analyse SWOT de Jumia", "synthese"),
    ("Rédige un rapport sur les concurrents", "synthese"),
    ("Collecte les prix des PC portables au Maroc", "etude"),
])
def test_classement_sans_ia(texte, attendu):
    from tableaux.reponses import classer_sans_ia
    assert classer_sans_ia(texte) == attendu


def test_chiffres_non_verifies():
    from tableaux.reponses import chiffres_non_verifies, nombres_du_texte
    assert [v for _, v in nombres_du_texte("8 999 MAD, 12,5 % et 1234.5")] == [8999.0, 12.5, 1234.5]
    texte = "Asus coûte 8 999 MAD en moyenne (+12,5 %), contre 7 400 pour Acer en 2025 [2] ; 3 marques, 9000 au plus."
    assert chiffres_non_verifies(texte, {8999.0, 12.5, 9000.0}) == ["7 400"]      # 9000 ≈ 8999 à 1 % près
    assert chiffres_non_verifies("7 400", set(), ignorer="moins de 7400 MAD") == []


def test_resultats_en_texte_et_consignes():
    import pandas as pd
    from tableaux.execution import Resultat, TableauDeBord
    from tableaux.reponses import consigne_question, consigne_reponse, resultats_en_texte
    g = {"titre": "Prix moyen par marque", "donnees": "lignes", "filtres": [
        {"colonne": "devise", "operateur": "=", "valeur": "MAD"}], "type": "barres"}
    tdb = TableauDeBord("t", 1, [Resultat(g, pd.DataFrame({"marque": ["Asus", "Acer"],
                                                           "moyenne de prix": [8999.0, 6499.5]})),
                                 Resultat({**g, "titre": "Vide"}, None, "Aucune donnée")])
    texte, nombres = resultats_en_texte(tdb)
    assert "### Prix moyen par marque (données : lignes, filtres : devise = MAD)" in texte
    assert "Asus | 8999" in texte and "Acer | 6499.5" in texte and "Aucune donnée" in texte
    assert nombres == {8999.0, 6499.5}
    assert "QUESTION : le moins cher ?" in consigne_question("le moins cher ?", catalogue_test())
    assert '"prix" (nombre)' in consigne_question("x", catalogue_test())
    assert "Asus | 8999" in consigne_reponse("q", texte) and '"complete"' in consigne_reponse("q", texte)


def test_dossier_de_faits(base):
    from tableaux.faits import rassembler
    from tableaux.reponses import chiffres_non_verifies, consigne_synthese
    chemin, sid = base
    with SourceDuckDB(chemin) as source:
        faits = rassembler(source, sid)
    texte = faits.en_texte()
    assert "prix : 4 valeurs, moyenne 7 624, médiane 7 249" in texte          # (7999+6499+9999+5999)/4
    assert "prix moyen par marque : Asus 8 999 (2 él.)" in texte
    assert "positif : 1 textes (50 %)" in texte
    assert "Jumia · pages_vues : du 2026-12-01 au 2026-12-02, de 120 à 80 (-33,3 %)" in texte
    assert faits.sources and faits.sources[0]["url"] == "https://a.ma"
    assert "Zen 14 | Asus | 7 999 | MAD | True | 2026-01-01 | b.ma" in texte      # dates sans heure
    assert {7624.0, 8999.0, 50.0, -33.3} <= faits.nombres
    assert chiffres_non_verifies("moyenne de 7 624 MAD, Asus à 8 999, baisse de 33,3 %, 5 000 ventes",
                                 faits.nombres) == ["5 000"]
    assert "DOSSIER DE FAITS" in consigne_synthese("SWOT", faits) and "[1]" in consigne_synthese("SWOT", faits)


# --------------------------------------------------------------------------- tableau trié sans colonne de tri
def test_tableau_trie_sans_colonne_de_tri_le_moins_cher():
    """Cas réel (forfaits mobiles) : « le moins cher à plus de 49 » -> tri croissant demandé sans "y" ;
    sans colonne de tri, 5 lignes quelconques étaient renvoyées au lieu des 5 moins chères."""
    plan = {"graphiques": [{"type": "tableau", "donnees": "lignes", "colonnes": ["modele", "marque", "prix"],
                            "tri": "croissant", "limite": 5,
                            "filtres": [{"colonne": "prix", "operateur": ">", "valeur": 49}]}]}
    v = verifier(plan, catalogue_test())
    g = v.plan["graphiques"][0]
    assert g["y"] == "prix" and g["tri"] == "croissant"
    assert any("trié sur « prix »" in a for a in v.avertissements)
    sql, _ = construire_sql(g, "SELECT 1", 1, SOURCE)
    assert 'ORDER BY "prix" ASC' in sql and sql.rstrip().endswith("LIMIT 5")


def test_tableau_trie_colonne_qui_ressemble_a_un_prix():
    plan = {"graphiques": [{"type": "tableau", "donnees": "lignes", "colonnes": ["modele", "prix"],
                            "tri": "decroissant"}]}
    g = verifier(plan, catalogue_test()).plan["graphiques"][0]
    assert g["y"] == "prix" and g["tri"] == "decroissant"


def test_tableau_sans_tri_reste_sans_tri():
    plan = {"graphiques": [{"type": "tableau", "donnees": "lignes", "colonnes": ["modele", "prix"]}]}
    g = verifier(plan, catalogue_test()).plan["graphiques"][0]
    assert g["y"] is None and g["tri"] == "aucun"
