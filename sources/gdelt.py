"""Articles de presse récents trouvés par l'API GDELT DOC 2.0, à partir des mots-clés.

GDELT ne fournit que le titre et l'URL : le crawler va ensuite lire chaque article.
GDELT demande au plus une requête toutes les 5 secondes ; une seule requête est faite ici.
Le service est parfois lent ou injoignable : en cas d'échec, la découverte continue sans lui.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone

from .http import ClientPoli, SourceIndisponible

log = logging.getLogger(__name__)

URL_API = "https://api.gdeltproject.org/api/v2/doc/doc"
ORIGINE = "gdelt"
LONGUEUR_MIN = 3                       # GDELT refuse les mots trop courts
MAX_API = 250                          # plafond de l'API en mode ArtList
LANGUES = {"french": "fr", "english": "en", "arabic": "ar", "spanish": "es", "german": "de"}
_NON_LATIN = re.compile(r"[^\u0000-ɏḀ-ỿ]")


def termes_utilisables(mots_cles: list[str]) -> list[str]:
    """Mots-clés que GDELT sait chercher : écriture latine, au moins 3 caractères, sans doublon."""
    gardes: list[str] = []
    for m in mots_cles:
        t = (m or "").replace('"', "").strip()
        if len(t.replace(" ", "")) < LONGUEUR_MIN or _NON_LATIN.search(t):
            continue
        if t.lower() not in (g.lower() for g in gardes):
            gardes.append(t)
    return gardes


def construire_requete(mots_cles: list[str]) -> str | None:
    termes = [f'"{t}"' if " " in t else t for t in termes_utilisables(mots_cles)]
    if not termes:
        return None
    return termes[0] if len(termes) == 1 else "(" + " OR ".join(termes) + ")"


def _date(valeur: str | None) -> str | None:
    try:
        return datetime.strptime(valeur or "", "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).isoformat()
    except ValueError:
        return None


def lire_articles(donnees: dict, langues: tuple[str, ...], maximum: int) -> list[dict]:
    articles, vus = [], set()
    for a in (donnees or {}).get("articles") or []:
        url = (a.get("url") or "").strip()
        langue = LANGUES.get((a.get("language") or "").strip().lower())
        if not url or url in vus or (langues and langue not in langues):
            continue
        vus.add(url)
        articles.append({"url": url, "titre": (a.get("title") or "").strip(), "origine": ORIGINE, "type": "article",
                         "langue": langue, "date": _date(a.get("seendate")), "domaine": a.get("domain")})
        if len(articles) >= maximum:
            break
    return articles


def chercher(mots_cles: list[str], maximum: int = 10, langues: tuple[str, ...] = ("fr", "en"),
             jours: int = 30, client: ClientPoli | None = None) -> tuple[list[dict], list[str]]:
    """Renvoie (articles, erreurs)."""
    requete = construire_requete(mots_cles)
    if not requete:
        return [], ["GDELT : aucun mot-clé utilisable (au moins 3 lettres, écriture latine)"]
    # GDELT est souvent lent ou injoignable : délai court et aucun nouvel essai, pour ne pas bloquer la découverte
    client = client or ClientPoli(delai_min=6, timeout=float(os.getenv("GDELT_TIMEOUT", 20)), reprises_timeout=0)
    params = {"query": requete, "mode": "artlist", "format": "json", "sort": "hybridrel",
              "maxrecords": min(MAX_API, maximum * 4), "timespan": f"{jours}d"}
    try:
        rep = client.get(URL_API, params=params, reprises=0)
        donnees = rep.json() if (rep.text or "").strip() else {}
    except SourceIndisponible as e:
        log.error("gdelt : indisponible (%s), source écartée pour cette recherche", e)
        return [], [f"GDELT indisponible ({e}) : source écartée"]
    except ValueError:
        texte = (rep.text or "")[:150]
        log.error("gdelt : réponse non JSON : %s", texte)
        return [], [f"GDELT : réponse inattendue ({texte})"]
    articles = lire_articles(donnees, langues, maximum)
    log.info("gdelt : requête %s -> %d article(s) retenu(s)", requete, len(articles))
    return articles, []
