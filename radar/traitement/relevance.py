"""
relevance.py
============
Choix des pages et des liens, 100 % local (aucune API payante) :

1. La demande devient des « notions » : un mot-clé, ses pluriels, ses synonymes et
   ses traductions (notions.py). Une page en anglais répond donc à un mot-clé français.
2. Score des liens pendant le crawl (texte d'ancre + URL vs notions).
3. Détection des mots-clés présents dans une page (+ nombre d'occurrences).
4. Score BM25 de chaque page, calculé sur les notions.
5. Choix des pages envoyées à l'IA, sans doublon (`choisir_pages`).
6. (Optionnel) Évaluation sémantique par un LLM local via Ollama.

Formule du score final `score_pertinence_objectif` (0 → 100) :

    local = 100 × (0.7 × BM25_normalisé + 0.3 × couverture_mots_clés)
    page avec une partie d'un mot-clé seulement (« électrique ») : local × 0.5
    page sans aucun mot-clé, même sous une autre forme : local × 0.05
    si Ollama actif : score = 0.5 × local + 0.5 × score_llm
    sinon           : score = local

* BM25_normalisé : score BM25 de la page / meilleur score BM25 de la session.
* couverture     : nb de mots-clés trouvés / nb de mots-clés demandés.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import logging
import math
import re
from collections import defaultdict
from dataclasses import replace
from itertools import zip_longest
from typing import Dict, Iterable, List, Optional, Sequence

import requests

from radar.config import OllamaConfig, PageScrapee
from radar.traitement.notions import (POIDS_MOT_PROCHE, Elargissement, Forme, Jeton, Notion, construire_notions,
                                      jeton, mots_de, mots_utiles)

log = logging.getLogger(__name__)

# BM25 : valeurs usuelles (k1 = saturation des répétitions, b = effet de la longueur du bloc).
K1, B = 1.5, 0.75
TAILLE_BLOC = 180                      # mots
ECART_MAX = 3                          # « voitures 100 % électriques » compte pour « voiture électrique »
CREDIT_DESORDRE = 0.5                  # tous les mots sont dans le bloc, mais séparés
CREDIT_PARTIEL = 0.2                   # « voiture » seul, pour « voiture électrique »
FACTEUR_SANS_MOT_CLE = 0.05
FACTEUR_MOT_CLE_PARTIEL = 0.5          # « véhicules électriques » pour « voiture électrique », sans synonyme de l'IA
PART_MAX_PARTIE_RARE = 0.5             # ... si ce mot est sur la moitié des pages au plus


def decouper_en_blocs(texte: str, taille: int = TAILLE_BLOC) -> List[str]:
    """Découpe un document en blocs d'environ `taille` mots (pour BM25)."""
    mots = texte.split()
    if not mots:
        return []
    return [" ".join(mots[i:i + taille]) for i in range(0, len(mots), taille)]


class Bloc:
    """Positions de chaque racine dans un morceau de texte."""

    def __init__(self, texte: str):
        mots = mots_de(texte)
        self.longueur = len(mots)
        self.positions: Dict[str, List[int]] = defaultdict(list)
        for i, mot in enumerate(mots):
            for racine in jeton(mot):
                self.positions[racine].append(i)

    def _positions(self, j: Jeton) -> set:
        return {p for racine in j for p in self.positions.get(racine, ())}

    def occurrences(self, forme: Forme) -> List[int]:
        """Débuts des passages où les mots de la forme se suivent (à ECART_MAX près)."""
        suites = [self._positions(j) for j in forme.jetons]
        debuts = []
        for debut in sorted(suites[0]):
            position = debut
            for suivants in suites[1:]:
                position = next((p for p in range(position + 1, position + ECART_MAX + 1) if p in suivants), None)
                if position is None:
                    break
            else:
                debuts.append(debut)
        return debuts

    def frequence(self, notion: Notion) -> tuple[float, bool]:
        """(fréquence pondérée, notion réellement présente ?). Deux formes au même endroit comptent une fois."""
        par_position: Dict[int, float] = {}
        ailleurs, presente = 0.0, False
        for f in notion.formes:
            debuts = self.occurrences(f)
            for p in debuts:
                par_position[p] = max(par_position.get(p, 0.0), f.poids)
            if not debuts and len(f.jetons) > 1:
                part = sum(1 for j in f.jetons if self._positions(j)) / len(f.jetons)
                presente = presente or part == 1
                ailleurs = max(ailleurs, f.poids * (CREDIT_DESORDRE if part == 1 else CREDIT_PARTIEL * part))
        return (sum(par_position.values()) or ailleurs), (presente or bool(par_position))


