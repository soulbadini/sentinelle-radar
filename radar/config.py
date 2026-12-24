"""
config.py
=========
Configuration centrale de l'application (valeurs par défaut + structures de données).

Toutes les valeurs peuvent être surchargées depuis la ligne de commande (voir main.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional

# --------------------------------------------------------------------------- #
# Pool de User-Agents réalistes (navigateurs de bureau récents).
# Le moteur choisit un UA différent pour chaque "contexte" navigateur
# (= chaque site, et à chaque nouvelle tentative après un blocage).
# --------------------------------------------------------------------------- #
USER_AGENTS: List[str] = [
    # Chrome / Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/141.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/139.0.0.0 Safari/537.36",
    # Chrome / macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/141.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0.0.0 Safari/537.36",
    # Edge / Windows (moteur Chromium : cohérent avec le navigateur réellement lancé)
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/141.0.0.0 Safari/537.36 Edg/141.0.0.0",
    # Chrome / Linux
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0.0.0 Safari/537.36",
]

# Tailles d'écran courantes (randomisées par contexte).
VIEWPORTS = [
    {"width": 1920, "height": 1080},
    {"width": 1536, "height": 864},
    {"width": 1440, "height": 900},
    {"width": 1366, "height": 768},
    {"width": 1600, "height": 900},
    {"width": 1280, "height": 800},
]

# Extensions de fichiers à ne jamais suivre pendant le crawl.
EXTENSIONS_IGNOREES = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".bmp",
    ".zip", ".rar", ".7z", ".gz", ".tar", ".exe", ".dmg", ".msi", ".apk",
    ".mp3", ".mp4", ".avi", ".mov", ".webm", ".wav", ".ogg",
    ".css", ".js", ".json", ".xml", ".rss", ".woff", ".woff2", ".ttf", ".eot",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".csv",
)

# Paramètres d'URL de tracking supprimés lors de la normalisation.
PARAMS_TRACKING = (
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "gclid", "fbclid", "msclkid", "mc_cid", "mc_eid", "ref", "_ga", "_gl",
)

# Marqueurs de pages de challenge anti-bot (Cloudflare, DataDome, PerimeterX...).
# 1) cherchés dans le <title> de la page
MARQUEURS_CHALLENGE_TITRE = (
    "just a moment",
    "un instant",
    "checking your browser",
    "vérification de votre navigateur",
    "attention required",
    "access denied",
    "accès refusé",
    "verify you are human",
    "are you a robot",
    "pardon our interruption",
)
# 2) cherchés dans le HTML (signatures techniques, peu de faux positifs)
MARQUEURS_CHALLENGE_HTML = (
    "cf-browser-verification",
    "/cdn-cgi/challenge-platform/h/",
    "cf-chl-widget",
    "id=\"challenge-form\"",
    "captcha-delivery.com",     # DataDome
    "px-captcha",               # PerimeterX / HUMAN
)


@dataclass
class ScraperConfig:
    """Paramètres du moteur de crawl/scraping."""

    profondeur_max: int = 2              # 0 = uniquement les URLs fournies
    max_pages_par_site: int = 25         # garde-fou par domaine
    concurrence_sites: int = 2           # nb de sites crawlés en parallèle
    delai_min: float = 1.5               # délai aléatoire entre 2 requêtes (s)
    delai_max: float = 4.0
    timeout_ms: int = 45_000             # timeout de navigation
    attente_challenge_s: int = 25        # temps max d'attente d'un challenge JS
    tentatives: int = 2                  # nb de tentatives par page (rotation UA/proxy)
    headless: bool = True
    moteur: str = "auto"                 # auto | patchright | playwright
    rotation_user_agent: bool = True     # False = UA natif du navigateur
    user_agents: List[str] = field(default_factory=lambda: list(USER_AGENTS))
    proxies: List[str] = field(default_factory=list)   # ex: http://user:pass@ip:port
    locale: str = "fr-FR"
    timezone: str = "Europe/Paris"
    respecter_robots: bool = True
    suivre_tous_liens: bool = False      # True = suit aussi les liens non pertinents
    score_lien_min: float = 1.0          # score mini d'un lien pour être suivi
    simuler_humain: bool = True          # mouvements souris + scroll progressif
    max_pdf_par_site: int = 0            # PDF à lire par site : 0 = aucun, -1 = tous (radar/crawler/pdf.py)


@dataclass
class OllamaConfig:
    """Paramètres optionnels du LLM local (Ollama)."""

    actif: bool = False
    modele: str = "llama3.1:8b"
    url: str = "http://localhost:11434"
    timeout_s: int = 120
    max_caracteres: int = 6000           # contenu envoyé au LLM (tronqué)


HTML_BRUT_MAX = 2_000_000   # caractères de HTML brut gardés par page (environ 2 Mo)


@dataclass
class PageScrapee:
    """Une page récupérée puis enrichie (scores, mots-clés)."""

    url_source: str                      # URL finale de la page scrapée
    url_racine: str                      # URL fournie par l'utilisateur (point d'entrée)
    domaine: str
    profondeur: int
    date_scraping: datetime
    titre: str = ""
    contenu_markdown: str = ""
    statut_http: Optional[int] = None
    moteur: str = ""
    bloque: bool = False                 # challenge anti-bot non franchi
    erreur: Optional[str] = None
    # --- copies brutes, prises avant tout nettoyage (pour HDFS), e-mails et téléphones masqués ---
    html_brut: str = ""                  # HTML tel que le navigateur l'a affiché (HTML_BRUT_MAX au plus)
    markdown_brut: str = ""              # Markdown avant le nettoyage de radar/traitement
    # --- enrichissements (relevance.py) ---
    mots_cles_trouves: List[str] = field(default_factory=list)
    occurrences: dict = field(default_factory=dict)      # {mot_cle: nb}
    score_bm25: float = 0.0
    score_llm: Optional[float] = None
    score_pertinence_objectif: float = 0.0
    nb_mots: int = 0
    hash_contenu: str = ""
    # --- analyse des textes (traitement/textes.py) ---
    langue: Optional[str] = None         # code ISO 639-1
    sentiment: Optional[str] = None      # positif | neutre | negatif ; None si la page n'est pas un texte
    note_sentiment: Optional[float] = None               # de -1 à 1
    methode_sentiment: Optional[str] = None              # ia | lexique
    concurrents_cites: dict = field(default_factory=dict)  # {nom: nb}
    id: Optional[int] = None             # attribué par la base (database.py)
