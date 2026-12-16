"""Sources complémentaires interrogées par API : YouTube, Wikipédia et, à la demande, données boursières.

Elles s'ajoutent aux pages collectées par le crawler, avec ou sans URL fournie par l'utilisateur.
Chaque vidéo et chaque article devient une « page » en Markdown (vers_pages) : le traitement (radar/traitement)
et l'extraction par l'IA (radar/ia) les prennent comme les autres pages, sans changement de leur côté.
Les pages vues Wikipédia et les statistiques YouTube sont aussi rendues en séries (series) pour les tableaux de bord.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

from . import finance, wikipedia, youtube

log = logging.getLogger(__name__)


@dataclass
class Complements:
    objectif: str
    mots_cles: list[str]
    noms_wikipedia: list[str] = field(default_factory=list)
    jours_wikipedia: int = 30
    youtube: youtube.ResultatYouTube | None = None
    wikipedia: wikipedia.ResultatWikipedia | None = None
    finance: finance.ResultatFinance | None = None
    date: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))

    @property
    def erreurs(self) -> list[str]:
        tout = ((self.youtube.erreurs if self.youtube else []) + (self.wikipedia.erreurs if self.wikipedia else [])
                + (self.finance.erreurs if self.finance else []))
        return list(dict.fromkeys(tout))

    def resume(self) -> str:
        v = len(self.youtube.videos) if self.youtube else 0
        c = sum(len(x["commentaires"]) for x in self.youtube.videos) if self.youtube else 0
        a = len(self.wikipedia.articles) if self.wikipedia else 0
        q = f", {self.youtube.unites} unité(s) de quota YouTube" if self.youtube else ""
        f = f", {len(self.finance.entreprises)} entreprise(s) cotée(s)" if self.finance else ""
        return f"{v} vidéo(s), {c} commentaire(s), {a} article(s) Wikipédia{f}{q}, {len(self.erreurs)} erreur(s)"


def _fusionner_youtube(a: youtube.ResultatYouTube | None, b: youtube.ResultatYouTube) -> youtube.ResultatYouTube:
    if a is None:
        return b
    deja = {v["video_id"] for v in a.videos}
    a.videos += [v for v in b.videos if v["video_id"] not in deja]
    a.erreurs += b.erreurs
    a.appels += b.appels
    a.unites += b.unites
    return a


def _fusionner_wikipedia(a: wikipedia.ResultatWikipedia | None,
                         b: wikipedia.ResultatWikipedia) -> wikipedia.ResultatWikipedia:
    if a is None:
        return b
    deja = {x["url"] for x in a.articles}
    a.articles += [x for x in b.articles if x["url"] not in deja]
    a.erreurs += b.erreurs
    a.appels += b.appels
    return a


def collecter(objectif: str = "", mots_cles: list[str] | None = None, noms_wikipedia: list[str] | None = None,
              avec_youtube: bool = True, avec_wikipedia: bool = True, langues: tuple[str, ...] = ("fr", "en"),
              max_videos: int | None = None, jours_wikipedia: int = 30, jours_youtube: int = 365,
              region: str | None = None,
              liens_youtube: list[str] | None = None, liens_wikipedia: list[str] | None = None,
              recherche: bool = True, avec_finance: bool = False, noms_finance: list[str] | None = None,
              symboles_finance: list[str] | None = None, client_youtube=None, client_wikipedia=None,
              client_finance=None, client_alpha_vantage=None) -> Complements:
    """YouTube (mots-clés ou objectif) et Wikipédia (noms donnés, sinon les mots-clés).

    noms_wikipedia : de préférence les concurrents cités (marques, enseignes) ; ce sont eux dont on veut
    comparer l'article et l'intérêt du public.
    liens_youtube, liens_wikipedia : chaînes, vidéos et articles de la bibliothèque de l'utilisateur, lus en plus.
    recherche=False : pas de recherche par mot-clé, seulement ces liens (« uniquement mes sources »).
    avec_finance : données boursières, seulement à la demande ; noms_finance (sinon noms_wikipedia) et
    symboles_finance désignent les entreprises.
    jours_youtube : vidéos publiées pendant cette période (recherche par mot-clé seulement).
    """
    mots_cles = [m.strip() for m in (mots_cles or []) if m and m.strip()]
    noms = [n.strip() for n in (noms_wikipedia or mots_cles) if n and n.strip()]
    res = Complements(objectif=(objectif or "").strip(), mots_cles=mots_cles, noms_wikipedia=noms,
                      jours_wikipedia=jours_wikipedia)
    if avec_youtube:
        if liens_youtube:
            res.youtube = youtube.depuis_liens(liens_youtube, max_videos=max_videos, client=client_youtube)
        if recherche:
            res.youtube = _fusionner_youtube(res.youtube, youtube.chercher(
                mots_cles, res.objectif, langues, max_videos=max_videos, periode_jours=jours_youtube,
                region=region, client=client_youtube))
    if avec_wikipedia:
        if liens_wikipedia:
            res.wikipedia = wikipedia.depuis_liens(liens_wikipedia, jours=jours_wikipedia, client=client_wikipedia)
        if recherche:
            res.wikipedia = _fusionner_wikipedia(res.wikipedia, wikipedia.chercher(
                noms, langues, jours=jours_wikipedia, client=client_wikipedia))
    if avec_finance:
        res.finance = finance.chercher(noms_finance if noms_finance is not None else noms, symboles_finance,
                                       client=client_finance, client_av=client_alpha_vantage)
    log.info("complements : %s", res.resume())
    return res


def _nombre(n) -> str:
    return "inconnu" if n is None else f"{n:,}".replace(",", " ")


def markdown_video(v: dict) -> str:
    lignes = [f"# {v['titre']}", "",
              f"Vidéo YouTube · chaîne {v.get('chaine') or 'inconnue'} · publiée le {(v.get('date_publication') or '')[:10]}",
              f"Vues : {_nombre(v.get('vues'))} · J'aime : {_nombre(v.get('likes'))} · "
              f"Commentaires : {_nombre(v.get('nb_commentaires'))}", ""]
    if v.get("description"):
        lignes += ["## Description", "", v["description"], ""]
    if v.get("commentaires"):
        lignes += [f"## Commentaires les plus pertinents ({len(v['commentaires'])})", ""]
        lignes += [f"- {c['texte']} ({c['likes']} j'aime)" for c in v["commentaires"]]
    return "\n".join(lignes).strip() + "\n"


def markdown_article(a: dict, jours: int) -> str:
    lignes = [f"# {a['titre']} (Wikipédia {a['langue']})", "",
              f"Sujet suivi : {a['nom']} · pages vues sur {jours} jours : {_nombre(a.get('vues_total'))}", ""]
    if a.get("extrait"):
        lignes.append(a["extrait"])
    return "\n".join(lignes).strip() + "\n"


def vers_pages(res: Complements, maintenant: datetime | None = None) -> list:
    """Une PageScrapee par vidéo et par article, à ajouter aux pages du crawler avant le traitement."""
    from radar.config import PageScrapee          # importé ici : sources/ reste utilisable seul
    maintenant = maintenant or datetime.now()
    pages = []

    def page(url, domaine, titre, md, moteur):
        p = PageScrapee(url_source=url, url_racine=url, domaine=domaine, profondeur=0, date_scraping=maintenant,
                        titre=titre, contenu_markdown=md, statut_http=200, moteur=moteur)
        if hasattr(p, "markdown_brut"):            # copies brutes pour HDFS (crawler), si le champ existe
            p.markdown_brut = md
        return p

    for v in (res.youtube.videos if res.youtube else []):
        pages.append(page(v["url"], "youtube.com", v["titre"], markdown_video(v), "api-youtube"))
    for a in (res.wikipedia.articles if res.wikipedia else []):
        pages.append(page(a["url"], f"{a['langue']}.wikipedia.org", a["titre"],
                          markdown_article(a, res.jours_wikipedia), "api-wikipedia"))
    for e in (res.finance.entreprises if res.finance else []):
        domaine = "casablanca-bourse.com" if e["source"] == "bourse_casablanca" else "alphavantage.co"
        pages.append(page(e["url"], domaine, f"{e['nom_officiel']} ({e['symbole']})",
                          finance.markdown_entreprise(e), "api-finance"))
    return pages


def series(res: Complements) -> list[dict]:
    """Lignes (source, nom, indicateur, date, valeur) pour les tableaux de bord (Superset, Streamlit)."""
    lignes = []
    for a in (res.wikipedia.articles if res.wikipedia else []):
        for jour, vues in sorted(a["vues_par_jour"].items()):
            lignes.append({"source": "wikipedia", "nom": a["nom"], "langue": a["langue"],
                           "indicateur": "pages_vues", "date": jour, "valeur": vues})
    for v in (res.youtube.videos if res.youtube else []):
        for ind in ("vues", "likes", "nb_commentaires"):
            if v.get(ind) is not None:
                lignes.append({"source": "youtube", "nom": v["titre"], "langue": v["langue_recherche"],
                               "indicateur": ind, "date": (v.get("date_publication") or "")[:10], "valeur": v[ind]})
    for e in (res.finance.entreprises if res.finance else []):
        for jour, cloture in sorted(e["historique"].items()):
            lignes.append({"source": e["source"], "nom": e["nom"], "langue": None,
                           "indicateur": "cours_cloture", "date": jour, "valeur": cloture})
        jour = e.get("date") or res.date[:10]
        for ind in ("cours", "variation_pct", "capitalisation"):
            if e.get(ind) is not None and not (ind == "cours" and e["historique"]):
                lignes.append({"source": e["source"], "nom": e["nom"], "langue": None,
                               "indicateur": ind, "date": jour, "valeur": e[ind]})
    return lignes


SQL_SERIES = """CREATE TABLE IF NOT EXISTS series_indicateurs (
    session_id BIGINT, source VARCHAR, nom VARCHAR, langue VARCHAR, indicateur VARCHAR, date DATE, valeur DOUBLE)"""


def enregistrer_series(con, session_id: int, res: Complements) -> int:
    """Range series(res) dans la table series_indicateurs (DuckDB) : courbes des tableaux de bord à la demande
    (pages vues, cours de bourse…). Les lignes de la session sont remplacées. Retourne le nombre de lignes."""
    def jour(texte):
        try:
            return date.fromisoformat(str(texte)[:10])
        except ValueError:
            return None

    lignes = [[session_id, s["source"], s["nom"], s.get("langue"), s["indicateur"], jour(s.get("date")),
               float(s["valeur"]) if isinstance(s.get("valeur"), (int, float)) else None]
              for s in series(res)]
    con.execute(SQL_SERIES)
    con.execute("DELETE FROM series_indicateurs WHERE session_id = ?", [session_id])
    if lignes:
        con.executemany("INSERT INTO series_indicateurs VALUES (?, ?, ?, ?, ?, ?, ?)", lignes)
    return len(lignes)


def enregistrer(res: Complements, dossier: str | Path = "data/complements") -> Path:
    """Trace JSON de ce qui a été récupéré (sans la clé YouTube, qui n'est jamais conservée)."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"complements-{res.date.replace(':', '').replace('+0000', 'Z')[:17]}.json"
    chemin.write_text(json.dumps(asdict(res), ensure_ascii=False, indent=2), encoding="utf-8")
    return chemin
