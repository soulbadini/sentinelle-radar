"""
pdf.py
======
PDF trouvés pendant le crawl (« Rapport annuel 2025 (PDF) » sur le site d'un ministère).

Fonction OPTIONNELLE, désactivée par défaut : `--pdf-site` (ou PDF_SITE dans .env).

1. repérer les liens PDF des pages visitées, y compris sans « .pdf » dans l'adresse (/file/249410/) ;
2. choisir les plus proches du sujet (texte du lien, texte autour, nom du fichier) ;
3. les faire lire par sources/documents.py (téléchargement poli, masquage des contacts) ;
4. garder dans chaque PDF les pages qui parlent du sujet, où qu'elles soient : pas seulement les premières.

La suite est commune à toutes les pages : stockage, tableau rempli par l'IA, RAG.
"""
from __future__ import annotations

import logging
import math
import re
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Dict, List, Optional
from urllib.parse import urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup

from radar.crawler.extractor import domaine_de
from radar.traitement.relevance import Bloc, ScoreurPertinence

log = logging.getLogger(__name__)

MOTEUR_PDF = "document-pdf"        # même valeur que sources.documents.MOTEUR
TOUS = -1                          # tous les PDF trouvés (dans la limite de PLAFOND_PDF)
PLAFOND_PDF = 200                  # garde-fou par site, même avec « tous »
PAGES_PAR_PDF = 30                 # pages gardées par PDF, les plus proches du sujet
LECTURE_MAX = 500                  # pages parcourues par PDF pour trouver les bonnes (sur le PC, sans IA)
CONTEXTE_MAX = 300                 # caractères lus autour d'un lien « Télécharger »
CARACTERES_PAR_APPEL = 38_000      # l'extraction coupe à 40 000 : un long PDF est envoyé en plusieurs parties

RE_FICHIER = re.compile(r"/(?:files?|attachments?|downloads?|telecharger|telechargements?)/\d+/?$", re.I)
RE_PAGE = re.compile(r"(?m)^(?=## Page \d+\s*$)")


# --------------------------------------------------------------------------- #
# Repérer et choisir les PDF d'un site
# --------------------------------------------------------------------------- #
def est_lien_pdf(url: str) -> bool:
    """Adresse d'un PDF, ou d'un fichier sans extension (le contenu est vérifié au téléchargement)."""
    p = urlparse(url)
    return (p.path.lower().endswith(".pdf") or p.query.lower().endswith(".pdf")
            or bool(RE_FICHIER.search(p.path)))


@dataclass
class LienPdf:
    url: str
    texte: str                     # texte du lien et texte autour (« Télécharger » seul ne dit rien)
    score: float = 0.0
    page_pertinente: bool = False


def _contexte(a) -> str:
    """Texte du plus grand bloc court autour du lien (ligne de tableau, élément de liste), sans aller
    jusqu'au bloc qui contient aussi d'autres fichiers : leur texte ne concerne pas ce lien."""
    texte = a.get_text(" ", strip=True) or a.get("title", "")
    for parent in a.parents:
        t = parent.get_text(" ", strip=True)
        if len(t) > CONTEXTE_MAX or any(b["href"] != a["href"] and est_lien_pdf(b["href"])
                                        for b in parent.find_all("a", href=True)):
            break
        texte = t or texte
    return texte


def _cle(url: str) -> str:
    """http ou https, avec ou sans « www. » ni « / » final : le même fichier."""
    p = urlparse(url)
    return f"{domaine_de(url)}{p.path.rstrip('/')}?{p.query}"


class CollectePdf:
    """PDF repérés sur un site, page après page."""

    def __init__(self, scoreur: ScoreurPertinence, domaine: str):
        self.scoreur, self.domaine = scoreur, domaine
        self.liens: Dict[str, LienPdf] = {}

    def noter(self, html: str, url_page: str, page_pertinente: bool) -> None:
        for a in BeautifulSoup(html, "lxml").find_all("a", href=True):
            url = urldefrag(urljoin(url_page, a["href"].strip()))[0]
            if not url.startswith(("http://", "https://")) or not est_lien_pdf(url):
                continue
            domaine = domaine_de(url)
            if domaine != self.domaine and not domaine.endswith("." + self.domaine):
                continue
            texte = _contexte(a)
            score = self.scoreur.score_lien(url, texte)
            connu = self.liens.setdefault(_cle(url), LienPdf(url, texte, score))
            if score > connu.score:
                connu.texte, connu.score = texte, score
            connu.page_pertinente |= page_pertinente

    def choisir(self, maximum: int, score_min: float = 1.0, autorise=lambda url: True) -> List[str]:
        """Les plus proches du sujet d'abord. Un PDF sans rapport n'est pris que s'il est sur une page
        pertinente, ou si l'on demande tous les PDF."""
        tous = maximum == TOUS
        candidats = [l for l in self.liens.values() if tous or l.score >= score_min or l.page_pertinente]
        candidats.sort(key=lambda l: -l.score)              # tri stable : ordre du site à score égal
        choisis = []
        for lien in candidats:
            if len(choisis) >= (PLAFOND_PDF if tous else maximum):
                break
            if autorise(lien.url):
                choisis.append(lien.url)
            else:
                log.info("robots.txt interdit : %s", lien.url)
        log.info("PDF du site %s : %d trouvé(s), %d choisi(s)", self.domaine, len(self.liens), len(choisis))
        return choisis


