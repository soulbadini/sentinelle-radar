"""
main.py
=======
Point d'entrée en ligne de commande.

Pipeline :  URLs  ->  crawl furtif (scraper.py)  ->  HTML -> Markdown (extractor.py)
            + vidéos YouTube et articles Wikipédia (sources/complements.py)
            ->  pertinence BM25 / Ollama (relevance.py)  ->  DuckDB (database.py)
            ->  graphiques + CSV (rapport.py)

Exemple :
    python -m radar.main --urls "https://site1.com,https://site2.com" \
                   --objectif "Trouver les informations de tarification" \
                   --mots-cles "prix,tarif,abonnement" --rapport
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import List, Tuple

from radar.config import OllamaConfig, ScraperConfig
from radar.stockage.plateforme import BasePlateforme as BaseDeDonnees
from radar.ia.llm import charger_env, creer_client, definir_schema, extraire_lignes
from radar.traitement.nettoyage import nettoyer_pages
from radar.traitement.notions import elargir
from radar.traitement.relevance import ScoreurPertinence, choisir_pages, verifier_ollama
from radar.traitement.textes import analyser_textes
from radar.crawler.pdf import (MOTEUR_PDF, PAGES_PAR_PDF, TOUS, appels_extraction, lire_pdf_du_site,
                               nombre_ou_tous)
from radar.crawler.scraper import Crawler


def etape(message: str) -> None:
    """Ligne de progression lue par l'interface (app.py)."""
    print(f"ETAPE|{message}", flush=True)


def liste_csv(valeur: str) -> List[str]:
    return [v.strip() for v in valeur.split(",") if v.strip()]


