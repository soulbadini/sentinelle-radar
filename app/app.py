"""
app.py : interface graphique de l'application (Streamlit)
=========================================================
Lancement :   streamlit run app.py

Assistant en 4 étapes, puis lancement et tableau de bord :
  1. Projet     : sujet / nom du projet
  2. Objectifs  : ce qu'on cherche, en langage naturel
  3. URLs       : les sites à collecter
  4. Mots-clés  : pour filtrer la pertinence
  5. Lancement  : le pipeline (main.py) tourne dans un processus séparé,
                  avec la progression affichée en direct
  -> Résultats  : tableau extrait par l'IA, graphiques, sites/pages, contenu

Tout est générique : les colonnes du tableau sont décidées par l'IA à partir
de l'objectif saisi, aucun site ni sujet n'est codé en dur.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

DOSSIER = Path(__file__).resolve().parent.parent  # racine du dépôt
sys.path.insert(0, str(DOSSIER))

from radar.ia.llm import charger_env  # noqa: E402

DB = DOSSIER / "data" / "scraping.duckdb"

st.set_page_config(page_title="Collecteur Web BI", page_icon="🕸️", layout="wide")
charger_env()

ETAPES = ["📁 Projet", "🎯 Objectifs", "🌐 URLs", "🔑 Mots-clés", "🚀 Lancement"]
DEFAUTS = {"etape": 0, "vue": "assistant", "session_id": None, "sujet": "", "description": "",
           "objectif": "", "urls_txt": "", "mots_txt": ""}
for cle, valeur in DEFAUTS.items():
    st.session_state.setdefault(cle, valeur)


# --------------------------------------------------------------------------- #
# Accès base (lecture seule)
# --------------------------------------------------------------------------- #
def requete(sql: str, params=None) -> pd.DataFrame:
    if not DB.exists():
        return pd.DataFrame()
    try:
        with duckdb.connect(str(DB), read_only=True) as con:
            return con.execute(sql, params or []).df()
    except duckdb.Error as exc:
        st.warning(f"Base momentanément indisponible : {exc}")
        return pd.DataFrame()


def liste_urls(texte: str) -> list[str]:
    urls = []
    for brut in texte.replace(",", "\n").splitlines():
        u = brut.strip()
        if u:
            urls.append(u if u.startswith(("http://", "https://")) else f"https://{u}")
    return list(dict.fromkeys(urls))


def liste_mots(texte: str) -> list[str]:
    return [m.strip() for m in texte.replace("\n", ",").split(",") if m.strip()]


# --------------------------------------------------------------------------- #
# Barre latérale : état de l'IA + historique
# --------------------------------------------------------------------------- #
with st.sidebar:
    st.title("🕸️ Collecteur Web BI")
    st.caption("Crawl furtif · extraction par IA · DuckDB")
    if st.button("➕ Nouveau projet", use_container_width=True, type="primary"):
        for cle, valeur in DEFAUTS.items():
            st.session_state[cle] = valeur
        st.rerun()

    st.divider()
    if os.environ.get("GEMINI_API_KEY"):
        st.success(f"IA : Gemini ({os.environ.get('GEMINI_MODEL', 'flash')})", icon="🧠")
    else:
        st.info("IA : Ollama si disponible, sinon pages + scores uniquement", icon="🧠")

    st.subheader("Historique")
    historique = requete("""
        SELECT s.session_id, COALESCE(NULLIF(s.sujet, ''), s.objectif) AS sujet, s.date_debut,
               s.nb_pages, (SELECT COUNT(*) FROM donnees_extraites d WHERE d.session_id = s.session_id) AS lignes
        FROM sessions_scraping s ORDER BY s.session_id DESC LIMIT 30""")
    if historique.empty:
        st.caption("Aucun projet pour l'instant.")
    for _, h in historique.iterrows():
        libelle = f"#{h.session_id} · {str(h.sujet)[:32]}\n{h.date_debut:%d/%m %H:%M} · {h.lignes} lignes"
        if st.button(libelle, key=f"hist_{h.session_id}", use_container_width=True):
            st.session_state.vue, st.session_state.session_id = "resultats", int(h.session_id)
            st.rerun()


# --------------------------------------------------------------------------- #
# Assistant (fenêtres de saisie)
# --------------------------------------------------------------------------- #
def entete_assistant():
    e = st.session_state.etape
    colonnes = st.columns(len(ETAPES))
    for i, (col, nom) in enumerate(zip(colonnes, ETAPES)):
        style = "**" if i == e else ""
        col.markdown(f"{'✅' if i < e else '⬜' if i > e else '👉'} {style}{nom}{style}")
    st.progress((e + 1) / len(ETAPES))


def navigation(valide: bool, message: str = ""):
    gauche, _, droite = st.columns([1, 4, 1])
    if st.session_state.etape > 0 and gauche.button("← Précédent", use_container_width=True):
        st.session_state.etape -= 1
        st.rerun()
    if droite.button("Suivant →", use_container_width=True, type="primary"):
        if valide:
            st.session_state.etape += 1
            st.rerun()
        else:
            st.warning(message)


def assistant():
    st.header("Nouveau projet de collecte")
    entete_assistant()
    e = st.session_state.etape

    if e == 0:
        st.subheader("📁 Fenêtre 1 : Projet")
        st.session_state.sujet = st.text_input(
            "Sujet du projet", st.session_state.sujet,
            placeholder="ex : Marché des voitures d'occasion au Maroc")
        st.session_state.description = st.text_area(
            "Description (optionnelle)", st.session_state.description, height=100,
            placeholder="Contexte, commanditaire, période étudiée…")
        navigation(bool(st.session_state.sujet.strip()), "Saisissez le sujet du projet.")

    elif e == 1:
        st.subheader("🎯 Fenêtre 2 : Objectifs")
        st.caption("Décrivez en langage naturel ce que vous cherchez. L'IA en déduit les colonnes du tableau.")
        st.session_state.objectif = st.text_area(
            "Objectifs de la collecte", st.session_state.objectif, height=160,
            placeholder="ex : Trouver tous les prix des Mercedes C220 modèle 2016, "
                        "avec le kilométrage et la ville de chaque annonce.")
        navigation(len(st.session_state.objectif.strip()) >= 10, "Décrivez l'objectif (10 caractères minimum).")

    elif e == 2:
        st.subheader("🌐 Fenêtre 3 : URLs à collecter")
        st.caption("Une URL par ligne. Le crawler explore aussi les liens internes pertinents.")
        st.session_state.urls_txt = st.text_area(
            "URLs", st.session_state.urls_txt, height=200,
            placeholder="https://www.site1.ma/recherche?q=...\nhttps://www.site2.com/categorie/...")
        urls = liste_urls(st.session_state.urls_txt)
        if urls:
            st.success(f"{len(urls)} URL(s) détectée(s)")
        navigation(bool(urls), "Ajoutez au moins une URL.")

    elif e == 3:
        st.subheader("🔑 Fenêtre 4 : Mots-clés")
        st.caption("Séparés par des virgules. Ils guident le crawl et le score de pertinence.")
        st.session_state.mots_txt = st.text_input(
            "Mots-clés", st.session_state.mots_txt, placeholder="ex : mercedes, c220, 2016, prix")
        mots = liste_mots(st.session_state.mots_txt)
        if mots:
            st.markdown(" ".join(f"`{m}`" for m in mots))
        navigation(bool(mots), "Ajoutez au moins un mot-clé.")

    else:
        lancement()


# --------------------------------------------------------------------------- #
# Lancement du pipeline (processus séparé, progression en direct)
# --------------------------------------------------------------------------- #
def lancement():
    st.subheader("🚀 Récapitulatif et lancement")
    urls, mots = liste_urls(st.session_state.urls_txt), liste_mots(st.session_state.mots_txt)
    c1, c2 = st.columns(2)
    c1.markdown(f"**Sujet :** {st.session_state.sujet}")
    c1.markdown(f"**Objectifs :** {st.session_state.objectif}")
    c1.markdown("**Mots-clés :** " + " ".join(f"`{m}`" for m in mots))
    c2.markdown("**URLs :**\n" + "\n".join(f"- {u}" for u in urls))

    with st.expander("⚙️ Paramètres avancés"):
        a, b, c = st.columns(3)
        profondeur = a.slider("Profondeur de crawl", 0, 3, 1, help="0 = uniquement les URLs saisies")
        max_pages = b.slider("Pages max par site", 1, 50, 10)
        max_ia = c.slider("Pages max analysées par l'IA", 1, 40, 10)
        ia = a.selectbox("IA d'extraction", ["auto", "gemini", "ollama", "aucune"])
        visible = b.checkbox("Navigateur visible", value=False, help="Plus discret face aux anti-bots, mais plus lent")
        robots = c.checkbox("Respecter robots.txt", value=True)
        suivre_tous = a.checkbox("Suivre aussi les liens non pertinents", value=False)

    gauche, _, droite = st.columns([1, 3, 2])
    if gauche.button("← Précédent", use_container_width=True):
        st.session_state.etape -= 1
        st.rerun()
    if not droite.button("🚀 Lancer la collecte", type="primary", use_container_width=True):
        return

    commande = [sys.executable, "-u", "-m", "radar.main",
                "--sujet", st.session_state.sujet, "--objectif", st.session_state.objectif,
                "--urls", ",".join(urls), "--mots-cles", ",".join(mots),
                "--profondeur", str(profondeur), "--max-pages", str(max_pages),
                "--max-pages-ia", str(max_ia), "--ia", ia, "--db", str(DB), "--rapport", "--export-csv"]
    if visible:
        commande.append("--headful")
    if not robots:
        commande.append("--ignorer-robots")
    if suivre_tous:
        commande.append("--suivre-tous")

    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    session_id, lignes = None, []
    with st.status("Collecte en cours…", expanded=True) as statut:
        zone_etape, zone_logs = st.empty(), st.empty()
        processus = subprocess.Popen(commande, cwd=DOSSIER, env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        for ligne in processus.stdout:
            ligne = ligne.rstrip()
            if ligne.startswith("SESSION_ID="):
                session_id = int(ligne.split("=", 1)[1])
            elif ligne.startswith("ETAPE|"):
                zone_etape.markdown(f"### ⏳ {ligne.split('|', 1)[1]}")
                statut.update(label=ligne.split("|", 1)[1])
            elif ligne:
                lignes.append(ligne)
                zone_logs.code("\n".join(lignes[-25:]), language="log")
        code = processus.wait()
        if code == 0:
            statut.update(label="Collecte terminée ✅", state="complete", expanded=False)
        else:
            statut.update(label=f"Le processus s'est arrêté (code {code})", state="error")

    if session_id is not None:
        st.session_state.vue, st.session_state.session_id = "resultats", session_id
        st.rerun()
    else:
        st.error("La collecte n'a pas démarré. Journal :")
        st.code("\n".join(lignes[-40:]))


# --------------------------------------------------------------------------- #
# Tableau de bord des résultats
# --------------------------------------------------------------------------- #
def graphiques_auto(df: pd.DataFrame, schema: dict):
    """Graphiques choisis selon le TYPE des colonnes décidées par l'IA."""
    nombres = [c["nom"] for c in schema.get("colonnes", [])
               if c["type"] == "nombre" and c["nom"] in df and df[c["nom"]].notna().sum() >= 2]
    # La 1re colonne identifie l'élément (nom, titre, modèle...) : pas de graphique de répartition.
    textes = [c["nom"] for c in schema.get("colonnes", [])[1:]
              if c["type"] in ("texte", "booleen") and c["nom"] in df
              and 2 <= df[c["nom"]].nunique() <= 30 and df[c["nom"]].nunique() < len(df)]
    if not nombres and not textes:
        st.info("Pas assez de données numériques ou catégorielles pour générer des graphiques.")
        return

    for col in nombres:
        st.markdown(f"#### {col}")
        g1, g2 = st.columns(2)
        g1.altair_chart(alt.Chart(df).mark_bar().encode(
            alt.X(f"{col}:Q", bin=alt.Bin(maxbins=15), title=col), alt.Y("count()", title="Nombre")
        ).properties(title=f"Distribution de {col}", height=280), use_container_width=True)
        if df["domaine"].nunique() > 1:
            g2.altair_chart(alt.Chart(df).mark_bar().encode(
                alt.X("domaine:N", title="Site"), alt.Y(f"mean({col}):Q", title=f"{col} moyen"),
                tooltip=["domaine", alt.Tooltip(f"mean({col}):Q", format=",.2f"), "count()"]
            ).properties(title=f"{col} moyen par site", height=280), use_container_width=True)
        else:
            stats = df[col].describe()[["count", "mean", "min", "50%", "max"]]
            g2.dataframe(stats.rename({"count": "nombre", "mean": "moyenne", "50%": "médiane"})
                         .to_frame(col).style.format("{:,.2f}"), use_container_width=True)

    if len(nombres) >= 2:
        x, y = nombres[0], nombres[1]
        st.altair_chart(alt.Chart(df).mark_circle(size=70).encode(
            alt.X(f"{x}:Q"), alt.Y(f"{y}:Q"), color="domaine:N", tooltip=list(df.columns[:6])
        ).properties(title=f"{y} en fonction de {x}", height=320), use_container_width=True)

    for col in textes[:3]:
        comptes = df[col].astype(str).value_counts().head(15).reset_index()
        comptes.columns = [col, "nombre"]
        st.altair_chart(alt.Chart(comptes).mark_bar().encode(
            alt.Y(f"{col}:N", sort="-x", title=col), alt.X("nombre:Q")
        ).properties(title=f"Répartition par {col}", height=min(40 * len(comptes) + 40, 420)),
            use_container_width=True)


