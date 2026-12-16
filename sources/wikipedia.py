"""Wikipédia : article et intérêt du public (pages vues par jour) pour chaque concurrent ou sujet d'une étude.

Repris de l'ancien dépôt projet-sentinelle, adapté à Sentinelle Radar : on donne une liste de noms
(concurrents cités, marques ou mots-clés) au lieu des « groupes » d'une étude.

Pour chaque nom :
1. recherche de l'article dans la Wikipédia de la première langue : premier résultat dont le titre contient
   le nom (sinon le premier résultat) ;
2. même article dans les autres langues par les liens interlangues (recherche directe s'il n'y a pas de lien) ;
3. introduction de l'article (texte brut) et pages vues quotidiennes (visiteurs humains seulement).

Aucune clé n'est nécessaire ; Wikimedia demande seulement un User-Agent avec un contact (USER_AGENT dans .env).
"""
from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, unquote, urlsplit

from .http import ClientPoli, SourceIndisponible

log = logging.getLogger(__name__)

URL_API = "https://{langue}.wikipedia.org/w/api.php"
URL_VUES = ("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
            "{langue}.wikipedia/all-access/user/{article}/daily/{debut}/{fin}")
MAX_EXTRAIT = 4000


@dataclass
class ResultatWikipedia:
    articles: list[dict] = field(default_factory=list)
    erreurs: list[str] = field(default_factory=list)
    appels: int = 0


def _normaliser(texte: str) -> str:
    texte = re.sub(r"<[^>]+>", " ", texte or "")
    return "".join(c for c in unicodedata.normalize("NFD", texte.lower()) if unicodedata.category(c) != "Mn")


class _Api:
    def __init__(self, client, res: ResultatWikipedia):
        self.client, self.res = client, res

    def __call__(self, url: str, params: dict | None = None) -> dict:
        self.res.appels += 1
        rep = self.client.get(url, params=params)
        try:
            return json.loads(rep.text or "{}")
        except json.JSONDecodeError:
            raise SourceIndisponible("réponse Wikipédia illisible") from None


def chercher_titre(api: _Api, langue: str, nom: str) -> str | None:
    donnees = api(URL_API.format(langue=langue), {
        "action": "query", "list": "search", "srsearch": nom, "srnamespace": 0, "srlimit": 5,
        "format": "json", "formatversion": 2})
    resultats = (donnees.get("query") or {}).get("search") or []
    if not resultats:
        return None
    cle = _normaliser(nom)
    return next((r["title"] for r in resultats if cle in _normaliser(r.get("title", ""))), resultats[0]["title"])


def liens_interlangues(api: _Api, langue: str, titre: str) -> dict[str, str]:
    donnees = api(URL_API.format(langue=langue), {
        "action": "query", "prop": "langlinks", "titles": titre, "lllimit": "max",
        "format": "json", "formatversion": 2})
    pages = (donnees.get("query") or {}).get("pages") or []
    liens = (pages[0].get("langlinks") or []) if pages else []
    return {l["lang"]: l.get("title") for l in liens if l.get("lang") and l.get("title")}


def extrait(api: _Api, langue: str, titre: str) -> str:
    donnees = api(URL_API.format(langue=langue), {
        "action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1, "titles": titre,
        "redirects": 1, "format": "json", "formatversion": 2})
    pages = (donnees.get("query") or {}).get("pages") or []
    return ((pages[0].get("extract") or "") if pages else "").strip()[:MAX_EXTRAIT]


def pages_vues(api: _Api, langue: str, titre: str, debut: datetime, fin: datetime) -> dict[str, int]:
    article = quote(titre.replace(" ", "_"), safe="")
    donnees = api(URL_VUES.format(langue=langue, article=article,
                                  debut=debut.strftime("%Y%m%d"), fin=fin.strftime("%Y%m%d")))
    return {f"{i['timestamp'][:4]}-{i['timestamp'][4:6]}-{i['timestamp'][6:8]}": int(i.get("views", 0))
            for i in donnees.get("items") or [] if i.get("timestamp")}


