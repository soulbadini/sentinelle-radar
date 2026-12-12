"""Ce que l'IA apporte à la découverte, à partir de l'objectif et des mots-clés :
- les sites à explorer (concurrents, boutiques, comparateurs, sites spécialisés) ;
- des mots-clés de presse en français et en anglais ;
- des flux RSS spécialisés du thème, en plus des flux généralistes du registre ;
- le tri des articles trouvés : ceux qui n'ont rien à voir avec l'objectif sont écartés
  (mots-clés ambigus : « Apple » le fruit, « Orange » la couleur).

Chaque site ou flux proposé est vérifié : une URL inventée par l'IA (domaine inexistant, page 404) est écartée.
"""
from __future__ import annotations

import logging
import re
from urllib.parse import urlsplit, urlunsplit

from .http import ClientPoli, SourceIndisponible

log = logging.getLogger(__name__)

ORIGINE = "ia"

CONSIGNE = """Tu aides une application d'intelligence concurrentielle qui doit choisir les sites web à explorer.

Objectif de l'utilisateur : {objectif}
Mots-clés fournis : {mots_cles}

Propose :
1. "mots_cles" : 4 à 8 mots-clés courts pour chercher des articles de presse sur ce sujet,
   en français ET en anglais, avec les noms des principaux concurrents ou marques concernés.
2. "sites" : jusqu'à {max_sites} sites web à explorer pour collecter les données utiles à l'objectif
   (sites officiels des concurrents, boutiques en ligne, comparateurs, sites spécialisés du secteur).
   Si l'objectif cite un pays ou une ville, privilégie les sites de ce pays.
   Pour chaque site, donne l'URL de la page la plus utile : une page de catégorie si tu es sûr qu'elle
   existe, sinon la page d'accueil.
3. "flux_rss" : jusqu'à {max_flux} flux RSS ou Atom de médias spécialisés dans ce secteur
   (presse professionnelle, blogs reconnus), en français ou en anglais, avec leur langue ("fr" ou "en").

Règles :
- Ne propose que des sites que tu connais réellement ; n'invente aucune URL.
- Pas de réseaux sociaux, pas de sites de petites annonces entre particuliers.

Réponds uniquement en JSON, sous cette forme :
{{"mots_cles": ["..."], "sites": [{{"nom": "...", "url": "https://...", "raison": "..."}}],
 "flux_rss": [{{"nom": "...", "url": "https://...", "langue": "fr"}}]}}
"""

CONSIGNE_TRI = """Tu aides une application d'intelligence concurrentielle à trier des articles de presse.

Objectif de l'utilisateur : {objectif}
Mots-clés : {mots_cles}

Voici des titres d'articles, numérotés :
{titres}

Garde tout article qui parle du même secteur, des mêmes produits ou des mêmes concurrents, même s'il ne
traite pas exactement de l'objectif (autre pays, test d'un produit, nouveauté, actualité d'une marque) :
ces articles servent à l'analyse concurrentielle.
Écarte seulement les articles sans aucun rapport avec le secteur, en particulier quand un mot-clé est pris
dans un autre sens (exemple : « Apple » le fruit et non l'entreprise). En cas de doute, garde l'article.

Réponds uniquement en JSON : {{"pertinents": [numéros des articles à garder]}}
"""

_DOMAINE = re.compile(r"^[a-z0-9.-]+\.[a-z]{2,}$")
EXCLUS = ("facebook.", "instagram.", "twitter.", "x.com", "tiktok.", "linkedin.", "youtube.", "avito.")


def normaliser_url(url: str) -> str | None:
    """URL http(s) propre, ou None si elle est inutilisable."""
    url = (url or "").strip()
    if not url:
        return None
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    p = urlsplit(url)
    hote = (p.hostname or "").lower()
    if not _DOMAINE.match(hote):
        return None
    return urlunsplit((p.scheme, p.netloc.lower(), p.path or "/", p.query, ""))


def _domaine(url: str) -> str:
    hote = urlsplit(url).hostname or ""
    return hote[4:] if hote.startswith("www.") else hote


def lire_flux_proposes(reponse, max_flux: int) -> list[dict]:
    """Flux RSS proposés par l'IA, au format du registre (nom, langue, url). Vérifiés ensuite par rss.py."""
    if not isinstance(reponse, dict):
        return []
    flux, vus = [], set()
    for f in reponse.get("flux_rss") or []:
        if not isinstance(f, dict):
            continue
        url = normaliser_url(f.get("url", ""))
        if not url or url in vus:
            continue
        vus.add(url)
        langue = str(f.get("langue") or "").strip().lower()[:2] or None
        flux.append({"nom": "ia:" + str(f.get("nom") or _domaine(url)).strip()[:40], "url": url,
                     "langue": langue if langue in ("fr", "en") else None, "origine": ORIGINE})
        if len(flux) >= max_flux:
            break
    return flux


