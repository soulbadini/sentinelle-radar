"""Recherche de passages pour le RAG : retrouver, dans le texte des pages d'une étude, ce qui répond à une demande.

Trois modes (réglage RAG_RECHERCHE dans .env) :
- bm25    : recherche par les mots (BM25, racines françaises et anglaises du module de Layla), sans appel externe ;
- faiss   : recherche par le sens : passages transformés en vecteurs par Gemini (embeddings), index FAISS ;
- hybride : les deux, classements fusionnés (Reciprocal Rank Fusion). Mode par défaut.

Si FAISS, la clé Gemini ou le quota manquent, la recherche se rabat sur BM25 et le dit : une demande n'échoue
jamais à cause de la recherche par le sens.

Les vecteurs sont calculés une fois par étude (à la fin de la collecte, ou au premier besoin) et gardés dans
data/rag/session_N/ : index.faiss + passages.json. Seuls les passages des pages les plus pertinentes sont
vectorisés (RAG_MAX_PASSAGES), pour tenir dans le quota gratuit de Gemini ; BM25 couvre toutes les pages.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

MODES = ("bm25", "faiss", "hybride")
TAILLE_PASSAGE = 150         # mots
CHEVAUCHEMENT = 30           # mots repris du passage précédent (une idée coupée en deux reste trouvable)
K1, B = 1.5, 0.75            # BM25, mêmes valeurs que radar/traitement/relevance.py
RRF_K = 60                   # fusion des classements : 1 / (60 + rang)
MAX_PAR_PAGE = 2             # passages d'une même page dans une réponse (variété des sources) ; les adresses
                             # qui ne diffèrent que par ?order=, ?page=… comptent comme une seule page
SEUIL_QUASI_DOUBLON = 0.6    # part de mots communs au-delà de laquelle deux passages disent la même chose
DOSSIER_RAG = Path("data/rag")


def reglages() -> dict:
    return {"mode": os.environ.get("RAG_RECHERCHE", "hybride").strip().lower() or "hybride",
            "modele": os.environ.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001").strip(),
            "dimension": int(os.environ.get("RAG_DIMENSION", "768")),
            "max_passages": int(os.environ.get("RAG_MAX_PASSAGES", "200")),
            "tpm": int(os.environ.get("RAG_TPM", "20000")),
            "par_lot": int(os.environ.get("RAG_PAR_LOT", "20"))}


# --------------------------------------------------------------------------- passages
@dataclass
class Passage:
    cle: str            # « page_id:position », stable d'une exécution à l'autre
    page_id: int
    titre: str
    url: str
    domaine: str
    score_page: float   # pertinence de la page pour l'objectif de l'étude
    texte: str
    score: float = 0.0  # pertinence pour la demande (rempli par la recherche)


def decouper(texte: str, taille: int = TAILLE_PASSAGE, chevauchement: int = CHEVAUCHEMENT) -> list[str]:
    mots = (texte or "").split()
    if not mots:
        return []
    pas = max(1, taille - chevauchement)
    return [" ".join(mots[i:i + taille]) for i in range(0, max(1, len(mots) - chevauchement), pas)]


def _adresse(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", (url or "").strip().lower()).rstrip("/")


def page_de_base(url: str) -> str:
    """Adresse sans paramètres : ultrapc.ma/15-pc-gamer?page=3 et ?order=… sont la même page. Seule exception :
    « rapport.pdf#page=12 » garde sa page, pour qu'un long document puisse être cité à plusieurs pages."""
    adresse = _adresse(url)
    page_pdf = re.search(r"#page=\d+$", adresse)
    return adresse.split("?")[0].split("#")[0].rstrip("/") + (page_pdf.group(0) if page_pdf else "")


_PAGE_PDF = re.compile(r"^## Page (\d+)\s*$", re.M)


def est_pdf(url: str) -> bool:
    u = (url or "").lower().split("?")[0].split("#")[0]
    return u.endswith(".pdf") or u.startswith("document://")


