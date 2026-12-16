"""Tests des données boursières à la demande (sources/finance.py). Aucun appel réseau réel."""
import json

import pytest

from sources import complements, finance
from sources.finance import meme_entreprise
from sources.http import SourceIndisponible

CASA = {"data": {"values": [
    {"label": "LABEL VIE", "ticker": "LBV", "sous_secteur": "Distributeurs", "field_cours_courant": "4 150,00",
     "field_var_veille": "-1,25", "field_capitalisation": "11 789 000 000"},
    {"label": "ITISSALAT AL-MAGHRIB", "ticker": "IAM", "sous_secteur": "Télécommunications",
     "field_closing_price": "98.5", "field_var_veille": "0.4", "field_capitalisation": "86589000000"},
]}}
RECHERCHE = {"bestMatches": [
    {"1. symbol": "JMIAX", "2. name": "Jumiax Mining", "3. type": "Equity", "4. region": "Canada",
     "8. currency": "CAD", "9. matchScore": "0.80"},
    {"1. symbol": "JMIA", "2. name": "Jumia Technologies AG", "3. type": "Equity", "4. region": "United States",
     "8. currency": "USD", "9. matchScore": "0.90"}]}
SERIE = {"Time Series (Daily)": {"2026-12-14": {"4. close": "5.00"}, "2026-12-15": {"4. close": "5.50"}}}


class Reponse:
    def __init__(self, donnees):
        self.text = json.dumps(donnees)


class Faux:
    """get(url, params) -> réponse choisie par une fonction ; garde la trace des appels."""

    def __init__(self, repondre):
        self.repondre, self.appels = repondre, []

    def get(self, url, params=None, **_):
        self.appels.append((url, dict(params or {})))
        r = self.repondre(url, params or {})
        if isinstance(r, Exception):
            raise r
        return Reponse(r)


def faux_casa(erreur=False):
    return Faux(lambda u, p: SourceIndisponible("HTTP 503", statut=503) if erreur else CASA)


def faux_av(limite=False):
    def repondre(u, p):
        if limite:
            return {"Information": "Our standard API rate limit is 25 requests per day."}
        if p["function"] == "SYMBOL_SEARCH":
            return RECHERCHE if p["keywords"] == "Jumia" else {"bestMatches": []}
        return SERIE
    return Faux(repondre)


@pytest.fixture(autouse=True)
def casablanca_active(monkeypatch):
    """La Bourse de Casablanca est désactivée par défaut ; ces tests l'activent (réponses simulées)."""
    monkeypatch.setenv("FINANCE_CASABLANCA", "1")


@pytest.fixture
def cle(monkeypatch):
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "CLE-AV")
    monkeypatch.delenv("ALPHAVANTAGE_MAX_APPELS", raising=False)


@pytest.mark.parametrize("nom,libelle,attendu", [
    ("Label'Vie", "LABEL VIE", True), ("Jumia", "Jumia Technologies AG", True), ("Tesla", "Teslin River", False),
    ("Maroc Telecom", "ITISSALAT AL-MAGHRIB", False), ("Jumia", "Jumiax Mining", False), ("SA", "SA", False),
])
def test_meme_entreprise(nom, libelle, attendu):
    assert meme_entreprise(nom, libelle) is attendu


def test_casablanca_par_nom_sans_alpha_vantage(cle):
    av = faux_av()
    res = finance.chercher(["Label'Vie"], client=faux_casa(), client_av=av)
    e = res.entreprises[0]
    assert (e["symbole"], e["place"], e["devise"], e["cours"], e["variation_pct"]) == \
        ("LBV", "Bourse de Casablanca", "MAD", 4150.0, -1.25)
    assert e["capitalisation"] == 11789000000.0 and e["secteur"] == "Distributeurs"
    assert av.appels == [] and res.appels_alpha_vantage == 0


def test_alpha_vantage_par_nom(cle):
    av = faux_av()
    res = finance.chercher(["Jumia", "Electroplanet"], client=faux_casa(), client_av=av)
    jumia = res.entreprises[0]
    assert (jumia["symbole"], jumia["place"], jumia["devise"]) == ("JMIA", "United States", "USD")   # pas « Jumiax »
    assert jumia["cours"] == 5.5 and jumia["variation_pct"] == 10.0 and jumia["date"] == "2026-12-15"
    assert res.non_trouvees == ["Electroplanet"]                    # non coté : ignoré, sans erreur
    assert res.appels_alpha_vantage == 3 and res.erreurs == []      # 2 pour Jumia, 1 recherche pour Electroplanet
    assert all(p["apikey"] == "CLE-AV" for _, p in av.appels)


def test_limite_alpha_vantage_arrete_les_appels(cle):
    av = faux_av(limite=True)
    res = finance.chercher(["Jumia", "Tesla", "BYD"], client=faux_casa(), client_av=av)
    assert len(av.appels) == 1 and res.non_trouvees == ["Jumia", "Tesla", "BYD"]
    assert "limite de requêtes Alpha Vantage" in res.erreurs[0]