def construire_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Crawler/scraper furtif + scoring de pertinence local + stockage DuckDB pour la BI.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    g = p.add_argument_group("Entrées")
    g.add_argument("--sujet", default="", help="Sujet / nom du projet")
    g.add_argument("--urls", help="URLs cibles séparées par des virgules")
    g.add_argument("--fichier-urls", help="Fichier texte : une URL par ligne")
    g.add_argument("--objectif", required=True, help="Objectif de recherche en langage naturel")
    g.add_argument("--mots-cles", required=True, type=liste_csv, help="Mots-clés séparés par des virgules")
    g.add_argument("--max-sites-decouverte", type=int, default=6,
                   help="Sans URL fournie : nb max de sites proposés par l'IA")
    g.add_argument("--max-articles-decouverte", type=int, default=10,
                   help="Sans URL fournie : nb max d'articles de presse (RSS + GDELT)")

    g = p.add_argument_group("Bibliothèque de sources de l'utilisateur (python -m sources.bibliotheque)")
    g.add_argument("--mes-sources", nargs="?", const="*", default=None, metavar="ETIQUETTES",
                   help="Ajouter les sources de la bibliothèque : toutes, ou celles des étiquettes données "
                        "(ex. --mes-sources presse,informatique)")
    g.add_argument("--uniquement-mes-sources", action="store_true",
                   help="Seulement les URL fournies et la bibliothèque : ni sites proposés par l'IA, "
                        "ni presse, ni recherche YouTube ou Wikipédia par mot-clé")
    g.add_argument("--bibliotheque", help="Fichier de la bibliothèque (défaut : sources_utilisateur.json "
                                          "dans le dossier de --db)")

    g = p.add_argument_group("Sources complémentaires par API (dossier sources/)")
    g.add_argument("--sans-youtube", action="store_true", help="Ne pas chercher de vidéos YouTube")
    g.add_argument("--sans-wikipedia", action="store_true", help="Ne pas chercher d'articles Wikipédia")
    g.add_argument("--max-videos", type=int, default=10, help="Nb max de vidéos YouTube par langue")
    g.add_argument("--jours-youtube", type=int, default=None,
                   help="Vidéos publiées pendant les N derniers jours (défaut : période de la consigne, sinon 365)")
    g.add_argument("--jours-wikipedia", type=int, default=None,
                   help="Période des pages vues Wikipédia en jours (défaut : période de la consigne, sinon 30)")
    g.add_argument("--region", default="", help="Code pays à 2 lettres (ex. MA) : YouTube privilégie ce pays")
    g.add_argument("--finance", action="store_true",
                   help="Ajouter les données boursières des concurrents cotés (sur demande ; Casablanca sans clé, "
                        "autres places avec ALPHAVANTAGE_API_KEY)")
    g.add_argument("--finance-noms", type=liste_csv, default=None,
                   help="Avec --finance : entreprises à chercher (sinon les concurrents proposés par l'IA)")
    g.add_argument("--finance-symboles", type=liste_csv, default=[],
                   help="Avec --finance : symboles connus (ex. JMIA,TSLA ; IAM.CS pour Casablanca)")
    g.add_argument("--documents", nargs="*", default=None, metavar="FICHIER",
                   help="Fichiers ou dossiers de l'utilisateur : PDF (rapports, études…) lus comme des pages, CSV et "
                        "Excel (.xlsx) importés comme tableaux de l'étude ; sans valeur : data/documents/")
    g.add_argument("--ignorer-consigne", action="store_true",
                   help="Ne pas déduire les options de l'objectif (sources demandées ou refusées, pays, période) : "
                        "seules les options passées comptent")
    g.add_argument("--sans-rag", action="store_true",
                   help="Ne pas calculer l'index FAISS de l'étude (recherche par le sens) à la fin de la collecte")
    g.add_argument("--ia-sur-api", action="store_true",
                   help="Envoyer aussi les vidéos et articles Wikipédia à l'extraction des lignes du tableau")

    g = p.add_argument_group("Crawl")
    g.add_argument("--profondeur", type=int, default=2, help="Profondeur max (0 = URLs fournies seulement)")
    g.add_argument("--max-pages", type=int, default=25, help="Nb max de pages par site")
    g.add_argument("--concurrence", type=int, default=2, help="Nb de sites crawlés en parallèle")
    g.add_argument("--suivre-tous", action="store_true", help="Suivre aussi les liens non pertinents")
    g.add_argument("--score-lien-min", type=float, default=1.0, help="Score mini d'un lien pour être suivi")
    g.add_argument("--ignorer-robots", action="store_true", help="Ne pas respecter robots.txt (déconseillé)")

    g = p.add_argument_group("PDF trouvés sur les sites (désactivé par défaut)")
    g.add_argument("--pdf-site", nargs="?", const=5, default=None, type=nombre_ou_tous, metavar="N",
                   help="Lire les PDF trouvés pendant le crawl : N par site (5 si vide) ou « tous » ; "
                        "sans l'option : PDF_SITE dans .env, sinon aucun")
    g.add_argument("--pdf-pages", default=PAGES_PAR_PDF, type=nombre_ou_tous, metavar="N",
                   help="Pages gardées par PDF, les plus proches du sujet, ou « toutes »")
    g.add_argument("--pdf-rag-seul", action="store_true",
                   help="PDF pour les questions (RAG) seulement : pas d'extraction en tableau")

    g = p.add_argument_group("Furtivité")
    g.add_argument("--moteur", choices=["auto", "patchright", "playwright"], default="auto")
    g.add_argument("--headful", action="store_true",
                   help="Navigateur visible (plus difficile à détecter, conseillé pour Cloudflare/DataDome)")
    g.add_argument("--ua-natif", action="store_true", help="Désactiver la rotation des User-Agents")
    g.add_argument("--proxies", type=liste_csv, default=[],
                   help="Proxies en rotation : http://user:pass@ip:port,socks5://ip:port")
    g.add_argument("--fichier-proxies", help="Fichier texte : un proxy par ligne")
    g.add_argument("--delai-min", type=float, default=1.5)
    g.add_argument("--delai-max", type=float, default=4.0)
    g.add_argument("--timeout", type=int, default=45, help="Timeout de navigation (s)")
    g.add_argument("--sans-simulation", action="store_true", help="Désactiver souris/scroll simulés")

    g = p.add_argument_group("Extraction en tableau par IA (générique, colonnes décidées par l'IA)")
    g.add_argument("--ia", choices=["auto", "gemini", "ollama", "aucune"], default="auto",
                   help="auto = Gemini si clé dans .env, sinon Ollama s'il tourne, sinon pas d'extraction")
    g.add_argument("--max-pages-ia", type=int, default=15, help="Nb max de pages envoyées à l'IA (les + pertinentes)")
    g.add_argument("--score-min-ia", type=float, default=5.0, help="Score de pertinence mini pour l'envoi à l'IA")

    g.add_argument("--max-textes-ia", type=int, default=12,
                   help="Nb max d'articles et d'avis lus par l'IA pour le sentiment (6 par appel)")

    g = p.add_argument_group("Score sémantique par LLM local (optionnel)")
    g.add_argument("--ollama-modele", help="Note aussi la pertinence avec Ollama (ex: llama3.1:8b)")
    g.add_argument("--ollama-url", default="http://localhost:11434")

    g = p.add_argument_group("Sorties")
    g.add_argument("--db", default="data/scraping.duckdb", help="Fichier DuckDB")
    g.add_argument("--rapport", action="store_true", help="Générer les graphiques PNG")
    g.add_argument("--export-csv", action="store_true", help="Exporter la session en CSV")
    g.add_argument("-v", "--verbose", action="store_true")
    return p


