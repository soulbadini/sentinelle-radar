"""
nettoyage.py
============
Nettoyage du Markdown, après le crawl et avant le score de pertinence.

extractor.py retire déjà les balises <nav>, <footer>, etc. page par page. Beaucoup de sites
font pourtant leurs menus avec de simples <div> : ici, on compare les pages d'un même site,
et ce qui revient au début ou à la fin de chacune est un menu ou un pied de page.

Prudence : un tableau est gardé ou retiré en entier, une ligne qui contient un prix ou une
disponibilité n'est jamais retirée comme menu, et une page presque vidée est restaurée.
Les adresses e-mail et les téléphones sont masqués (aucune donnée personnelle conservée).
"""
from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from typing import List, Sequence

from radar.config import PageScrapee
from radar.traitement.notions import sans_accents

log = logging.getLogger(__name__)

PAGES_MIN = 3                # sous ce nombre de pages par site, la répétition ne prouve rien
PART_REPETEE = 0.5           # ligne « du site » : présente sur la moitié des pages
SUITE_BORD = 2               # lignes répétées de suite, au début ou à la fin de la page
SUITE_MILIEU = 8             # ... ou au milieu (mega-menu, bloc d'aide)
MOTS_MILIEU = 40
AVANT_UTILE = 2              # lignes gardées avant un prix : le nom du produit
MENU_MIN = 5                 # page isolée : nb de lignes courtes de suite qui font un menu
MOTS_BLOC_DOUBLE = 8         # bloc répété dans la même page (version mobile + version bureau)

# Longueurs bornées : un texte piégé ne peut pas bloquer le traitement.
_EMAIL = re.compile(r"(?<![\w.+\-])[\w.+\-]{1,64}@[\w\-]{1,63}(?:\.[\w\-]{1,63})+")
_TELEPHONE = re.compile(r"(?<![\w+])\+\d{1,3}(?:[ .\-]?\(?\d\)?){8,12}(?!\w)"       # +212 6 12 34 56 78
                        r"|(?<![\w.,])0[1-9](?:[ .\-]\d{2}){4}(?!\w)"              # 06 12 34 56 78
                        r"|(?<![\w.,])0[5-7]\d{8}(?!\w)")                          # 0612345678

_UTILE = re.compile(r"\d[\d\s.,]*\s*(?:dhs?|mad|eur|usd|gbp|fcfa|€|\$|£|%)(?!\w)|(?:[€$£]|\b(?:mad|eur|usd|dh))\s*\d|"
                    r"\bstock\b|disponib|availab|rupture|epuise|sold out", re.I)
# Phrases de service, sans intérêt même sur une page isolée (comparées sans accents).
_SERVICE = re.compile(
    r"mentions legales|politique de (?:confidentialite|cookies)|conditions generales|gerer (?:mes|les) cookies|"
    r"accepter (?:les|tous les) cookies|tous droits reserves|plan du site|suivez[- ]nous|partager (?:sur|cet)|"
    r"s'inscrire a la newsletter|abonnez[- ]vous a (?:notre|la) newsletter|"
    r"privacy policy|terms (?:of|and) (?:use|service|conditions)|cookie (?:policy|settings)|all rights reserved|"
    r"follow us|share (?:on|this)|subscribe to our newsletter|site ?map|^©", re.I)
MOTS_SERVICE_MAX = 12        # au-delà, c'est un vrai texte qui parle de ces sujets


def masquer_contacts(texte: str) -> str:
    return _TELEPHONE.sub("[téléphone]", _EMAIL.sub("[email]", texte))


def _cle(ligne: str) -> str:
    """Ligne comparable d'une page à l'autre : sans puce, casse, accents ni ponctuation."""
    return " ".join(re.findall(r"[^\W_]+", sans_accents(ligne.lower())))


def _est_tableau(ligne: str) -> bool:
    return ligne.lstrip().startswith("|")


def _unites(markdown: str) -> List[str]:
    """Lignes du texte ; un tableau entier compte pour une seule unité."""
    unites: List[str] = []
    for ligne in markdown.splitlines():
        if _est_tableau(ligne) and unites and _est_tableau(unites[-1]):
            unites[-1] += "\n" + ligne
        else:
            unites.append(ligne)
    return unites


def _suites(lignes: List[int], repetee) -> List[List[int]]:
    """Groupes de lignes répétées qui se suivent."""
    suites, courante = [], []
    for i in lignes:
        if repetee(i):
            courante.append(i)
        elif courante:
            suites.append(courante)
            courante = []
    return suites + [courante] if courante else suites