# --------------------------------------------------------------------------- #
# Scoreur
# --------------------------------------------------------------------------- #
class ScoreurPertinence:
    def __init__(self, objectif: str, mots_cles: Sequence[str], ollama: Optional[OllamaConfig] = None,
                 elargissement: Optional[Elargissement] = None, mots_presse: Sequence[str] = ()):
        self.objectif = objectif
        self.mots_cles = list(dict.fromkeys(m.strip() for m in mots_cles if m.strip()))
        self.ollama = ollama or OllamaConfig()
        self.notions = construire_notions(objectif, self.mots_cles, elargissement, mots_presse)

    # ---------------- crawl : priorisation des liens ---------------- #
    def jetons_lien(self, url: str, texte_ancre: str) -> set:
        """Jetons normalisés d'un lien : texte d'ancre + chemin de l'URL découpé."""
        chemin = re.sub(r"[/\-_.?=&]+", " ", url.split("://", 1)[-1].split("/", 1)[-1])
        return {jeton(m) for m in mots_de(f"{texte_ancre} {chemin}")}

    def score_lien(self, url: str, texte_ancre: str, ignorer: frozenset = frozenset()) -> float:
        """
        Pertinence d'un lien interne : +2 par mot d'un mot-clé trouvé, +1 par mot de l'objectif
        (un peu moins pour un synonyme). Seule la meilleure forme de chaque notion compte.
        Le chemin de l'URL est découpé ("/nos-tarifs/pro" -> "nos tarifs pro").
        `ignorer` : jetons trop fréquents sur la page (ex : "/books/" dans toutes
        les URLs d'une librairie) qui ne permettent pas de distinguer les liens.
        """
        racines = {r for j in self.jetons_lien(url, texte_ancre) - ignorer for r in j}
        return sum(n.poids * max(f.poids * sum(1 for j in f.jetons if j & racines) for f in n.formes)
                   for n in self.notions)

    # ---------------- détection des mots-clés ---------------- #
    def compter_mots_cles(self, texte: str) -> Dict[str, int]:
        """{mot-clé saisi: nb d'occurrences, toutes formes et traductions comprises}."""
        bloc = Bloc(texte)
        comptes = {n.libelle: len({p for f in n.formes for p in bloc.occurrences(f)})
                   for n in self.notions if n.mot_cle}
        return {mot: n for mot, n in comptes.items() if n}

    # ---------------- scoring global ---------------- #
    def _notions_corrigees(self, vocabulaire: set) -> List[Notion]:
        """Mot absent de toutes les pages : on ajoute le mot le plus proche (« ultrabok » -> « ultrabook »)."""
        connues = {r for m in vocabulaire for r in jeton(m)}
        corrigees = []
        for n in self.notions:
            mots = mots_utiles(n.libelle)
            proches = []
            for mot in mots:
                if len(mot) >= 5 and mot.isalpha() and not jeton(mot) & connues:
                    voisins = [v for v in vocabulaire if v[0] == mot[0] and len(v) >= 5 and v.isalpha()]
                    proches.append((difflib.get_close_matches(mot, sorted(voisins), 1, 0.85) or [mot])[0])
                else:
                    proches.append(mot)
            copie = replace(n, formes=list(n.formes))
            if proches != mots:
                log.info("Mot-clé absent des pages, mot proche recherché : %s -> %s", n.libelle, " ".join(proches))
                copie.ajouter(" ".join(proches), POIDS_MOT_PROCHE)
            corrigees.append(copie)
        return corrigees

    @staticmethod
    def _pages_avec_partie_rare(pages: List[PageScrapee], notions: List[Notion]) -> set:
        """Pages qui contiennent un mot d'un mot-clé composé, si ce mot est rare dans la collecte.

        « électrique », sur 1 page sur 10, signale l'article sur les véhicules électriques ;
        « voiture », sur toutes les pages, ne départage rien.
        """
        textes = [Bloc(f"{p.titre}\n{p.contenu_markdown}") for p in pages]
        trouvees = set()
        for n in notions:
            if not n.ouvre:
                continue
            for f in n.formes:
                if len(f.jetons) < 2:
                    continue
                for j in f.jetons:
                    avec = {i for i, t in enumerate(textes) if t._positions(j)}
                    if len(avec) <= PART_MAX_PARTIE_RARE * len(pages):
                        trouvees |= avec
        return trouvees

    def _scores_bm25(self, pages: List[PageScrapee]) -> List[tuple[float, bool]]:
        """(score du meilleur bloc, facteur de présence des mots-clés : 1, 0.5 ou 0.05) pour chaque page.

        Une page vaut son meilleur bloc : une section « Tarifs » dans une longue page doit ressortir.
        Le titre est ajouté à chaque bloc, car il dit de quoi parle toute la page.
        """
        blocs, proprietaires, vocabulaire = [], [], set()
        for i, p in enumerate(pages):
            vocabulaire.update(mots_de(f"{p.titre} {p.contenu_markdown}"))
            for morceau in decouper_en_blocs(p.contenu_markdown):
                blocs.append(Bloc(f"{p.titre}\n{morceau}"))
                proprietaires.append(i)
        if not blocs:
            return [(0.0, False)] * len(pages)

        longueur_moyenne = sum(b.longueur for b in blocs) / len(blocs) or 1.0
        scores, presence = [0.0] * len(blocs), [FACTEUR_SANS_MOT_CLE] * len(pages)
        notions = self._notions_corrigees(vocabulaire)
        for n in notions:
            frequences = [b.frequence(n) for b in blocs]
            contenant = sum(1 for tf, _ in frequences if tf)
            # Rareté de la notion (IDF), lissée : une idée rare compte plus, mais une idée présente partout
            # (« pc portable » dans le titre de chaque page d'UltraPC) compte encore.
            idf = math.log(1 + (len(blocs) + 1) / (contenant + 0.5))
            for i, (tf, presente) in enumerate(frequences):
                norme = K1 * (1 - B + B * blocs[i].longueur / longueur_moyenne)
                scores[i] += n.poids * idf * tf * (K1 + 1) / (tf + norme)
                if n.ouvre and presente:
                    presence[proprietaires[i]] = 1.0
        for i in self._pages_avec_partie_rare(pages, notions):
            presence[i] = max(presence[i], FACTEUR_MOT_CLE_PARTIEL)
        if not any(n.ouvre for n in notions):          # aucun mot-clé fourni : l'objectif suffit
            presence = [1.0] * len(pages)
        meilleurs = [0.0] * len(pages)
        for i, s in zip(proprietaires, scores):
            meilleurs[i] = max(meilleurs[i], s)
        return list(zip(meilleurs, presence))

    def scorer(self, pages: List[PageScrapee]) -> List[PageScrapee]:
        """Enrichit toutes les pages (mots-clés, BM25, LLM, score final)."""
        for p in pages:
            p.nb_mots = len(p.contenu_markdown.split())
            p.hash_contenu = hashlib.sha256(p.contenu_markdown.encode("utf-8")).hexdigest()
            p.occurrences = self.compter_mots_cles(f"{p.titre}\n{p.contenu_markdown}")
            p.mots_cles_trouves = sorted(p.occurrences, key=p.occurrences.get, reverse=True)

        valides = [p for p in pages if p.contenu_markdown and not p.bloque]
        resultats = self._scores_bm25(valides)
        max_bm25 = max((s for s, _ in resultats), default=0.0)
        for p, (score, facteur) in zip(valides, resultats):
            bm25_norm = score / max_bm25 if max_bm25 > 0 else 0.0
            couverture = (len(p.mots_cles_trouves) / len(self.mots_cles)) if self.mots_cles else 0.0
            local = 100.0 * (0.7 * bm25_norm + 0.3 * couverture)
            local *= facteur

            if self.ollama.actif:
                p.score_llm = self._score_ollama(p)
            if p.score_llm is not None:
                p.score_pertinence_objectif = round(0.5 * local + 0.5 * p.score_llm, 2)
            else:
                p.score_pertinence_objectif = round(local, 2)
            p.score_bm25 = round(score, 4)
        return pages

    # ---------------- LLM local (optionnel) ---------------- #
    def _score_ollama(self, page: PageScrapee) -> Optional[float]:
        """Demande à un LLM local (Ollama) une note de pertinence 0-100."""
        prompt = (
            "Tu es un analyste. Évalue à quel point le contenu d'une page web répond à "
            "l'objectif de recherche suivant.\n"
            f"OBJECTIF : {self.objectif}\n"
            f"MOTS-CLÉS : {', '.join(self.mots_cles)}\n\n"
            f"TITRE : {page.titre}\nCONTENU (Markdown, tronqué) :\n"
            f"{page.contenu_markdown[: self.ollama.max_caracteres]}\n\n"
            'Réponds UNIQUEMENT en JSON : {"score": <entier 0-100>, "justification": "<1 phrase>"}'
        )
        try:
            r = requests.post(
                f"{self.ollama.url.rstrip('/')}/api/generate",
                json={"model": self.ollama.modele, "prompt": prompt, "stream": False,
                      "format": "json", "options": {"temperature": 0}},
                timeout=self.ollama.timeout_s,
            )
            r.raise_for_status()
            donnees = json.loads(r.json().get("response", "{}"))
            score = float(donnees.get("score"))
            log.debug("Ollama %s -> %s (%s)", page.url_source, score, donnees.get("justification"))
            return max(0.0, min(100.0, score))
        except Exception as exc:  # LLM indisponible : on garde le score local
            log.warning("Ollama indisponible pour %s : %s", page.url_source, exc)
            return None


