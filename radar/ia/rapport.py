"""
rapport.py
==========
Génération des graphiques BI à partir de la base DuckDB (matplotlib, PNG).

Utilisable seul :
    python -m radar.ia.rapport --db data/scraping.duckdb               # dernière session
    python -m radar.ia.rapport --db data/scraping.duckdb --session 3
"""
from __future__ import annotations

import argparse
import logging
import re
import textwrap
import warnings
from pathlib import Path
from typing import List, Optional

import duckdb
import matplotlib

matplotlib.use("Agg")  # rendu sans écran
import matplotlib.pyplot as plt  # noqa: E402

log = logging.getLogger(__name__)
# Les titres de pages contiennent parfois des emojis absents de la police par défaut.
warnings.filterwarnings("ignore", message="Glyph .* missing from font")


def _sauver(fig, chemin: Path, fichiers: List[str]):
    fig.tight_layout()
    fig.savefig(chemin, dpi=130)
    plt.close(fig)
    fichiers.append(str(chemin))


def generer_rapport(db_path: str, session_id: Optional[int] = None, dossier: str = "rapports") -> List[str]:
    con = duckdb.connect(db_path, read_only=True)
    if session_id is None:
        session_id = con.execute("SELECT MAX(session_id) FROM sessions_scraping").fetchone()[0]
        if session_id is None:
            raise SystemExit("Aucune session dans la base.")
    sortie = Path(dossier) / f"session_{session_id}"
    sortie.mkdir(parents=True, exist_ok=True)
    fichiers: List[str] = []
    sid = [session_id]

    # 1. Top 15 des pages les plus pertinentes
    df = con.execute("""
        SELECT COALESCE(NULLIF(titre, ''), url_source) AS libelle, domaine, score_pertinence_objectif AS score
        FROM pages WHERE session_id = ? AND NOT bloque AND erreur IS NULL
        ORDER BY score DESC LIMIT 15""", sid).df()
    if not df.empty:
        df = df.iloc[::-1]
        fig, ax = plt.subplots(figsize=(11, 6))
        libelles = [textwrap.shorten(re.sub(r"[^\u0000-￿]", "", f"{t} ({d})"), 70)  # sans emojis
                    for t, d in zip(df.libelle, df.domaine)]
        ax.barh(libelles, df.score, color="#3b6fb6")
        ax.set_xlabel("Score de pertinence (0-100)")
        ax.set_title("Top des pages les plus pertinentes pour l'objectif")
        ax.set_xlim(0, 100)
        _sauver(fig, sortie / "01_top_pages.png", fichiers)

    # 2. Score moyen / nb de pages par domaine
    df = con.execute("SELECT * FROM v_synthese_domaines WHERE session_id = ? ORDER BY score_moyen DESC", sid).df()
    if not df.empty:
        fig, ax1 = plt.subplots(figsize=(10, 5))
        ax1.bar(df.domaine, df.score_moyen, color="#3b6fb6", label="Score moyen")
        ax1.set_ylabel("Score moyen")
        ax1.tick_params(axis="x", rotation=30)
        ax2 = ax1.twinx()
        ax2.plot(df.domaine, df.nb_pages, color="#d9822b", marker="o", label="Nb pages")
        ax2.set_ylabel("Nombre de pages")
        ax1.set_title("Pertinence moyenne et volume crawlé par domaine")
        _sauver(fig, sortie / "02_domaines.png", fichiers)

    # 3. Occurrences des mots-clés par domaine (barres empilées)
    df = con.execute("""SELECT domaine, mot_cle, total_occurrences FROM v_mots_cles_par_domaine
                        WHERE session_id = ?""", sid).df()
    if not df.empty:
        pivot = df.pivot_table(index="mot_cle", columns="domaine", values="total_occurrences",
                               aggfunc="sum", fill_value=0)
        pivot = pivot.loc[pivot.sum(axis=1).sort_values(ascending=False).index]
        fig, ax = plt.subplots(figsize=(10, 5))
        pivot.plot(kind="bar", stacked=True, ax=ax, colormap="tab10")
        ax.set_ylabel("Occurrences")
        ax.set_xlabel("")
        ax.set_title("Fréquence des mots-clés par domaine")
        ax.tick_params(axis="x", rotation=30)
        _sauver(fig, sortie / "03_mots_cles.png", fichiers)

    # 4. Distribution des scores
    df = con.execute("""SELECT score_pertinence_objectif AS score FROM pages
                        WHERE session_id = ? AND NOT bloque AND erreur IS NULL""", sid).df()
    if not df.empty:
        fig, ax = plt.subplots(figsize=(8, 4.5))
        ax.hist(df.score, bins=10, range=(0, 100), color="#3b6fb6", edgecolor="white")
        ax.set_xlabel("Score de pertinence")
        ax.set_ylabel("Nombre de pages")
        ax.set_title("Distribution des scores de pertinence")
        _sauver(fig, sortie / "04_distribution_scores.png", fichiers)

    # 5. Score moyen selon la profondeur de crawl
    df = con.execute("""SELECT profondeur, AVG(score_pertinence_objectif) AS score, COUNT(*) AS n
                        FROM pages WHERE session_id = ? AND NOT bloque AND erreur IS NULL
                        GROUP BY profondeur ORDER BY profondeur""", sid).df()
    if not df.empty:
        fig, ax = plt.subplots(figsize=(7, 4.5))
        barres = ax.bar(df.profondeur.astype(str), df.score, color="#5a9e6f")
        ax.bar_label(barres, labels=[f"n={n}" for n in df.n])
        ax.set_xlabel("Profondeur (0 = URL fournie)")
        ax.set_ylabel("Score moyen")
        ax.set_title("Pertinence moyenne selon la profondeur")
        _sauver(fig, sortie / "05_profondeur.png", fichiers)

    con.close()
    log.info("%d graphique(s) générés dans %s", len(fichiers), sortie)
    return fichiers


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    ap = argparse.ArgumentParser(description="Génère les graphiques BI d'une session de scraping.")
    ap.add_argument("--db", default="data/scraping.duckdb")
    ap.add_argument("--session", type=int, default=None, help="ID de session (défaut : la dernière)")
    ap.add_argument("--dossier", default="rapports")
    a = ap.parse_args()
    for f in generer_rapport(a.db, a.session, a.dossier):
        print(f)
