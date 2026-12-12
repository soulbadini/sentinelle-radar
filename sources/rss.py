"""Articles récents des flux RSS du registre (registre/flux_rss.yaml) qui citent les mots-clés.

Lecture RSS 2.0 et Atom sans dépendance supplémentaire. Le robots.txt de chaque site est consulté
avant de lire son flux. Un flux ne contient que ses derniers articles (souvent 20 à 50).
"""
from __future__ import annotations

import html
import logging
import os
import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import yaml

from .http import ClientPoli, SourceIndisponible

log = logging.getLogger(__name__)

ORIGINE = "rss"
REGISTRE = Path(__file__).resolve().parent / "registre" / "flux_rss.yaml"
_ATOM = "{http://www.w3.org/2005/Atom}"
_CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"


def charger_registre(chemin: str | Path | None = None) -> list[dict]:
    with open(Path(chemin or os.getenv("REGISTRE_FLUX", REGISTRE)), encoding="utf-8") as f:
        return (yaml.safe_load(f) or {}).get("flux") or []


def _texte(contenu: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", contenu or ""))).strip()


def _date(valeur: str | None) -> datetime | None:
    if not valeur:
        return None
    valeur = valeur.strip()
    try:
        d = parsedate_to_datetime(valeur)                                # RSS : RFC 822
    except (TypeError, ValueError, IndexError):
        try:
            d = datetime.fromisoformat(valeur.replace("Z", "+00:00"))    # Atom : ISO 8601
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def lire_flux(xml: bytes | str) -> list[dict]:
    """Entrées d'un flux RSS 2.0 ou Atom : titre, lien, résumé, date."""
    racine = ET.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    entrees = []
    for item in racine.iter("item"):
        entrees.append({"titre": _texte(item.findtext("title")), "url": (item.findtext("link") or "").strip(),
                        "resume": _texte(item.findtext(_CONTENT) or item.findtext("description")),
                        "date": _date(item.findtext("pubDate") or item.findtext("{http://purl.org/dc/elements/1.1/}date"))})
    for e in racine.iter(f"{_ATOM}entry"):
        lien = next((l.get("href") for l in e.findall(f"{_ATOM}link") if l.get("rel") in (None, "alternate")), "")
        entrees.append({"titre": _texte(e.findtext(f"{_ATOM}title")), "url": (lien or "").strip(),
                        "resume": _texte(e.findtext(f"{_ATOM}summary") or e.findtext(f"{_ATOM}content")),
                        "date": _date(e.findtext(f"{_ATOM}published") or e.findtext(f"{_ATOM}updated"))})
    return [x for x in entrees if x["url"]]


def normaliser(texte: str) -> str:
    """Minuscules, sans accents : « Véhicule » et « vehicule » correspondent."""
    return "".join(c for c in unicodedata.normalize("NFD", (texte or "").lower()) if unicodedata.category(c) != "Mn")


def motifs(mots_cles: list[str]) -> list[re.Pattern]:
    """Un motif par mot-clé, en mots entiers : « BYD » ne correspond pas à « abydos »."""
    termes = {normaliser(m.replace('"', "").strip()) for m in mots_cles}
    return [re.compile(r"(?<!\w)" + re.escape(t) + r"(?!\w)") for t in termes if len(t) >= 2]


def mots_cites(texte: str, liste: list[re.Pattern]) -> list[str]:
    t = normaliser(texte)
    return [m.pattern for m in liste if m.search(t)]


class Robots:
    """robots.txt par site, en cache. 404/410 : tout est permis ; autre erreur : on s'abstient."""

    def __init__(self, client: ClientPoli):
        self.client = client
        self.cache: dict[str, RobotFileParser | None] = {}

    def autorise(self, url: str) -> bool:
        p = urlsplit(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self.cache:
            rp = RobotFileParser()
            try:
                rp.parse(self.client.get(f"{base}/robots.txt", reprises=0).text.splitlines())
            except SourceIndisponible as e:
                if e.statut not in (404, 410):
                    self.cache[base] = None
                    return False
                rp.parse([])
            self.cache[base] = rp
        rp = self.cache[base]
        return bool(rp) and rp.can_fetch(self.client.session.headers.get("User-Agent", "*"), url)


def valider_flux(proposes: list[dict], client: ClientPoli | None = None) -> tuple[list[dict], list[str]]:
    """Garde les flux proposés par l'IA qui existent vraiment : robots.txt autorise, réponse lisible,
    au moins une entrée. Renvoie (flux valides, erreurs)."""
    client = client or ClientPoli(timeout=20)
    robots = Robots(client)
    valides, erreurs = [], []
    for f in proposes:
        if not robots.autorise(f["url"]):
            erreurs.append(f"RSS proposé écarté ({f['url']} : robots.txt ne l'autorise pas)")
            continue
        try:
            entrees = lire_flux(client.get(f["url"], reprises=0).content)
        except SourceIndisponible as e:
            erreurs.append(f"RSS proposé écarté ({f['url']} : {e})")
            continue
        except ET.ParseError:
            erreurs.append(f"RSS proposé écarté ({f['url']} : pas un flux RSS/Atom)")
            continue
        if not entrees:
            erreurs.append(f"RSS proposé écarté ({f['url']} : flux vide)")
            continue
        valides.append(f)
    log.info("rss : %d flux proposé(s) par l'IA, %d valide(s)", len(proposes), len(valides))
    return valides, erreurs


def chercher(mots_cles: list[str], maximum: int = 10, langues: tuple[str, ...] = ("fr", "en"), jours: int = 30,
             client: ClientPoli | None = None, registre: list[dict] | None = None,
             maintenant: datetime | None = None, flux_en_plus: list[dict] | None = None
             ) -> tuple[list[dict], list[str]]:
    """Renvoie (articles qui citent au moins un mot-clé, du plus récent au plus ancien ; erreurs).
    flux_en_plus : flux spécialisés proposés par l'IA et déjà validés, lus en plus du registre."""
    liste = motifs(mots_cles)
    if not liste:
        return [], ["RSS : aucun mot-clé utilisable"]
    client = client or ClientPoli(timeout=30)
    limite = (maintenant or datetime.now(timezone.utc)) - timedelta(days=jours)
    robots = Robots(client)
    tous = list(flux_en_plus or []) + list(registre if registre is not None else charger_registre())
    flux = [f for f in tous if f.get("actif", True)
            and (not langues or f.get("langue") is None or f.get("langue") in langues)]
    trouves: dict[str, dict] = {}
    erreurs: list[str] = []
    for f in flux:
        if not robots.autorise(f["url"]):
            erreurs.append(f"RSS {f['nom']} : robots.txt n'autorise pas la lecture du flux")
            continue
        try:
            rep = client.get(f["url"], reprises=1)
            entrees = lire_flux(rep.content if hasattr(rep, "content") else rep.text)
        except (SourceIndisponible, ET.ParseError) as e:
            erreurs.append(f"RSS {f['nom']} : {e}")
            log.warning("rss : %s : %s", f["nom"], e)
            continue
        for e in entrees:
            if (e["date"] and e["date"] < limite) or e["url"] in trouves:
                continue
            if mots_cites(f"{e['titre']} {e['resume']}", liste):
                trouves[e["url"]] = {"url": e["url"], "titre": e["titre"], "origine": ORIGINE, "type": "article",
                                     "langue": f.get("langue"), "date": e["date"].isoformat() if e["date"] else None,
                                     "domaine": urlsplit(e["url"]).netloc, "flux": f["nom"],
                                     "flux_propose_par_ia": f.get("origine") == "ia"}
    articles = sorted(trouves.values(), key=lambda a: a["date"] or "", reverse=True)[:maximum]
    log.info("rss : %d flux lu(s), %d article(s) retenu(s)", len(flux), len(articles))
    return articles, erreurs


def verifier_flux(client: ClientPoli | None = None, registre: list[dict] | None = None) -> list[dict]:
    """Pour chaque flux du registre : robots.txt, réponse et nombre d'entrées. Ne modifie rien."""
    client = client or ClientPoli(timeout=30)
    robots = Robots(client)
    rapport = []
    for f in (registre if registre is not None else charger_registre()):
        ligne = {"nom": f["nom"], "langue": f.get("langue"), "robots": "?", "etat": "?", "entrees": 0}
        if not robots.autorise(f["url"]):
            ligne.update(robots="interdit", etat="non lu")
        else:
            ligne["robots"] = "autorisé"
            try:
                rep = client.get(f["url"], reprises=1)
                ligne.update(etat="OK", entrees=len(lire_flux(rep.content)))
            except SourceIndisponible as e:
                ligne["etat"] = f"HTTP {e.statut}" if e.statut else "sans réponse"
            except ET.ParseError:
                ligne["etat"] = "pas un flux RSS/Atom"
        rapport.append(ligne)
    return rapport
