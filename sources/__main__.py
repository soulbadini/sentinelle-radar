"""Ligne de commande de la découverte d'URL de départ (depuis la racine du dépôt).

    python -m sources --objectif "Comparer les prix des PC portables au Maroc" --mots-cles "pc portable,laptop"
    python -m sources --mots-cles "voiture électrique,BYD,Tesla" --sortie data/urls.txt
    python -m sources --verifier-flux
    python -m sources --complements --mots-cles "pc portable" --noms "Jumia,Electroplanet" --region MA
    python -m sources --complements --finance "Jumia,Label'Vie,Tesla" --sans-youtube --sans-wikipedia

Le fichier --sortie (une URL par ligne) peut ensuite être donné au pipeline :
    python -m radar.main --fichier-urls data/urls.txt --objectif "..." --mots-cles "..."
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .decouverte import decouvrir, enregistrer
from .rss import verifier_flux


def _liste(valeur: str) -> list[str]:
    return [m.strip() for m in (valeur or "").split(",") if m.strip()]


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="python -m sources", description="Trouver les URL de départ sans URL fournie")
    p.add_argument("--objectif", default="", help="Objectif en langage naturel")
    p.add_argument("--mots-cles", default="", type=_liste, help="Mots-clés séparés par des virgules")
    p.add_argument("--max-sites", type=int, default=6, help="Nb max de sites proposés par l'IA")
    p.add_argument("--max-articles", type=int, default=10, help="Nb max d'articles (RSS + GDELT)")
    p.add_argument("--langues", default="fr,en", type=_liste)
    p.add_argument("--ia", choices=["auto", "gemini", "ollama", "aucune"], default="auto")
    p.add_argument("--sans-verification", action="store_true", help="Ne pas vérifier que les sites proposés répondent")
    p.add_argument("--sans-presse", action="store_true", help="Ne pas chercher d'articles (GDELT, RSS)")
    p.add_argument("--sortie", help="Fichier texte où écrire les URL (une par ligne)")
    p.add_argument("--verifier-flux", action="store_true", help="Vérifier les flux du registre RSS et quitter")
    p.add_argument("--complements", action="store_true",
                   help="Chercher seulement sur YouTube et Wikipédia (sans IA ni collecte) et quitter")
    p.add_argument("--noms", default="", type=_liste,
                   help="Avec --complements : noms à chercher sur Wikipédia (sinon les mots-clés)")
    p.add_argument("--region", default="", help="Avec --complements : code pays à 2 lettres pour YouTube (ex. MA)")
    p.add_argument("--sans-youtube", action="store_true", help="Avec --complements : ne pas interroger YouTube")
    p.add_argument("--sans-wikipedia", action="store_true", help="Avec --complements : ne pas interroger Wikipédia")
    p.add_argument("--finance", default=None, type=_liste,
                   help="Avec --complements : entreprises dont on veut les données boursières (ex. \"Jumia,Label'Vie\")")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    if args.verifier_flux:
        for l in verifier_flux():
            print(f"{l['nom']:<22} {l['langue'] or '':<3} robots={l['robots']:<9} {l['etat']:<20} {l['entrees']} entrée(s)")
        return 0
    if not args.objectif and not args.mots_cles and not (args.complements and args.finance):
        p.error("donner au moins --objectif ou --mots-cles")

    if args.complements:
        from .complements import collecter, enregistrer as enregistrer_complements
        res = collecter(args.objectif, args.mots_cles, noms_wikipedia=args.noms or None, langues=tuple(args.langues),
                        region=args.region or None, avec_youtube=not args.sans_youtube,
                        avec_wikipedia=not args.sans_wikipedia, avec_finance=args.finance is not None,
                        noms_finance=args.finance or None)
        print(f"\n{res.resume()}")
        for v in (res.youtube.videos if res.youtube else []):
            print(f"  [youtube  ] {v['url']}  {v['vues'] or 0:>9} vues  {v['titre'][:60]}")
        for a in (res.wikipedia.articles if res.wikipedia else []):
            print(f"  [wikipedia] {a['url']}  {a['vues_total'] or 0:>9} vues en {res.jours_wikipedia} j")
        for e in (res.finance.entreprises if res.finance else []):
            print(f"  [bourse   ] {e['nom']} -> {e['nom_officiel']} ({e['symbole']}, {e.get('place')}) : "
                  f"{e.get('cours')} {e.get('devise') or ''}, {e.get('variation_pct')} %")
        for n in (res.finance.non_trouvees if res.finance else []):
            print(f"  [bourse   ] {n} : non coté ou introuvable")
        for e in res.erreurs:
            print(f"  ! {e}")
        print(f"Trace : {enregistrer_complements(res)}")
        return 0

    client_ia = None
    if args.ia != "aucune":
        from radar.ia.llm import creer_client          # importé ici : la vérification des flux n'en a pas besoin
        try:
            client_ia = creer_client(args.ia)
        except RuntimeError as e:
            logging.getLogger("sources").warning("IA indisponible : %s", e)

    res = decouvrir(args.objectif, args.mots_cles, args.max_sites, args.max_articles, tuple(args.langues),
                    client_ia=client_ia, verifier_sites=not args.sans_verification, avec_presse=not args.sans_presse)
    trace = enregistrer(res)

    print(f"\n{res.resume()}")
    if res.mots_cles_presse:
        print("Mots-clés de presse : " + ", ".join(res.mots_cles_presse))
    for f in res.flux_specialises:
        print(f"  [flux  ] {f['url']}  - flux spécialisé proposé par l'IA")
    for x in res.sites + res.articles:
        print(f"  [{x['origine']:<6}] {x['url']}  {('- ' + x['titre'][:70]) if x.get('titre') else ''}")
    for a in res.articles_ecartes:
        print(f"  [écarté] {a['url']}  - {a.get('titre', '')[:70]}")
    for e in res.erreurs:
        print(f"  ! {e}")
    print(f"Trace : {trace}")
    if args.sortie:
        Path(args.sortie).parent.mkdir(parents=True, exist_ok=True)
        Path(args.sortie).write_text("\n".join(res.urls()) + "\n", encoding="utf-8")
        print(f"URL écrites dans {args.sortie}")
    return 0 if res.urls() else 1


if __name__ == "__main__":
    raise SystemExit(main())