def resultats():
    sid = st.session_state.session_id
    session = requete("SELECT * FROM sessions_scraping WHERE session_id = ?", [sid])
    if session.empty:
        st.error("Session introuvable.")
        return
    s = session.iloc[0]
    schema = json.loads(s.schema_json) if isinstance(s.get("schema_json"), str) and s.schema_json else {}
    pages = requete("""SELECT id, domaine, profondeur, statut_http, bloque, erreur, score_pertinence_objectif AS score,
                              mots_cles_trouves, nb_mots, titre, url_source, contenu_markdown
                       FROM pages WHERE session_id = ? ORDER BY score DESC""", [sid])
    brutes = requete("SELECT url_source, domaine, donnees FROM donnees_extraites WHERE session_id = ? ORDER BY id", [sid])
    donnees = pd.DataFrame()
    if not brutes.empty:
        donnees = pd.DataFrame([json.loads(d) for d in brutes.donnees])
        donnees["domaine"], donnees["url_source"] = brutes.domaine.values, brutes.url_source.values

    st.header(f"📊 {s.sujet or 'Projet'}  ·  session #{sid}")
    st.markdown(f"**Objectif :** {s.objectif}")
    mots_cles = list(s.mots_cles) if s.mots_cles is not None else []
    urls = list(s.urls) if s.urls is not None else []
    st.markdown("**Mots-clés :** " + " ".join(f"`{m}`" for m in mots_cles))

    ok = pages[~pages.bloque & pages.erreur.isna()] if not pages.empty else pages
    m = st.columns(5)
    m[0].metric("Sites", len(urls))
    m[1].metric("Pages collectées", len(ok))
    m[2].metric("Pages bloquées / erreurs", len(pages) - len(ok))
    m[3].metric(f"Lignes extraites ({schema.get('entite', 'éléments')})", len(donnees))
    if pd.notna(s.date_fin):
        m[4].metric("Durée", f"{(s.date_fin - s.date_debut).total_seconds():.0f} s")

    onglets = st.tabs(["📋 Données extraites", "📈 Graphiques", "🌐 Sites & pages", "📝 Contenu", "🧠 Schéma IA"])

    with onglets[0]:
        if donnees.empty:
            if not schema:
                st.info("Aucune IA n'était disponible : consultez les pages pertinentes dans « Sites & pages ».")
            else:
                st.warning("L'IA n'a trouvé aucun élément correspondant aux critères dans les pages collectées.")
        else:
            st.caption(f"1 ligne = 1 {schema.get('entite', 'élément')} · critères : {schema.get('criteres', '')}")
            st.dataframe(donnees, use_container_width=True, hide_index=True, height=480,
                         column_config={"url_source": st.column_config.LinkColumn("source")})
            d1, d2 = st.columns(2)
            d1.download_button("⬇️ Télécharger en CSV", donnees.to_csv(index=False, sep=";").encode("utf-8-sig"),
                               f"session_{sid}_donnees.csv", "text/csv", use_container_width=True)
            d2.download_button("⬇️ Télécharger en JSON",
                               donnees.to_json(orient="records", force_ascii=False, indent=1).encode("utf-8"),
                               f"session_{sid}_donnees.json", "application/json", use_container_width=True)

    with onglets[1]:
        if not donnees.empty and schema:
            graphiques_auto(donnees, schema)
        if not ok.empty:
            st.markdown("#### Pertinence des pages collectées")
            top = ok.head(15).assign(page=lambda d: d.titre.fillna("").str.slice(0, 60))
            st.altair_chart(alt.Chart(top).mark_bar().encode(
                alt.Y("page:N", sort="-x", title=None), alt.X("score:Q", scale=alt.Scale(domain=[0, 100])),
                color="domaine:N", tooltip=["titre", "url_source", "score"]
            ).properties(height=min(30 * len(top) + 40, 500)), use_container_width=True)

    with onglets[2]:
        if pages.empty:
            st.info("Aucune page.")
        else:
            synthese = pages.groupby("domaine").agg(
                pages=("id", "count"), ok=("bloque", lambda b: int((~b).sum())),
                bloquees=("bloque", "sum"), score_moyen=("score", "mean")).reset_index()
            synthese["statut"] = synthese.apply(
                lambda r: "✅ accessible" if r.ok > 0 else "⛔ site protégé (accès refusé par l'anti-bot)", axis=1)
            st.dataframe(synthese, use_container_width=True, hide_index=True,
                         column_config={"score_moyen": st.column_config.NumberColumn(format="%.1f")})
            vue = pages.assign(etat=pages.apply(
                lambda r: "⛔ bloquée" if r.bloque else ("⚠️ erreur" if pd.notna(r.erreur) else "✅ ok"), axis=1))
            st.dataframe(vue[["etat", "score", "domaine", "profondeur", "statut_http", "mots_cles_trouves",
                              "nb_mots", "titre", "url_source"]],
                         use_container_width=True, hide_index=True,
                         column_config={"url_source": st.column_config.LinkColumn("url"),
                                        "score": st.column_config.ProgressColumn(min_value=0, max_value=100,
                                                                                 format="%.0f")})

    with onglets[3]:
        if ok.empty:
            st.info("Aucun contenu.")
        else:
            choix = st.selectbox("Page", ok.index, format_func=lambda i: f"[{ok.score[i]:.0f}] {ok.titre[i] or ok.url_source[i]}")
            st.caption(ok.url_source[choix])
            with st.container(height=500):
                st.markdown(ok.contenu_markdown[choix] or "_(vide)_")

    with onglets[4]:
        if schema:
            st.markdown(f"**IA utilisée :** {s.fournisseur_ia}  \n**1 ligne =** {schema['entite']}  \n"
                        f"**Critères :** {schema['criteres']}")
            st.dataframe(pd.DataFrame(schema["colonnes"]), use_container_width=True, hide_index=True)
        else:
            st.info("Pas de schéma : aucune IA n'était disponible pour cette session.")


# --------------------------------------------------------------------------- #
if st.session_state.vue == "resultats" and st.session_state.session_id is not None:
    resultats()
else:
    assistant()
