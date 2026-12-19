"""YouTube Data API v3 : vidéos, statistiques et commentaires liés aux mots-clés d'une étude.

Repris de l'ancien dépôt projet-sentinelle, adapté à Sentinelle Radar : on part des mots-clés (et de l'objectif),
plus des « groupes » d'une étude.

Coût en quota (quota par défaut d'un projet Google : 10 000 unités par jour) :
- une recherche par langue : 100 unités ;
- les statistiques des vidéos trouvées : 1 unité par appel ;
- les commentaires d'une vidéo : 1 unité par vidéo.
Un budget par étude (YOUTUBE_QUOTA_ETUDE, 1 000 unités par défaut) protège le quota du jour.

Données personnelles : aucun nom ni identifiant d'auteur de commentaire n'est conservé, et les e-mails et
numéros de téléphone écrits dans les commentaires ou les descriptions sont masqués.
La clé (YOUTUBE_API_KEY, dans .env) n'apparaît ni dans les journaux ni dans les traces.
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .http import ClientPoli, SourceIndisponible

log = logging.getLogger(__name__)

API = "https://www.googleapis.com/youtube/v3"
COUT = {"search": 100, "videos": 1, "commentThreads": 1, "channels": 1, "playlistItems": 1}

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# 06 12 34 56 78, 0612345678, +212 6 12 34 56 78, 0033 1 23 45 67 89 ; pas les dates ni les prix
_TELEPHONE = re.compile(r"(?<![\w+])(?:(?:\+|00)\d{1,3}[ .-]?|0)\d(?:[ .-]?\d{2}){4}(?!\w)")


def masquer(texte: str) -> str:
    """Masque les e-mails et les numéros de téléphone."""
    return _TELEPHONE.sub("[téléphone masqué]", _EMAIL.sub("[e-mail masqué]", texte or ""))


class QuotaEpuise(RuntimeError):
    pass


@dataclass
class ResultatYouTube:
    requete: str = ""
    videos: list[dict] = field(default_factory=list)
    erreurs: list[str] = field(default_factory=list)
    appels: int = 0
    unites: int = 0


def construire_requete(mots_cles: list[str], objectif: str = "", maximum: int = 5) -> str:
    """Mots-clés reliés par « | » (OU pour YouTube), expressions entre guillemets, sans doublon.
    Sans mot-clé, l'objectif sert de requête."""
    termes: list[str] = []
    for m in mots_cles or []:
        t = (m or "").replace('"', "").strip()
        if t and t.lower() not in (x.strip('"').lower() for x in termes):
            termes.append(f'"{t}"' if " " in t else t)
    if not termes:
        return (objectif or "").replace('"', "").strip()[:100]
    return "|".join(termes[:maximum])


class _Appelant:
    """Appels à l'API avec comptage du quota."""

    def __init__(self, client, cle: str, budget: int, res: ResultatYouTube):
        self.client, self.cle, self.budget, self.res = client, cle, budget, res

    def __call__(self, ressource: str, **params) -> dict:
        cout = COUT[ressource]
        if self.res.unites + cout > self.budget:
            raise QuotaEpuise(f"budget de quota de l'étude atteint ({self.res.unites}/{self.budget} unités)")
        self.res.appels += 1
        self.res.unites += cout
        try:
            rep = self.client.get(f"{API}/{ressource}", params={**params, "key": self.cle})
        except SourceIndisponible as e:
            if e.statut == 403 and "quotaExceeded" in (e.corps or ""):
                raise QuotaEpuise("quota quotidien YouTube épuisé") from None
            raise
        try:
            return json.loads(rep.text or "{}")
        except json.JSONDecodeError:
            raise SourceIndisponible(f"réponse YouTube illisible ({ressource})") from None


def _nouvelle_video(vid: str, sn: dict, langue: str | None) -> dict:
    return {
        "source": "youtube", "video_id": vid, "url": f"https://www.youtube.com/watch?v={vid}",
        "titre": html.unescape(sn.get("title", "")).strip(),
        "description": masquer(html.unescape(sn.get("description", "")).strip()),
        "chaine": sn.get("channelTitle", ""),         # chaîne publique, pas un particulier
        "date_publication": sn.get("publishedAt"),
        "langue_recherche": langue,
        "vues": None, "likes": None, "nb_commentaires": None,
        "commentaires": [],
    }