# --------------------------------------------------------------------------- #
# Lire les PDF et garder les bonnes pages
# --------------------------------------------------------------------------- #
def pages_utiles(textes: List[str], scoreur: ScoreurPertinence, maximum: Optional[int]) -> set:
    """Numéros (à partir de 0) des pages à garder : celles qui citent le plus le sujet.
    maximum=None : toutes. S'il reste de la place, on complète avec les premières pages (résumé, sommaire)."""
    pleines = [i for i, t in enumerate(textes) if t]
    if maximum is None or len(pleines) <= maximum:
        return set(pleines)

    def score(i: int) -> float:
        bloc = Bloc(textes[i])
        return sum(n.poids * math.log1p(len({p for f in n.formes for p in bloc.occurrences(f)}))
                   for n in scoreur.notions)

    return set(sorted(pleines, key=lambda i: (-score(i), i))[:maximum])


@contextmanager
def _lecture_longue(documents):
    """sources.documents s'arrête aux 30 premières pages : ici, on choisit après avoir tout parcouru."""
    avant = documents.MAX_PAGES
    documents.MAX_PAGES = max(avant, LECTURE_MAX)
    try:
        yield
    finally:
        documents.MAX_PAGES = avant


def lire_pdf_du_site(urls: List[str], scoreur: ScoreurPertinence, pages_max: Optional[int] = PAGES_PAR_PDF,
                     client=None) -> list:
    """Télécharge et lit les PDF ; une PageScrapee par document, numéros de page conservés."""
    if not urls:
        return []
    from sources import documents

    pages = []
    with _lecture_longue(documents):
        if client is None:
            from sources.http import ClientPoli
            client = ClientPoli(delai_min=1.0, reprises=1)
        for i, url in enumerate(urls, 1):                    # un par un : un long PDF ne reste pas en mémoire
            res = documents.collecter([url], client=client)
            for erreur in res.erreurs:
                log.warning("[PDF %d/%d] %s", i, len(urls), erreur)
            for doc in res.documents:
                gardees = pages_utiles(doc.pages, scoreur, pages_max)
                doc.pages = [t if n in gardees else "" for n, t in enumerate(doc.pages)]
                log.info("[PDF %d/%d] %s : %d page(s) gardée(s) sur %d", i, len(urls), doc.nom,
                         len(gardees), doc.nb_pages_total)
            for page in documents.vers_pages(res):
                page.domaine = domaine_de(url)               # même nom de site que les pages web
                pages.append(page)
    return pages


# --------------------------------------------------------------------------- #
# Extraction du tableau : un long PDF en plusieurs parties
# --------------------------------------------------------------------------- #
def parties(page, taille: int = CARACTERES_PAR_APPEL) -> List[str]:
    """Texte envoyé à l'IA : une page web en une fois, un long PDF coupé entre deux de ses pages."""
    texte = page.contenu_markdown
    if page.moteur != MOTEUR_PDF or len(texte) <= taille:
        return [texte]
    blocs, courant = [], ""
    for morceau in RE_PAGE.split(texte):
        if courant and len(courant) + len(morceau) > taille:
            blocs.append(courant)
            courant = ""
        courant += morceau
    return blocs + [courant] if courant.strip() else blocs


def appels_extraction(pages: list, maximum: int) -> list:
    """[(page, texte)] : la première partie de chaque page, puis les suivantes, sans dépasser `maximum`
    appels à l'IA (le quota reste celui de --max-pages-ia)."""
    decoupes = [(p, parties(p)) for p in pages]
    rangs = max((len(t) for _, t in decoupes), default=0)
    appels = [(p, t[r]) for r in range(rangs) for p, t in decoupes if r < len(t)]
    if len(appels) > maximum:
        log.warning("Extraction : %d partie(s) de PDF non envoyée(s) à l'IA (augmenter --max-pages-ia)",
                    len(appels) - maximum)
    return appels[:maximum]


# --------------------------------------------------------------------------- #
# Options
# --------------------------------------------------------------------------- #
def nombre_ou_tous(valeur: str) -> int:
    """« 5 » -> 5 ; « tous » ou « toutes » -> TOUS."""
    v = str(valeur).strip().lower()
    if v in ("tous", "toutes", "tout"):
        return TOUS
    n = int(v)                     # ValueError : message d'erreur habituel d'argparse
    if n < 0:
        raise ValueError(valeur)
    return n
