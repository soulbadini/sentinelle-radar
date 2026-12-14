"""
app.py : interface Sentinelle Radar (Streamlit)
===============================================
Lancement (depuis la racine du dépôt) :   streamlit run app/app.py

Parcours utilisateur :
  1. Écran de départ « Que voulez-vous surveiller ? » : objectif, mots-clés et URL,
     tous facultatifs, au moins un des trois. Sans URL, le pipeline appelle la
     solution de secours (dossier sources/ : IA, GDELT, RSS).
  2. Options avancées (profondeur, pages, IA), fermées par défaut.
  3. Collecte : progression lisible (étape, pages visitées, pages retenues,
     lignes extraites) ; le journal technique reste disponible mais replié.
  4. Résultats en onglets : Synthèse, Tableau, Graphiques, Sources ;
     filtre par concurrent (site), exports CSV / JSON / PDF, lien vers Superset.

Tout est générique : les colonnes du tableau sont décidées par l'IA à partir
de l'objectif saisi, aucun site ni sujet n'est codé en dur.
"""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

DOSSIER = Path(__file__).resolve().parent.parent  # racine du dépôt
sys.path.insert(0, str(DOSSIER))

from radar.ia.llm import charger_env  # noqa: E402

DB = DOSSIER / "data" / "scraping.duckdb"
NOM_APP = "Sentinelle Radar"
SUPERSET_URL = os.environ.get("SUPERSET_URL", f"http://localhost:{os.environ.get('SUPERSET_PORT', '8088')}")

# --------------------------------------------------------------------------- #
# Charte graphique
# --------------------------------------------------------------------------- #
BLEU_NUIT = "#0B2545"
BLEU = "#134074"
TURQUOISE = "#13A89E"
CLAIR = "#EEF4F8"
PALETTE = [TURQUOISE, BLEU, "#F2A541", "#8DA9C4", "#E4572E", "#5C6F82", "#76B041", "#B07BAC"]

LOGO_SVG = f"""<svg width="{{t}}" height="{{t}}" viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg">
<circle cx="32" cy="32" r="30" fill="{BLEU_NUIT}"/>
<circle cx="32" cy="32" r="21" fill="none" stroke="{TURQUOISE}" stroke-width="2" opacity=".55"/>
<circle cx="32" cy="32" r="12" fill="none" stroke="{TURQUOISE}" stroke-width="2" opacity=".8"/>
<path d="M32 32 L32 2 A30 30 0 0 1 58 17 Z" fill="{TURQUOISE}" opacity=".35"/>
<line x1="32" y1="32" x2="56" y2="16" stroke="{TURQUOISE}" stroke-width="3" stroke-linecap="round"/>
<circle cx="45" cy="21" r="3.2" fill="#F2A541"/><circle cx="32" cy="32" r="3" fill="#fff"/>
</svg>"""


def logo(taille: int = 40) -> str:
    return LOGO_SVG.replace("{t}", str(taille))


CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
html, body, [class*="css"], .stMarkdown, .stTextInput, .stTextArea, button {{
    font-family: 'Inter', 'Segoe UI', sans-serif; }}
