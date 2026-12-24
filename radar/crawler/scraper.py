"""
scraper.py
==========
Moteur de crawl furtif.

* `NavigateurFurtif` : pilote Chromium via **Patchright** (fork de Playwright patché
  contre la détection : pas de fuite `Runtime.enable`, pas de `navigator.webdriver`,
  etc.) ou, à défaut, **Playwright + playwright-stealth**.
  - rotation du User-Agent, du viewport et du proxy à chaque contexte ;
  - exécution complète du JavaScript ;
  - attente passive des challenges JS (Cloudflare "Just a moment", DataDome...) ;
  - simulation de comportement humain (souris, scroll progressif -> lazy-loading) ;
  - délais aléatoires entre les requêtes.
  Aucun CAPTCHA n'est résolu : si un challenge interactif persiste, la page est
  marquée `bloque=True` et une nouvelle tentative est faite avec une autre identité.

* `Crawler` : exploration "best-first" à profondeur limitée. Les liens internes
  sont priorisés selon leur pertinence (mots-clés / objectif), le robots.txt est
  respecté par défaut, et un plafond de pages par site est appliqué.
"""
from __future__ import annotations

import asyncio
import heapq
import itertools
import logging
import random
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional
from urllib.parse import parse_qsl, urlparse
from urllib.robotparser import RobotFileParser

import requests

from radar.config import (
    HTML_BRUT_MAX,
    MARQUEURS_CHALLENGE_HTML,
    MARQUEURS_CHALLENGE_TITRE,
    VIEWPORTS,
    PageScrapee,
    ScraperConfig,
)
from radar.crawler.extractor import domaine_de, est_lien_interne, html_vers_markdown, normaliser_url
from radar.traitement.nettoyage import masquer_contacts
from radar.crawler.pdf import CollectePdf, est_lien_pdf
from radar.traitement.notions import POIDS_TRADUCTION
from radar.traitement.relevance import ScoreurPertinence

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Filtre de liens
# --------------------------------------------------------------------------- #
# Une page qui parle du sujet transmet une partie de sa pertinence aux liens de son CONTENU :
# sur une liste de produits, les liens s'appellent « HP 250 G9 », jamais « PC portable ».
# Les menus et barres latérales (autres catégories, tarifs, connexion) ne reçoivent rien.
SCORE_HERITE = 0.5           # lien du contenu sans mot-clé, page pertinente : suivi après les liens à mot-clé
SCORE_MENU_PROCHE = 0.25     # lien de menu seulement proche du sujet (« Fiction » pour des romans policiers) :
                             # suivi après le contenu, s'il reste de la place
SCORE_PAGINATION = 5.0       # « Suivant », « 2 », ?page=2 d'une page pertinente : suivi en premier
                             # (une page de liste contient beaucoup de produits d'un coup)
# Liens qui ne mènent jamais à du contenu : ils prendraient la place des bonnes pages.
RE_LIEN_INUTILE = re.compile(
    r"panier|cart\b|basket|checkout|commande|login|logout|connexion|deconnexion|sign-?in|sign-?up|register|"
    r"inscription|mon-?compte|my-?account|\baccount\b|wishlist|favoris|compare\b|comparateur|"
    r"\bcgv\b|\bcgu\b|conditions-generales|terms|mentions-legales|privacy|confidentialite|cookies?\b|"
    r"newsletter|password|mot-de-passe|\bshare\b|partager|imprimer|print\b", re.I)
PARAMS_DOUBLONS = {"sort", "order", "orderby", "tri", "dir", "direction", "limit", "view", "display", "mode",
                   "lang", "currency", "devise"}      # même contenu, autre ordre ou autre affichage
RE_PAGINATION_URL = re.compile(r"[?&](?:page|p|pg|paged|start|offset)=\d+|/page[/-]?\d+|[/_-]p(?:age)?-?\d+(?:\.html?)?$",
                               re.I)
TEXTES_PAGINATION = {"suivant", "suivante", "page suivante", "next", "next page", "plus", "voir plus",
                     "load more", "›", "»", ">", ">>", "→"}