def lire_reponse(reponse, max_sites: int) -> tuple[list[dict], list[str]]:
    """Valide la réponse de l'IA : sites bien formés, un seul par domaine, hors réseaux sociaux."""
    if not isinstance(reponse, dict):
        return [], []
    mots = []
    for m in reponse.get("mots_cles") or []:
        if isinstance(m, str) and m.strip() and m.strip().lower() not in (x.lower() for x in mots):
            mots.append(m.strip())
    sites, vus = [], set()
    for s in reponse.get("sites") or []:
        if len(sites) >= max_sites:
            break
        if not isinstance(s, dict):
            continue
        url = normaliser_url(s.get("url", ""))
        if not url:
            continue
        dom = _domaine(url)
        if dom in vus or any(x in dom for x in EXCLUS):
            continue
        vus.add(dom)
        sites.append({"url": url, "titre": str(s.get("nom") or dom).strip(), "raison": str(s.get("raison") or "").strip(),
                      "origine": ORIGINE, "type": "site", "domaine": dom})
    return sites, mots


def site_repond(url: str, client: ClientPoli) -> tuple[bool, str]:
    """Le site existe-t-il ? Un refus d'accès (401, 403, 429) prouve qu'il existe : on le garde."""
    try:
        client.get(url, timeout=15, reprises=0)
        return True, "accessible"
    except SourceIndisponible as e:
        if e.statut in (401, 403, 429, 503):
            return True, f"existe (HTTP {e.statut})"
        return False, f"{e}"


def proposer(client_ia, objectif: str, mots_cles: list[str], max_sites: int = 6, max_flux: int = 4,
             verifier: bool = True, http: ClientPoli | None = None
             ) -> tuple[list[dict], list[str], list[dict], list[str]]:
    """Renvoie (sites retenus, mots-clés de presse proposés, flux RSS proposés non vérifiés, erreurs)."""
    erreurs: list[str] = []
    consigne = CONSIGNE.format(objectif=objectif or "(non précisé)", mots_cles=", ".join(mots_cles) or "(aucun)",
                               max_sites=max_sites, max_flux=max_flux)
    try:
        reponse = client_ia.generer_json(consigne)
    except Exception as e:                      # quota, clé invalide, réseau : on continue sans l'IA
        log.error("ia : proposition de sites impossible : %s", e)
        return [], [], [], [f"IA : proposition de sites impossible ({e})"]

    sites, mots = lire_reponse(reponse, max_sites)
    flux = lire_flux_proposes(reponse, max_flux)
    if not verifier:
        return sites, mots, flux, erreurs

    http = http or ClientPoli(delai_min=0, timeout=15)
    retenus = []
    for s in sites:
        ok, etat = site_repond(s["url"], http)
        s["etat"] = etat
        if ok:
            retenus.append(s)
        else:
            erreurs.append(f"IA : site proposé écarté ({s['url']} : {etat})")
            log.warning("ia : site proposé écarté : %s (%s)", s["url"], etat)
    log.info("ia : %d site(s) proposé(s), %d retenu(s), %d mot(s)-clé(s) de presse, %d flux RSS proposé(s)",
             len(sites), len(retenus), len(mots), len(flux))
    return retenus, mots, flux, erreurs


def trier_articles(client_ia, objectif: str, mots_cles: list[str], articles: list[dict]
                   ) -> tuple[list[dict], list[str]]:
    """Garde les articles en rapport avec le secteur de l'objectif. Si l'IA ne répond pas, tous sont gardés.
    Les articles écartés sont marqués (cle "ecarte_par_ia") par l'appelant via la différence des listes."""
    if not articles or not (objectif or "").strip():
        return articles, []
    titres = "\n".join(f"{i}. {a.get('titre') or a['url']}" for i, a in enumerate(articles, 1))
    try:
        reponse = client_ia.generer_json(CONSIGNE_TRI.format(objectif=objectif, mots_cles=", ".join(mots_cles) or "(aucun)",
                                                             titres=titres))
        numeros = {int(n) for n in (reponse or {}).get("pertinents", []) if str(n).strip().isdigit()}
    except Exception as e:
        log.warning("ia : tri des articles impossible (%s), tous les articles sont gardés", e)
        return articles, [f"IA : tri des articles impossible ({e}), tous les articles sont gardés"]
    gardes = [a for i, a in enumerate(articles, 1) if i in numeros]
    ecartes = len(articles) - len(gardes)
    log.info("ia : tri des articles : %d gardé(s), %d écarté(s) car hors sujet", len(gardes), ecartes)
    return gardes, ([f"IA : {ecartes} article(s) écarté(s) car hors sujet"] if ecartes else [])
