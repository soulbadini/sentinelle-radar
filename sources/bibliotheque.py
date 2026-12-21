"""Bibliothèque de sources de l'utilisateur : les liens qu'il veut suivre, réutilisables d'une étude à l'autre.

L'utilisateur colle des liens ; pour chacun, la bibliothèque reconnaît le type (site, flux RSS, chaîne ou vidéo
YouTube, PDF, article Wikipédia), teste l'accès et garde ses réglages : pages à suivre (cette page, tout le
site, ou les pages dont l'adresse contient un motif) et étiquettes (« presse », « informatique »…).

Une étude utilise ensuite toutes les sources d'une ou plusieurs étiquettes, seules ou en plus des sources
trouvées automatiquement (voir radar/main.py : --sources-etiquettes, --uniquement-mes-sources).

Stockage : un fichier JSON (data/sources_utilisateur.json par défaut), écrit de façon atomique.

    python -m sources.bibliotheque ajouter https://www.ultrapc.ma https://www.hespress.com/feed --etiquettes informatique
    python -m sources.bibliotheque lister --etiquettes presse
    python -m sources.bibliotheque tester
    python -m sources.bibliotheque retirer https://www.ultrapc.ma/
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from . import wikipedia, youtube
from .gemini_sites import site_repond
from .http import ClientPoli, SourceIndisponible
from .rss import Robots, lire_flux

log = logging.getLogger(__name__)

TYPES = ("site", "rss", "youtube_chaine", "youtube_video", "pdf", "wikipedia")
NOMS_TYPES = {"site": "Site web", "rss": "Flux RSS", "youtube_chaine": "Chaîne YouTube",
              "youtube_video": "Vidéo YouTube", "pdf": "Document PDF", "wikipedia": "Article Wikipédia"}
PERIMETRES = ("page", "site", "motif")
CHEMIN_PAR_DEFAUT = "data/sources_utilisateur.json"
_FLUX = re.compile(r"(/feed/?$|/rss/?$|/atom/?$|\.rss$|\.xml$|/feeds?/|[?&]feed=)", re.I)
_DOMAINE = re.compile(r"^[a-z0-9.-]+\.[a-z]{2,}$")


@dataclass
class SourceUtilisateur:
    url: str
    type: str = "site"
    perimetre: str = "site"            # page | site | motif (sites seulement)
    motif: str = ""                    # avec perimetre « motif » : partie d'adresse que les pages doivent contenir
    etiquettes: list[str] = field(default_factory=list)
    nom: str = ""
    etat: str = "non testée"           # accessible | inaccessible | non testée
    message: str = ""
    ajoutee_le: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    testee_le: str | None = None

    @property
    def domaine(self) -> str:
        return urlsplit(self.url).netloc


def nettoyer_url(url: str) -> str | None:
    """Adresse http(s) propre (sans fragment), ou None si elle est inutilisable."""
    url = (url or "").strip().strip("<>\"'")
    if not url:
        return None
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    p = urlsplit(url)
    hote = (p.hostname or "").lower()
    if not _DOMAINE.match(hote):
        return None
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path or "/", p.query, ""))


def detecter_type(url: str) -> str:
    """Type probable d'après l'adresse ; un test réseau peut ensuite corriger site → rss."""
    if youtube.identifiant_video(url):
        return "youtube_video"
    if youtube.identifiant_chaine(url):
        return "youtube_chaine"
    if wikipedia.article_du_lien(url):
        return "wikipedia"
    chemin = urlsplit(url).path.lower()
    if chemin.endswith(".pdf"):
        return "pdf"
    if _FLUX.search(url):
        return "rss"
    return "site"


def tester(source: SourceUtilisateur, client=None) -> SourceUtilisateur:
    """Ouvre la source une fois et note le résultat dans source.etat / source.message.
    YouTube n'est pas testé ici (il faudrait la clé et du quota) : il le sera à la collecte."""
    client = client or ClientPoli(delai_min=1.0, timeout=20)
    source.testee_le = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if source.type.startswith("youtube"):
        source.etat, source.message = "non testée", "testée à la collecte (clé YouTube)"
        return source
    if source.type == "rss":
        if not Robots(client).autorise(source.url):
            source.etat, source.message = "inaccessible", "robots.txt n'autorise pas la lecture du flux"
            return source
        try:
            entrees = lire_flux(client.get(source.url, reprises=0).content)
        except SourceIndisponible as e:
            source.etat, source.message = "inaccessible", str(e)
            return source
        except ET.ParseError:
            source.etat, source.message = "inaccessible", "pas un flux RSS/Atom"
            return source
        source.etat = "accessible" if entrees else "inaccessible"
        source.message = f"flux valide, {len(entrees)} entrée(s)" if entrees else "flux vide"
        return source
    ok, message = site_repond(source.url, client)
    source.etat, source.message = ("accessible" if ok else "inaccessible"), message
    return source