def test_budget_par_etude(cle, monkeypatch):
    monkeypatch.setenv("ALPHAVANTAGE_MAX_APPELS", "1")
    res = finance.chercher(["Jumia"], client=faux_casa(), client_av=faux_av())
    assert res.appels_alpha_vantage == 1 and res.entreprises == [] and "budget" in res.erreurs[0]


def test_symboles(cle):
    av = faux_av()
    res = finance.chercher(symboles=["IAM.CS", "CASA:LBV", "TSLA", "XXX.CS"], client=faux_casa(), client_av=av)
    assert [e["symbole"] for e in res.entreprises] == ["IAM", "LBV", "TSLA"]
    assert res.entreprises[0]["cours"] == 98.5 and res.non_trouvees == ["XXX.CS"]
    assert [p["function"] for _, p in av.appels] == ["TIME_SERIES_DAILY"]     # symbole connu : pas de recherche


def test_sans_cle_seulement_casablanca(monkeypatch):
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY", raising=False)
    res = finance.chercher(["Label'Vie", "Jumia"], client=faux_casa())
    assert [e["symbole"] for e in res.entreprises] == ["LBV"] and res.non_trouvees == ["Jumia"]
    assert any("ALPHAVANTAGE_API_KEY" in e for e in res.erreurs)


def test_casablanca_indisponible(cle):
    res = finance.chercher(["Jumia"], client=faux_casa(erreur=True), client_av=faux_av())
    assert [e["symbole"] for e in res.entreprises] == ["JMIA"]             # Alpha Vantage prend le relais
    assert "Bourse de Casablanca" in res.erreurs[0]


def test_pages_et_series(cle):
    res = complements.collecter("o", ["pc"], avec_youtube=False, avec_wikipedia=False, avec_finance=True,
                                noms_finance=["Jumia", "Label'Vie"],
                                client_finance=faux_casa(), client_alpha_vantage=faux_av())
    pages = complements.vers_pages(res)
    assert [(p.domaine, p.moteur) for p in pages] == [("alphavantage.co", "api-finance"),
                                                      ("casablanca-bourse.com", "api-finance")]
    assert "Dernier cours : 5,50 (séance du 2026-12-15)" in pages[0].contenu_markdown
    assert "| 2026-12-15 | 5,50 |" in pages[0].contenu_markdown
    assert "Capitalisation : 11 789 000 000" in pages[1].contenu_markdown
    lignes = complements.series(res)
    assert {"source": "alphavantage", "nom": "Jumia", "langue": None, "indicateur": "cours_cloture",
            "date": "2026-12-15", "valeur": 5.5} in lignes
    assert any(l["nom"] == "Label'Vie" and l["indicateur"] == "capitalisation" for l in lignes)


def test_finance_pas_demandee_par_defaut(monkeypatch):
    monkeypatch.setattr(finance, "chercher", lambda *a, **k: pytest.fail("finance appelée sans demande"))
    res = complements.collecter("o", ["pc"], avec_youtube=False, avec_wikipedia=False)
    assert res.finance is None


def test_pipeline_options_finance():
    from radar.main import construire_parser
    args = construire_parser().parse_args(["--objectif", "o", "--mots-cles", "a", "--finance",
                                           "--finance-noms", "Jumia,Label'Vie", "--finance-symboles", "TSLA"])
    assert args.finance and args.finance_noms == ["Jumia", "Label'Vie"] and args.finance_symboles == ["TSLA"]


# --------------------------------------------------------------------------- certificat intermédiaire manquant
def test_adresse_intermediaire_lue_dans_le_certificat():
    from sources.http import adresses_intermediaire
    der = b"\x30\x82...\x86\x2ahttp://crt.exemple-ca.com/ExempleCA-R2.crt\x30\x0b..."
    assert adresses_intermediaire(der) == ["http://crt.exemple-ca.com/ExempleCA-R2.crt"]


def test_completer_chaine_ajoute_l_intermediaire_a_certifi(tmp_path):
    import ssl
    import certifi
    from sources.http import completer_chaine
    pem_site = ssl.DER_cert_to_PEM_cert(b"\x30\x00 caIssuers http://ca.exemple.com/inter.crt fin")
    der_inter = b"\x30\x82\x01\x00 intermediaire"
    vus = []
    chemin = completer_chaine("bourse.exemple", dossier=tmp_path, lire_certificat=lambda h, p: pem_site,
                              telecharger=lambda u: vus.append(u) or der_inter)
    contenu = open(chemin, encoding="ascii").read()
    assert vus == ["http://ca.exemple.com/inter.crt"]
    assert contenu.startswith(open(certifi.where(), encoding="ascii").read()[:200])      # autorités habituelles
    assert contenu.rstrip().endswith("-----END CERTIFICATE-----")                        # + l'intermédiaire