h1, h2, h3, h4 {{ color: {BLEU_NUIT}; font-weight: 700; letter-spacing: -0.01em; }}
section[data-testid="stSidebar"] {{ background: {BLEU_NUIT}; }}
section[data-testid="stSidebar"] * {{ color: #E8EEF4; }}
section[data-testid="stSidebar"] .stButton button {{
    background: rgba(255,255,255,.06); border: 1px solid rgba(255,255,255,.15); text-align: left; }}
section[data-testid="stSidebar"] .stButton button[kind="primary"] {{
    background: {TURQUOISE}; border-color: {TURQUOISE}; color: #fff; text-align: center; }}
section[data-testid="stSidebar"] [data-testid^="stAlert"], section[data-testid="stSidebar"] [data-testid^="stAlert"] > div {{
    background: rgba(255,255,255,.08) !important; }}
section[data-testid="stSidebar"] .stLinkButton a {{ background: rgba(255,255,255,.06);
    border: 1px solid rgba(255,255,255,.15); }}
span[data-baseweb="tag"] {{ background: {TURQUOISE} !important; }}
.stButton button[kind="primary"], .stDownloadButton button[kind="primary"],
.stFormSubmitButton button[kind="primary"] {{ background: {TURQUOISE}; border-color: {TURQUOISE}; }}
div[data-testid="stMetric"] {{ background: {CLAIR}; border-radius: 12px; padding: 12px 16px;
    border-left: 4px solid {TURQUOISE}; }}
div[data-testid="stMetricValue"] {{ color: {BLEU_NUIT}; }}
.sr-banniere {{ display: flex; align-items: center; gap: 16px; padding: 18px 22px; border-radius: 14px;
    background: linear-gradient(120deg, {BLEU_NUIT} 0%, {BLEU} 70%, {TURQUOISE} 140%); color: #fff;
    margin-bottom: 18px; }}
.sr-banniere h1 {{ color: #fff; margin: 0; font-size: 1.9rem; }}
.sr-banniere p {{ color: #D6E4F0; margin: 2px 0 0 0; }}
.sr-aide {{ color: #5C6F82; font-size: .85rem; margin: -6px 0 14px 2px; }}
.sr-carte {{ background: {CLAIR}; border-radius: 12px; padding: 14px 18px; margin-bottom: 10px; }}
.sr-etape {{ font-size: 1.05rem; font-weight: 600; color: {BLEU_NUIT}; }}
.stTabs [data-baseweb="tab"] {{ font-weight: 600; }}
.stTabs [aria-selected="true"] {{ color: {TURQUOISE}; }}
</style>
"""

st.set_page_config(page_title=NOM_APP, page_icon="📡", layout="wide")
st.markdown(CSS, unsafe_allow_html=True)
charger_env()

DEFAUTS = {"vue": "accueil", "session_id": None, "sujet": "", "objectif": "", "urls_txt": "", "mots_txt": ""}
for cle, valeur in DEFAUTS.items():
    st.session_state.setdefault(cle, valeur)

EXEMPLES = {
    "💻 PC portables au Maroc": {
        "sujet": "PC portables au Maroc",
        "objectif": "Comparer les prix, les marques et les caractéristiques des PC portables vendus en ligne au Maroc",
        "mots_txt": "pc portable, laptop, prix, processeur, RAM, marque",
        "urls_txt": "https://www.ultrapc.ma\nhttps://www.duga.ma",
    },
    "🚗 Voitures électriques": {
        "sujet": "Voitures électriques",
        "objectif": "Suivre l'actualité et les offres des constructeurs de voitures électriques (Tesla, BYD, Renault)",
        "mots_txt": "voiture électrique, Tesla, BYD, Renault, autonomie, prix",
        "urls_txt": "",
    },
    "📚 Livres (site d'essai)": {
        "sujet": "Livres en ligne",
        "objectif": "Comparer les prix et les notes des livres par catégorie",
        "mots_txt": "livre, prix, note, catégorie, stock",
        "urls_txt": "https://books.toscrape.com",
    },
}

MOTS_VIDES = set("""le la les un une des du de d l au aux et ou en dans sur pour par avec sans ce ces cet cette
son sa ses leur leurs nos vos notre votre qui que quoi dont est sont être avoir plus moins tous toutes tout
comparer suivre trouver analyser chercher surveiller entre chaque leurs vendus vendues ligne online the and for
with from into about of to in on by a an is are compare find track all their""".split())


# --------------------------------------------------------------------------- #
# Outils
# --------------------------------------------------------------------------- #
def requete(sql: str, params=None) -> pd.DataFrame:
    if not DB.exists():
        return pd.DataFrame()
    try:
        with duckdb.connect(str(DB), read_only=True) as con:
            return con.execute(sql, params or []).df()
    except duckdb.Error as exc:
        if "lock" in str(exc).lower():
            st.warning("La base est occupée par une collecte en cours. Réessayez dans un instant.")
        else:
            st.warning(f"Base momentanément indisponible : {exc}")
        return pd.DataFrame()


def liste_urls(texte: str) -> list[str]:
    urls = []
    for brut in texte.replace(",", "\n").split():
        u = brut.strip()
        if u:
            urls.append(u if u.startswith(("http://", "https://")) else f"https://{u}")
    return list(dict.fromkeys(urls))


def liste_mots(texte: str) -> list[str]:
    return [m.strip() for m in texte.replace("\n", ",").split(",") if m.strip()]


def sans_accents(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte) if unicodedata.category(c) != "Mn")


def mots_depuis_objectif(objectif: str, maximum: int = 6) -> list[str]:
    """Mots-clés déduits de l'objectif quand l'utilisateur n'en donne pas."""
    mots = []
    for m in re.findall(r"[\wÀ-ÿ'-]+", objectif):
        m = m.strip("'-")
        if len(m) >= 3 and sans_accents(m.lower()) not in MOTS_VIDES and m.lower() not in mots:
            mots.append(m.lower())
    return mots[:maximum]


def nom_site(url: str) -> str:
    hote = urlparse(url).netloc or url
    return hote.removeprefix("www.")


def completer_entrees(objectif: str, mots: list[str], urls: list[str]) -> tuple[str, list[str], list[str]]:
    """Le pipeline attend un objectif et des mots-clés : on complète ce qui manque.
    Retourne (objectif, mots-clés, notes affichées à l'utilisateur)."""
    notes = []
    if not mots and objectif:
        mots = mots_depuis_objectif(objectif)
        notes.append("Mots-clés déduits de l'objectif : " + ", ".join(mots))
    if not objectif and mots:
        objectif = "Veille concurrentielle sur : " + ", ".join(mots)
        notes.append("Objectif construit à partir des mots-clés.")
    if not objectif and not mots and urls:
        sites = [nom_site(u) for u in urls]
        objectif = "Analyse concurrentielle des offres présentées sur " + ", ".join(sites)
        mots = list(dict.fromkeys(s.split(".")[0] for s in sites)) + ["prix", "offre", "produit"]
        notes.append("Objectif et mots-clés construits à partir des sites fournis.")
    if not mots:  # objectif trop court pour en tirer des mots
        mots = [objectif.strip()]
    return objectif, mots, notes


def message_erreur(journal: list[str]) -> str:
    """Traduit le journal technique en un message compréhensible."""
    texte = "\n".join(journal[-80:]).lower()
    cas = [
        (("could not set lock", "conflicting lock"),
         "La base de données est déjà utilisée par une autre collecte. Fermez l'autre fenêtre ou attendez "
         "qu'elle se termine, puis relancez."),
        (("aucune url fournie, et la découverte",),
         "Aucun site de départ n'a été trouvé automatiquement. Ajoutez une ou deux URL, ou précisez "
         "l'objectif et les mots-clés."),
        (("429", "resource_exhausted", "quota"),
         "Le quota gratuit de l'IA Gemini est atteint. Attendez quelques minutes puis relancez."),
        (("503", "unavailable", "overloaded"),
         "Le service d'IA est momentanément surchargé. Relancez dans quelques minutes."),
        (("api key", "api_key", "permission_denied", "401", "403 forbidden"),
         "La clé Gemini est absente ou invalide. Vérifiez le fichier .env (GEMINI_API_KEY)."),
        (("executable doesn't exist", "playwright install", "patchright install"),
         "Le navigateur de collecte n'est pas installé. Lancez : python -m patchright install chromium"),
        (("modulenotfounderror",),
         "Une bibliothèque manque. Lancez : pip install -r requirements.txt (depuis la racine du dépôt)."),
        (("timeout", "net::err"),
         "Les sites n'ont pas répondu à temps. Vérifiez la connexion internet ou essayez d'autres URL."),
    ]
    for motifs, message in cas:
        if any(m in texte for m in motifs):
            return message
    return "La collecte s'est arrêtée de façon inattendue. Le journal technique ci-dessous donne le détail."


def banniere(titre: str, sous_titre: str) -> None:
    st.markdown(f'<div class="sr-banniere">{logo(54)}<div><h1>{titre}</h1><p>{sous_titre}</p></div></div>',
                unsafe_allow_html=True)


def aide(texte: str) -> None:
    st.markdown(f'<div class="sr-aide">{texte}</div>', unsafe_allow_html=True)


def appliquer_exemple(nom: str) -> None:
    for cle, valeur in EXEMPLES[nom].items():
        st.session_state[cle] = valeur


def nouvelle_etude() -> None:
    for cle, valeur in DEFAUTS.items():
        st.session_state[cle] = valeur


# --------------------------------------------------------------------------- #
# Barre latérale : marque, IA, historique des études, Superset
# --------------------------------------------------------------------------- #
with st.sidebar:
    st.markdown(f'<div style="display:flex;align-items:center;gap:10px;margin-bottom:4px">{logo(38)}'
                f'<span style="font-size:1.35rem;font-weight:700">{NOM_APP}</span></div>', unsafe_allow_html=True)
    st.caption("Veille concurrentielle automatisée")
    st.button("➕ Nouvelle étude", width="stretch", type="primary", on_click=nouvelle_etude)

    st.divider()
    if os.environ.get("GEMINI_API_KEY"):
        st.success(f"IA active : Gemini ({os.environ.get('GEMINI_MODEL', 'flash')})", icon="🧠")
    else:
        st.info("IA non configurée : les pages seront explorées et classées, sans tableau extrait.", icon="🧠")
    st.link_button("📊 Tableaux de bord Superset", SUPERSET_URL, width="stretch")

    st.subheader("Mes études")
    historique = requete("""
        SELECT s.session_id, COALESCE(NULLIF(s.sujet, ''), s.objectif) AS sujet, s.date_debut,
               s.nb_pages, (SELECT COUNT(*) FROM donnees_extraites d WHERE d.session_id = s.session_id) AS lignes
        FROM sessions_scraping s ORDER BY s.session_id DESC LIMIT 30""")
    if historique.empty:
        st.caption("Aucune étude pour l'instant.")
    for _, h in historique.iterrows():
        libelle = f"#{h.session_id} · {str(h.sujet)[:30]}\n{h.date_debut:%d/%m %H:%M} · {h.lignes} lignes"
        if st.button(libelle, key=f"hist_{h.session_id}", width="stretch"):
            st.session_state.vue, st.session_state.session_id = "resultats", int(h.session_id)
            st.rerun()


# --------------------------------------------------------------------------- #
# Écran de départ : « Que voulez-vous surveiller ? »
# --------------------------------------------------------------------------- #
def accueil():
    banniere("Que voulez-vous surveiller ?",
             "Décrivez votre besoin : un objectif, quelques mots-clés ou des sites. Un seul suffit.")

    st.markdown("**Exemples pour démarrer**")
    cols = st.columns(len(EXEMPLES))
    for col, nom in zip(cols, EXEMPLES):
        col.button(nom, width="stretch", on_click=appliquer_exemple, args=(nom,), key=f"ex_{nom}")

    st.write("")
    gauche, droite = st.columns([3, 2], gap="large")
    with gauche:
        st.text_area("🎯 Objectif", key="objectif", height=110,
                     placeholder="ex : Comparer les prix et les caractéristiques des PC portables vendus au Maroc")
        aide("Ce que vous voulez savoir, en une phrase. L'IA en déduit les colonnes du tableau de résultats.")
        st.text_input("🔑 Mots-clés", key="mots_txt", placeholder="ex : pc portable, prix, RAM, marque")
        aide("Séparés par des virgules. Ils servent à choisir les pages les plus pertinentes.")
    with droite:
        st.text_area("🌐 Sites à analyser", key="urls_txt", height=110,
                     placeholder="https://www.site-concurrent-1.ma\nhttps://www.site-concurrent-2.com")
        aide("Une adresse par ligne. <b>Laissez vide</b> : Sentinelle Radar trouvera lui-même les sites "
             "et articles de départ (IA, GDELT, flux RSS).")
        st.text_input("📁 Nom de l'étude (facultatif)", key="sujet", placeholder="ex : PC portables au Maroc")

    objectif = st.session_state.objectif.strip()
    mots = liste_mots(st.session_state.mots_txt)
    urls = liste_urls(st.session_state.urls_txt)

    with st.expander("⚙️ Options avancées", expanded=False):
        a, b, c = st.columns(3)
        options = {
            "profondeur": a.slider("Profondeur d'exploration", 0, 3, 1,
                                   help="0 = uniquement les pages indiquées ; 1 ou 2 = suivre aussi leurs liens"),
            "max_pages": b.slider("Pages max par site", 1, 50, 10, help="Plus de pages = plus de résultats, mais plus long"),
            "max_ia": c.slider("Pages max analysées par l'IA", 1, 40, 10, help="Limite la consommation du quota Gemini"),
            "ia": a.selectbox("IA d'extraction", ["auto", "gemini", "ollama", "aucune"]),
            "visible": b.checkbox("Navigateur visible", value=False, help="Plus discret face aux anti-bots, mais plus lent"),
            "robots": c.checkbox("Respecter robots.txt", value=True),
            "suivre_tous": a.checkbox("Suivre aussi les liens non pertinents", value=False),
        }

    st.write("")
    if not (objectif or mots or urls):
        st.button("🚀 Lancer la veille", type="primary", disabled=True)
        st.caption("Renseignez au moins un objectif, un mot-clé ou un site.")
        return

    resume = []
    if urls:
        resume.append(f"{len(urls)} site(s) : " + ", ".join(nom_site(u) for u in urls[:4]) + ("…" if len(urls) > 4 else ""))
    else:
        resume.append("sites de départ trouvés automatiquement")
    if mots:
        resume.append(f"{len(mots)} mot(s)-clé(s)")
    st.caption("Prêt : " + " · ".join(resume))

    if st.button("🚀 Lancer la veille", type="primary"):
        lancer(objectif, mots, urls, options)


# --------------------------------------------------------------------------- #
# Collecte : pipeline dans un processus séparé, progression lisible
# --------------------------------------------------------------------------- #
RE_PAGE = re.compile(r"\| \S+\s*\| \[[^\]]+\] p=\d+ \|")
RE_IA = re.compile(r"\[IA (\d+)/(\d+)\] (\d+) ligne")
RE_RETENUES = re.compile(r"Extraction par l'IA sur (\d+) page")
RE_ETAPE = re.compile(r"^(\d)/5\s*(.*)$")

LIBELLES_ETAPES = {
    "0": "Recherche des sites de départ",
    "1": "L'IA prépare le tableau de résultats",
    "2": "Exploration des sites",
    "3": "Tri des pages les plus pertinentes",
    "4": "Extraction des données par l'IA",
    "5": "Terminé",
}


def lancer(objectif: str, mots: list[str], urls: list[str], o: dict):
    objectif, mots, notes = completer_entrees(objectif, mots, urls)
    sujet = st.session_state.sujet.strip() or (objectif[:60] if objectif else "Étude")
    for n in notes:
        st.info(n, icon="💡")

    commande = [sys.executable, "-u", "-m", "radar.main",
                "--sujet", sujet, "--objectif", objectif, "--mots-cles", ",".join(mots),
                "--profondeur", str(o["profondeur"]), "--max-pages", str(o["max_pages"]),
                "--max-pages-ia", str(o["max_ia"]), "--ia", o["ia"], "--db", str(DB), "--rapport", "--export-csv"]
    if urls:
        commande += ["--urls", ",".join(urls)]
    if o["visible"]:
        commande.append("--headful")
    if not o["robots"]:
        commande.append("--ignorer-robots")
    if o["suivre_tous"]:
        commande.append("--suivre-tous")

    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    session_id, journal = None, []
    visitees = retenues = lignes_extraites = 0

    with st.status("Collecte en cours…", expanded=True) as statut:
        zone_etape = st.empty()
        barre = st.progress(0.0)
        m1, m2, m3 = st.columns(3)
        z_visitees, z_retenues, z_lignes = m1.empty(), m2.empty(), m3.empty()

        def afficher():
            z_visitees.metric("Pages visitées", visitees)
            z_retenues.metric("Pages retenues pour l'IA", retenues)
            z_lignes.metric("Lignes extraites", lignes_extraites)

        afficher()
        zone_etape.markdown('<div class="sr-etape">⏳ Démarrage…</div>', unsafe_allow_html=True)
        with st.expander("Journal technique", expanded=False):
            zone_logs = st.empty()

        processus = subprocess.Popen(commande, cwd=DOSSIER, env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        for ligne in processus.stdout:
            ligne = ligne.rstrip()
            if not ligne:
                continue
            if ligne.startswith("SESSION_ID="):
                session_id = int(ligne.split("=", 1)[1])
                continue
            if ligne.startswith("ETAPE|"):
                brut = ligne.split("|", 1)[1]
                m = RE_ETAPE.match(brut)
                num = m.group(1) if m else None
                libelle = LIBELLES_ETAPES.get(num, brut)
                if m and (r := RE_RETENUES.search(brut)):
                    retenues = int(r.group(1))
                zone_etape.markdown(f'<div class="sr-etape">⏳ {libelle}</div>', unsafe_allow_html=True)
                statut.update(label=libelle)
                if num is not None:
                    barre.progress(min(int(num) / 5, 1.0))
                afficher()
                continue
            journal.append(ligne)
            if RE_PAGE.search(ligne):
                visitees += 1
                afficher()
            elif (r := RE_IA.search(ligne)):
                lignes_extraites += int(r.group(3))
                afficher()
            zone_logs.code("\n".join(journal[-25:]), language="log")
        code = processus.wait()
        if code == 0:
            barre.progress(1.0)
            statut.update(label="Collecte terminée ✅", state="complete", expanded=False)
        else:
            statut.update(label="La collecte n'a pas abouti", state="error")

    if code == 0 and session_id is not None:
        st.session_state.vue, st.session_state.session_id = "resultats", session_id
        st.rerun()
    st.error(message_erreur(journal), icon="⚠️")
    with st.expander("Voir le journal technique"):
        st.code("\n".join(journal[-40:]))
    if session_id is not None:
        if st.button("Voir les résultats partiels"):
            st.session_state.vue, st.session_state.session_id = "resultats", session_id
            st.rerun()


# --------------------------------------------------------------------------- #
# Résultats
# --------------------------------------------------------------------------- #
def colonnes_nombres(df: pd.DataFrame, schema: dict) -> list[str]:
    return [c["nom"] for c in schema.get("colonnes", [])
            if c["type"] == "nombre" and c["nom"] in df and pd.to_numeric(df[c["nom"]], errors="coerce").notna().sum() >= 2]


def colonnes_categories(df: pd.DataFrame, schema: dict) -> list[str]:
    # La 1re colonne identifie l'élément (nom, titre, modèle...) : pas de graphique de répartition.
    return [c["nom"] for c in schema.get("colonnes", [])[1:]
            if c["type"] in ("texte", "booleen") and c["nom"] in df
            and 2 <= df[c["nom"]].astype(str).nunique() <= 30 and df[c["nom"]].astype(str).nunique() < len(df)]


def nombre(x: float) -> str:
    """Nombre lisible à la française : 12 450 ou 19,8."""
    if abs(x) >= 100:
        return f"{x:,.0f}".replace(",", "\u202f")
    return f"{x:.1f}".replace(".0", "").replace(".", ",")


def constats(df: pd.DataFrame, schema: dict, pages: pd.DataFrame) -> list[str]:
    """Synthèse automatique calculée sur les données (en attendant la synthèse rédigée par l'IA)."""
    points = []
    entite = schema.get("entite", "éléments")
    if not df.empty:
        par_site = df["domaine"].value_counts()
        points.append(f"**{len(df)} {entite}** relevé(s) sur **{par_site.size} site(s)** ; "
                      f"le plus fourni est **{par_site.index[0]}** ({par_site.iloc[0]} lignes).")
        for col in colonnes_nombres(df, schema)[:3]:
            v = pd.to_numeric(df[col], errors="coerce")
            texte = f"**{col}** : de {nombre(v.min())} à {nombre(v.max())}, moyenne {nombre(v.mean())}"
            if par_site.size > 1:
                moy = df.assign(_v=v).groupby("domaine")["_v"].mean().dropna()
                if len(moy) > 1:
                    texte += (f" ; plus bas en moyenne chez **{moy.idxmin()}**, plus haut chez **{moy.idxmax()}**")
            points.append(texte + ".")
        for col in colonnes_categories(df, schema)[:2]:
            top = df[col].astype(str).value_counts()
            points.append(f"**{col}** le plus fréquent : **{top.index[0]}** ({top.iloc[0]} sur {len(df)}).")
    if not pages.empty:
        bloques = pages.groupby("domaine")["bloque"].all()
        if bloques.any():
            points.append("Sites protégés (accès refusé) : " + ", ".join(bloques[bloques].index) + ".")
    return points


def graphiques_auto(df: pd.DataFrame, schema: dict):
    """Graphiques choisis selon le TYPE des colonnes décidées par l'IA."""
    nombres = colonnes_nombres(df, schema)
    textes = colonnes_categories(df, schema)
    if not nombres and not textes:
        st.info("Pas assez de données numériques ou catégorielles pour générer des graphiques.")
        return
    df = df.copy()
    for col in nombres:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    couleur = alt.Color("domaine:N", title="Site", scale=alt.Scale(range=PALETTE))

    for col in nombres:
        st.markdown(f"#### {col}")
        g1, g2 = st.columns(2)
        g1.altair_chart(alt.Chart(df).mark_bar(color=TURQUOISE, cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
            alt.X(f"{col}:Q", bin=alt.Bin(maxbins=15), title=col), alt.Y("count()", title="Nombre")
        ).properties(title=f"Distribution de {col}", height=280), width="stretch")
        if df["domaine"].nunique() > 1:
            g2.altair_chart(alt.Chart(df).mark_bar().encode(
                alt.X("domaine:N", title="Site", sort="-y"), alt.Y(f"mean({col}):Q", title=f"{col} moyen"), couleur,
                tooltip=["domaine", alt.Tooltip(f"mean({col}):Q", format=",.2f"), "count()"]
            ).properties(title=f"{col} moyen par site", height=280), width="stretch")
        else:
            stats = df[col].describe()[["count", "mean", "min", "50%", "max"]]
            g2.dataframe(stats.rename({"count": "nombre", "mean": "moyenne", "50%": "médiane"})
                         .to_frame(col).style.format("{:,.2f}"), width="stretch")

    if len(nombres) >= 2:
        x, y = nombres[0], nombres[1]
        st.altair_chart(alt.Chart(df).mark_circle(size=70, opacity=.8).encode(
            alt.X(f"{x}:Q"), alt.Y(f"{y}:Q"), couleur, tooltip=list(df.columns[:6])
        ).properties(title=f"{y} en fonction de {x}", height=320), width="stretch")

    for col in textes[:3]:
        comptes = df[col].astype(str).value_counts().head(15).reset_index()
        comptes.columns = [col, "nombre"]
        st.altair_chart(alt.Chart(comptes).mark_bar(color=BLEU).encode(
            alt.Y(f"{col}:N", sort="-x", title=col), alt.X("nombre:Q")
        ).properties(title=f"Répartition par {col}", height=min(40 * len(comptes) + 40, 420)), width="stretch")


def rapport_pdf(s, schema: dict, df: pd.DataFrame, points: list[str], pages: pd.DataFrame) -> bytes:
    """Rapport PDF (matplotlib) : page de synthèse, extrait du tableau, graphiques."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from textwrap import fill

    tampon = io.BytesIO()
    nettoyer = lambda t: re.sub(r"\*\*", "", t)
    with PdfPages(tampon) as pdf:
        fig = plt.figure(figsize=(8.27, 11.69))
        fig.patch.set_facecolor("white")
        fig.text(.08, .94, NOM_APP, fontsize=11, color=TURQUOISE, weight="bold")
        fig.text(.08, .905, fill(str(s.sujet or "Étude"), 55), fontsize=20, color=BLEU_NUIT, weight="bold", va="top")
        fig.text(.08, .85, f"Session #{s.session_id} · {pd.Timestamp(s.date_debut):%d/%m/%Y %H:%M}", fontsize=9, color="#5C6F82")
        y = .80
        fig.text(.08, y, "Objectif", fontsize=12, color=BLEU_NUIT, weight="bold"); y -= .03
        fig.text(.08, y, fill(str(s.objectif), 90), fontsize=10, va="top"); y -= .07
        ok = pages[~pages.bloque & pages.erreur.isna()] if not pages.empty else pages
        fig.text(.08, y, f"Pages collectées : {len(ok)}    Lignes extraites : {len(df)}    "
                         f"Sites : {df['domaine'].nunique() if not df.empty else pages['domaine'].nunique() if not pages.empty else 0}",
                 fontsize=10, color=BLEU); y -= .05
        fig.text(.08, y, "Constats", fontsize=12, color=BLEU_NUIT, weight="bold"); y -= .03
        for p in points or ["Aucune donnée extraite pour cette étude."]:
            bloc = fill("• " + nettoyer(p), 95)
            fig.text(.08, y, bloc, fontsize=9.5, va="top")
            y -= .022 * (bloc.count("\n") + 1) + .012
        pdf.savefig(fig); plt.close(fig)

        if not df.empty:
            cols = [c for c in df.columns if c != "url_source"][:6]
            extrait = df[cols].head(30).map(lambda v: "" if v is None or (isinstance(v, float) and v != v) else str(v)[:28])
            fig, ax = plt.subplots(figsize=(11.69, 8.27))
            ax.axis("off")
            ax.set_title(f"Extrait du tableau ({min(30, len(df))} / {len(df)} lignes)", color=BLEU_NUIT, weight="bold", loc="left")
            t = ax.table(cellText=extrait.values, colLabels=cols, loc="upper left", cellLoc="left")
            t.auto_set_font_size(False); t.set_fontsize(7); t.scale(1, 1.25)
            for (r, _), cell in t.get_celld().items():
                if r == 0:
                    cell.set_facecolor(BLEU_NUIT); cell.set_text_props(color="white", weight="bold")
                elif r % 2 == 0:
                    cell.set_facecolor(CLAIR)
            pdf.savefig(fig); plt.close(fig)

            for col in colonnes_nombres(df, schema)[:3]:
                v = df.assign(_v=pd.to_numeric(df[col], errors="coerce")).dropna(subset=["_v"])
                fig, (a1, a2) = plt.subplots(1, 2, figsize=(11.69, 5))
                a1.hist(v["_v"], bins=15, color=TURQUOISE); a1.set_title(f"Distribution de {col}", color=BLEU_NUIT)
                moy = v.groupby("domaine")["_v"].mean().sort_values()
                a2.barh(moy.index, moy.values, color=BLEU); a2.set_title(f"{col} moyen par site", color=BLEU_NUIT)
                fig.tight_layout(); pdf.savefig(fig); plt.close(fig)
    return tampon.getvalue()


def resultats():
    sid = st.session_state.session_id
    session = requete("SELECT * FROM sessions_scraping WHERE session_id = ?", [sid])
    if session.empty:
        st.error("Étude introuvable.")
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
    if not pages.empty:
        pages["bloque"] = pages["bloque"].fillna(False).astype(bool)

    banniere(str(s.sujet or "Étude"), f"Étude #{sid} · {pd.Timestamp(s.date_debut):%d/%m/%Y à %H:%M}")

    # Filtre par concurrent (site)
    sites = sorted(set(donnees["domaine"]) if not donnees.empty else set(pages["domaine"].dropna()) if not pages.empty else set())
    choix = st.multiselect("Filtrer par concurrent (site)", sites, default=sites, placeholder="Tous les sites") if len(sites) > 1 else sites
    if len(sites) > 1:
        donnees = donnees[donnees["domaine"].isin(choix)] if not donnees.empty else donnees
        pages = pages[pages["domaine"].isin(choix)] if not pages.empty else pages

    ok = pages[~pages.bloque & pages.erreur.isna()] if not pages.empty else pages
    m = st.columns(4)
    m[0].metric("Sites analysés", pages["domaine"].nunique() if not pages.empty else 0)
    m[1].metric("Pages collectées", len(ok))
    m[2].metric(f"Lignes extraites", len(donnees), help=f"1 ligne = 1 {schema.get('entite', 'élément')}")
    if pd.notna(s.date_fin):
        m[3].metric("Durée", f"{(s.date_fin - s.date_debut).total_seconds() / 60:.1f} min")

    points = constats(donnees, schema, pages)
    onglets = st.tabs(["🧭 Synthèse", "📋 Tableau", "📈 Graphiques", "🌐 Sources"])

    with onglets[0]:
        st.markdown(f"**Objectif :** {s.objectif}")
        mots_cles = list(s.mots_cles) if s.mots_cles is not None else []
        st.markdown("**Mots-clés :** " + " ".join(f"`{m}`" for m in mots_cles))
        st.markdown("#### Ce qu'il faut retenir")
        if points:
            for p in points:
                st.markdown(f"- {p}")
        elif not schema:
            if os.environ.get("GEMINI_API_KEY"):
                st.warning("L'IA n'a pas pu répondre pendant cette étude (clé Gemini invalide, quota atteint ou "
                           "service surchargé). Les pages collectées restent visibles dans l'onglet « Sources ».")
            else:
                st.info("Aucune IA n'était configurée : les pages pertinentes sont listées dans l'onglet « Sources ».")
        else:
            st.warning("L'IA n'a trouvé aucun élément correspondant dans les pages collectées. "
                       "Essayez des URL plus précises (page de catégorie ou d'article).")
        st.write("")
        e1, e2 = st.columns(2)
        try:
            e1.download_button("📄 Télécharger le rapport PDF", rapport_pdf(s, schema, donnees, points, pages),
                               f"sentinelle_radar_etude_{sid}.pdf", "application/pdf", type="primary", width="stretch")
        except Exception as exc:  # le PDF ne doit jamais bloquer l'affichage
            e1.caption(f"Rapport PDF indisponible : {exc}")
        e2.link_button("📊 Ouvrir les tableaux de bord Superset", SUPERSET_URL, width="stretch")
        if schema:
            with st.expander("🧠 Comment l'IA a construit le tableau"):
                st.markdown(f"**IA utilisée :** {s.fournisseur_ia}  \n**1 ligne =** {schema.get('entite', '')}  \n"
                            f"**Critères :** {schema.get('criteres', '')}")
                st.dataframe(pd.DataFrame(schema.get("colonnes", [])), width="stretch", hide_index=True)

    with onglets[1]:
        if donnees.empty:
            st.info("Aucune ligne extraite pour cette étude.")
        else:
            st.caption(f"1 ligne = 1 {schema.get('entite', 'élément')} · critères : {schema.get('criteres', '')}")
            st.dataframe(donnees, width="stretch", hide_index=True, height=480,
                         column_config={"url_source": st.column_config.LinkColumn("source"),
                                        "domaine": st.column_config.TextColumn("site")})
            d1, d2 = st.columns(2)
            d1.download_button("⬇️ Télécharger en CSV", donnees.to_csv(index=False, sep=";").encode("utf-8-sig"),
                               f"etude_{sid}_donnees.csv", "text/csv", width="stretch")
            d2.download_button("⬇️ Télécharger en JSON",
                               donnees.to_json(orient="records", force_ascii=False, indent=1).encode("utf-8"),
                               f"etude_{sid}_donnees.json", "application/json", width="stretch")

    with onglets[2]:
        if not donnees.empty and schema:
            graphiques_auto(donnees, schema)
        if not ok.empty:
            st.markdown("#### Pertinence des pages collectées")
            top = ok.head(15).assign(page=lambda d: d.titre.fillna("").str.slice(0, 60))
            st.altair_chart(alt.Chart(top).mark_bar().encode(
                alt.Y("page:N", sort="-x", title=None), alt.X("score:Q", scale=alt.Scale(domain=[0, 100])),
                alt.Color("domaine:N", title="Site", scale=alt.Scale(range=PALETTE)),
                tooltip=["titre", "url_source", "score"]
            ).properties(height=min(30 * len(top) + 40, 500)), width="stretch")

    with onglets[3]:
        if pages.empty:
            st.info("Aucune page.")
        else:
            synthese = pages.groupby("domaine").agg(
                pages=("id", "count"), ok=("bloque", lambda b: int((~b).sum())),
                bloquees=("bloque", "sum"), score_moyen=("score", "mean")).reset_index()
            synthese["statut"] = synthese.apply(
                lambda r: "✅ accessible" if r.ok > 0 else "⛔ site protégé (accès refusé)", axis=1)
            st.markdown("#### Sites")
            st.dataframe(synthese.rename(columns={"domaine": "site", "score_moyen": "pertinence moyenne"}),
                         width="stretch", hide_index=True,
                         column_config={"pertinence moyenne": st.column_config.NumberColumn(format="%.1f")})
            st.markdown("#### Pages")
            vue = pages.assign(etat=pages.apply(
                lambda r: "⛔ bloquée" if r.bloque else ("⚠️ erreur" if pd.notna(r.erreur) else "✅ ok"), axis=1))
            st.dataframe(vue[["etat", "score", "domaine", "titre", "mots_cles_trouves", "nb_mots", "url_source"]],
                         width="stretch", hide_index=True,
                         column_config={"url_source": st.column_config.LinkColumn("url"),
                                        "domaine": st.column_config.TextColumn("site"),
                                        "score": st.column_config.ProgressColumn("pertinence", min_value=0, max_value=100,
                                                                                 format="%.0f")})
            if not ok.empty:
                with st.expander("📝 Lire le contenu d'une page"):
                    choix_page = st.selectbox("Page", ok.index,
                                              format_func=lambda i: f"[{ok.score[i]:.0f}] {ok.titre[i] or ok.url_source[i]}")
                    st.caption(ok.url_source[choix_page])
                    with st.container(height=450):
                        st.markdown(ok.contenu_markdown[choix_page] or "_(vide)_")


# --------------------------------------------------------------------------- #
if st.session_state.vue == "resultats" and st.session_state.session_id is not None:
    resultats()
else:
    accueil()