class Bibliotheque:
    def __init__(self, chemin: str | Path = CHEMIN_PAR_DEFAUT):
        self.chemin = Path(chemin)
        self.sources: list[SourceUtilisateur] = []
        if self.chemin.exists():
            donnees = json.loads(self.chemin.read_text(encoding="utf-8") or "{}")
            noms = set(SourceUtilisateur.__dataclass_fields__)
            self.sources = [SourceUtilisateur(**{k: v for k, v in s.items() if k in noms})
                            for s in donnees.get("sources", [])]

    def enregistrer(self) -> Path:
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        temporaire = self.chemin.with_suffix(".tmp")
        temporaire.write_text(json.dumps({"version": 1, "sources": [asdict(s) for s in self.sources]},
                                         ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporaire, self.chemin)          # jamais de fichier à moitié écrit
        return self.chemin

    @staticmethod
    def _cle(url: str | None) -> str | None:
        """Même source avec ou sans « www. » et sans « / » final."""
        if not url:
            return None
        p = urlsplit(url)
        hote = p.netloc[4:] if p.netloc.startswith("www.") else p.netloc
        return f"{hote}{p.path.rstrip('/')}?{p.query}"

    def trouver(self, url: str) -> SourceUtilisateur | None:
        cle = self._cle(nettoyer_url(url))
        return next((s for s in self.sources if self._cle(s.url) == cle), None) if cle else None

    def ajouter(self, liens: list[str], etiquettes: list[str] | None = None, perimetre: str = "site",
                motif: str = "", type_force: str | None = None, avec_test: bool = True, client=None
                ) -> tuple[list[SourceUtilisateur], list[str]]:
        """Ajoute des liens (un déjà présent reçoit seulement les nouvelles étiquettes).
        Renvoie (sources ajoutées ou mises à jour, erreurs). N'enregistre pas : appeler enregistrer()."""
        if perimetre not in PERIMETRES:
            raise ValueError(f"périmètre inconnu : {perimetre} (choix : {', '.join(PERIMETRES)})")
        if type_force and type_force not in TYPES:
            raise ValueError(f"type inconnu : {type_force} (choix : {', '.join(TYPES)})")
        if perimetre == "motif" and not motif.strip():
            raise ValueError("le périmètre « motif » demande un motif (ex. /ordinateurs-portables)")
        etiquettes = [e.strip().lower() for e in (etiquettes or []) if e and e.strip()]
        traitees, erreurs = [], []
        for lien in liens:
            url = nettoyer_url(lien)
            if not url:
                erreurs.append(f"lien inutilisable : {lien!r}")
                continue
            existante = self.trouver(url)
            if existante:
                existante.etiquettes = sorted(set(existante.etiquettes) | set(etiquettes))
                traitees.append(existante)
                continue
            source = SourceUtilisateur(url=url, type=type_force or detecter_type(url), perimetre=perimetre,
                                       motif=motif.strip() if perimetre == "motif" else "",
                                       etiquettes=sorted(set(etiquettes)))
            if avec_test:
                tester(source, client)
            self.sources.append(source)
            traitees.append(source)
        return traitees, erreurs

    def retirer(self, url: str) -> bool:
        source = self.trouver(url)
        if source:
            self.sources.remove(source)
        return bool(source)

    def lister(self, etiquettes: list[str] | None = None, types: list[str] | None = None) -> list[SourceUtilisateur]:
        """Sources qui ont au moins une des étiquettes (toutes si aucune) et l'un des types (tous si aucun)."""
        voulues = {e.strip().lower() for e in (etiquettes or []) if e and e.strip()}
        return [s for s in self.sources
                if (not voulues or voulues & set(s.etiquettes)) and (not types or s.type in types)]

    def etiquettes(self) -> list[str]:
        return sorted({e for s in self.sources for e in s.etiquettes})


@dataclass
class Selection:
    """Sources de la bibliothèque rangées par usage dans le pipeline."""
    urls_crawl: list[str] = field(default_factory=list)          # sites : URL de départ du crawler
    pdfs: list[str] = field(default_factory=list)                # PDF : lus par sources/documents.py
    perimetres: dict[str, dict] = field(default_factory=dict)    # url -> {"perimetre", "motif"} pour le crawler
    flux: list[dict] = field(default_factory=list)               # flux RSS, au format de sources.rss.chercher
    liens_youtube: list[str] = field(default_factory=list)
    liens_wikipedia: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.urls_crawl or self.pdfs or self.flux or self.liens_youtube or self.liens_wikipedia)

    def resume(self) -> str:
        return (f"{len(self.urls_crawl)} site(s), {len(self.pdfs)} PDF, {len(self.flux)} flux RSS, "
                f"{len(self.liens_youtube)} lien(s) YouTube, {len(self.liens_wikipedia)} article(s) Wikipédia")