def _completer(appeler, videos: dict[str, dict], ids: list[str], nb_comm: int, res: "ResultatYouTube",
               contexte: str) -> None:
    """Statistiques (1 unité pour 50 vidéos) puis commentaires (1 unité par vidéo) des vidéos ids."""
    for i in range(0, len(ids), 50):
        try:
            stats = appeler("videos", part="statistics", id=",".join(ids[i:i + 50]))
        except SourceIndisponible as e:
            res.erreurs.append(f"YouTube / {contexte} / statistiques : {e}")
            continue
        for it in stats.get("items") or []:
            st, v = it.get("statistics") or {}, videos.get(it.get("id"))
            if v:
                v.update(vues=int(st.get("viewCount", 0) or 0), likes=int(st.get("likeCount", 0) or 0),
                         nb_commentaires=int(st.get("commentCount", 0) or 0))
    for vid in ids:
        v = videos[vid]
        if nb_comm == 0 or v["nb_commentaires"] == 0:
            continue
        try:
            fils = appeler("commentThreads", part="snippet", videoId=vid, maxResults=nb_comm,
                           order="relevance", textFormat="plainText")
        except SourceIndisponible as e:      # commentaires désactivés : fréquent, pas une erreur d'étude
            log.info("youtube : commentaires indisponibles pour %s (%s)", vid, e)
            continue
        for f in fils.get("items") or []:
            c = ((f.get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {}
            texte = masquer((c.get("textOriginal") or "").strip())
            if texte:      # ni nom ni identifiant d'auteur
                v["commentaires"].append({"texte": texte, "likes": int(c.get("likeCount", 0) or 0),
                                          "date": c.get("publishedAt")})


def _preparer(max_commentaires, res: "ResultatYouTube", client):
    """Clé, client et budget ; None si la clé est absente (erreur notée dans res)."""
    cle = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not cle:
        res.erreurs.append("YOUTUBE_API_KEY vide dans .env : YouTube ignoré")
        log.warning("youtube : YOUTUBE_API_KEY vide dans .env, source ignorée")
        return None
    client = client or ClientPoli(delai_min=float(os.getenv("YOUTUBE_DELAI", 0.5)), timeout=30)
    appeler = _Appelant(client, cle, int(os.getenv("YOUTUBE_QUOTA_ETUDE", 1000)), res)
    nb_comm = max(0, min(int(max_commentaires if max_commentaires is not None
                             else os.getenv("YOUTUBE_COMMENTAIRES_PAR_VIDEO", 20)), 100))
    return appeler, nb_comm


def chercher(mots_cles: list[str], objectif: str = "", langues: tuple[str, ...] = ("fr", "en"),
             max_videos: int | None = None, max_commentaires: int | None = None, periode_jours: int = 365,
             region: str | None = None, client=None, maintenant: datetime | None = None) -> ResultatYouTube:
    """Vidéos récentes liées aux mots-clés, avec leurs statistiques et leurs commentaires les plus pertinents.

    region : code pays ISO à 2 lettres (MA, FR…) ; YouTube privilégie alors les vidéos visibles dans ce pays.
    Sans région, des mots-clés anglais (« laptop ») ramènent surtout des vidéos américaines.

    Ne lève pas d'exception : les erreurs (clé absente, quota, source indisponible) sont dans res.erreurs.
    """
    res = ResultatYouTube(requete=construire_requete(mots_cles, objectif))
    if not res.requete:
        res.erreurs.append("YouTube : ni mot-clé ni objectif")
        return res
    prep = _preparer(max_commentaires, res, client)
    if prep is None:
        return res
    appeler, nb_comm = prep
    maintenant = maintenant or datetime.now(timezone.utc)
    nb_videos = max(1, min(int(max_videos or os.getenv("YOUTUBE_VIDEOS_PAR_RECHERCHE", 10)), 50))
    depuis = (maintenant - timedelta(days=periode_jours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    region = (region or os.getenv("YOUTUBE_REGION", "")).strip().upper()
    filtre_pays = {"regionCode": region} if re.fullmatch(r"[A-Z]{2}", region) else {}

    videos: dict[str, dict] = {}
    try:
        for langue in langues:
            try:
                trouve = appeler("search", part="snippet", q=res.requete, type="video", order="relevance",
                                 maxResults=nb_videos, publishedAfter=depuis, relevanceLanguage=langue,
                                 **filtre_pays)
            except SourceIndisponible as e:
                res.erreurs.append(f"YouTube / {langue} / recherche : {e}")
                log.warning("youtube : %s : recherche : %s", langue, e)
                continue
            nouvelles = []
            for it in trouve.get("items") or []:
                vid = (it.get("id") or {}).get("videoId")
                if vid and vid not in videos:
                    videos[vid] = _nouvelle_video(vid, it.get("snippet") or {}, langue)
                    nouvelles.append(vid)
            log.info("youtube : %s : %d vidéo(s) nouvelle(s) pour %s", langue, len(nouvelles), res.requete)
            if nouvelles:
                _completer(appeler, videos, nouvelles, nb_comm, res, langue)
    except QuotaEpuise as e:
        res.erreurs.append(str(e))
        log.error("youtube : %s ; collecte YouTube arrêtée", e)

    res.videos = list(videos.values())
    log.info("youtube : %d vidéo(s), %d commentaire(s), %d unité(s) de quota",
             len(res.videos), sum(len(v["commentaires"]) for v in res.videos), res.unites)
    return res


_CHAINE = re.compile(r"youtube\.com/(?:(@[\w.-]+)|channel/(UC[\w-]{20,}))", re.I)
_VIDEO = re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|live/)|youtu\.be/)([\w-]{11})", re.I)


def identifiant_chaine(url: str) -> str | None:
    """« @pseudo » ou identifiant « UC… » d'une adresse de chaîne YouTube."""
    m = _CHAINE.search(url or "")
    return (m.group(1) or m.group(2)) if m else None


def identifiant_video(url: str) -> str | None:
    m = _VIDEO.search(url or "")
    return m.group(1) if m else None


def depuis_liens(liens: list[str], max_videos: int | None = None, max_commentaires: int | None = None,
                 client=None) -> ResultatYouTube:
    """Vidéos des chaînes et vidéos données par l'utilisateur (bibliothèque de sources).

    Chaîne : ses dernières vidéos (2 unités de quota) ; vidéo : elle-même (statistiques, 1 unité).
    Aucune recherche par mot-clé : seules les sources choisies par l'utilisateur sont lues.
    """
    res = ResultatYouTube(requete="liens de l'utilisateur")
    chaines = list(dict.fromkeys(c for c in map(identifiant_chaine, liens or []) if c))
    ids_videos = list(dict.fromkeys(v for v in map(identifiant_video, liens or []) if v))
    if not chaines and not ids_videos:
        return res
    prep = _preparer(max_commentaires, res, client)
    if prep is None:
        return res
    appeler, nb_comm = prep
    nb_videos = max(1, min(int(max_videos or os.getenv("YOUTUBE_VIDEOS_PAR_RECHERCHE", 10)), 50))
    videos: dict[str, dict] = {}
    try:
        for chaine in chaines:
            params = {"forHandle": chaine} if chaine.startswith("@") else {"id": chaine}
            try:
                infos = appeler("channels", part="contentDetails", **params)
                items = infos.get("items") or []
                if not items:
                    res.erreurs.append(f"YouTube : chaîne introuvable ({chaine})")
                    continue
                envois = ((items[0].get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
                liste = appeler("playlistItems", part="snippet", playlistId=envois, maxResults=nb_videos)
            except SourceIndisponible as e:
                res.erreurs.append(f"YouTube / chaîne {chaine} : {e}")
                continue
            nouvelles = []
            for it in liste.get("items") or []:
                sn = it.get("snippet") or {}
                vid = (sn.get("resourceId") or {}).get("videoId")
                if vid and vid not in videos:
                    videos[vid] = _nouvelle_video(vid, sn, None)
                    nouvelles.append(vid)
            log.info("youtube : chaîne %s : %d vidéo(s)", chaine, len(nouvelles))
            _completer(appeler, videos, nouvelles, nb_comm, res, f"chaîne {chaine}")

        seules = [v for v in ids_videos if v not in videos]
        for i in range(0, len(seules), 50):
            try:
                infos = appeler("videos", part="snippet", id=",".join(seules[i:i + 50]))
            except SourceIndisponible as e:
                res.erreurs.append(f"YouTube / vidéos : {e}")
                continue
            for it in infos.get("items") or []:
                videos[it["id"]] = _nouvelle_video(it["id"], it.get("snippet") or {}, None)
        trouvees = [v for v in seules if v in videos]
        _completer(appeler, videos, trouvees, nb_comm, res, "vidéos")
    except QuotaEpuise as e:
        res.erreurs.append(str(e))
        log.error("youtube : %s ; collecte YouTube arrêtée", e)
    res.videos = list(videos.values())
    log.info("youtube : %d vidéo(s) depuis les liens de l'utilisateur, %d unité(s) de quota",
             len(res.videos), res.unites)
    return res