def morceaux(texte: str, url: str = "") -> list[tuple[int | None, str]]:
    """Passages d'une page : [(numéro de page du PDF ou None, texte)]. Un document PDF (sources/documents.py)
    est découpé page par page, pour citer « Rapport annuel, p. 12 »."""
    if not (est_pdf(url) and _PAGE_PDF.search(texte or "")):
        return [(None, m) for m in decouper(texte)]
    parties = _PAGE_PDF.split(texte)                       # [en-tête, "1", texte p. 1, "2", texte p. 2, …]
    return [(int(n), m) for n, corps in zip(parties[1::2], parties[2::2]) for m in decouper(corps)]


def regrouper_sources(sources: list[dict], cites=None) -> list[tuple[list[int], str, str]]:
    """Sources numérotées regroupées par page : [([1, 2], titre, url), …] au lieu d'une ligne par passage.
    `sources` : [{"numero", "titre", "url"}] ; `cites` : numéros à garder (tous si None ou vide)."""
    cites = {int(n) for n in cites or [] if str(n).isdigit()}
    groupes: dict[str, list] = {}
    for s in sources:
        if cites and s["numero"] not in cites:
            continue
        g = groupes.setdefault(page_de_base(s["url"]), [[], s["titre"], s["url"]])
        g[0].append(s["numero"])
    return [tuple(g) for g in groupes.values()]


def passages_etude(source, session_id: int) -> list[Passage]:
    """Passages de toutes les pages lisibles de l'étude, des plus pertinentes aux moins pertinentes.
    Une page collectée deux fois (même adresse, ou même texte) n'est comptée qu'une fois, et un passage identique
    à un autre (texte de catégorie répété sur les pages triées ou paginées d'un site) aussi."""
    df = source.executer(
        "SELECT id, titre, url_source, domaine, COALESCE(score_pertinence_objectif, 0) AS score, contenu_markdown "
        "FROM pages WHERE session_id = ? AND NOT COALESCE(bloque, FALSE) AND erreur IS NULL "
        "AND contenu_markdown IS NOT NULL ORDER BY score DESC, id", [session_id])
    passages, adresses, textes, vus = [], set(), set(), set()
    for r in df.itertuples():
        adresse = _adresse(r.url_source)
        empreinte = " ".join(str(r.contenu_markdown).split())[:2000]
        if adresse in adresses or empreinte in textes:
            continue
        adresses.add(adresse)
        textes.add(empreinte)
        titre, url = str(r.titre or r.domaine or ""), str(r.url_source or "")
        for i, (page, morceau) in enumerate(morceaux(str(r.contenu_markdown), url)):
            cle_texte = " ".join(jetons(morceau)[:40])            # même début : même passage
            if cle_texte in vus:
                continue
            vus.add(cle_texte)
            passages.append(Passage(f"{int(r.id)}:{i}", int(r.id),
                                    titre + (f", p. {page}" if page else ""), url + (f"#page={page}" if page else ""),
                                    str(r.domaine or ""), float(r.score), morceau))
    return passages


# --------------------------------------------------------------------------- BM25
def _sans_accents(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


try:                                   # racines FR/EN et mots vides du module de Layla
    from radar.traitement.notions import MOTS_VIDES, jeton, mots_de

    def jetons(texte: str) -> list[str]:
        return [r for m in mots_de(texte) if len(m) > 1 and m not in MOTS_VIDES for r in jeton(m)]
except Exception:                      # pragma: no cover - environnement sans snowballstemmer
    def jetons(texte: str) -> list[str]:
        return [m for m in re.findall(r"[^\W_]+", _sans_accents(texte.lower())) if len(m) > 2]


class RechercheBM25:
    def __init__(self, passages: list[Passage]):
        self.passages = passages
        self.docs = [Counter(jetons(p.texte)) for p in passages]
        self.longueurs = [sum(d.values()) for d in self.docs]
        self.moyenne = (sum(self.longueurs) / len(self.longueurs)) if self.longueurs else 0
        df = defaultdict(int)
        for d in self.docs:
            for t in d:
                df[t] += 1
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def chercher(self, demande: str, k: int = 8) -> list[tuple[int, float]]:
        termes = set(jetons(demande))
        scores = []
        for i, d in enumerate(self.docs):
            s = 0.0
            for t in termes:
                f = d.get(t)
                if f:
                    s += self.idf[t] * f * (K1 + 1) / (f + K1 * (1 - B + B * self.longueurs[i] / (self.moyenne or 1)))
            if s > 0:
                scores.append((i, s))
        return sorted(scores, key=lambda x: -x[1])[:k]


# --------------------------------------------------------------------------- embeddings Gemini
class QuotaEpuise(RuntimeError):
    """Quota d'embeddings du jour épuisé : inutile de réessayer avant la remise à zéro."""


def texte_pour_vecteur(texte: str, max_caracteres: int = 1200) -> str:
    """Texte envoyé aux embeddings : sans adresses ni syntaxe Markdown des liens et images (beaucoup de jetons
    pour peu de sens), coupé à max_caracteres."""
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", texte or "")          # images
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)                 # [texte](lien) -> texte
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"[#*_`>|]+", " ", t)
    return " ".join(t.split())[:max_caracteres]