def selection(sources: list[SourceUtilisateur], inclure_inaccessibles: bool = False) -> Selection:
    sel = Selection()
    for s in sources:
        if s.etat == "inaccessible" and not inclure_inaccessibles:
            continue
        if s.type == "site":
            sel.urls_crawl.append(s.url)
            sel.perimetres[s.url] = {"perimetre": s.perimetre, "motif": s.motif}
        elif s.type == "pdf":                    # le navigateur ne lit pas un PDF : sources/documents.py
            sel.pdfs.append(s.url)
        elif s.type == "rss":
            sel.flux.append({"nom": s.nom or s.domaine, "url": s.url, "langue": None, "origine": "utilisateur"})
        elif s.type.startswith("youtube"):
            sel.liens_youtube.append(s.url)
        elif s.type == "wikipedia":
            sel.liens_wikipedia.append(s.url)
    return sel


def _liste(valeur: str) -> list[str]:
    return [m.strip() for m in (valeur or "").split(",") if m.strip()]


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="python -m sources.bibliotheque", description="Bibliothèque de sources")
    p.add_argument("--fichier", default=CHEMIN_PAR_DEFAUT, help="Fichier JSON de la bibliothèque")
    sous = p.add_subparsers(dest="commande", required=True)
    a = sous.add_parser("ajouter", help="Ajouter des liens")
    a.add_argument("liens", nargs="*", help="Liens (ou --depuis un fichier, un lien par ligne)")
    a.add_argument("--depuis", help="Fichier texte ou CSV : un lien par ligne (première colonne)")
    a.add_argument("--etiquettes", type=_liste, default=[])
    a.add_argument("--perimetre", choices=PERIMETRES, default="site")
    a.add_argument("--motif", default="")
    a.add_argument("--type", choices=TYPES, help="Forcer le type au lieu de le reconnaître")
    a.add_argument("--sans-test", action="store_true")
    l = sous.add_parser("lister", help="Lister les sources")
    l.add_argument("--etiquettes", type=_liste, default=[])
    t = sous.add_parser("tester", help="Retester l'accès aux sources")
    t.add_argument("--etiquettes", type=_liste, default=[])
    r = sous.add_parser("retirer", help="Retirer des liens")
    r.add_argument("liens", nargs="+")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s | %(message)s")

    biblio = Bibliotheque(args.fichier)
    if args.commande == "ajouter":
        liens = list(args.liens)
        if args.depuis:
            for ligne in Path(args.depuis).read_text(encoding="utf-8").splitlines():
                premier = ligne.split(",")[0].split(";")[0].strip()
                if premier and not premier.startswith("#") and "." in premier:
                    liens.append(premier)
        if not liens:
            p.error("aucun lien à ajouter")
        try:
            traitees, erreurs = biblio.ajouter(liens, args.etiquettes, args.perimetre, args.motif, args.type,
                                               avec_test=not args.sans_test)
        except ValueError as e:
            p.error(str(e))
        biblio.enregistrer()
        for s in traitees:
            print(f"  [{NOMS_TYPES[s.type]:<17}] {s.url}  {s.etat} ({s.message})  {', '.join(s.etiquettes)}")
        for e in erreurs:
            print(f"  ! {e}")
    elif args.commande == "tester":
        for s in biblio.lister(args.etiquettes):
            tester(s)
            print(f"  [{NOMS_TYPES[s.type]:<17}] {s.url}  {s.etat} ({s.message})")
        biblio.enregistrer()
    elif args.commande == "retirer":
        for lien in args.liens:
            print(f"  {'retiré' if biblio.retirer(lien) else 'absent'} : {lien}")
        biblio.enregistrer()
    else:
        sources = biblio.lister(args.etiquettes)
        for s in sources:
            per = s.perimetre + (f" {s.motif}" if s.motif else "") if s.type == "site" else ""
            print(f"  [{NOMS_TYPES[s.type]:<17}] {s.url}  {s.etat}  {per}  {', '.join(s.etiquettes)}")
        print(f"{len(sources)} source(s) ; étiquettes : {', '.join(biblio.etiquettes()) or 'aucune'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