def test_casablanca_reessaie_apres_erreur_de_certificat(cle):
    class Session:
        verify = True

    etats = []

    def repondre(u, p):
        etats.append(client.session.verify)
        return SourceIndisponible("www.casablanca-bourse.com : SSLError") if client.session.verify is True else CASA

    client = Faux(repondre)
    client.session = Session()
    res = finance.societes_casablanca(client, completer=lambda h: "/tmp/chaine.pem")
    assert etats == [True, "/tmp/chaine.pem"] and len(res) == 2


def test_casablanca_autre_erreur_pas_de_contournement():
    appels = []
    client = Faux(lambda u, p: SourceIndisponible("HTTP 503", statut=503))
    with pytest.raises(SourceIndisponible):
        finance.societes_casablanca(client, completer=lambda h: appels.append(h),
                                    navigateur=lambda: appels.append("navigateur"))
    assert appels == []


def test_casablanca_connexion_coupee_lecture_par_le_navigateur():
    vus = []
    client = Faux(lambda u, p: SourceIndisponible("www.casablanca-bourse.com : ConnectionError"))
    res = finance.societes_casablanca(client, completer=lambda h: None,
                                      navigateur=lambda: vus.append("page") or CASA["data"]["values"])
    assert [v["ticker"] for v in res] == ["LBV", "IAM"] and vus == ["page"]


def test_casablanca_navigateur_refuse_aussi():
    client = Faux(lambda u, p: SourceIndisponible("x : ConnectionError"))

    def refuse():
        raise SourceIndisponible("navigateur : HTTP 403", statut=403)
    with pytest.raises(SourceIndisponible):
        finance.societes_casablanca(client, completer=lambda h: None, navigateur=refuse)


def test_cotations_lues_dans_la_page():
    widget = {"instruments": [{"uuid": "u1", "label": "LABEL VIE", "symbol": "LBV"},
                              {"uuid": "u2", "label": "ITISSALAT AL-MAGHRIB"}],
              "extra_field": {"collection": {"data": {"data": [
                  {"attributes": {"coursCourant": "4150", "varVeille": "-1.25", "capitalisation": "11789000000"},
                   "relationships": {"symbol": {"data": {"id": "u1"}}}},
                  {"attributes": {"coursCourant": "98.5", "varVeille": "0.4"},
                   "relationships": {"symbol": {"data": {"id": "u2"}}}},
                  {"attributes": {}, "relationships": {"symbol": {"data": {"id": "inconnu"}}}}]}}}}
    next_data = {"props": {"pageProps": {"node": {"field_vactory_paragraphs": [
        {"field_vactory_component": {"widget_id": "autre"}},
        {"field_vactory_component": {"widget_id": "bourse_data_listing:marches-actions",
                                     "widget_data": json.dumps(widget)}}]}}}}
    societes = finance.societes_depuis_page(next_data)
    assert [(s["label"], s["ticker"]) for s in societes] == [("LABEL VIE", "LBV"),
                                                             ("ITISSALAT AL-MAGHRIB", "ITISSALAT AL-MAGHRIB")]
    e = finance._depuis_casablanca("Label'Vie", societes[0])
    assert (e["cours"], e["variation_pct"], e["capitalisation"]) == (4150.0, -1.25, 11789000000.0)
    with pytest.raises(SourceIndisponible):
        finance.societes_depuis_page({"props": {"pageProps": {"node": {"field_vactory_paragraphs": []}}}})


def test_casablanca_desactivee_par_defaut(cle, monkeypatch):
    monkeypatch.delenv("FINANCE_CASABLANCA")
    casa = faux_casa()
    res = finance.chercher(["Jumia", "Label'Vie"], client=casa, client_av=faux_av())
    assert casa.appels == [] and [e["symbole"] for e in res.entreprises] == ["JMIA"]


def test_cotation_principale_preferee(cle):
    recherche = {"bestMatches": [
        {"1. symbol": "0R0X.LON", "2. name": "Tesla", "3. type": "Equity", "4. region": "United Kingdom",
         "8. currency": "LSE", "9. matchScore": "1.0000"},
        {"1. symbol": "TL0.DEX", "2. name": "Tesla Inc", "3. type": "Equity", "4. region": "XETRA",
         "8. currency": "EUR", "9. matchScore": "0.8889"},
        {"1. symbol": "TSLA", "2. name": "Tesla Inc", "3. type": "Equity", "4. region": "United States",
         "8. currency": "USD", "9. matchScore": "0.8889"}]}
    av = Faux(lambda u, p: recherche if p["function"] == "SYMBOL_SEARCH" else SERIE)
    res = finance.chercher(["Tesla"], client=faux_casa(), client_av=av)
    assert (res.entreprises[0]["symbole"], res.entreprises[0]["devise"]) == ("TSLA", "USD")