def _jetons_estimes(texte: str) -> int:
    return len(texte) // 3 + 10                                     # prudent : chiffres et noms coûtent cher


class EmbeddeurGemini:
    """Vecteurs de textes par l'API Gemini (batchEmbedContents), normalisés pour la similarité cosinus.

    Quota gratuit limité en jetons par minute : envoi par petits lots, au rythme de `tpm` jetons par minute ;
    sur un refus (429), attente du délai indiqué par Google et lots réduits de moitié ; arrêt immédiat si le
    quota du jour est épuisé (la recherche passe alors à BM25)."""

    URL = "https://generativelanguage.googleapis.com/v1beta/models/{modele}:batchEmbedContents"
    ESSAIS_MAX = 6

    def __init__(self, cle: str, modele: str = "gemini-embedding-001", dimension: int = 768, tpm: int = 20000,
                 par_lot: int = 20, session=None):
        import requests
        self.cle, self.modele, self.dimension, self.tpm, self.par_lot = cle, modele, dimension, tpm, par_lot
        self.http = session or requests
        self._fenetre: list[tuple[float, int]] = []          # (instant, jetons) des 60 dernières secondes
        self._message_affiche = False

    def _corps(self, textes: list[str], tache: str, titres: list[str] | None) -> dict:
        requetes = []
        for i, t in enumerate(textes):
            r = {"model": f"models/{self.modele}", "content": {"parts": [{"text": t}]}, "taskType": tache,
                 "outputDimensionality": self.dimension}
            if titres and tache == "RETRIEVAL_DOCUMENT" and titres[i]:
                r["title"] = titres[i][:200]
            requetes.append(r)
        return {"requests": requetes}

    def _respecter_quota(self, jetons_lot: int):
        while True:
            maintenant = time.monotonic()
            self._fenetre = [(t, n) for t, n in self._fenetre if maintenant - t < 60]
            if sum(n for _, n in self._fenetre) + jetons_lot <= self.tpm or not self._fenetre:
                self._fenetre.append((maintenant, jetons_lot))
                return
            time.sleep(max(1.0, 60 - (maintenant - self._fenetre[0][0])))

    @staticmethod
    def _analyser_refus(reponse) -> tuple[str, float | None, bool]:
        """(message de Google, délai d'attente conseillé en s, quota du jour ?) d'une réponse 429."""
        try:
            erreur = (reponse.json() or {}).get("error", {})
        except Exception:
            erreur = {}
        message = str(erreur.get("message") or getattr(reponse, "text", ""))[:300]
        delai, du_jour = None, False
        for d in erreur.get("details") or []:
            if str(d.get("@type", "")).endswith("RetryInfo"):
                m = re.match(r"([\d.]+)s", str(d.get("retryDelay", "")))
                delai = float(m.group(1)) if m else None
            for v in d.get("violations") or []:
                du_jour = du_jour or "perday" in str(v.get("quotaId", "")).lower()
        return message, delai, du_jour

    def vecteurs(self, textes: list[str], tache: str = "RETRIEVAL_DOCUMENT", titres: list[str] | None = None):
        import numpy as np
        textes = [texte_pour_vecteur(t) or "." for t in textes]
        sortie, position, par_lot, refus = [], 0, self.par_lot, 0
        while position < len(textes):
            lot = textes[position:position + par_lot]
            self._respecter_quota(sum(_jetons_estimes(t) for t in lot))
            corps = self._corps(lot, tache, titres[position:position + par_lot] if titres else None)
            r = self.http.post(self.URL.format(modele=self.modele), json=corps, timeout=90,
                               headers={"x-goog-api-key": self.cle})
            if r.status_code == 200:
                sortie.extend(e["values"] for e in r.json()["embeddings"])
                position += len(lot)
                if len(textes) > par_lot:
                    log.info("Embeddings : %d / %d passages", position, len(textes))
                continue
            if r.status_code not in (429, 500, 503):
                raise RuntimeError(f"embeddings Gemini : HTTP {r.status_code} {r.text[:200]}")
            refus += 1
            message, delai, du_jour = self._analyser_refus(r) if r.status_code == 429 else (r.text[:300], None, False)
            if du_jour:
                raise QuotaEpuise(f"quota d'embeddings du jour épuisé ({message})")
            if refus > self.ESSAIS_MAX:
                raise RuntimeError(f"embeddings Gemini : refus répétés ({message})")
            if not self._message_affiche:
                log.warning("Embeddings Gemini refusés (HTTP %s) : %s", r.status_code, message)
                self._message_affiche = True
            par_lot = max(5, par_lot // 2)
            attente = min(max(delai or 30.0, 5.0), 90.0)
            log.warning("Embeddings : attente de %.0fs, puis lots de %d passages", attente, par_lot)
            time.sleep(attente)
        m = np.asarray(sortie, dtype="float32")
        return m / np.clip(np.linalg.norm(m, axis=1, keepdims=True), 1e-12, None)


def embeddeur_par_defaut():
    from radar.ia.llm import charger_env
    charger_env()
    cle = os.environ.get("GEMINI_API_KEY", "").strip()
    if not cle:
        raise RuntimeError("pas de clé Gemini (GEMINI_API_KEY)")
    r = reglages()
    return EmbeddeurGemini(cle, r["modele"], r["dimension"], r["tpm"], r["par_lot"])


# --------------------------------------------------------------------------- index FAISS
class IndexFAISS:
    """Vecteurs des passages d'une étude dans un index FAISS (produit scalaire sur vecteurs normalisés = cosinus)."""

    def __init__(self, cles: list[str], index):
        self.cles, self.index = cles, index

    @staticmethod
    def dossier(session_id: int, racine: Path | None = None) -> Path:
        return (racine or DOSSIER_RAG) / f"session_{session_id}"

    @classmethod
    def construire(cls, passages: list[Passage], embeddeur, session_id: int, racine: Path | None = None,
                   max_passages: int | None = None) -> "IndexFAISS":
        import faiss
        choisis = passages[:max_passages or reglages()["max_passages"]]          # pages les plus pertinentes
        debut = time.perf_counter()
        vecteurs = embeddeur.vecteurs([p.texte for p in choisis], "RETRIEVAL_DOCUMENT", [p.titre for p in choisis])
        index = faiss.IndexFlatIP(vecteurs.shape[1])
        index.add(vecteurs)
        dossier = cls.dossier(session_id, racine)
        dossier.mkdir(parents=True, exist_ok=True)
        faiss.write_index(index, str(dossier / "index.faiss"))
        (dossier / "passages.json").write_text(json.dumps({
            "modele": getattr(embeddeur, "modele", "?"), "dimension": int(vecteurs.shape[1]),
            "cles": [p.cle for p in choisis], "duree_s": round(time.perf_counter() - debut, 1)}), encoding="utf-8")
        log.info("Index FAISS de l'étude %d : %d passages vectorisés en %.0fs", session_id, len(choisis),
                 time.perf_counter() - debut)
        return cls([p.cle for p in choisis], index)

    @classmethod
    def charger(cls, session_id: int, racine: Path | None = None) -> "IndexFAISS | None":
        dossier = cls.dossier(session_id, racine)
        if not (dossier / "index.faiss").exists():
            return None
        import faiss
        meta = json.loads((dossier / "passages.json").read_text(encoding="utf-8"))
        return cls(meta["cles"], faiss.read_index(str(dossier / "index.faiss")))

    def chercher(self, vecteur_demande, k: int = 8) -> list[tuple[str, float]]:
        scores, positions = self.index.search(vecteur_demande.reshape(1, -1), min(k, len(self.cles)))
        return [(self.cles[i], float(s)) for s, i in zip(scores[0], positions[0]) if i >= 0]


# --------------------------------------------------------------------------- recherche
@dataclass
class Recherche:
    passages: list[Passage]
    mode: str                                   # mode réellement utilisé
    remarques: list[str] = field(default_factory=list)


def fusion_rrf(*classements: list[str], k: int = RRF_K) -> list[tuple[str, float]]:
    """Reciprocal Rank Fusion : un passage bien classé par les deux méthodes passe devant."""
    scores: dict[str, float] = defaultdict(float)
    for classement in classements:
        for rang, cle in enumerate(classement, 1):
            scores[cle] += 1 / (k + rang)
    return sorted(scores.items(), key=lambda x: -x[1])


def retrouver(source, session_id: int, demande: str, k: int = 8, mode: str | None = None, embeddeur=None,
              racine: Path | None = None, construire_si_absent: bool = True) -> Recherche:
    """Les k passages de l'étude les plus proches de la demande."""
    mode = (mode or reglages()["mode"]).lower()
    if mode not in MODES:
        raise ValueError(f"mode « {mode} » inconnu ({', '.join(MODES)})")
    passages = passages_etude(source, session_id)
    if not passages:
        return Recherche([], mode, ["aucun texte de page dans cette étude"])
    par_cle = {p.cle: p for p in passages}
    remarques = []

    classement_bm25 = []
    if mode in ("bm25", "hybride"):
        classement_bm25 = [(passages[i].cle, s) for i, s in RechercheBM25(passages).chercher(demande, k * 3)]

    classement_sens = []
    if mode in ("faiss", "hybride"):
        try:
            index = IndexFAISS.charger(session_id, racine)
            embeddeur = embeddeur or embeddeur_par_defaut()
            if index is None:
                if not construire_si_absent:
                    raise RuntimeError("index FAISS absent (python -m tableaux --indexer)")
                index = IndexFAISS.construire(passages, embeddeur, session_id, racine)
            vecteur = embeddeur.vecteurs([demande], "RETRIEVAL_QUERY")[0]
            classement_sens = index.chercher(vecteur, k * 3)
        except Exception as exc:
            remarques.append(f"recherche par le sens indisponible ({exc}) : recherche par les mots (BM25)")
            log.warning(remarques[-1])
            if mode == "faiss" or not classement_bm25:
                classement_bm25 = [(passages[i].cle, s) for i, s in RechercheBM25(passages).chercher(demande, k * 3)]
            mode = "bm25"

    if mode == "hybride":
        retenus = fusion_rrf([c for c, _ in classement_bm25], [c for c, _ in classement_sens])
    else:
        retenus = classement_sens if mode == "faiss" else classement_bm25

    choisis, par_page, mots_choisis = [], Counter(), []
    for cle, score in retenus:
        if cle not in par_cle or par_page[page_de_base(par_cle[cle].url)] >= MAX_PAR_PAGE:
            continue                                    # page en double écartée, ou déjà assez citée
        mots = set(jetons(par_cle[cle].texte))
        if any(len(mots & m) / (len(mots | m) or 1) >= SEUIL_QUASI_DOUBLON for m in mots_choisis):
            continue                                    # même texte sur une autre adresse (page triée, paginée)
        mots_choisis.append(mots)
        par_page[page_de_base(par_cle[cle].url)] += 1
        choisis.append(Passage(**{**asdict(par_cle[cle]), "score": round(float(score), 4)}))
        if len(choisis) == k:
            break
    if not choisis:
        remarques.append("aucun passage ne contient les mots de la demande")
    return Recherche(choisis, mode, remarques)


def passages_en_texte(passages: list[Passage], premier_numero: int = 1) -> str:
    """Passages numérotés pour la consigne de l'IA : [n] titre (lien) : texte."""
    return "\n".join(f"[{i}] {p.titre} ({p.url}) : {p.texte}" for i, p in enumerate(passages, premier_numero))


def indexer(source, session_id: int, embeddeur=None, racine: Path | None = None) -> int:
    """Calcule l'index FAISS d'une étude (à la fin de la collecte). Retourne le nombre de passages vectorisés."""
    passages = passages_etude(source, session_id)
    if not passages:
        return 0
    return len(IndexFAISS.construire(passages, embeddeur or embeddeur_par_defaut(), session_id, racine).cles)