def lire_lignes(chemin: str) -> List[str]:
    return [l.strip() for l in Path(chemin).read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.strip().startswith("#")]


def urls_par_decouverte(args, log) -> Tuple[List[str], List[str]]:
    """Aucune URL fournie : la solution de secours (dossier sources/) cherche les URL de départ.
    L'IA propose des sites, GDELT et les flux RSS des articles récents. Trace dans data/decouverte/.
    Retourne (URL de départ, mots-clés de presse en français et en anglais)."""
    from sources import decouvrir, enregistrer

    etape("0/5 Aucune URL fournie : recherche des URL de départ (IA, GDELT, RSS)")
    client = None
    if args.ia != "aucune":
        try:
            client = creer_client(args.ia)
        except RuntimeError as exc:
            log.warning("IA indisponible pour la découverte : %s", exc)
    res = decouvrir(args.objectif, args.mots_cles, max_sites=args.max_sites_decouverte,
                    max_articles=args.max_articles_decouverte, langues=("fr", "en"), client_ia=client)
    trace = enregistrer(res, Path(args.db).parent / "decouverte")
    for erreur in res.erreurs:
        log.warning("Découverte : %s", erreur)
    log.info("Découverte : %s (trace : %s)", res.resume(), trace)
    return res.urls(), res.mots_cles_presse


def sources_de_la_bibliotheque(args, log):
    """Sources choisies dans la bibliothèque de l'utilisateur (--mes-sources), rangées par usage ; None sinon."""
    if args.mes_sources is None and not args.uniquement_mes_sources:
        return None
    from sources.bibliotheque import Bibliotheque, selection

    chemin = args.bibliotheque or Path(args.db).parent / "sources_utilisateur.json"
    etiquettes = [] if args.mes_sources in (None, "*") else liste_csv(args.mes_sources)
    biblio = Bibliotheque(chemin)
    choisies = biblio.lister(etiquettes)
    sel = selection(choisies)
    ecartees = len(choisies) - len([s for s in choisies if s.etat != "inaccessible"])
    log.info("Bibliothèque %s : %s%s", chemin, sel.resume(),
             f" ({ecartees} source(s) inaccessible(s) écartée(s))" if ecartees else "")
    if etiquettes and not choisies:
        log.warning("Bibliothèque : aucune source avec les étiquettes %s (étiquettes connues : %s)",
                    ", ".join(etiquettes), ", ".join(biblio.etiquettes()) or "aucune")
    return sel


def articles_des_flux(args, sel, log) -> List[str]:
    """Articles récents des flux RSS de la bibliothèque qui citent un mot-clé : URL ajoutées au crawl."""
    if not sel or not sel.flux:
        return []
    from sources import rss
    articles, erreurs = rss.chercher(args.mots_cles, maximum=args.max_articles_decouverte,
                                     registre=[], flux_en_plus=sel.flux)
    for e in erreurs:
        log.warning("Flux de la bibliothèque : %s", e)
    return [a["url"] for a in articles]