TEXTES_INUTILES = {"panier", "mon panier", "mon compte", "connexion", "se connecter", "s'inscrire", "inscription",
                   "déconnexion", "login", "log in", "sign in", "sign up", "register", "cart", "my account"}


def est_lien_inutile(url: str, texte: str) -> bool:
    """Seule l'adresse est testée par motif : un produit peut s'appeler « Imprimante Print+ »."""
    p = urlparse(url)
    if RE_LIEN_INUTILE.search(p.path) or (texte or "").strip().lower() in TEXTES_INUTILES:
        return True
    return any(cle.lower() in PARAMS_DOUBLONS for cle, _ in parse_qsl(p.query))


def est_pagination(url: str, texte: str) -> bool:
    texte = (texte or "").strip().lower()
    return texte in TEXTES_PAGINATION or texte.isdigit() or bool(RE_PAGINATION_URL.search(url))


# --------------------------------------------------------------------------- #
# Chargement du moteur de navigation
# --------------------------------------------------------------------------- #
def charger_moteur(preference: str = "auto"):
    """
    Retourne (nom_moteur, async_playwright, fonction_stealth|None).
    Ordre de préférence en mode "auto" : patchright > playwright + stealth.
    """
    if preference in ("auto", "patchright"):
        try:
            from patchright.async_api import async_playwright
            return "patchright", async_playwright, None
        except ImportError:
            if preference == "patchright":
                raise RuntimeError("patchright n'est pas installé : pip install patchright")
            log.info("patchright absent -> repli sur playwright + playwright-stealth")

    from playwright.async_api import async_playwright

    stealth = None
    try:  # playwright-stealth >= 2.0
        from playwright_stealth import Stealth
        _s = Stealth(navigator_languages_override=("fr-FR", "fr"))

        async def stealth(context):
            await _s.apply_stealth_async(context)
    except ImportError:
        try:  # playwright-stealth 1.x
            from playwright_stealth import stealth_async

            async def stealth(context):
                context.on("page", lambda p: asyncio.ensure_future(stealth_async(p)))
        except ImportError:
            log.warning("playwright-stealth absent : furtivité réduite")
    return "playwright", async_playwright, stealth


def parser_proxy(proxy: str) -> Dict[str, str]:
    """'http://user:pass@1.2.3.4:8080' -> format attendu par Playwright."""
    p = urlparse(proxy if "://" in proxy else f"http://{proxy}")
    cfg = {"server": f"{p.scheme}://{p.hostname}:{p.port}"}
    if p.username:
        cfg["username"] = p.username
        cfg["password"] = p.password or ""
    return cfg


@dataclass
class ResultatPage:
    url_demandee: str
    url_finale: str
    statut: Optional[int]
    html: str
    bloque: bool
    erreur: Optional[str] = None


