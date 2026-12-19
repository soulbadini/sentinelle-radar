"""Pipeline complet (radar.main) avec un crawler et une IA simulés : ce que le traitement écrit dans la base."""
import pytest

duckdb = pytest.importorskip("duckdb")

from test_traitement_textes import ARTICLE, FICHE, page  # noqa: E402

import radar.main as pipeline  # noqa: E402


class IA:
    nom = "simulée"

    def __init__(self):
        self.appels = []

    def generer_json(self, prompt):
        if '"notions"' in prompt:
            self.appels.append("notions")
            return {"notions": [{"mot": "voiture électrique", "traductions": ["electric car"]}], "concurrents": ["BYD", "Volvo"]}
        if '"textes"' in prompt:
            self.appels.append("textes")
            return {"textes": [{"id": 1, "type": "article", "note": 0.5, "noms": ["Tesla"]}]}
        if '"elements"' in prompt:
            self.appels.append("lignes")
            return {"elements": [{"titre": "BYD"}]}
        self.appels.append("schema")
        return {"entite": "article", "criteres": "x", "colonnes": [{"nom": "titre", "type": "texte"}]}


class FauxCrawler:
    def __init__(self, cfg, scoreur):
        assert scoreur.score_lien("https://a.com/electric-car", "") > 0      # les traductions guident déjà le crawl

    async def executer(self, urls):
        return [page(ARTICLE, "BYD au Maroc"), page(FICHE, "PC Zen"), page("", "Bloquée", bloque=True)]


@pytest.mark.parametrize("avec_ia", [True, False])
def test_pipeline(tmp_path, monkeypatch, avec_ia):
    ia = IA() if avec_ia else None
    monkeypatch.setattr(pipeline, "Crawler", FauxCrawler if avec_ia else
                        type("C", (), {"__init__": lambda *a: None, "executer": FauxCrawler.executer}))
    monkeypatch.setattr(pipeline, "creer_client", lambda _: ia)
    monkeypatch.chdir(tmp_path)
    base = str(tmp_path / "t.duckdb")
    assert pipeline.main(["--urls", "https://site.ma", "--objectif", "Suivre le marché", "--mots-cles",
                          "voiture électrique", "--db", base, "--export-csv",
                          "--sans-youtube", "--sans-wikipedia"]) == 0     # pas d'appel réseau dans les tests
    con = duckdb.connect(base, read_only=True)
    assert con.execute("SELECT langue, sentiment, methode_sentiment FROM analyse_textes ORDER BY page_id").fetchall() == \
        [("fr", "positif" if avec_ia else "neutre", "ia" if avec_ia else "lexique"), ("fr", None, None)]
    cites = dict(con.execute("SELECT concurrent, occurrences FROM concurrents_cites").fetchall())
    assert cites == ({"BYD": 2, "Tesla": 1} if avec_ia else {})
    if avec_ia:
        assert ia.appels == ["notions", "schema", "lignes", "textes"]        # la fiche PC n'est pas envoyée
    assert (tmp_path / "exports" / "session_1_concurrents_cites.csv").exists()


def test_comparer_une_ancienne_session(tmp_path, capsys):
    from radar.stockage.database import BaseDeDonnees
    from radar.traitement.comparer import main

    base = str(tmp_path / "ancienne.duckdb")
    pages = [page(ARTICLE, "BYD au Maroc", score_pertinence_objectif=40),
             page("Au Maroc, le budget des écoles est voté.", "Budget", score_pertinence_objectif=60)]
    pages[1].url_source = "https://site.ma/budget"
    with BaseDeDonnees(base) as db:
        db.inserer_pages(db.creer_session("Le marché au Maroc", ["voiture électrique"], []), pages)
    assert main(["--db", base, "--session", "1"]) == 0
    sortie = capsys.readouterr().out
    assert "GARDÉES (1)" in sortie and "RETIRÉES (1)" in sortie and "2 avant, 1 maintenant" in sortie
    with pytest.raises(SystemExit):
        main(["--db", base, "--session", "9"])
