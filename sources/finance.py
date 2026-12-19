"""Données boursières des concurrents cotés, à la demande de l'utilisateur.

Aucune place ni thème imposés : l'utilisateur donne des noms d'entreprises (ou des symboles), sinon les
concurrents proposés par l'IA sont utilisés. Pour chaque entreprise, la source est choisie automatiquement :

1. Bourse de Casablanca (expérimental, désactivé par défaut : FINANCE_CASABLANCA=1) : liste de toutes les
   sociétés cotées en un appel, sans clé. Pas d'API officielle ; en décembre 2026, le site refuse les accès
   automatisés (connexion coupée, y compris depuis le navigateur du crawler) : voir docs/sources.md.
2. Alpha Vantage pour les autres places (NYSE, Nasdaq, Paris, Londres…) : clé gratuite ALPHAVANTAGE_API_KEY,
   25 requêtes par jour et 5 par minute ; 2 requêtes par entreprise (recherche du symbole, puis cours
   quotidiens des 100 dernières séances). Sans clé, seule la Bourse de Casablanca est interrogée.

Une entreprise non cotée (ou introuvable) est simplement ignorée.
"""
from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from dataclasses import dataclass, field

from .http import ClientPoli, SourceIndisponible, completer_chaine

log = logging.getLogger(__name__)

URL_CASA = "https://www.casablanca-bourse.com/api/proxy/fr/api/bourse/dashboard/ticker"
URL_AV = "https://www.alphavantage.co/query"
_MOTS_VIDES = {"sa", "s", "a", "de", "du", "la", "le", "les", "et", "group", "groupe", "holding", "inc", "corp",
               "corporation", "ltd", "plc", "co", "company", "technologies", "maroc", "morocco", "the"}


@dataclass
class ResultatFinance:
    entreprises: list[dict] = field(default_factory=list)
    non_trouvees: list[str] = field(default_factory=list)
    erreurs: list[str] = field(default_factory=list)
    appels_alpha_vantage: int = 0


