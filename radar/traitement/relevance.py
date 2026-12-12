"""
relevance.py
============
Analyse de pertinence 100 % locale (aucune API payante) :

1. Normalisation du texte (minuscules, suppression des accents, stopwords,
   racinisation Snowball FR/EN).
2. Score des liens pendant le crawl (texte d'ancre + URL vs mots-clés/objectif).
3. Détection des mots-clés présents dans une page (+ nombre d'occurrences).
4. Score BM25 de chaque page par rapport à l'objectif + mots-clés.
5. (Optionnel) Évaluation sémantique par un LLM local via Ollama.

Formule du score final `score_pertinence_objectif` (0 → 100) :

    local = 100 × (0.7 × BM25_normalisé + 0.3 × couverture_mots_clés)
    si Ollama actif : score = 0.5 × local + 0.5 × score_llm
    sinon           : score = local

* BM25_normalisé : score BM25 de la page / meilleur score BM25 de la session.
* couverture     : nb de mots-clés trouvés / nb de mots-clés demandés.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from typing import Dict, Iterable, List, Optional, Sequence

import requests
import snowballstemmer
from rank_bm25 import BM25Plus

from radar.config import OllamaConfig, PageScrapee

log = logging.getLogger(__name__)

STOPWORDS = {
    "fr": set("""
        a au aux avec ce ces cet cette dans de des du elle en et eux il ils je la le les
        leur leurs lui ma mais me meme mes moi mon ne nos notre nous on ou par pas pour
        qu que qui sa se ses son sur ta te tes toi ton tu un une vos votre vous c d j l
        m n s t y est sont etre avoir ai as avons avez ont etait fait faire plus moins
        tres tout tous toute toutes trouver chercher information informations quel quels
        quelle quelles comment ainsi aussi donc car si sans sous entre vers chez
    """.split()),
    "en": set("""
        a an the and or of to in on for with by from at as is are was were be been being
        this that these those it its into about over under find search information how
        what which who whom do does did not no yes can could should would will your our
    """.split()),
}


# --------------------------------------------------------------------------- #
# Normalisation
# --------------------------------------------------------------------------- #
def sans_accents(texte: str) -> str:
    texte = unicodedata.normalize("NFKD", texte)
    return "".join(c for c in texte if not unicodedata.combining(c))


class Normaliseur:
    """Tokenisation + stopwords + racinisation (Snowball)."""

    def __init__(self, langue: str = "fr"):
        self.langue = langue if langue in STOPWORDS else "fr"
        nom = "french" if self.langue == "fr" else "english"
        self._stemmer = snowballstemmer.stemmer(nom)
        self._stop = STOPWORDS[self.langue]

    def tokens(self, texte: str) -> List[str]:
        mots = re.findall(r"[a-z0-9]+", sans_accents(texte.lower()))
        mots = [m for m in mots if len(m) > 1 and m not in self._stop]
        return self._stemmer.stemWords(mots)


def decouper_en_blocs(texte: str, taille: int = 180) -> List[str]:
    """Découpe un document en blocs d'environ `taille` mots (pour BM25)."""
    mots = texte.split()
    if not mots:
        return []
    return [" ".join(mots[i:i + taille]) for i in range(0, len(mots), taille)]