def appliquer_consigne(args, log) -> None:
    """L'utilisateur peut tout demander dans son objectif (sources.consigne) : « avec les cours de bourse »,
    « sans vidéos », « au Maroc », « sur les 30 derniers jours », « uniquement mes sources »…
    Les options passées explicitement (cases de l'interface) restent prioritaires ; la consigne complète le reste.
    Les choix retenus sont affichés dans le journal et sur une ligne CONSIGNE| lue par l'interface."""
    from sources.consigne import Intentions, analyser

    i = Intentions() if args.ignorer_consigne else analyser(args.objectif)
    retenus, ecartes = [], []

    if i.finance and not (args.finance or args.finance_noms or args.finance_symboles):
        args.finance = True
        retenus.append("données boursières")
    elif i.finance is False and (args.finance or args.finance_noms or args.finance_symboles):
        ecartes.append("la consigne refuse les données boursières, mais l'option --finance est passée")
    for nom, cle, option in (("YouTube", "youtube", "sans_youtube"), ("Wikipédia", "wikipedia", "sans_wikipedia")):
        voulu = getattr(i, cle)
        if voulu is False and not getattr(args, option):
            setattr(args, option, True)
            retenus.append(f"sans {nom}")
        elif voulu and getattr(args, option):
            ecartes.append(f"la consigne demande {nom}, mais l'option --{option.replace('_', '-')} est passée")
    if i.mes_sources and args.mes_sources is None:
        args.mes_sources = "*"
        retenus.append("mes sources")
    if i.uniquement_mes_sources and not args.uniquement_mes_sources:
        args.uniquement_mes_sources = True
        retenus.append("uniquement mes sources")
    if i.region and not args.region:
        args.region = i.region
        retenus.append(f"région {i.region}")
    if i.jours and (args.jours_youtube is None or args.jours_wikipedia is None):
        args.jours_youtube = args.jours_youtube or i.jours
        args.jours_wikipedia = args.jours_wikipedia or i.jours
        retenus.append(f"période {i.jours} jours")
    args.jours_youtube = args.jours_youtube or 365
    args.jours_wikipedia = args.jours_wikipedia or 30

    if retenus:
        log.info("D'après la consigne : %s (%s)", ", ".join(retenus), " ; ".join(i.indices))
    for e in ecartes:
        log.warning("Consigne : %s (l'option l'emporte)", e)
    print(f"CONSIGNE|{', '.join(retenus) or 'aucune option déduite'}", flush=True)    # lu par l'interface


def indexer_rag(db, session_id: int, client_ia, log) -> None:
    """Index FAISS de l'étude pour le RAG (tableaux/rag.py), calculé une fois à la fin de la collecte.
    Seulement avec Gemini (embeddings) et FAISS installé ; sinon les synthèses utilisent BM25. Un échec ne
    bloque rien : l'index sera calculé à la première demande, ou la recherche se fera par les mots."""
    from radar.ia.llm import ClientGemini
    from tableaux.rag import reglages
    if reglages()["mode"] == "bm25" or not isinstance(client_ia, ClientGemini):
        return
    try:
        import faiss  # noqa: F401
    except ImportError:
        log.info("FAISS non installé : le RAG utilisera la recherche par les mots (BM25)")
        return
    try:
        from tableaux.base import SourceDuckDB
        from tableaux.rag import indexer
        etape("Index des passages pour les synthèses (RAG)")
        n = indexer(SourceDuckDB(connexion=db.con), session_id)
        log.info("Index RAG (FAISS) : %d passages vectorisés", n)
    except Exception as exc:
        log.warning("Index RAG non calculé (%s) : recherche par les mots en attendant", exc)


def pages_complementaires(args, elargissement, log, sel=None, db=None, session_id=None) -> list:
    """YouTube et Wikipédia (dossier sources/) : une page Markdown par vidéo et par article, ajoutée à celles
    du crawler. Wikipédia porte sur les concurrents probables proposés par l'IA, sinon sur les mots-clés.
    Trace (avec les pages vues par jour) dans data/complements/ ; séries datées dans la table series_indicateurs
    (tableaux de bord à la demande)."""
    if args.sans_youtube and args.sans_wikipedia and not (args.finance or args.finance_symboles):
        return []
    from sources.complements import collecter, enregistrer, enregistrer_series, vers_pages

    noms = list(getattr(elargissement, "concurrents", None) or []) or args.mots_cles
    res = collecter(args.objectif, args.mots_cles, noms_wikipedia=noms,
                    avec_youtube=not args.sans_youtube, avec_wikipedia=not args.sans_wikipedia,
                    max_videos=args.max_videos, jours_wikipedia=args.jours_wikipedia or 30,
                    jours_youtube=args.jours_youtube or 365, region=args.region or None,
                    liens_youtube=sel.liens_youtube if sel else None,
                    liens_wikipedia=sel.liens_wikipedia if sel else None,
                    recherche=not args.uniquement_mes_sources,
                    avec_finance=bool(args.finance or args.finance_symboles or args.finance_noms),
                    noms_finance=args.finance_noms, symboles_finance=args.finance_symboles)
    trace = enregistrer(res, Path(args.db).parent / "complements")
    for erreur in res.erreurs:
        log.warning("Sources complémentaires : %s", erreur)
    log.info("Sources complémentaires : %s (trace : %s)", res.resume(), trace)
    if db is not None and session_id is not None:      # séries datées pour les tableaux de bord à la demande
        try:
            log.info("Séries enregistrées : %d ligne(s)", enregistrer_series(db.con, session_id, res))
        except Exception as exc:
            log.warning("Séries non enregistrées : %s", exc)
    return vers_pages(res)


