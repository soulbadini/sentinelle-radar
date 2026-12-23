"""
extractor.py
============
Transformation du HTML brut en données exploitables :

* extraction du titre ;
* extraction des liens internes (avec leur texte d'ancre, pour le crawl ciblé) ;
* suppression du "bruit" (menus, pieds de page, bannières cookies, scripts...) ;
* conversion du contenu principal en Markdown propre et normalisé.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Tuple
from urllib.parse import parse_qsl, urldefrag, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup, Comment
from markdownify import markdownify

from radar.config import EXTENSIONS_IGNOREES, PARAMS_TRACKING

# Balises toujours supprimées avant conversion.
BALISES_BRUIT = [
    "script", "style", "noscript", "svg", "canvas", "iframe", "template",
    "form", "button", "input", "select", "textarea", "nav", "footer", "aside",
    "link", "meta", "object", "embed", "video", "audio", "picture", "img",
]

# Classes / id typiques des éléments parasites.
RE_CLASSES_BRUIT = re.compile(
    r"(cookie|consent|gdpr|rgpd|didomi|onetrust|tarteaucitron|newsletter|popup|"
    r"social|share|partage|breadcrumb|fil-ariane|advert|publicite|sidebar|"
    r"skip-link|visually-hidden|sr-only|navbar|menu-mobile|mega-menu)",
    re.IGNORECASE,
)


@dataclass
class Lien:
    url: str
    texte: str
    dans_contenu: bool = False      # dans la zone principale (pas menu, barre latérale, pied)


# --------------------------------------------------------------------------- #
# URLs
# --------------------------------------------------------------------------- #
def normaliser_url(url: str) -> str:
    """Normalise une URL pour la déduplication (fragment, tracking, slash final)."""
    url, _ = urldefrag(url.strip())
    p = urlparse(url)
    query = urlencode(
        [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
         if k.lower() not in PARAMS_TRACKING]
    )
    chemin = p.path or "/"
    if len(chemin) > 1 and chemin.endswith("/"):
        chemin = chemin[:-1]
    return urlunparse((p.scheme.lower(), p.netloc.lower(), chemin, "", query, ""))


def domaine_de(url: str) -> str:
    """Domaine sans le préfixe 'www.'."""
    netloc = urlparse(url).netloc.lower()
    return netloc[4:] if netloc.startswith("www.") else netloc


def est_lien_interne(url: str, domaine_racine: str) -> bool:
    """Vrai si l'URL appartient au même site (sous-domaines inclus)."""
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        return False
    d = domaine_de(url)
    if not (d == domaine_racine or d.endswith("." + domaine_racine)):
        return False
    return not p.path.lower().endswith(EXTENSIONS_IGNOREES)


# --------------------------------------------------------------------------- #
# HTML -> données
# --------------------------------------------------------------------------- #
def extraire_titre(soup: BeautifulSoup) -> str:
    for sel in ('meta[property="og:title"]', 'meta[name="twitter:title"]'):
        tag = soup.select_one(sel)
        if tag and tag.get("content"):
            return tag["content"].strip()
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    h1 = soup.find("h1")
    return h1.get_text(" ", strip=True) if h1 else ""


def extraire_liens(soup: BeautifulSoup, url_base: str) -> List[Lien]:
    """Tous les liens <a href> absolus et normalisés (dédupliqués)."""
    vus, liens = set(), []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#", "data:")):
            continue
        absolue = normaliser_url(urljoin(url_base, href))
        if absolue in vus:
            continue
        vus.add(absolue)
        texte = a.get_text(" ", strip=True) or a.get("title", "") or a.get("aria-label", "")
        liens.append(Lien(url=absolue, texte=texte[:200]))
    return liens


def _nettoyer_dom(soup: BeautifulSoup) -> None:
    """Supprime le bruit du DOM (en place)."""
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    # Sites ASP.NET / SharePoint (finances.gov.ma) : toute la page est dans un <form>, à garder.
    texte_page = len(soup.get_text(" ", strip=True))
    for form in soup.find_all("form"):
        taille = len(form.get_text(" ", strip=True))
        if taille > 500 and taille > 0.5 * texte_page:
            form.unwrap()
    for balise in soup.find_all(BALISES_BRUIT):
        balise.decompose()
    # Éléments cachés ou parasites (repérés par class / id / role / aria-hidden).
    a_supprimer = []
    for el in soup.find_all(True):
        if el.attrs is None:
            continue
        attributs = " ".join(
            [" ".join(el.get("class", []) or []), el.get("id", "") or "", el.get("role", "") or ""]
        )
        style = (el.get("style") or "").replace(" ", "").lower()
        if (
            el.get("aria-hidden") == "true"
            or "display:none" in style
            or el.get("role") in ("navigation", "banner", "contentinfo", "dialog")
            or (attributs.strip() and RE_CLASSES_BRUIT.search(attributs))
        ):
            a_supprimer.append(el)
    for el in a_supprimer:
        if not getattr(el, "decomposed", False):
            el.decompose()


def _zone_principale(soup: BeautifulSoup):
    """Retourne <main>/<article>/[role=main] s'il contient assez de texte, sinon <body>."""
    for sel in ("main", "article", '[role="main"]', "#content", "#main", ".content"):
        zone = soup.select_one(sel)
        if zone and len(zone.get_text(" ", strip=True)) > 300:
            return zone
    return soup.body or soup


def nettoyer_markdown(md: str) -> str:
    """Normalisation du Markdown généré."""
    md = md.replace("\xa0", " ").replace("​", "")
    lignes, precedente = [], None
    for ligne in md.splitlines():
        ligne = re.sub(r"[ \t]+", " ", ligne).rstrip()
        # lignes composées uniquement de symboles (séparateurs, puces vides...)
        if ligne and re.fullmatch(r"[\s\-\*_|#>•·.,:;=+~]*", ligne) and not re.fullmatch(r"\|?\s*-{3,}.*", ligne):
            continue
        if ligne and ligne == precedente:          # doublons consécutifs
            continue
        lignes.append(ligne)
        precedente = ligne if ligne else precedente
    md = "\n".join(lignes)
    md = re.sub(r"\n{3,}", "\n\n", md)              # max 1 ligne vide
    md = re.sub(r"\[\s*\]\([^)]*\)", "", md)         # liens vides
    return md.strip()


def html_vers_markdown(html: str, url: str) -> Tuple[str, str, List[Lien]]:
    """
    Point d'entrée du module.

    Retourne (titre, markdown_nettoyé, liens). Les liens sont extraits AVANT le
    nettoyage, car les menus (supprimés ensuite) contiennent souvent les liens
    les plus utiles (ex : "Tarifs", "Pricing"). `Lien.dans_contenu` dit si le lien
    est aussi dans la zone principale : produits d'une liste, articles, pagination.
    """
    soup = BeautifulSoup(html, "lxml")
    titre = extraire_titre(soup)
    liens = extraire_liens(soup, url)

    _nettoyer_dom(soup)
    zone = _zone_principale(soup)
    du_contenu = {normaliser_url(urljoin(url, a["href"].strip())) for a in zone.find_all("a", href=True)}
    for lien in liens:
        lien.dans_contenu = lien.url in du_contenu
    md = markdownify(
        str(zone),
        heading_style="ATX",
        bullets="-",
        strip=["a", "img", "span"],     # on garde le texte des liens, pas les URLs
        escape_asterisks=False,
        escape_underscores=False,
    )
    return titre, nettoyer_markdown(md), liens