# --------------------------------------------------------------------------- #
# Navigateur furtif
# --------------------------------------------------------------------------- #
class NavigateurFurtif:
    """Gère le navigateur, les contextes (identités) et le chargement des pages."""

    def __init__(self, cfg: ScraperConfig):
        self.cfg = cfg
        self.nom_moteur, self._async_playwright, self._stealth = charger_moteur(cfg.moteur)
        self._pw = None
        self.browser = None
        self._ua_natif: Optional[str] = None
        self._proxies = itertools.cycle(cfg.proxies) if cfg.proxies else None

    async def __aenter__(self):
        self._pw = await self._async_playwright().start()
        args = [
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-dev-shm-usage",
        ]
        options = {"headless": self.cfg.headless, "args": args}
        # Patchright est plus furtif avec le vrai Google Chrome s'il est installé.
        if self.nom_moteur == "patchright":
            try:
                self.browser = await self._pw.chromium.launch(channel="chrome", **options)
            except Exception:
                self.browser = await self._pw.chromium.launch(**options)
        else:
            self.browser = await self._pw.chromium.launch(**options)

        # UA natif, débarrassé de la mention "HeadlessChrome" qui trahit le mode headless.
        ctx = await self.browser.new_context()
        page = await ctx.new_page()
        self._ua_natif = (await page.evaluate("navigator.userAgent")).replace("HeadlessChrome", "Chrome")
        await ctx.close()
        log.info("Moteur : %s | Chromium %s | headless=%s",
                 self.nom_moteur, self.browser.version, self.cfg.headless)
        return self

    async def __aexit__(self, *exc):
        if self.browser:
            await self.browser.close()
        if self._pw:
            await self._pw.stop()

    async def nouveau_contexte(self):
        """Crée une nouvelle 'identité' : UA, viewport, proxy, langue, fuseau."""
        if self.cfg.rotation_user_agent:
            # On aligne la version de Chrome annoncée sur la version réelle du navigateur :
            # sinon l'en-tête Sec-CH-UA (version réelle) contredit le User-Agent -> détection.
            majeure = (self.browser.version or "0").split(".")[0]
            ua = re.sub(r"(Chrome|Edg)/\d+\.0\.0\.0", rf"\g<1>/{majeure}.0.0.0",
                        random.choice(self.cfg.user_agents))
        else:
            ua = self._ua_natif
        viewport = random.choice(VIEWPORTS)
        options = {
            "user_agent": ua,
            "viewport": viewport,
            "screen": viewport,
            "locale": self.cfg.locale,
            "timezone_id": self.cfg.timezone,
            "java_script_enabled": True,
            "ignore_https_errors": True,
            "extra_http_headers": {"Accept-Language": f"{self.cfg.locale},{self.cfg.locale[:2]};q=0.9,en;q=0.8"},
        }
        if self._proxies:
            options["proxy"] = parser_proxy(next(self._proxies))
        contexte = await self.browser.new_context(**options)
        if self._stealth:
            await self._stealth(contexte)
        log.debug("Nouveau contexte : UA=%s | viewport=%s | proxy=%s",
                  ua, viewport, options.get("proxy", {}).get("server"))
        return contexte

    # ------------------------------------------------------------------ #
    @staticmethod
    async def _est_challenge(page) -> bool:
        """
        Détecte une page de challenge anti-bot. Les signatures HTML seules ne
        suffisent pas (Cloudflare injecte aussi ses scripts/widgets dans des pages
        normales) : on exige en plus une page quasi vide de texte visible.
        """
        try:
            titre = (await page.title() or "").lower()
            if any(m in titre for m in MARQUEURS_CHALLENGE_TITRE):
                return True
            html = (await page.content())[:300_000].lower()
            if not any(m in html for m in MARQUEURS_CHALLENGE_HTML):
                return False
            longueur_texte = await page.evaluate("document.body ? document.body.innerText.length : 0")
            return longueur_texte < 1500
        except Exception:  # navigation en cours (ex : redirection après challenge)
            return True

    async def _simuler_humain(self, page):
        """Mouvements de souris aléatoires + scroll progressif jusqu'en bas."""
        try:
            vp = page.viewport_size or {"width": 1280, "height": 800}
            for _ in range(random.randint(2, 4)):
                await page.mouse.move(random.randint(50, vp["width"] - 50),
                                      random.randint(50, vp["height"] - 50),
                                      steps=random.randint(8, 20))
                await asyncio.sleep(random.uniform(0.1, 0.4))
            hauteur = await page.evaluate("document.body ? document.body.scrollHeight : 0")
            position = 0
            while position < min(hauteur, 15_000):
                pas = random.randint(300, 700)
                await page.mouse.wheel(0, pas)
                position += pas
                await asyncio.sleep(random.uniform(0.15, 0.45))
            await page.evaluate("window.scrollTo(0, 0)")
        except Exception as exc:
            log.debug("Simulation humaine interrompue : %s", exc)

    async def charger(self, contexte, url: str) -> ResultatPage:
        """Charge une page, attend le JS et les challenges, retourne le HTML rendu."""
        page = await contexte.new_page()
        try:
            reponse = await page.goto(url, wait_until="domcontentloaded", timeout=self.cfg.timeout_ms)
            statut = reponse.status if reponse else None
            try:
                await page.wait_for_load_state("networkidle", timeout=10_000)
            except Exception:
                pass  # sites avec polling permanent : on continue

            # Attente passive d'un éventuel challenge JS (il se résout seul
            # pour un navigateur jugé légitime). Aucun CAPTCHA n'est résolu.
            bloque = await self._est_challenge(page)
            attente = 0.0
            while bloque and attente < self.cfg.attente_challenge_s:
                await asyncio.sleep(2.0)
                attente += 2.0
                bloque = await self._est_challenge(page)
            if attente and not bloque:
                log.info("Challenge anti-bot franchi en %.0fs : %s", attente, url)
                try:
                    await page.wait_for_load_state("networkidle", timeout=10_000)
                except Exception:
                    pass

            if not bloque and self.cfg.simuler_humain:
                await self._simuler_humain(page)

            return ResultatPage(url, page.url, statut, await page.content(), bloque)
        except Exception as exc:
            return ResultatPage(url, url, None, "", False, erreur=f"{type(exc).__name__}: {exc}"[:500])
        finally:
            await page.close()