def pages_documents(args, sel, log) -> list:
    """PDF de la bibliothèque (téléchargés) et fichiers PDF déposés (--documents) : une page par document."""
    urls = list(sel.pdfs) if sel else []
    if not urls and args.documents is None:
        return []
    from sources.documents import DOSSIER_PAR_DEFAUT, collecter, vers_pages
    chemins = [] if args.documents is None else (args.documents or [DOSSIER_PAR_DEFAUT])
    res = collecter(urls, chemins)
    for erreur in res.erreurs:
        log.warning("Documents PDF : %s", erreur)
    log.info("Documents PDF : %s", res.resume())
    return vers_pages(res)


def importer_fichiers(args, log, db=None, session_id=None) -> int:
    """CSV et Excel désignés par --documents : un jeu de données de l'étude par tableau (sources/fichiers.py),
    utilisable dans les demandes (tableaux de bord, questions, synthèses). Retourne le nombre de lignes."""
    if args.documents is None or db is None or session_id is None:
        return 0
    from sources.documents import DOSSIER_PAR_DEFAUT
    from sources.fichiers import enregistrer, importer
    res = importer(args.documents or [DOSSIER_PAR_DEFAUT])
    for erreur in res.erreurs:
        log.warning("Fichiers de données : %s", erreur)
    for t in res.tableaux:
        log.info("Tableau importé %s (%s) : %d ligne(s), %s", t.jeu, t.fichier, len(t.lignes),
                 ", ".join(f"{c['nom']} ({c['type']})" for c in t.colonnes[:8]))
        for remarque in t.remarques:
            log.warning("%s : %s", t.jeu, remarque)
    if not res.tableaux:
        return 0
    try:
        return enregistrer(db.con, session_id, res.tableaux)
    except Exception as exc:
        log.warning("Tableaux importés non enregistrés : %s", exc)
        return 0


def pdf_par_site(args, log) -> int:
    """Option --pdf-site, sinon PDF_SITE du fichier .env (pour l'interface) ; 0 = fonction désactivée."""
    if args.pdf_site is not None:
        return args.pdf_site
    charger_env()
    valeur = os.getenv("PDF_SITE", "").strip()
    try:
        return nombre_ou_tous(valeur) if valeur else 0
    except ValueError:
        log.warning("PDF_SITE ignoré : un nombre ou « tous » est attendu")
        return 0


def nettoyer_toutes(pages) -> None:
    """Chaque PDF est nettoyé seul : comparés entre eux, leurs titres « Page 1 » passeraient pour un menu."""
    nettoyer_pages([p for p in pages if p.moteur != MOTEUR_PDF])
    for p in pages:
        if p.moteur == MOTEUR_PDF:
            nettoyer_pages([p])


def synchroniser_superset(db, log) -> None:
    """Tables d'indicateurs pour Superset (tableaux/superset.py), mises à jour à la fin de chaque collecte.
    Sans PostgreSQL (PG_DSN absent), rien ; un échec ne change rien à la collecte."""
    if not os.environ.get("PG_DSN"):
        return
    try:
        from tableaux.base import SourceDuckDB
        from tableaux.superset import synchroniser
        comptes = synchroniser(SourceDuckDB(connexion=db.con))
        log.info("Superset : tables à jour (%s)", ", ".join(f"{t} {n}" for t, n in comptes.items()))
    except Exception as exc:
        log.warning("Tables Superset non mises à jour : %s", exc)