# --------------------------------------------------------------------------- #
# Scoreur
# --------------------------------------------------------------------------- #
class ScoreurPertinence:
    def __init__(self, objectif: str, mots_cles: Sequence[str], langue: str = "fr",
                 ollama: Optional[OllamaConfig] = None):
        self.objectif = objectif
        self.mots_cles = [m.strip() for m in mots_cles if m.strip()]
        self.norm = Normaliseur(langue)
        self.ollama = ollama or OllamaConfig()

        # Requête BM25 = objectif + mots-clés (les mots-clés comptent double).
        self.termes_objectif = self.norm.tokens(objectif)
        self.termes_mots_cles = [t for m in self.mots_cles for t in self.norm.tokens(m)]
        self.requete = self.termes_objectif + self.termes_mots_cles * 2

        # Regex de détection des mots-clés : insensible casse/accents, pluriel toléré.
        self._regex_mots_cles = {
            m: re.compile(r"(?<![a-z0-9])" + re.escape(sans_accents(m.lower()))
                          + r"(?:s|x|es)?(?![a-z0-9])")
            for m in self.mots_cles
        }

    # ---------------- crawl : priorisation des liens ---------------- #
    def jetons_lien(self, url: str, texte_ancre: str) -> set:
        """Jetons normalisés d'un lien : texte d'ancre + chemin de l'URL découpé."""
        chemin = re.sub(r"[/\-_.?=&]+", " ", url.split("://", 1)[-1].split("/", 1)[-1])
        return set(self.norm.tokens(f"{texte_ancre} {chemin}"))

    def score_lien(self, url: str, texte_ancre: str, ignorer: frozenset = frozenset()) -> float:
        """
        Pertinence d'un lien interne. Mot-clé trouvé = +2, terme de l'objectif = +1.
        Le chemin de l'URL est découpé ("/nos-tarifs/pro" -> "nos tarifs pro").
        `ignorer` : jetons trop fréquents sur la page (ex : "/books/" dans toutes
        les URLs d'une librairie) qui ne permettent pas de distinguer les liens.
        """
        jetons = self.jetons_lien(url, texte_ancre) - ignorer
        if not jetons:
            return 0.0
        score = 2.0 * len(set(self.termes_mots_cles) & jetons)
        score += 1.0 * len(set(self.termes_objectif) & jetons)
        return score

    # ---------------- détection des mots-clés ---------------- #
    def compter_mots_cles(self, texte: str) -> Dict[str, int]:
        cible = sans_accents(texte.lower())
        resultat = {}
        for mot, regex in self._regex_mots_cles.items():
            n = len(regex.findall(cible))
            if n:
                resultat[mot] = n
        return resultat

    # ---------------- scoring global ---------------- #
    def scorer(self, pages: List[PageScrapee]) -> List[PageScrapee]:
        """Enrichit toutes les pages (mots-clés, BM25, LLM, score final)."""
        valides = [p for p in pages if p.contenu_markdown and not p.bloque]

        for p in pages:
            p.nb_mots = len(p.contenu_markdown.split())
            p.hash_contenu = hashlib.sha256(p.contenu_markdown.encode("utf-8")).hexdigest()
            p.occurrences = self.compter_mots_cles(f"{p.titre}\n{p.contenu_markdown}")
            p.mots_cles_trouves = sorted(p.occurrences, key=p.occurrences.get, reverse=True)

        # Corpus BM25 = tous les blocs de toutes les pages ; une page vaut son
        # meilleur bloc (une section "Tarifs" dans une longue page doit ressortir).
        blocs, proprietaires = [], []
        for idx, p in enumerate(valides):
            for bloc in decouper_en_blocs(f"{p.titre}. {p.titre}. {p.contenu_markdown}"):
                blocs.append(self.norm.tokens(bloc))
                proprietaires.append(idx)

        if blocs and self.requete and any(blocs):
            # BM25+ : IDF toujours positif, même avec 1 seule page (BM25 Okapi donne alors 0).
            # On retire la constante "delta" de BM25+ pour qu'un bloc sans aucun terme vaille 0.
            bm25 = BM25Plus([b if b else ["_vide_"] for b in blocs])
            base = bm25.delta * sum(bm25.idf.get(t, 0.0) for t in self.requete)
            scores = [s - base for s in bm25.get_scores(self.requete)]
            for idx, s in zip(proprietaires, scores):
                valides[idx].score_bm25 = max(valides[idx].score_bm25, float(s))

        max_bm25 = max((p.score_bm25 for p in valides), default=0.0)
        for p in valides:
            bm25_norm = p.score_bm25 / max_bm25 if max_bm25 > 0 else 0.0
            couverture = (len(p.mots_cles_trouves) / len(self.mots_cles)) if self.mots_cles else 0.0
            local = 100.0 * (0.7 * bm25_norm + 0.3 * couverture)

            if self.ollama.actif:
                p.score_llm = self._score_ollama(p)
            if p.score_llm is not None:
                p.score_pertinence_objectif = round(0.5 * local + 0.5 * p.score_llm, 2)
            else:
                p.score_pertinence_objectif = round(local, 2)
            p.score_bm25 = round(p.score_bm25, 4)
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
