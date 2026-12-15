"""
comparer.py
===========
Compare, sur une collecte DÉJÀ enregistrée, les pages envoyées à l'IA par l'ancien calcul (score stocké dans la
base) et par le calcul actuel (nettoyage + notions). Aucune nouvelle collecte, la base est lue seulement.

    python -m radar.traitement.comparer --session 1            # sans IA
    python -m radar.traitement.comparer --session 1 --ia auto  # avec synonymes et traductions (1 appel)

N'a de sens que pour une session collectée avant la nouvelle version du traitement.
"""
from __future__ import annotations

import argparse
import sys
from typing import List, Tuple

import duckdb

from radar.config import PageScrapee
from radar.ia.llm import creer_client
from radar.traitement.nettoyage import nettoyer_pages
from radar.traitement.notions import elargir
from radar.traitement.relevance import ScoreurPertinence, choisir_pages


def comparer(db: str, session_id: int, client=None, score_min: float = 5.0,
             maximum: int = 15) -> Tuple[List[PageScrapee], List[PageScrapee]]:
    """(pages envoyées avant, pages envoyées maintenant)."""
    with duckdb.connect(db, read_only=True) as con:
        session = con.execute("SELECT sujet, objectif, mots_cles FROM sessions_scraping WHERE session_id = ?",
                              [session_id]).fetchone()
        if session is None:
            raise SystemExit(f"Session {session_id} introuvable dans {db}")
        lignes = con.execute("""SELECT url_source, url_racine, domaine, profondeur, date_scraping, titre,
                                       contenu_markdown, bloque, score_pertinence_objectif
                                FROM pages WHERE session_id = ? ORDER BY id""", [session_id]).fetchall()
    pages = [PageScrapee(url_source=u, url_racine=r or "", domaine=d or "", profondeur=n or 0, date_scraping=j,
                         titre=t or "", contenu_markdown=c or "", bloque=bool(b), score_pertinence_objectif=s or 0.0)
             for u, r, d, n, j, t, c, b, s in lignes]
    # L'ancien choix ne retirait pas les pages identiques.
    avant = sorted((p for p in pages if p.contenu_markdown and not p.bloque and p.score_pertinence_objectif >= score_min),
                   key=lambda p: p.score_pertinence_objectif, reverse=True)[:maximum]
    sujet, objectif, mots_cles = session[0] or "", session[1] or "", list(session[2] or [])
    nettoyer_pages(pages)
    ScoreurPertinence(objectif, mots_cles, elargissement=elargir(client, sujet, objectif, mots_cles)).scorer(pages)
    return avant, choisir_pages(pages, score_min, maximum)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pages envoyées à l'IA : ancien calcul et calcul actuel.")
    ap.add_argument("--db", default="data/scraping.duckdb")
    ap.add_argument("--session", type=int, required=True)
    ap.add_argument("--ia", choices=["aucune", "auto", "gemini", "ollama"], default="aucune")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    avant, apres = comparer(a.db, a.session, None if a.ia == "aucune" else creer_client(a.ia))
    adresses = [{p.url_source for p in liste} for liste in (avant, apres)]
    for titre, liste in (("GARDÉES", [p for p in apres if p.url_source in adresses[0]]),
                         ("AJOUTÉES", [p for p in apres if p.url_source not in adresses[0]]),
                         ("RETIRÉES", [p for p in avant if p.url_source not in adresses[1]])):
        print(f"\n{titre} ({len(liste)})")
        for p in liste:
            print(f"  {p.score_pertinence_objectif:5.1f}  {p.titre[:70]}\n         {p.url_source}")
    print(f"\nPages envoyées à l'IA : {len(avant)} avant, {len(apres)} maintenant.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