# --------------------------------------------------------------------------- #
# robots.txt
# --------------------------------------------------------------------------- #
class GestionRobots:
    """Cache des robots.txt par domaine (téléchargés via requests)."""

    def __init__(self, user_agent: str = "*"):
        self._cache: Dict[str, Optional[RobotFileParser]] = {}
        self.user_agent = user_agent

    def autorise(self, url: str) -> bool:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self._cache:
            rp = None
            try:
                r = requests.get(f"{base}/robots.txt", timeout=10,
                                 headers={"User-Agent": "Mozilla/5.0 (compatible; ProjetAcademiqueBI/1.0)"})
                if r.status_code == 200:
                    rp = RobotFileParser()
                    rp.parse(r.text.splitlines())
            except requests.RequestException:
                pass
            self._cache[base] = rp          # None = pas de robots.txt exploitable -> tout autorisé
        rp = self._cache[base]
        return True if rp is None else rp.can_fetch(self.user_agent, url)


# --------------------------------------------------------------------------- #
# Crawler
# --------------------------------------------------------------------------- #
class Crawler:
    """Crawl best-first, à profondeur limitée, guidé par les mots-clés."""

    def __init__(self, cfg: ScraperConfig, scoreur: ScoreurPertinence):
        self.cfg = cfg
        self.scoreur = scoreur
        self.robots = GestionRobots()
        self.urls_pdf: List[str] = []    # PDF choisis sur les sites (max_pdf_par_site), à lire après le crawl

    async def executer(self, urls: List[str]) -> List[PageScrapee]:
        """Un crawl par site : les adresses d'un même site (articles de presse…) partagent la limite de pages."""
        sites: Dict[str, List[str]] = {}
        for url in urls:
            url = normaliser_url(url if "://" in url else f"https://{url}")
            sites.setdefault(domaine_de(url), []).append(url)

        async with NavigateurFurtif(self.cfg) as nav:
            semaphore = asyncio.Semaphore(max(1, self.cfg.concurrence_sites))

            async def borne(adresses):
                async with semaphore:
                    return await self._crawler_site(nav, adresses)

            resultats = await asyncio.gather(*(borne(a) for a in sites.values()), return_exceptions=True)

        pages: List[PageScrapee] = []
        for domaine, res in zip(sites, resultats):
            if isinstance(res, Exception):
                log.error("Échec du crawl de %s : %s", domaine, res)
            else:
                pages.extend(res)
        return pages

    async def _crawler_site(self, nav: NavigateurFurtif, urls_racines) -> List[PageScrapee]:
        """`urls_racines` : adresse(s) de départ d'un même site. Elles sont toutes lues, en premier."""
        if isinstance(urls_racines, str):
            urls_racines = [urls_racines]
        departs = list(dict.fromkeys(normaliser_url(u if "://" in u else f"https://{u}") for u in urls_racines))
        racines = {u: u for u in departs}        # page -> adresse de départ qui y a mené
        limite = max(self.cfg.max_pages_par_site, len(departs))
        domaine = domaine_de(departs[0])
        log.info("=== Début du site %s ===", domaine)

        # File de priorité : (-score, ordre, url, profondeur). Les URLs fournies passent en premier.
        compteur = itertools.count()
        file = [(-1e9, next(compteur), u, 0) for u in departs]
        vus = set(departs)
        pages: List[PageScrapee] = []
        hashes = set()
        collecte_pdf = CollectePdf(self.scoreur, domaine) if self.cfg.max_pdf_par_site else None
        contexte = await nav.nouveau_contexte()

        try:
            while file and len(pages) < limite:
                _, _, url, profondeur = heapq.heappop(file)
                url_racine = racines[url]

                if self.cfg.respecter_robots and not self.robots.autorise(url):
                    log.info("robots.txt interdit : %s", url)
                    continue

                # Tentatives avec rotation d'identité si blocage.
                res = None
                for tentative in range(1, self.cfg.tentatives + 1):
                    res = await nav.charger(contexte, url)
                    if not res.bloque and not res.erreur:
                        break
                    log.warning("[%s/%s] %s sur %s -> nouvelle identité", tentative,
                                self.cfg.tentatives, "Bloqué" if res.bloque else res.erreur, url)
                    await contexte.close()
                    contexte = await nav.nouveau_contexte()
                    await asyncio.sleep(random.uniform(self.cfg.delai_max, self.cfg.delai_max * 2))

                page = PageScrapee(
                    url_source=normaliser_url(res.url_finale or url),
                    url_racine=url_racine, domaine=domaine, profondeur=profondeur,
                    date_scraping=datetime.now(), statut_http=res.statut,
                    moteur=nav.nom_moteur, bloque=res.bloque, erreur=res.erreur,
                )
                # Copies brutes pour HDFS, e-mails et téléphones masqués (mêmes règles que le traitement).
                page.html_brut = masquer_contacts((res.html or "")[:HTML_BRUT_MAX])   # aussi si bloqué : diagnostic

                if res.html and not res.bloque:
                    titre, markdown, liens = html_vers_markdown(res.html, res.url_finale or url)
                    page.titre, page.contenu_markdown = titre, markdown
                    page.markdown_brut = masquer_contacts(markdown)   # copie : le nettoyage modifie contenu_markdown
                    empreinte = hash(markdown)
                    if markdown and empreinte in hashes:
                        log.info("Contenu dupliqué ignoré : %s", url)
                        continue
                    hashes.add(empreinte)
                    vus.add(page.url_source)   # URL finale après redirection

                    # L'adresse fournie compte comme pertinente : l'utilisateur l'a choisie.
                    pertinente = profondeur == 0 or self._page_pertinente(titre, markdown)
                    if collecte_pdf:
                        collecte_pdf.noter(res.html, res.url_finale or url, pertinente)
                    if profondeur < self.cfg.profondeur_max:
                        self._ajouter_liens(file, compteur, vus, liens, domaine, profondeur + 1, pertinente)

                racines.update({u: url_racine for u in vus if u not in racines})    # liens de cette page
                pages.append(page)
                log.info("[%s] p=%d | %s | %s | %d mots", domaine, profondeur, res.statut,
                         page.url_source, len(page.contenu_markdown.split()))
                await asyncio.sleep(random.uniform(self.cfg.delai_min, self.cfg.delai_max))
        finally:
            await contexte.close()

        if collecte_pdf:
            self.urls_pdf += collecte_pdf.choisir(
                self.cfg.max_pdf_par_site, self.cfg.score_lien_min,
                self.robots.autorise if self.cfg.respecter_robots else lambda url: True)
        log.info("=== Fin du site %s : %d page(s) ===", domaine, len(pages))
        return pages

    def _page_pertinente(self, titre: str, markdown: str) -> bool:
        """La page cite au moins un mot-clé (sous une de ses formes) ; sans mot-clé, toute page compte."""
        if not any(n.ouvre for n in self.scoreur.notions):
            return True
        return bool(self.scoreur.compter_mots_cles(f"{titre}\n{markdown}"))

    def _jetons_trop_frequents(self, internes) -> frozenset:
        """Jetons présents dans plus de la moitié des liens (ex : « catalogue », « html ») : ils ne
        départagent rien. Jamais ceux des mots-clés ni de l'objectif : sur une page de PC portables,
        « portable » est dans presque tous les liens, et c'est justement le sujet."""
        if len(internes) < 6:
            return frozenset()
        frequences = Counter(j for l in internes for j in self.scoreur.jetons_lien(l.url, l.texte))
        du_sujet = [fj for n in self.scoreur.notions for f in n.formes for fj in f.jetons]
        return frozenset(j for j, n in frequences.items()
                         if n > 0.5 * len(internes) and not any(j & fj for fj in du_sujet))

    def _menu_cite_le_sujet(self, lien, frequents) -> bool:
        """Le lien de menu contient un mot-clé (ou sa traduction) ou un mot écrit dans l'objectif.

        Les synonymes proposés par l'IA ne suffisent pas, ni un mot présent dans plus de la moitié
        des liens du menu (« books » dans toutes les adresses d'une librairie).
        """
        racines = {r for j in self.scoreur.jetons_lien(lien.url, lien.texte) - frequents for r in j}
        return any(all(j & racines for j in f.jetons)
                   for n in self.scoreur.notions
                   for f in (n.formes if n.mot_cle else n.formes[:1])     # objectif : le mot écrit seulement
                   if f.poids >= POIDS_TRADUCTION)

    def _ajouter_liens(self, file, compteur, vus, liens, domaine, profondeur, page_pertinente=False):
        """Ajoute à la file les liens internes à suivre, les plus pertinents d'abord.

        1. pagination d'une page pertinente (SCORE_PAGINATION) ;
        2. lien qui cite le sujet, même dans un menu (score_lien_min) ;
        3. autres liens du contenu d'une page pertinente (SCORE_HERITE) ;
        4. lien de menu seulement proche du sujet, par un synonyme (SCORE_MENU_PROCHE) ;
        - autres liens de menu : écartés ;
        - panier, connexion, conditions générales, tris et affichages en double : jamais suivis.
        """
        internes = [l for l in liens if est_lien_interne(l.url, domaine)
                    and not (self.cfg.max_pdf_par_site and est_lien_pdf(l.url))]     # lus à part, sans navigateur
        ignorer = self._jetons_trop_frequents(internes)
        if ignorer:
            log.debug("Jetons ignorés (trop fréquents) : %s", sorted(ignorer, key=str))
        menus = [l for l in internes if not l.dans_contenu]
        freq_menu = Counter(j for l in menus for j in self.scoreur.jetons_lien(l.url, l.texte))
        frequents_menu = frozenset(j for j, n in freq_menu.items() if len(menus) >= 6 and n > 0.5 * len(menus))
        compte = Counter()
        for lien in internes:
            if lien.url in vus:
                continue
            if est_lien_inutile(lien.url, lien.texte) and not self.cfg.suivre_tous_liens:
                compte["inutiles"] += 1
                continue
            hors_sujet = ignorer if lien.dans_contenu else ignorer | frequents_menu
            score = self.scoreur.score_lien(lien.url, lien.texte, hors_sujet)
            if page_pertinente and est_pagination(lien.url, lien.texte):
                score = max(score, SCORE_PAGINATION)
                compte["pagination"] += 1
            elif score >= self.cfg.score_lien_min:
                if lien.dans_contenu or self._menu_cite_le_sujet(lien, frequents_menu):
                    compte["mot-clé"] += 1
                else:
                    score = SCORE_MENU_PROCHE
                    compte["menu proche du sujet"] += 1
            elif (page_pertinente and lien.dans_contenu) or self.cfg.suivre_tous_liens:
                score = max(score, SCORE_HERITE)
                compte["contenu d'une page pertinente"] += 1
            else:
                compte["écartés"] += 1
                continue
            vus.add(lien.url)
            # À score égal, on préfère les pages moins profondes.
            heapq.heappush(file, (-(score - 0.1 * profondeur), next(compteur), lien.url, profondeur))
        log.info("Liens suivis (profondeur %d) : %s", profondeur,
                 ", ".join(f"{n} {raison}" for raison, n in compte.items()) or "aucun")