def _retirer_repetitions(unites: List[str], repetees: set) -> set:
    """Indices des menus, pieds de page et blocs communs à tout le site."""
    cles = [_cle(u) for u in unites]
    pleines = [i for i, c in enumerate(cles) if c]
    a_retirer = set()
    for suite in _suites(pleines, lambda i: cles[i] in repetees):
        au_bord = suite[0] == pleines[0] or suite[-1] == pleines[-1]
        nb_mots = sum(len(cles[i].split()) for i in suite)
        if (au_bord and len(suite) >= SUITE_BORD) or len(suite) >= SUITE_MILIEU or nb_mots >= MOTS_MILIEU:
            utiles = [k for k, i in enumerate(suite) if _UTILE.search(unites[i])]
            proteges = {suite[j] for k in utiles for j in range(max(0, k - AVANT_UTILE), k + 1)}
            a_retirer.update(i for i in suite if i not in proteges)
    return a_retirer


def _est_lien_court(ligne: str) -> bool:
    return (len(ligne.split()) <= 5 and not ligne.startswith("#") and not _est_tableau(ligne)
            and not re.search(r"[.!?:;]$|\d", ligne))


def _retirer_bords(unites: List[str]) -> set:
    """Page isolée : phrases de service, puis longue liste de liens courts avant le titre ou en fin de page."""
    a_retirer = {i for i, u in enumerate(unites)
                 if len(u.split()) <= MOTS_SERVICE_MAX and _SERVICE.search(sans_accents(u).lstrip("-*# "))
                 and not _UTILE.search(u)}
    pleines = [i for i, u in enumerate(unites) if u.strip()]
    if any(unites[i].startswith("# ") for i in pleines):
        debut = []
        for i in pleines:
            if not (_est_lien_court(unites[i]) and not _UTILE.search(unites[i])):
                break
            debut.append(i)
        if len(debut) >= MENU_MIN:
            a_retirer.update(debut)
    fin = []
    for i in reversed(pleines):
        if i not in a_retirer and not (_est_lien_court(unites[i]) and not _UTILE.search(unites[i])):
            break
        fin.append(i)
    # En fin de page, une liste de mots courts peut être utile (marques, options) : il faut aussi un lien de service.
    if len(fin) >= MENU_MIN and any(i in a_retirer for i in fin):
        a_retirer.update(fin)
    return a_retirer


def _retirer_doubles(unites: List[str]) -> set:
    """Même bloc écrit deux fois dans la page : seule la première version reste."""
    vus, a_retirer = set(), set()
    for i, u in enumerate(unites):
        c = _cle(u)
        if len(c.split()) >= MOTS_BLOC_DOUBLE:
            if c in vus:
                a_retirer.add(i)
            vus.add(c)
    return a_retirer


def _assembler(unites: List[str], a_retirer: set) -> str:
    gardees = [u for i, u in enumerate(unites) if i not in a_retirer]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(gardees)).strip()


def nettoyer_pages(pages: Sequence[PageScrapee]) -> int:
    """Nettoie `titre` et `contenu_markdown` en place. Retourne le nombre de mots retirés."""
    par_site = defaultdict(list)
    for p in pages:
        if p.contenu_markdown and not p.bloque:
            par_site[p.domaine].append(p)

    retires = 0
    for site in par_site.values():
        textes = [_unites(p.contenu_markdown) for p in site]
        # Une même page servie à plusieurs adresses ne doit pas faire passer son texte pour un menu.
        distincts = {tuple(c for c in map(_cle, t) if c) for t in textes}
        presence = Counter(c for t in distincts for c in set(t))
        repetees = {c for c, n in presence.items() if n >= max(PAGES_MIN, PART_REPETEE * len(distincts))}
        for p, unites in zip(site, textes):
            a_retirer = _retirer_repetitions(unites, repetees)
            reste = [u if i not in a_retirer else "" for i, u in enumerate(unites)]
            a_retirer |= _retirer_bords(reste) | _retirer_doubles(reste)
            propre = _assembler(unites, a_retirer)
            avant, apres = len(p.contenu_markdown.split()), len(propre.split())
            if apres < 0.1 * avant:                 # presque tout serait retiré : on se trompe sûrement
                propre, apres = p.contenu_markdown, avant
            p.contenu_markdown = masquer_contacts(propre)
            p.titre = masquer_contacts(p.titre)
            retires += avant - apres
    log.info("Nettoyage : %d mot(s) de menus, pieds de page et répétitions retirés", retires)
    return retires