def verifier_ollama(cfg: OllamaConfig) -> bool:
    """Vérifie que le serveur Ollama répond et que le modèle est installé."""
    try:
        r = requests.get(f"{cfg.url.rstrip('/')}/api/tags", timeout=5)
        r.raise_for_status()
        modeles: Iterable[str] = (m.get("name", "") for m in r.json().get("models", []))
        if not any(m == cfg.modele or m.split(":")[0] == cfg.modele for m in modeles):
            log.warning("Modèle '%s' absent d'Ollama (faire : ollama pull %s)", cfg.modele, cfg.modele)
            return False
        return True
    except Exception as exc:
        log.warning("Serveur Ollama injoignable (%s) : %s", cfg.url, exc)
        return False


def choisir_pages(pages: Sequence[PageScrapee], score_min: float, maximum: int,
                  urls_fournies: bool = False) -> List[PageScrapee]:
    """Pages à envoyer à l'IA : les plus pertinentes, sans page au contenu identique (quota économisé).

    Deux pages qui ont les mêmes lignes dans un autre ordre (liste triée par prix croissant, puis décroissant)
    comptent comme identiques.

    Les places sont partagées entre les sites, à tour de rôle : un site très bavard sur les mots-clés
    (arXiv, presse) ne prend plus toutes les places des pages de prix des autres sites.
    `urls_fournies` : les adresses de départ données par l'utilisateur (profondeur 0) sont gardées même sous
    `score_min`. Une page de tarifs peut ne contenir aucun mot-clé (« EV3 à partir de 420 000 DH »).
    """
    par_site, contenus = {}, set()
    for p in sorted(pages, key=lambda p: p.score_pertinence_objectif, reverse=True):
        if not p.contenu_markdown or p.bloque:
            continue
        if p.score_pertinence_objectif < score_min and not (urls_fournies and p.profondeur == 0):
            continue
        contenu = tuple(sorted({" ".join(mots_de(l)) for l in p.contenu_markdown.splitlines()} - {""}))
        if contenu not in contenus:
            contenus.add(contenu)
            par_site.setdefault(p.domaine, []).append(p)
    # 1re page de chaque site, puis 2e de chaque site... ; les sites les mieux notés d'abord
    tours = zip_longest(*par_site.values())
    return [p for tour in tours for p in tour if p is not None][:maximum]