def _norm(texte: str) -> str:
    texte = "".join(c for c in unicodedata.normalize("NFD", (texte or "").lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", texte).strip()


def _mots(texte: str) -> set[str]:
    return {m for m in _norm(texte).split() if m not in _MOTS_VIDES and len(m) > 1}


def meme_entreprise(nom: str, libelle: str) -> bool:
    """« Label'Vie » = « LABEL VIE » ; « Jumia » = « Jumia Technologies AG » ; « Tesla » ≠ « Teslin »."""
    a, b = _mots(nom), _mots(libelle)
    if not a or not b:
        return False
    return a <= b or b <= a or _norm(nom).replace(" ", "") == _norm(libelle).replace(" ", "")


def _nombre(v):
    try:
        return float(str(v).replace(" ", "").replace(",", ".").rstrip("%"))
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- Bourse de Casablanca
def _json_direct(client, params: dict, completer) -> dict:
    """Appel direct ; le site n'envoie pas son certificat intermédiaire : en cas d'erreur de certificat, la
    chaîne est complétée (voir sources/http.py) et l'appel refait une fois, vérification toujours active."""
    try:
        rep = client.get(URL_CASA, params=params)
    except SourceIndisponible as e:
        if "SSLError" not in str(e):
            raise
        bundle = os.getenv("CASABLANCA_CA_BUNDLE") or completer("www.casablanca-bourse.com")
        if not bundle:
            raise
        client.session.verify = bundle
        rep = client.get(URL_CASA, params=params)
    try:
        return json.loads(rep.text or "{}")
    except json.JSONDecodeError:
        raise SourceIndisponible("Bourse de Casablanca : réponse illisible") from None


PAGE_COURS = "https://www.casablanca-bourse.com/fr/live-market/marche-actions-listing"
WIDGET_COURS = "bourse_data_listing:marches-actions"


def societes_depuis_page(next_data: dict) -> list[dict]:
    """Sociétés et cours inclus dans la page des cours (bloc __NEXT_DATA__ du site, en Next.js),
    au même format que le point d'accès direct. Structure lue comme la bibliothèque libre « casabourse »."""
    props = next_data.get("props", next_data)
    paragraphes = ((props.get("pageProps") or {}).get("node") or {}).get("field_vactory_paragraphs") or []
    for bloc in paragraphes:
        composant = bloc.get("field_vactory_component") or {}
        if composant.get("widget_id") != WIDGET_COURS:
            continue
        widget = composant.get("widget_data")
        widget = json.loads(widget) if isinstance(widget, str) else (widget or {})
        instruments = {i.get("uuid"): i for i in widget.get("instruments") or []}
        lignes = ((((widget.get("extra_field") or {}).get("collection") or {}).get("data") or {}).get("data")) or []
        societes = []
        for item in lignes:
            attr = item.get("attributes") or {}
            uuid = (((item.get("relationships") or {}).get("symbol") or {}).get("data") or {}).get("id")
            inst = instruments.get(uuid) or {}
            nom = inst.get("label")
            if not nom:
                continue
            ticker = inst.get("symbol") or inst.get("ticker") or inst.get("code") or nom
            societes.append({"label": nom, "ticker": str(ticker), "sous_secteur": inst.get("sector"),
                             "field_cours_courant": attr.get("coursCourant"),
                             "field_closing_price": attr.get("closingPrice"),
                             "field_var_veille": attr.get("varVeille"),
                             "field_capitalisation": attr.get("capitalisation")})
        return societes
    raise SourceIndisponible("page des cours : bloc des cotations introuvable (structure du site changée ?)")


def page_cours_par_navigateur() -> list[dict]:
    """Ouvre la page des cours avec le navigateur du crawler (Patchright, sans affichage), comme un visiteur,
    et lit les cotations incluses dans la page. Le site raccroche sans répondre aux accès directs automatisés."""
    try:
        from patchright.sync_api import sync_playwright
    except ImportError:
        raise SourceIndisponible("navigateur Patchright non installé") from None
    try:
        with sync_playwright() as p:
            nav = p.chromium.launch(headless=True)
            try:
                page = nav.new_page()
                rep = page.goto(PAGE_COURS, wait_until="domcontentloaded", timeout=60_000)
                if rep is None or rep.status >= 400:
                    raise SourceIndisponible(f"navigateur : HTTP {rep.status if rep else 'sans réponse'}",
                                             statut=rep.status if rep else None)
                texte = page.evaluate("() => { const e = document.getElementById('__NEXT_DATA__');"
                                      " return e ? e.textContent : JSON.stringify(window.__NEXT_DATA__ || null); }")
            finally:
                nav.close()
    except SourceIndisponible:
        raise
    except Exception as e:      # navigateur absent, délai dépassé, page refusée
        detail = (str(e).splitlines() or [type(e).__name__])[0][:160]
        raise SourceIndisponible(f"navigateur : {detail}") from None
    try:
        donnees = json.loads(texte or "null")
    except json.JSONDecodeError:
        raise SourceIndisponible("navigateur : données de la page illisibles") from None
    if not donnees:
        raise SourceIndisponible("navigateur : la page ne contient pas les cotations (__NEXT_DATA__ absent)")
    return societes_depuis_page(donnees)


def societes_casablanca(client, completer=completer_chaine, navigateur=None) -> list[dict]:
    """Toutes les sociétés cotées au marché principal, en un appel.
    Si le site refuse l'accès direct (connexion coupée, 401/403/429), la page des cours est lue par le navigateur."""
    params = {"marche": 59, "class[]": [50]}
    try:
        donnees = _json_direct(client, params, completer)
    except SourceIndisponible as e:
        if not ("ConnectionError" in str(e) or "SSLError" in str(e) or e.statut in (401, 403, 429)):
            raise
        log.info("Bourse de Casablanca : accès direct refusé (%s), lecture de la page des cours par le navigateur", e)
        valeurs = (navigateur or page_cours_par_navigateur)()
        return [v for v in valeurs if v.get("label") and v.get("ticker")]
    valeurs = (donnees.get("data") or {}).get("values") or []
    return [v for v in valeurs if v.get("label") and v.get("ticker")]


def _depuis_casablanca(nom: str, v: dict) -> dict:
    return {"source": "bourse_casablanca", "nom": nom, "nom_officiel": v.get("label"), "symbole": v.get("ticker"),
            "place": "Bourse de Casablanca", "devise": "MAD", "secteur": v.get("sous_secteur"),
            "cours": _nombre(v.get("field_cours_courant") or v.get("field_closing_price")),
            "variation_pct": _nombre(v.get("field_var_veille")),
            "capitalisation": _nombre(v.get("field_capitalisation")),
            "date": None, "historique": {},
            "url": f"https://www.casablanca-bourse.com/fr/live-market/marche-actions-listing#{v.get('ticker')}"}


# --------------------------------------------------------------------------- Alpha Vantage
class LimiteAlphaVantage(RuntimeError):
    pass


class _AlphaVantage:
    def __init__(self, client, cle: str, budget: int, res: ResultatFinance):
        self.client, self.cle, self.budget, self.res = client, cle, budget, res

    def __call__(self, **params) -> dict:
        if self.res.appels_alpha_vantage >= self.budget:
            raise LimiteAlphaVantage(f"budget Alpha Vantage de l'étude atteint ({self.budget} requêtes)")
        self.res.appels_alpha_vantage += 1
        rep = self.client.get(URL_AV, params={**params, "apikey": self.cle})
        try:
            donnees = json.loads(rep.text or "{}")
        except json.JSONDecodeError:
            raise SourceIndisponible("Alpha Vantage : réponse illisible") from None
        if "Note" in donnees or "Information" in donnees:          # limite quotidienne ou par minute
            raise LimiteAlphaVantage("limite de requêtes Alpha Vantage atteinte (25 par jour, 5 par minute)")
        if "Error Message" in donnees:
            raise SourceIndisponible("Alpha Vantage : symbole ou paramètre refusé")
        return donnees


_DEVISES = {"USD", "EUR", "GBP", "GBX", "CAD", "CHF", "JPY", "CNY", "HKD", "INR", "AUD", "SEK", "NOK", "DKK",
            "BRL", "ZAR", "KRW", "SGD", "MXN", "PLN", "TRY", "SAR", "AED", "EGP", "NGN", "MAD"}


def chercher_symbole(av: _AlphaVantage, nom: str) -> dict | None:
    """Symbole de l'entreprise : parmi les résultats dont le nom correspond, la cotation principale d'abord.
    Une même entreprise a souvent plusieurs cotations (« TSLA » à New York, « 0R0X.LON » à Londres) : on préfère
    une devise reconnue, puis un symbole sans suffixe de place étrangère, puis le meilleur score."""
    meilleurs = av(function="SYMBOL_SEARCH", keywords=nom).get("bestMatches") or []
    valides = [m for m in meilleurs
               if m.get("3. type") in ("Equity", "ETF", None) and meme_entreprise(nom, m.get("2. name", ""))
               and (_nombre(m.get("9. matchScore")) or 0) >= 0.5]
    if not valides:
        return None
    m = min(valides, key=lambda x: ((x.get("8. currency") or "").upper() not in _DEVISES,
                                     "." in (x.get("1. symbol") or ""), -(_nombre(x.get("9. matchScore")) or 0)))
    return {"symbole": m.get("1. symbol"), "nom_officiel": m.get("2. name"),
            "place": m.get("4. region"), "devise": m.get("8. currency")}


def cours_quotidiens(av: _AlphaVantage, symbole: str) -> dict[str, float]:
    serie = av(function="TIME_SERIES_DAILY", symbol=symbole, outputsize="compact").get("Time Series (Daily)") or {}
    return {jour: _nombre(v.get("4. close")) for jour, v in sorted(serie.items())}


def _depuis_alpha_vantage(nom: str, info: dict, historique: dict[str, float]) -> dict:
    jours = sorted(historique)
    dernier = historique[jours[-1]] if jours else None
    precedent = historique[jours[-2]] if len(jours) > 1 else None
    return {"source": "alphavantage", "nom": nom, **info, "secteur": None, "cours": dernier,
            "variation_pct": round((dernier / precedent - 1) * 100, 2) if dernier and precedent else None,
            "capitalisation": None, "date": jours[-1] if jours else None, "historique": historique,
            "url": f"https://www.alphavantage.co/query?function=TIME_SERIES_DAILY&symbol={info['symbole']}"}


# --------------------------------------------------------------------------- point d'entrée
def chercher(noms: list[str] | None = None, symboles: list[str] | None = None, max_entreprises: int = 5,
             client=None, client_av=None) -> ResultatFinance:
    """Cours et indicateurs boursiers des entreprises données.

    noms : noms d'entreprises (« Jumia », « Label'Vie ») ; la place est trouvée automatiquement.
    symboles : symboles déjà connus ; « IAM.CS » ou « CASA:IAM » = Bourse de Casablanca, sinon Alpha Vantage.
    Ne lève pas d'exception : les erreurs sont dans res.erreurs.
    """
    res = ResultatFinance()
    noms = list(dict.fromkeys(n.strip() for n in (noms or []) if n and n.strip()))[:max_entreprises]
    symboles = list(dict.fromkeys(s.strip() for s in (symboles or []) if s and s.strip()))
    if not noms and not symboles:
        return res
    client = client or ClientPoli(delai_min=1.0, timeout=30)
    cle = os.getenv("ALPHAVANTAGE_API_KEY", "").strip()
    # 5 requêtes par minute au plus sur la clé gratuite : 13 s entre deux appels
    client_av = client_av or ClientPoli(delai_min=float(os.getenv("ALPHAVANTAGE_DELAI", 13)), timeout=30, reprises=0)
    av = _AlphaVantage(client_av, cle, int(os.getenv("ALPHAVANTAGE_MAX_APPELS", 20)), res) if cle else None

    casa: list[dict] | None = None

    casa_active = os.getenv("FINANCE_CASABLANCA", "0").strip() == "1"

    def liste_casa() -> list[dict]:
        nonlocal casa
        if not casa_active:
            return []
        if casa is None:
            try:
                casa = societes_casablanca(client)
            except SourceIndisponible as e:
                res.erreurs.append(f"Bourse de Casablanca : {e}")
                casa = []
        return casa

    for s in symboles:
        m = re.fullmatch(r"(?:CASA:)?([A-Z0-9]+)(\.CS)?", s.upper())
        if m and (s.upper().startswith("CASA:") or m.group(2)):
            v = next((x for x in liste_casa() if x["ticker"].upper() == m.group(1)), None)
            if v:
                res.entreprises.append(_depuis_casablanca(v["label"], v))
            else:
                res.non_trouvees.append(s)
        elif av:
            try:
                info = {"symbole": s.upper(), "nom_officiel": s.upper(), "place": None, "devise": None}
                res.entreprises.append(_depuis_alpha_vantage(s.upper(), info, cours_quotidiens(av, s.upper())))
            except (SourceIndisponible, LimiteAlphaVantage) as e:
                res.erreurs.append(f"Alpha Vantage / {s} : {e}")
        else:
            res.erreurs.append(f"{s} : ALPHAVANTAGE_API_KEY vide dans .env, symbole hors Casablanca ignoré")

    limite = False
    for nom in noms:
        v = next((x for x in liste_casa() if meme_entreprise(nom, x["label"])), None)
        if v:
            res.entreprises.append(_depuis_casablanca(nom, v))
            continue
        if not av or limite:
            res.non_trouvees.append(nom)
            continue
        try:
            info = chercher_symbole(av, nom)
            if not info:
                res.non_trouvees.append(nom)
                continue
            res.entreprises.append(_depuis_alpha_vantage(nom, info, cours_quotidiens(av, info["symbole"])))
        except LimiteAlphaVantage as e:
            res.erreurs.append(str(e))
            res.non_trouvees.append(nom)
            limite = True
        except SourceIndisponible as e:
            res.erreurs.append(f"Alpha Vantage / {nom} : {e}")
            res.non_trouvees.append(nom)
    if noms and not cle:
        res.erreurs.append("ALPHAVANTAGE_API_KEY vide dans .env : données boursières indisponibles"
                           + (" hors Bourse de Casablanca" if casa_active else ""))
    log.info("finance : %d entreprise(s) cotée(s) trouvée(s), %d non trouvée(s), %d requête(s) Alpha Vantage",
             len(res.entreprises), len(res.non_trouvees), res.appels_alpha_vantage)
    return res


def markdown_entreprise(e: dict) -> str:
    def n(v, d=2):
        return "inconnu" if v is None else f"{v:,.{d}f}".replace(",", " ").replace(".", ",")
    lignes = [f"# {e['nom_officiel']} ({e['symbole']}) : données boursières", "",
              f"Entreprise suivie : {e['nom']} · place : {e.get('place') or 'inconnue'} · devise : {e.get('devise') or '?'}"
              + (f" · secteur : {e['secteur']}" if e.get("secteur") else ""), "",
              f"- Dernier cours : {n(e.get('cours'))}" + (f" (séance du {e['date']})" if e.get("date") else ""),
              f"- Variation sur la dernière séance : {n(e.get('variation_pct'))} %"]
    if e.get("capitalisation") is not None:
        lignes.append(f"- Capitalisation : {n(e['capitalisation'], 0)}")
    if e.get("historique"):
        lignes += ["", "| Séance | Clôture |", "|---|---|"]
        lignes += [f"| {j} | {n(c)} |" for j, c in sorted(e["historique"].items())[-10:]]
    return "\n".join(lignes) + "\n"