def chercher(noms: list[str], langues: tuple[str, ...] = ("fr", "en"), jours: int = 30, max_noms: int = 8,
             client=None, maintenant: datetime | None = None) -> ResultatWikipedia:
    """Article et pages vues de chaque nom, dans chaque langue où l'article existe.

    Ne lève pas d'exception : les erreurs sont dans res.erreurs ; un nom sans article est simplement ignoré.
    """
    res = ResultatWikipedia()
    noms = list(dict.fromkeys(n.strip() for n in (noms or []) if n and n.strip()))[:max_noms]
    if not noms or not langues:
        return res
    client = client or ClientPoli(delai_min=float(os.getenv("WIKIPEDIA_DELAI", 1.0)), timeout=30)
    api = _Api(client, res)
    fin = (maintenant or datetime.now(timezone.utc)) - timedelta(days=1)     # le jour en cours est incomplet
    debut = fin - timedelta(days=jours - 1)
    reference = langues[0]

    for nom in noms:
        titres: dict[str, str] = {}
        try:
            titre = chercher_titre(api, reference, nom)
            if titre:
                titres[reference] = titre
                if len(langues) > 1:
                    liens = liens_interlangues(api, reference, titre)
                    titres.update({l: liens[l] for l in langues[1:] if liens.get(l)})
            for langue in langues[1:]:
                if langue not in titres:
                    t = chercher_titre(api, langue, nom)
                    if t:
                        titres[langue] = t
        except SourceIndisponible as e:
            res.erreurs.append(f"Wikipédia / {nom} / recherche : {e}")
            log.warning("wikipedia : %s : recherche : %s", nom, e)
        if not titres:
            log.info("wikipedia : aucun article pour %s", nom)
            continue

        for langue, titre in titres.items():
            article = {"source": "wikipedia", "nom": nom, "langue": langue, "titre": titre,
                       "url": f"https://{langue}.wikipedia.org/wiki/{quote(titre.replace(' ', '_'))}",
                       "extrait": "", "vues_par_jour": {}, "vues_total": None}
            try:
                article["extrait"] = extrait(api, langue, titre)
            except SourceIndisponible as e:
                res.erreurs.append(f"Wikipédia / {nom} / {langue} / extrait : {e}")
            try:
                article["vues_par_jour"] = pages_vues(api, langue, titre, debut, fin)
                article["vues_total"] = sum(article["vues_par_jour"].values())
            except SourceIndisponible as e:
                res.erreurs.append(f"Wikipédia / {nom} / {langue} / pages vues : {e}")
            res.articles.append(article)

    log.info("wikipedia : %d article(s) pour %d nom(s), %d appel(s)", len(res.articles), len(noms), res.appels)
    return res


_PAGE = re.compile(r"^([a-z]{2,3})(?:\.m)?\.wikipedia\.org$")


def article_du_lien(url: str) -> tuple[str, str] | None:
    """(langue, titre) d'une adresse d'article Wikipédia, ou None."""
    p = urlsplit(url or "")
    m = _PAGE.match((p.hostname or "").lower())
    if not m or not p.path.startswith("/wiki/") or len(p.path) <= 6:
        return None
    return m.group(1), unquote(p.path[6:]).replace("_", " ")


def depuis_liens(liens: list[str], jours: int = 30, client=None,
                 maintenant: datetime | None = None) -> ResultatWikipedia:
    """Articles donnés par l'utilisateur (bibliothèque de sources) : introduction et pages vues, sans recherche."""
    res = ResultatWikipedia()
    articles = list(dict.fromkeys(a for a in map(article_du_lien, liens or []) if a))
    if not articles:
        return res
    client = client or ClientPoli(delai_min=float(os.getenv("WIKIPEDIA_DELAI", 1.0)), timeout=30)
    api = _Api(client, res)
    fin = (maintenant or datetime.now(timezone.utc)) - timedelta(days=1)
    debut = fin - timedelta(days=jours - 1)
    for langue, titre in articles:
        article = {"source": "wikipedia", "nom": titre, "langue": langue, "titre": titre,
                   "url": f"https://{langue}.wikipedia.org/wiki/{quote(titre.replace(' ', '_'))}",
                   "extrait": "", "vues_par_jour": {}, "vues_total": None}
        try:
            article["extrait"] = extrait(api, langue, titre)
        except SourceIndisponible as e:
            res.erreurs.append(f"Wikipédia / {titre} / {langue} / extrait : {e}")
        try:
            article["vues_par_jour"] = pages_vues(api, langue, titre, debut, fin)
            article["vues_total"] = sum(article["vues_par_jour"].values())
        except SourceIndisponible as e:
            res.erreurs.append(f"Wikipédia / {titre} / {langue} / pages vues : {e}")
        res.articles.append(article)
    log.info("wikipedia : %d article(s) depuis les liens de l'utilisateur", len(res.articles))
    return res