def pages_pour_extraction(pages, inclure_api: bool = False) -> list:
    """Pages proposées à l'extraction des lignes du tableau : sans les vidéos YouTube ni les articles Wikipédia
    (sauf --ia-sur-api). Elles servent au sentiment, à la part de voix et aux pages vues, et ne doivent pas
    prendre les places des pages des sites (--max-pages-ia)."""
    return list(pages) if inclure_api else [p for p in pages if not (p.moteur or "").startswith("api-")]


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):      # accents corrects dans la console Windows
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")

    args = construire_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    for bruyant in ("asyncio", "urllib3", "matplotlib", "PIL"):
        logging.getLogger(bruyant).setLevel(logging.WARNING)
    log = logging.getLogger("main")
    appliquer_consigne(args, log)

    urls = (liste_csv(args.urls) if args.urls else []) + (lire_lignes(args.fichier_urls) if args.fichier_urls else [])
    mots_presse: List[str] = []
    sel = sources_de_la_bibliotheque(args, log)
    if sel:
        urls = list(dict.fromkeys(urls + sel.urls_crawl + articles_des_flux(args, sel, log)))
    if not urls and not args.uniquement_mes_sources:
        urls, mots_presse = urls_par_decouverte(args, log)
    if not urls and not (sel and (sel.liens_youtube or sel.liens_wikipedia or sel.pdfs)) \
            and args.documents is None:
        log.error("Aucune URL à collecter : ni URL fournie, ni source de la bibliothèque"
                  + ("" if args.uniquement_mes_sources else ", ni URL trouvée par la découverte (IA, GDELT, RSS)")
                  + ".")
        return 2
    proxies = args.proxies + (lire_lignes(args.fichier_proxies) if args.fichier_proxies else [])

    cfg = ScraperConfig(
        profondeur_max=args.profondeur, max_pages_par_site=args.max_pages,
        concurrence_sites=args.concurrence, delai_min=args.delai_min, delai_max=args.delai_max,
        timeout_ms=args.timeout * 1000, headless=not args.headful, moteur=args.moteur,
        rotation_user_agent=not args.ua_natif, proxies=proxies,
        respecter_robots=not args.ignorer_robots, suivre_tous_liens=args.suivre_tous,
        score_lien_min=args.score_lien_min, simuler_humain=not args.sans_simulation,
        max_pdf_par_site=pdf_par_site(args, log),
    )
    ollama = OllamaConfig(actif=bool(args.ollama_modele), modele=args.ollama_modele or "", url=args.ollama_url)
    if ollama.actif and not verifier_ollama(ollama):
        log.warning("Ollama désactivé : le score sera calculé uniquement en local (BM25).")
        ollama.actif = False

    client_ia = None
    if args.ia != "aucune":
        try:
            client_ia = creer_client(args.ia)
        except RuntimeError as exc:
            log.warning("IA indisponible : %s", exc)

    debut = time.perf_counter()
    with BaseDeDonnees(args.db) as db:
        session_id = db.creer_session(args.objectif, args.mots_cles, urls, sujet=args.sujet)
        print(f"SESSION_ID={session_id}", flush=True)       # lu par l'interface (app.py)
        log.info("Session %s : %d URL(s), profondeur %d", session_id, len(urls), cfg.profondeur_max)

        # 1) L'IA propose synonymes et traductions, puis décide des colonnes du tableau
        elargissement = elargir(client_ia, args.sujet, args.objectif, args.mots_cles)
        scoreur = ScoreurPertinence(args.objectif, args.mots_cles, ollama=ollama,
                                    elargissement=elargissement, mots_presse=mots_presse)
        log.info("Objectif : %s | Notions : %s", args.objectif,
                 " ; ".join(" = ".join(f.texte for f in n.formes) for n in scoreur.notions))
        schema = None
        if args.ia != "aucune":
            if client_ia:
                etape(f"1/5 L'IA ({client_ia.nom}) définit les colonnes du tableau")
                try:
                    schema = definir_schema(client_ia, args.sujet, args.objectif, args.mots_cles)
                    db.enregistrer_schema(session_id, schema, client_ia.nom)
                    log.info("Tableau : 1 ligne = %s | colonnes : %s", schema["entite"],
                             ", ".join(c["nom"] for c in schema["colonnes"]))
                except Exception as exc:
                    log.error("Définition du schéma impossible : %s", exc)
                    client_ia = None
            else:
                log.warning("Aucune IA disponible : seules les pages et leurs scores seront produits.")

        # 2) Crawl furtif + Markdown
        etape("2/5 Crawl des sites")
        crawler = Crawler(cfg, scoreur)
        pages = asyncio.run(crawler.executer(urls)) if urls else []   # vide : YouTube/Wikipédia seuls
        urls_pdf = crawler.urls_pdf if cfg.max_pdf_par_site else []
        urls_pdf = [u for u in urls_pdf if not (sel and u in sel.pdfs)]           # déjà dans la bibliothèque
        if urls_pdf:
            etape(f"2/5 Lecture de {len(urls_pdf)} PDF trouvé(s) sur les sites")
            pages += lire_pdf_du_site(urls_pdf, scoreur,
                                      None if args.pdf_pages == TOUS else args.pdf_pages)
        etape("2/5 Recherche sur YouTube, Wikipédia, documents PDF et données boursières demandées")
        pages += pages_complementaires(args, elargissement, log, sel, db, session_id)
        pages += pages_documents(args, sel, log)
        importer_fichiers(args, log, db, session_id)
        # 3) Nettoyage, pertinence (BM25) et stockage des pages
        etape("3/5 Calcul de la pertinence et stockage des pages")
        nettoyer_toutes(pages)
        scoreur.scorer(pages)
        db.inserer_pages(session_id, pages)

        # 4) Extraction des lignes par l'IA, sur les pages les plus pertinentes
        nb_lignes = 0
        if client_ia and schema:
            proposees = [p for p in pages_pour_extraction(pages, args.ia_sur_api)
                         if not (args.pdf_rag_seul and p.moteur == MOTEUR_PDF)]
            candidates = appels_extraction(choisir_pages(proposees, args.score_min_ia, args.max_pages_ia,
                                                         urls_fournies=bool(args.urls or args.fichier_urls)),
                                           args.max_pages_ia)
            etape(f"4/5 Extraction par l'IA sur {len(candidates)} page(s) pertinente(s)")
            deja_vues = set()       # le même élément peut apparaître sur plusieurs pages
            for i, (p, texte) in enumerate(candidates, 1):
                try:
                    lignes = extraire_lignes(client_ia, schema, args.objectif, p.titre,
                                             p.url_source, texte)
                    uniques = []
                    for l in lignes:
                        cle = json.dumps({k: (str(v).lower().rstrip(". …") if isinstance(v, str) else v)
                                          for k, v in l.items()}, sort_keys=True)
                        if cle not in deja_vues:
                            deja_vues.add(cle)
                            uniques.append(l)
                    if len(uniques) < len(lignes):
                        log.info("%d doublon(s) ignoré(s)", len(lignes) - len(uniques))
                    lignes = uniques
                    nb_lignes += db.inserer_lignes(session_id, p, lignes)
                    log.info("[IA %d/%d] %d ligne(s) <- %s", i, len(candidates), len(lignes), p.url_source)
                except Exception as exc:
                    log.error("[IA %d/%d] échec sur %s : %s", i, len(candidates), p.url_source, exc)

        # 5) Langue, sentiment et concurrents cités
        etape("5/5 Analyse des textes (langue, sentiment, concurrents cités)")
        try:
            concurrents = analyser_textes(pages, args.objectif, args.mots_cles, elargissement.concurrents,
                                          client=client_ia, max_textes_ia=args.max_textes_ia)
            db.enregistrer_analyses(session_id, pages)
            log.info("Concurrents cités : %s", ", ".join(concurrents[:15]) or "aucun")
        except Exception as exc:        # les pages et les lignes sont déjà enregistrées
            log.error("Analyse des textes impossible : %s", exc)

        if not args.sans_rag:
            indexer_rag(db, session_id, client_ia, log)

        etape("Terminé")
        db.cloturer_session(session_id, len(pages))
        synchroniser_superset(db, log)

        # 6) Résumé console
        ok = sum(1 for p in pages if not p.bloque and not p.erreur)
        if schema:
            print(f"\n{nb_lignes} ligne(s) extraite(s) par l'IA ({schema['entite']}) -> table donnees_extraites")
        print("\n" + "=" * 100)
        print(f"Session {session_id} terminée en {time.perf_counter() - debut:.0f}s : "
              f"{len(pages)} page(s), {ok} OK, {len(pages) - ok} bloquée(s)/en erreur -> {args.db}")
        print("=" * 100)
        print(f"{'Score':>6}  {'Domaine':<25} {'Mots-clés':<30} Titre / URL")
        for _id, dom, score, titre, url, mots in db.top_pages(session_id, 10):
            print(f"{score:6.1f}  {dom[:25]:<25} {', '.join(mots or [])[:30]:<30} {(titre or '')[:50]}")
            print(f"{'':6}  {url}")

        if args.export_csv:
            for f in db.exporter_csv(session_id):
                print("CSV :", f)

    if args.rapport:
        from radar.ia.rapport import generer_rapport
        for f in generer_rapport(args.db, session_id):
            print("Graphique :", f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
