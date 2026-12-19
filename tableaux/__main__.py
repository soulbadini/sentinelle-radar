"""Ligne de commande des tableaux de bord à la demande (depuis la racine du dépôt).

    python -m tableaux --catalogue                          # données disponibles pour la dernière étude
    python -m tableaux --exemple                            # vue d'ensemble construite sans IA
    python -m tableaux --plan plan.json --session 3         # calcule un plan écrit à la main ou par l'IA
    python -m tableaux --demande "prix moyen par marque et sentiment par site"     # avec l'IA (radar/ia)
    python -m tableaux --consigne "prix moyen par marque"   # affiche la consigne envoyée à l'IA
    python -m tableaux --question "quel concurrent est le moins cher ?"           # avec l'IA (radar/ia)
    python -m tableaux --synthese "fais une analyse SWOT de Jumia"                # avec l'IA (radar/ia)
    python -m tableaux --faits                              # dossier de faits donné à l'IA pour une synthèse
    python -m tableaux --classer "résume la position de Jumia"                    # type de demande
    python -m tableaux --passages "délais de livraison" --mode hybride            # passages retrouvés (RAG)
    python -m tableaux --indexer                            # calcule l'index FAISS de l'étude

La page HTML est écrite dans data/rapports/ (ou --sortie), visible depuis Windows, et s'ouvre dans un navigateur.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import SourceDuckDB, catalogue_etude, consigne_ia, generer, plan_par_defaut


def _ia(fonction: str):
    """Fonction d'IA d'Abdellah (radar/ia/tableaux.py) et client IA (Gemini ou Ollama)."""
    try:
        import radar.ia.tableaux as module
        f = getattr(module, fonction)
    except (ImportError, AttributeError):
        raise SystemExit(f"La fonction d'IA « {fonction} » (radar/ia/tableaux.py) n'est pas encore disponible. "
                         "En attendant : --exemple, --plan fichier.json, --consigne ou --faits.") from None
    from . import client_pour_demandes
    client = client_pour_demandes()
    if client is None:
        raise SystemExit("Aucune IA disponible (clé Gemini dans .env ou Ollama).")
    return f, client


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    import logging
    logging.basicConfig(level=logging.INFO, format="%(message)s")     # progression des embeddings
    logging.getLogger("faiss").setLevel(logging.WARNING)               # messages de chargement sans intérêt
    p = argparse.ArgumentParser(prog="python -m tableaux", description="Tableaux de bord à la demande")
    p.add_argument("--db", default="data/scraping.duckdb", help="Base DuckDB")
    p.add_argument("--session", type=int, default=None, help="Numéro de l'étude (défaut : la dernière)")
    quoi = p.add_mutually_exclusive_group(required=True)
    quoi.add_argument("--catalogue", action="store_true", help="Afficher les données disponibles")
    quoi.add_argument("--plan", help="Fichier JSON du plan à calculer")
    quoi.add_argument("--exemple", action="store_true", help="Vue d'ensemble construite sans IA (pour essayer)")
    quoi.add_argument("--demande", help="Demande en langage naturel (traduite en plan par l'IA)")
    quoi.add_argument("--consigne", help="Afficher la consigne qui serait envoyée à l'IA pour cette demande")
    quoi.add_argument("--question", help="Question sur les données (réponse rédigée par l'IA)")
    quoi.add_argument("--synthese", help="Texte à rédiger : résumé, analyse SWOT, recommandations…")
    quoi.add_argument("--faits", action="store_true", help="Afficher le dossier de faits de l'étude")
    quoi.add_argument("--classer", help="Type de la demande (étude, tableau, question, synthèse) sans IA")
    quoi.add_argument("--passages", help="Passages retrouvés pour une demande (RAG), avec le mode utilisé")
    quoi.add_argument("--indexer", action="store_true", help="Calculer l'index FAISS de l'étude (embeddings Gemini)")
    p.add_argument("--mode", choices=["bm25", "faiss", "hybride"], help="Avec --passages : mode de recherche "
                   "(défaut : RAG_RECHERCHE du .env, sinon hybride)")
    p.add_argument("-k", type=int, default=8, help="Avec --passages : nombre de passages")
    p.add_argument("--json", action="store_true", help="Avec --catalogue : sortie JSON")
    p.add_argument("--sortie", help="Fichier HTML (défaut : data/rapports/session_N/tableau_de_bord.html)")
    args = p.parse_args(argv)

    if args.classer:
        from .reponses import classer_sans_ia
        print(classer_sans_ia(args.classer))
        return 0

    with SourceDuckDB(args.db) as source:
        cat = catalogue_etude(source, args.session)
        if args.passages:
            return _afficher_passages(source, cat.session_id, args.passages, args.mode, args.k)
        if args.indexer:
            from .rag import indexer
            print(f"Index FAISS : {indexer(source, cat.session_id)} passages vectorisés "
                  f"(data/rag/session_{cat.session_id}/)")
            return 0
        if args.faits or args.synthese:
            from .faits import rassembler
            faits = rassembler(source, cat.session_id, demande=args.synthese)
            if args.faits:
                print(faits.en_texte())
                return 0
            return _afficher_synthese(*_ia("rediger_synthese"), args.synthese, faits)
        if args.question:
            f, client = _ia("repondre_question")
            rep = f(client, args.question, cat, source)
            print(rep.get("reponse"))
            for n in rep.get("a_verifier") or []:
                print("  ! chiffre à vérifier :", n)
            from .rag import regrouper_sources
            sources = [{"numero": i, "titre": p.titre, "url": p.url}
                       for i, p in enumerate(rep.get("passages") or [], 1)]
            for nums, titre, url in regrouper_sources(sources, rep.get("sources")) if rep.get("sources") else []:
                print(f"[{', '.join(map(str, nums))}] {titre} — {url}")
            return 0
        if args.catalogue:
            print(json.dumps(cat.en_dict(), ensure_ascii=False, indent=1, default=str) if args.json
                  else cat.decrire())
            return 0
        if args.consigne:
            print(consigne_ia(args.consigne, cat))
            return 0
        if args.plan:
            plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        elif args.exemple:
            plan = plan_par_defaut(cat)
        else:
            f, client = _ia("planifier_tableau")
            plan = f(client, args.demande, cat)
        tdb = generer(plan, source, cat.session_id)

    print(f"{tdb.titre} (étude n°{tdb.session_id})")
    if tdb.remarque:
        print("  Remarque :", tdb.remarque)
    for e in tdb.erreurs + tdb.avertissements:
        print("  !", e)
    for r in tdb.resultats:
        etat = r.message or f"{len(r.donnees)} ligne(s)"
        print(f"  - [{r.graphique['type']}] {r.titre} : {etat}")
    if not tdb.resultats:
        return 1
    from .figures import en_html
    sortie = Path(args.sortie or f"data/rapports/session_{tdb.session_id}/tableau_de_bord.html")
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(en_html(tdb), encoding="utf-8")
    print("Page :", sortie)
    return 0


def _afficher_passages(source, session_id, demande, mode, k) -> int:
    import time
    from .rag import retrouver
    debut = time.perf_counter()
    rech = retrouver(source, session_id, demande, k=k, mode=mode)
    print(f"Recherche {rech.mode} : {len(rech.passages)} passage(s) en {time.perf_counter() - debut:.2f}s")
    for r in rech.remarques:
        print("  !", r)
    for i, p in enumerate(rech.passages, 1):
        print(f"\n[{i}] score {p.score:.4f} · {p.titre} ({p.url})\n    {p.texte[:300]}")
    return 0


def _afficher_synthese(f, client, demande, faits) -> int:
    syn = f(client, demande, faits)
    print("#", syn.get("titre") or "Synthèse", "\n")
    print(syn.get("texte"))
    for n in syn.get("a_verifier") or []:
        print("  ! chiffre à vérifier :", n)
    from .rag import regrouper_sources
    for nums, titre, url in regrouper_sources(faits.sources, syn.get("sources")):
        print(f"[{', '.join(map(str, nums))}] {titre} — {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
