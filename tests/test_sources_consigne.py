"""Options déduites de la consigne de l'utilisateur (sources/consigne.py) et leur application dans radar.main."""
import logging

import pytest

from sources.consigne import analyser, normaliser


@pytest.mark.parametrize("consigne, attendu", [
    ("Compare le cours de bourse de Jumia et de ses concurrents au Maroc sur les 30 derniers jours, sans vidéos",
     dict(finance=True, youtube=False, wikipedia=None, region="MA", jours=30)),
    ("Les avis sur Jumia au Maroc, sans YouTube ni Wikipédia, depuis 6 mois",
     dict(finance=None, youtube=False, wikipedia=False, region="MA", jours=180)),
    ("Je ne veux pas de données boursières, mais ajoute les vidéos YouTube",
     dict(finance=False, youtube=True)),
    ("Analyse la réputation de Tesla in France over the last 2 weeks, include stock prices",
     dict(finance=True, region="FR", jours=14)),
    ("Sans oublier la capitalisation boursière des concurrents marocains cette année",
     dict(finance=True, region="MA", jours=365)),
    ("N'utilise pas YouTube. Je veux les pages vues Wikipédia de Label'Vie et Marjane",
     dict(youtube=False, wikipedia=True)),
    ("plan d'actions marketing des opérateurs en Côte d'Ivoire",           # « actions » seul n'est pas la bourse
     dict(finance=None, region="CI")),
    ("Suivre le marché", dict(finance=None, youtube=None, wikipedia=None, region=None, jours=None)),
])
def test_analyser(consigne, attendu):
    res = analyser(consigne)
    for cle, valeur in attendu.items():
        assert getattr(res, cle) == valeur, cle


def test_mes_sources_et_uniquement():
    assert analyser("Prix des PC portables avec mes sources").mes_sources is True
    res = analyser("Prix des PC portables, uniquement mes sources")
    assert res.mes_sources and res.uniquement_mes_sources
    assert not analyser("Prix des PC portables avec mes sources").uniquement_mes_sources


def test_resume_et_normalisation():
    assert analyser("Suivre le marché").vide() and analyser("Suivre le marché").resume() == "aucune option détectée"
    assert "région MA" in analyser("au Maroc").resume()
    assert normaliser("Côte-d’Ivoire, l'été") == " cote d ivoire , l ete "


# --------------------------------------------------------------------------- application dans le pipeline
def _args(*options, objectif="o"):
    from radar.main import construire_parser
    return construire_parser().parse_args(["--objectif", objectif, "--mots-cles", "a", *options])


def test_consigne_active_les_options(capsys):
    from radar.main import appliquer_consigne
    args = _args(objectif="Cours de bourse des concurrents au Maroc sur 3 mois, sans vidéos, uniquement mes sources")
    appliquer_consigne(args, logging.getLogger("test"))
    assert args.finance and args.sans_youtube and not args.sans_wikipedia
    assert args.region == "MA" and (args.jours_youtube, args.jours_wikipedia) == (90, 90)
    assert args.mes_sources == "*" and args.uniquement_mes_sources
    assert "CONSIGNE|données boursières, sans YouTube" in capsys.readouterr().out


def test_options_explicites_prioritaires(caplog):
    from radar.main import appliquer_consigne
    args = _args("--sans-youtube", "--region", "FR", "--jours-wikipedia", "7",
                 objectif="Ajoute les vidéos YouTube des opérateurs au Maroc sur les 60 derniers jours")
    appliquer_consigne(args, logging.getLogger("test"))
    assert args.sans_youtube and args.region == "FR"                  # la case décochée et le pays choisi restent
    assert (args.jours_wikipedia, args.jours_youtube) == (7, 60)
    assert "l'option l'emporte" in caplog.text


def test_ignorer_consigne():
    from radar.main import appliquer_consigne
    args = _args("--ignorer-consigne", objectif="Cours de bourse au Maroc, sans vidéos")
    appliquer_consigne(args, logging.getLogger("test"))
    assert not args.finance and not args.sans_youtube and args.region == ""
    assert (args.jours_youtube, args.jours_wikipedia) == (365, 30)


def test_periode_transmise_a_youtube(monkeypatch):
    from sources import complements
    vus = {}
    monkeypatch.setattr(complements.youtube, "chercher", lambda *a, **k: vus.update(k) or None)
    monkeypatch.setattr(complements, "_fusionner_youtube", lambda a, b: b)
    complements.collecter("o", ["pc"], avec_wikipedia=False, jours_youtube=30)
    assert vus["periode_jours"] == 30
