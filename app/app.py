"""
app.py : interface Sentinelle Radar (Streamlit)
===============================================
Lancement (depuis la racine du dépôt) :   streamlit run app/app.py

Écrans (menu en haut) :
  Études       : mes études (indicateurs, études récentes, alertes) ; accueil + modèles si aucune étude
  Nouvelle     : « Que voulez-vous surveiller ? » (objectif, mots-clés, sites : un seul suffit)
                 + résultats souhaités (tableau, tableau de bord, PDF, synthèse, alerte) + options avancées
  Vérification : sites fournis et proposés par l'IA (test d'accès), presse et flux RSS, colonnes proposées
  Collecte     : suivi en direct (étapes, compteurs, progression par site, activité) ; la collecte tourne
                 en arrière-plan : on peut quitter la page
  Étude        : zone « Que voulez-vous savoir ou voir ? » (tableau de bord, question, synthèse, nouvelle étude :
                 tableaux/ de Souleymane, radar/ia/tableaux.py d'Abdellah) ;
                 onglets Synthèse, Données, Graphiques, Sources, Qualité ; Relancer, Superset, CSV, PDF
  Analyses, Rapports, Sources (sources suivies, mes sources = bibliothèque, historique), Paramètres

La logique sans Streamlit (données, alertes, qualité, journal de collecte, PDF) est dans app/outils.py.
"""
from __future__ import annotations

import html
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
sys.path.insert(0, str(ICI.parent))

import outils as o  # noqa: E402
from radar.ia.llm import charger_env  # noqa: E402

NOM_APP = "Sentinelle Radar"
SUPERSET_URL = os.environ.get("SUPERSET_URL", f"http://localhost:{os.environ.get('SUPERSET_PORT', '8088')}")

# --------------------------------------------------------------------------- #
# Charte : vert sarcelle, fond gris très clair, cartes blanches
# --------------------------------------------------------------------------- #
ACCENT = "#0F766E"
ACCENT_FONCE = "#115E59"
ACCENT_CLAIR = "#E6F4F1"
TEXTE = "#111827"
DOUX = "#6B7280"
BORD = "#E5E7EB"
FOND = "#F5F6F8"
BLEU = "#1D4ED8"
ORANGE = "#B45309"
ROUGE = "#B91C1C"
PALETTE = [ACCENT, "#14B8A6", "#64748B", "#F59E0B", "#1D4ED8", "#B91C1C", "#7C3AED", "#84CC16"]
COULEURS_PDF = {"fonce": "#134E4A", "accent": ACCENT, "clair": ACCENT_CLAIR}

LOGO = f"""<svg width="{{t}}" height="{{t}}" viewBox="0 0 40 40" xmlns="http://www.w3.org/2000/svg">
<circle cx="20" cy="20" r="17" fill="none" stroke="{ACCENT}" stroke-width="2.6"/>
<circle cx="20" cy="20" r="10.5" fill="none" stroke="{ACCENT}" stroke-width="2.2" opacity=".55"/>
<line x1="20" y1="20" x2="31" y2="11" stroke="{ACCENT}" stroke-width="2.6" stroke-linecap="round"/>
<circle cx="20" cy="20" r="3.2" fill="{ACCENT}"/></svg>"""


def logo(t: int = 32) -> str:
    return LOGO.replace("{t}", str(t))


CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
html, body, [class*="css"], .stMarkdown, button, input, textarea {{ font-family: 'Inter', 'Segoe UI', sans-serif; }}
.stApp {{ background: {FOND}; }}
header[data-testid="stHeader"], section[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {{ display: none; }}
.block-container {{ padding-top: 0 !important; max-width: 1320px; }}
h1, h2, h3, h4 {{ color: {TEXTE}; letter-spacing: -0.01em; }}

/* barre du haut pleine largeur */
.st-key-srtopbar {{ position: relative; background: #fff; box-shadow: 0 0 0 100vmax #fff; clip-path: inset(0 -100vmax);
    padding: 10px 0 !important; margin-bottom: 22px; }}
.st-key-srtopbar::after {{ content: ""; position: absolute; left: -100vmax; right: -100vmax; bottom: 0; height: 1px;
    background: {BORD}; }}
.sr-marque {{ display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 1.15rem; color: {TEXTE};
    white-space: nowrap; }}
[class*="st-key-nav_"] button {{ border: none !important; background: transparent; color: #374151; font-weight: 500;
    padding: 6px 14px; border-radius: 10px; }}
[class*="st-key-nav_"] button:hover {{ background: #F3F4F6; color: {TEXTE}; }}
.st-key-srmenu, .st-key-sractions {{ flex-wrap: nowrap !important; }}
.st-key-srmenu button p, .st-key-sractions button p, .st-key-filtre_etudes button p {{ white-space: nowrap; }}
.st-key-srfil {{ flex-wrap: nowrap !important; align-items: center !important; min-width: 0; }}
.st-key-srfil .stMarkdown, .st-key-srfil [data-testid="stMarkdownContainer"] {{ margin: 0 !important; }}
.st-key-srfil [data-testid="stElementContainer"] {{ width: auto !important; }}
.sr-fil {{ display: flex; align-items: center; gap: 8px; font-size: .95rem; color: {DOUX}; white-space: nowrap;
    line-height: 38px; }}
.sr-fil b {{ display: inline-block; max-width: 560px; overflow: hidden; text-overflow: ellipsis; vertical-align: bottom; }}
.sr-fil a, .sr-lien {{ color: {ACCENT}; text-decoration: underline; }}
/* animation pendant la collecte : le logo tourne, une onde part du centre */
.sr-radar {{ display: flex; align-items: center; justify-content: flex-end; gap: 12px; margin-bottom: 10px;
    color: {DOUX}; font-size: .9rem; }}
.sr-radar .disque {{ position: relative; width: 56px; height: 56px; display: grid; place-items: center; }}
.sr-radar .disque svg {{ animation: sr-tour 2.4s linear infinite; transform-origin: 50% 50%; }}
.sr-radar .disque::before {{ content: ""; position: absolute; inset: 0; border-radius: 50%;
    border: 2px solid {ACCENT}; opacity: 0; animation: sr-onde 2.4s ease-out infinite; }}
@keyframes sr-tour {{ from {{ transform: rotate(0deg); }} to {{ transform: rotate(360deg); }} }}
@keyframes sr-onde {{ 0% {{ transform: scale(.6); opacity: .55; }} 100% {{ transform: scale(1.35); opacity: 0; }} }}
@media (prefers-reduced-motion: reduce) {{ .sr-radar .disque svg, .sr-radar .disque::before {{ animation: none; }} }}
.sr-fil b {{ color: {TEXTE}; font-weight: 600; }}

/* boutons */
.stButton button, .stDownloadButton button, .stLinkButton a {{ border-radius: 10px; font-weight: 600; }}
.stButton button[kind="primary"], .stDownloadButton button[kind="primary"] {{ background: {ACCENT}; border-color: {ACCENT}; }}
.stButton button[kind="primary"]:hover, .stDownloadButton button[kind="primary"]:hover {{ background: {ACCENT_FONCE};
    border-color: {ACCENT_FONCE}; }}
.stFormSubmitButton button[kind="primary"], .stFormSubmitButton button[kind="primaryFormSubmit"] {{
    background: {ACCENT} !important; border-color: {ACCENT} !important; color: #fff !important; }}
[class*="st-key-card_rep"] h1 {{ font-size: 1.35rem !important; }}
[class*="st-key-card_rep"] h2 {{ font-size: 1.15rem !important; margin-top: .6rem; }}
[class*="st-key-card_rep"] h3 {{ font-size: 1.02rem !important; }}
[class*="st-key-card_demande"] {{ border: 1.5px solid #A7DCD3 !important; }}
[class*="st-key-danger"] button {{ color: {ROUGE}; border-color: #FCA5A5; }}
[class*="st-key-lien_"] button {{ border: none !important; background: transparent !important; color: {ACCENT} !important;
    text-decoration: underline; padding: 0 !important; min-height: 0; font-weight: 600; }}

/* titres de page */
.sr-titre {{ font-size: 2.05rem; font-weight: 800; color: {TEXTE}; line-height: 1.15; margin: 4px 0 6px 0; }}
.sr-sous {{ color: {DOUX}; font-size: 1.02rem; margin-bottom: 14px; }}
.sr-h2 {{ font-size: 1.12rem; font-weight: 700; color: {TEXTE}; margin: 0 0 2px 0; }}
.sr-h2 .n {{ color: {ACCENT}; margin-right: 6px; }}
.sr-cap {{ color: {DOUX}; font-size: .86rem; margin-bottom: 8px; }}

/* cartes */
[class*="st-key-card"] {{ background: #fff; border: 1px solid {BORD} !important; border-radius: 14px; padding: 18px 20px !important; }}
.sr-card {{ background: #fff; border: 1px solid {BORD}; border-radius: 14px; padding: 18px 20px; }}
.sr-kpis {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 18px; margin: 6px 0 22px 0; }}
.sr-kpi {{ background: #fff; border: 1px solid {BORD}; border-radius: 14px; padding: 18px 20px; }}
.sr-kpi .l {{ color: #374151; font-size: .92rem; }}
.sr-kpi .v {{ font-size: 2.1rem; font-weight: 800; color: {TEXTE}; margin-top: 6px; line-height: 1.1; }}
.sr-kpi .v small {{ font-size: 1rem; font-weight: 500; color: {DOUX}; }}
.sr-kpi .s {{ color: {DOUX}; font-size: .86rem; margin-top: 6px; }}
.sr-kpi.rouge .v {{ color: {ROUGE}; }}

/* badges */
.sr-b {{ display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; font-size: .8rem;
    font-weight: 600; white-space: nowrap; }}
.sr-b::before {{ content: ""; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }}
.sr-b.nodot::before {{ display: none; }}
.sr-b.ok {{ background: {ACCENT_CLAIR}; color: {ACCENT}; }}
.sr-b.encours {{ background: #E0E7FF; color: {BLEU}; }}
.sr-b.alerte {{ background: #FEF3C7; color: {ORANGE}; }}
.sr-b.erreur {{ background: #FEE2E2; color: {ROUGE}; }}
.sr-b.gris {{ background: #F3F4F6; color: #4B5563; }}
.sr-b.bleu {{ background: #E0E7FF; color: #3730A3; }}

/* tableaux HTML */
.sr-table {{ width: 100%; border-collapse: collapse; font-size: .93rem; }}
.sr-table th {{ text-align: left; color: #374151; font-weight: 600; font-size: .84rem; padding: 10px 14px;
    background: #F9FAFB; border-bottom: 1px solid {BORD}; }}
.sr-table td {{ padding: 12px 14px; border-bottom: 1px solid #F0F1F3; color: {TEXTE}; vertical-align: middle; }}
.sr-table tr:last-child td {{ border-bottom: none; }}
.sr-table td.num, .sr-table th.num {{ text-align: right; }}
.sr-table .sub {{ color: {DOUX}; font-size: .86rem; }}
.sr-table a {{ color: {ACCENT}; }}
.sr-wrap {{ background: #fff; border: 1px solid {BORD}; border-radius: 14px; overflow: hidden; }}
.sr-wrap .tete {{ display: flex; justify-content: space-between; align-items: baseline; padding: 16px 20px;
    border-bottom: 1px solid {BORD}; }}
.sr-ligne {{ border-bottom: 1px solid #F0F1F3; padding: 4px 0; }}
.sr-th {{ color: #374151; font-weight: 600; font-size: .84rem; }}

/* barres de progression et listes en barres */
.sr-barre {{ height: 7px; background: #EEF0F3; border-radius: 99px; overflow: hidden; }}
.sr-barre > div {{ height: 100%; background: {ACCENT}; border-radius: 99px; }}
.sr-barre.bleu > div {{ background: #2563EB; }}
.sr-barre.rouge > div {{ background: {ROUGE}; }}
.sr-bars {{ display: grid; grid-template-columns: 1.3fr 1.6fr auto; gap: 10px 14px; align-items: center; font-size: .9rem; }}
.sr-bars .b {{ height: 18px; background: {ACCENT}; border-radius: 4px; }}
.sr-bars .b.gris {{ background: #9CA3AF; }}
.sr-bars .v {{ text-align: right; font-weight: 600; }}

/* étapes (collecte) */
.sr-etapes {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 14px; }}
.sr-etapes .e .t {{ font-weight: 600; margin-top: 12px; color: #4B5563; display: flex; gap: 6px; align-items: center; }}
.sr-etapes .e .d {{ color: {DOUX}; font-size: .88rem; margin-top: 4px; }}
.sr-etapes .e.fait .t {{ color: {TEXTE}; }}
.sr-etapes .e.actif .t {{ color: {ACCENT}; }}
.sr-fil-etapes {{ display: flex; gap: 10px; align-items: center; color: {DOUX}; font-size: .92rem; margin: 4px 0 10px 0;
    flex-wrap: wrap; }}
.sr-fil-etapes .ok {{ color: {ACCENT}; font-weight: 600; }}
.sr-fil-etapes .cur {{ color: {ACCENT}; font-weight: 700; }}
.sr-rond {{ display: inline-flex; width: 22px; height: 22px; border-radius: 50%; border: 1.5px solid #9CA3AF;
    align-items: center; justify-content: center; font-size: .78rem; }}
.sr-rond.plein {{ background: {ACCENT}; border-color: {ACCENT}; color: #fff; }}
.sr-num {{ display: inline-flex; width: 30px; height: 30px; border-radius: 50%; background: {ACCENT}; color: #fff;
    align-items: center; justify-content: center; font-weight: 700; font-size: .85rem; flex: none; }}
.sr-num.clair {{ background: {ACCENT_CLAIR}; color: {ACCENT}; }}

/* pictogrammes */
.sr-mi {{ font-family: 'Material Symbols Rounded'; font-weight: normal; font-style: normal; line-height: 1;
    letter-spacing: normal; text-transform: none; white-space: nowrap; direction: ltr; vertical-align: middle;
    -webkit-font-feature-settings: 'liga'; font-feature-settings: 'liga'; }}
.sr-tuile {{ display: inline-flex; width: 44px; height: 44px; border-radius: 10px; background: {ACCENT_CLAIR};
    align-items: center; justify-content: center; color: {ACCENT}; }}
.sr-tuile.rouge {{ background: #FEE2E2; color: {ROUGE}; }}
.sr-tuile.jaune {{ background: #FEF3C7; color: {ORANGE}; }}
.sr-tuile.gris {{ background: #F3F4F6; color: #4B5563; }}

/* problèmes (Qualité) */
[class*="st-key-pb_alerte"] {{ background: #FFFBEB; border: 1px solid #FCD34D !important; border-radius: 12px;
    padding: 16px 20px !important; }}
[class*="st-key-pb_erreur"] {{ background: #FEF2F2; border: 1px solid #FCA5A5 !important; border-radius: 12px;
    padding: 16px 20px !important; }}
.sr-pb {{ display: flex; gap: 12px; }}
.sr-pb b {{ color: {TEXTE}; font-size: 1rem; }}
.sr-pb p {{ color: #374151; margin: 4px 0 0 0; font-size: .93rem; }}
.sr-bandeau {{ background: #FFFBEB; border-top: 1px solid #FCD34D; color: #92400E; padding: 10px 18px; font-size: .9rem; }}

/* choix des résultats (Nouvelle étude) */
[class*="st-key-choix_"] {{ background: #fff; border: 1.5px solid {BORD} !important; border-radius: 12px;
    padding: 14px 16px !important; min-height: 178px; }}
[class*="st-key-reglage"] {{ background: #F0FAF8; border: 1px solid #A7DCD3 !important; border-radius: 12px;
    padding: 16px 20px !important; }}
.sr-choix-t {{ font-weight: 700; color: {TEXTE}; margin-top: 8px; }}
.sr-choix-d {{ color: {DOUX}; font-size: .88rem; margin-top: 4px; }}
.sr-info {{ background: #F0FAF8; border: 1px solid #A7DCD3; border-radius: 14px; padding: 16px 20px; color: #134E4A;
    font-size: .92rem; }}

/* onglets */
.stTabs [data-baseweb="tab-list"] {{ gap: 18px; border-bottom: 1px solid {BORD}; }}
.stTabs [data-baseweb="tab"] {{ font-weight: 500; color: #374151; padding: 10px 4px; }}
.stTabs [aria-selected="true"] {{ color: {ACCENT} !important; font-weight: 600; }}
.stTabs [data-baseweb="tab-highlight"] {{ background: {ACCENT}; }}

/* champs */
.stTextInput input, .stTextArea textarea, .stNumberInput input {{ background: #fff; }}
div[data-baseweb="select"] > div, .stTextInput > div > div, .stTextArea > div > div {{ background: #fff; }}
</style>
"""

st.set_page_config(page_title=NOM_APP, page_icon="📡", layout="wide", initial_sidebar_state="collapsed")
st.markdown(CSS, unsafe_allow_html=True)
charger_env()


# --------------------------------------------------------------------------- #
# Petits composants HTML
# --------------------------------------------------------------------------- #
def e(t) -> str:
    return html.escape(str(t if t is not None else ""))


def mi(nom: str, taille: int = 20, couleur: str = "") -> str:
    style = f"font-size:{taille}px;" + (f"color:{couleur};" if couleur else "")
    return f'<span class="sr-mi" style="{style}">{nom}</span>'


def badge(texte: str, ton: str = "gris", point: bool = True) -> str:
    return f'<span class="sr-b {ton}{"" if point else " nodot"}">{e(texte)}</span>'


def md(h: str) -> None:
    st.markdown(h, unsafe_allow_html=True)


def kpis(items: list[tuple]) -> None:
    """items : (libellé, valeur, sous-texte, classe)."""
    h = '<div class="sr-kpis">'
    for it in items:
        lib, val, sous = it[0], it[1], it[2] if len(it) > 2 else ""
        cl = it[3] if len(it) > 3 else ""
        h += f'<div class="sr-kpi {cl}"><div class="l">{e(lib)}</div><div class="v">{val}</div>' \
             + (f'<div class="s">{e(sous)}</div>' if sous else "") + "</div>"
    md(h + "</div>")


def barre(part: float, cl: str = "") -> str:
    return f'<div class="sr-barre {cl}"><div style="width:{max(0, min(1, part)) * 100:.0f}%"></div></div>'


def titre(t: str, sous: str = "") -> None:
    md(f'<div class="sr-titre">{e(t)}</div>' + (f'<div class="sr-sous">{e(sous)}</div>' if sous else ""))


TONS_STATUT = {"Terminée": "ok", "Réussie": "ok", "En cours": "encours", "À vérifier": "alerte", "Partielle": "alerte",
               "Échec": "erreur"}


# --------------------------------------------------------------------------- #
# État de l'application
# --------------------------------------------------------------------------- #
DEFAUTS_FORM = {"f_nom": "", "f_objectif": "", "f_mots": [], "f_urls": "", "f_tableau": True, "f_dashboard": True,
                "f_pdf": True, "f_synthese": False, "f_alerte": False, "f_alerte_prix": True, "f_seuil": 5,
                "f_alerte_acteur": True, "f_pages": 10, "f_prof": 1, "f_presse": True,
                "f_articles": 6, "f_ia": "auto", "f_visible": False, "f_robots": True,
                "f_youtube": True, "f_wikipedia": True, "f_finance": False, "f_finance_noms": "",
                "f_mes_sources": [], "f_uniquement": False, "f_documents": []}
BIBLIOTHEQUE = Path(__file__).resolve().parent.parent / "data" / "sources_utilisateur.json"
TOUTES = "Toutes mes sources"
st.session_state.setdefault("page", "etudes")
st.session_state.setdefault("etude", None)        # nom de l'étude ouverte
st.session_state.setdefault("collecte_vue", None)  # session_id d'une collecte précise (historique)
st.session_state.setdefault("prepa", None)        # préparation de la vérification
st.session_state.setdefault("collecte", None)     # collecte en cours lancée depuis l'interface
st.session_state.setdefault("demandes", {})       # historique des demandes, par collecte (session_id)
st.session_state.setdefault("onglet_sources", None)
st.session_state.setdefault("joints_v", 0)        # change la clé du champ « Joindre des fichiers » pour le vider
for k, v in DEFAUTS_FORM.items():
    if k not in st.session_state:
        st.session_state[k] = v
    else:  # garde les valeurs du formulaire quand on change d'écran
        st.session_state[k] = st.session_state[k]


@st.cache_resource
def processus() -> dict:
    """Collectes lancées depuis l'interface (survivent aux rechargements de la page)."""
    return {}


def aller(page: str, **etat) -> None:
    st.session_state.page = page
    for k, v in etat.items():
        st.session_state[k] = v


def collecte_active() -> dict | None:
    c = st.session_state.collecte
    if not c:
        return None
    p = processus().get(c["id"])
    return c if (p is not None and p.poll() is None) else None


def bibliotheque():
    from sources.bibliotheque import Bibliotheque
    return Bibliotheque(BIBLIOTHEQUE)


def consigne_resume(objectif: str) -> str:
    """Options que radar.main déduira de l'objectif (sources/consigne.py), sans appel à l'IA."""
    if not objectif.strip():
        return ""
    try:
        from sources.consigne import analyser
        intentions = analyser(objectif)
        return "" if intentions.vide() else intentions.resume()
    except Exception:  # la lecture de la consigne ne doit jamais bloquer le formulaire
        return ""


# --------------------------------------------------------------------------- #
# Données (avec cache, et tolérantes à une base occupée par une collecte)
# --------------------------------------------------------------------------- #
def mtime() -> tuple:
    """Empreinte de la base : date et taille de scraping.duckdb ET de son journal .wal.

    Sur Docker Desktop pour Windows, DuckDB écrit d'abord dans scraping.duckdb.wal et la date de
    scraping.duckdb ne change pas de façon fiable : on regarde donc les deux fichiers.
    """
    empreinte = []
    for f in (o.DB, o.DB.with_name(o.DB.name + ".wal")):
        try:
            s = f.stat()
            empreinte += [s.st_mtime, s.st_size]
        except OSError:
            empreinte += [0.0, 0]
    return tuple(empreinte)


# Attention : st.cache_data ignore les paramètres dont le nom commence par « _ ».
# L'empreinte de la base doit donc s'appeler « empreinte » (et non « _m ») pour invalider le cache.
@st.cache_data(show_spinner=False, ttl=30)
def _collectes(empreinte: tuple) -> pd.DataFrame:
    return o.collectes()


@st.cache_data(show_spinner=False, ttl=30)
def _collecte(sid: int, empreinte: tuple) -> dict | None:
    return o.charger_collecte(sid)


BASE_OCCUPEE = False


def toutes_collectes() -> pd.DataFrame:
    global BASE_OCCUPEE
    try:
        df = _collectes(mtime())
        st.session_state["_cache_collectes"] = df
        return df
    except o.BaseOccupee:
        BASE_OCCUPEE = True
        return st.session_state.get("_cache_collectes", pd.DataFrame())


def collecte(sid) -> dict | None:
    if sid is None or pd.isna(sid):
        return None
    try:
        return _collecte(int(sid), mtime())
    except o.BaseOccupee:
        return None


def journal_de(sid: int) -> str:
    for c in o.lire_registre().get("collectes", []):
        if c.get("session_id") == sid and c.get("journal"):
            try:
                return Path(c["journal"]).read_text(encoding="utf-8", errors="replace")
            except OSError:
                return ""
    return ""


def masquer(df: pd.DataFrame, meta: dict, tout: bool = False) -> pd.DataFrame:
    if df.empty:
        return df
    if not tout:
        df = df.drop(columns=[c for c in meta.get("masquees", []) if c in df.columns])
    return df.rename(columns=meta.get("renommage", {}))


def alertes_globales(etudes: pd.DataFrame) -> list[dict]:
    al = []
    for _, et in etudes.iterrows():
        cour, prec = collecte(et.session_id), collecte(et.precedente)
        seuil = float(o.meta_etude(et.nom).get("seuil", 5))
        al += o.alertes_etude(et, cour, prec, seuil)
        if cour and et.resultat in ("Partielle", "Échec"):
            al.append({"type": "qualite", "titre": "Étude à vérifier", "texte": "Des problèmes de qualité ont été détectés",
                       "etude": et.nom, "date": et.date_debut})
    return sorted(al, key=lambda a: pd.Timestamp(a["date"]), reverse=True)


COLS = toutes_collectes()
ETUDES = o.etudes(COLS)
ALERTES = alertes_globales(ETUDES) if not ETUDES.empty else []


# --------------------------------------------------------------------------- #
# Barre du haut (menu ou fil d'Ariane)
# --------------------------------------------------------------------------- #
MENU = [("etudes", "Études"), ("analyses", "Analyses"), ("rapports", "Rapports"), ("sources", "Sources"),
        ("parametres", "Paramètres")]
PAGES_FIL = {"nouvelle", "verification", "collecte", "etude"}


def retirer_joints() -> None:
    st.session_state.f_documents = []
    st.session_state.joints_v += 1


def ouvrir_nouvelle(**prefill) -> None:
    for k, v in DEFAUTS_FORM.items():
        st.session_state[k] = v
    defauts = o.lire_registre().get("defauts", {})
    for k in ("f_pages", "f_prof", "f_presse", "f_articles"):
        if k in defauts:
            st.session_state[k] = defauts[k]
    for k, v in prefill.items():
        st.session_state[k] = v
    st.session_state.prepa = None
    st.session_state.page = "nouvelle"


def prefill_depuis(nom: str) -> dict:
    et = ETUDES[ETUDES.nom == nom]
    if et.empty:
        return {}
    et = et.iloc[0]
    meta = o.meta_etude(nom)
    urls = [u for u in (list(et.urls) if et.urls is not None else []) if u not in set(meta.get("articles", []))]
    pre = {"f_nom": nom, "f_objectif": et.objectif or "", "f_mots": list(et.mots_cles) if et.mots_cles is not None else [],
           "f_urls": "\n".join(urls)}
    for k in ("tableau", "dashboard", "pdf", "synthese", "alerte"):
        if k in meta.get("resultats", {}):
            pre[f"f_{k}"] = meta["resultats"][k]
    if "seuil" in meta:
        pre["f_seuil"] = int(meta["seuil"])
    return pre


def barre_haut() -> None:
    page = st.session_state.page
    with st.container(key="srtopbar"):
        if page in PAGES_FIL:
            fil = [("etudes", "Études")]
            if page in ("nouvelle", "verification"):
                fil.append(("nouvelle", "Nouvelle étude"))
            if page == "verification":
                fil.append((None, "Vérification"))
            if page in ("collecte", "etude"):
                nom = st.session_state.etude or (st.session_state.collecte or {}).get("nom", "Étude")
                fil.append((None, nom))
            # Fil d'Ariane sur une ligne : chaque élément prend sa largeur, quel que soit le nom de l'étude
            c = st.columns([2.2, 8.9, 1.1], vertical_alignment="center")
            c[0].markdown(f'<div class="sr-marque">{logo(32)}{NOM_APP}</div>', unsafe_allow_html=True)
            with c[1].container(horizontal=True, vertical_alignment="center", gap="small", key="srfil"):
                for i, (cible, lib) in enumerate(fil):
                    if i:
                        st.markdown('<div class="sr-fil">/</div>', unsafe_allow_html=True, width="content")
                    if i == len(fil) - 1:
                        st.markdown(f'<div class="sr-fil" title="{e(lib)}"><b>{e(lib)}</b></div>',
                                    unsafe_allow_html=True, width="content")
                    else:
                        st.button(lib, key=f"lien_fil_{i}", on_click=aller, args=(cible,))
            if page in ("nouvelle", "verification"):
                c[-1].button("Annuler", key="nav_annuler", on_click=aller, args=("etudes",))
            return
        # Menu et actions dans des rangées souples : chaque bouton prend la largeur de son libellé (plus de « Analys… »)
        c = st.columns([2.1, 6.2, 2.7], vertical_alignment="center", gap="small")
        c[0].markdown(f'<div class="sr-marque">{logo(32)}{NOM_APP}</div>', unsafe_allow_html=True)
        with c[1].container(horizontal=True, vertical_alignment="center", gap="small", key="srmenu"):
            for cle, lib in MENU:
                st.button(lib, key=f"nav_{cle}", on_click=aller, args=(cle,))
        actions = c[2].container(horizontal=True, horizontal_alignment="right", vertical_alignment="center",
                                 gap="small", key="sractions")
        md(f"""<style>.st-key-nav_{page} button {{ background: {ACCENT_CLAIR} !important; color: {ACCENT} !important;
            font-weight: 600 !important; }}</style>""")
        recentes = [a for a in ALERTES if pd.Timestamp(a["date"]) >= pd.Timestamp.now() - pd.Timedelta(days=7)]
        with actions.popover(str(len(recentes)) if recentes else "", icon=":material/notifications:"):
            st.markdown("**Alertes des 7 derniers jours**")
            for a in recentes[:8] or []:
                st.markdown(f"**{a['titre']}** — {a['texte']}  \n:gray[{a['etude']} · {o.il_y_a(a['date'])}]")
            if not recentes:
                st.caption("Aucune alerte.")
        actions.button("Nouvelle étude", icon=":material/add:", type="primary", key="btn_nouvelle_haut",
                       on_click=ouvrir_nouvelle)


# --------------------------------------------------------------------------- #
# Écran : Mes études (ou accueil s'il n'y en a aucune)
# --------------------------------------------------------------------------- #
MODELES = [
    {"icone": "sell", "titre": "Comparer des prix",
     "desc": "Relevez les prix d'un type de produit chez plusieurs concurrents et repérez le moins cher.",
     "res": "tableau de données, tableau de bord",
     "pre": {"f_nom": "PC portables au Maroc",
             "f_objectif": "Comparer les prix et la disponibilité des PC portables chez les revendeurs marocains.",
             "f_mots": ["ordinateur portable", "laptop", "prix"],
             "f_urls": "https://www.ultrapc.ma\nhttps://www.electroplanet.ma", "f_tableau": True, "f_dashboard": True}},
    {"icone": "feed", "titre": "Suivre la réputation dans la presse",
     "desc": "Mesurez qui est le plus cité dans les articles et sur quel ton.",
     "res": "synthèse rédigée, rapport PDF",
     "pre": {"f_nom": "Voitures électriques",
             "f_objectif": "Mesurer quels constructeurs de voitures électriques sont les plus cités dans la presse, "
                           "et sur quel ton.",
             "f_mots": ["voiture électrique", "Tesla", "BYD", "Renault"], "f_urls": "", "f_synthese": True,
             "f_pdf": True, "f_tableau": False}},
    {"icone": "travel_explore", "titre": "Repérer de nouveaux concurrents",
     "desc": "Trouvez les acteurs d'un marché à partir de mots-clés, sans connaître les sites à l'avance.",
     "res": "tableau de données, alerte",
     "pre": {"f_nom": "Serveurs informatiques", "f_objectif": "Trouver les revendeurs de serveurs informatiques au Maroc "
                                                              "et comparer leurs offres.",
             "f_mots": ["serveur", "rack", "Dell PowerEdge", "HPE"], "f_urls": "", "f_alerte": True}},
]


def accueil_vide() -> None:
    with st.container(key="card_bienvenue"):
        md(f"""<div style="text-align:center;padding:26px 0 6px 0">{logo(66)}
            <div class="sr-titre" style="margin-top:14px">Bienvenue sur Sentinelle Radar</div>
            <div class="sr-sous" style="max-width:640px;margin:10px auto 18px auto">Vous n'avez pas encore d'étude.
            Décrivez ce que vous voulez surveiller : Sentinelle Radar trouve les sources, collecte les pages et vous
            rend des résultats exploitables.</div></div>""")
        _, c, _ = st.columns([2, 1.2, 2])
        c.button("Créer ma première étude", icon=":material/add:", type="primary", on_click=ouvrir_nouvelle,
                 width="stretch", key="btn_premiere")
        st.write("")
    md('<div class="sr-h2" style="margin-top:26px">Ou partez d\'un modèle</div>'
       '<div class="sr-cap">Le formulaire est prérempli, vous l\'adaptez à votre marché.</div>')
    cols = st.columns(3)
    for i, (col, m) in enumerate(zip(cols, MODELES)):
        with col.container(key=f"card_modele_{i}"):
            md(f'<span class="sr-tuile">{mi(m["icone"], 22)}</span><div class="sr-h2" style="margin-top:14px">'
               f'{e(m["titre"])}</div><div class="sr-cap" style="font-size:.93rem;min-height:46px">{e(m["desc"])}</div>'
               f'<div style="font-size:.9rem;margin-bottom:10px"><b>Résultats :</b> {e(m["res"])}</div>')
            st.button("Utiliser ce modèle", key=f"modele_{i}", on_click=ouvrir_nouvelle, kwargs=m["pre"])
    comment_ca_marche()


def comment_ca_marche() -> None:
    etapes = [("Décrivez", "Un objectif, des mots-clés ou des sites."), ("Vérifiez", "Les sites et colonnes proposés."),
              ("Laissez collecter", "Quelques minutes, page fermée ou non."),
              ("Exploitez", "Tableau, graphiques, rapport, alertes.")]
    h = '<div class="sr-card" style="margin-top:22px"><div class="sr-h2" style="margin-bottom:14px">Comment ça marche</div>' \
        '<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:18px">'
    for i, (t, d) in enumerate(etapes, 1):
        h += f'<div style="display:flex;gap:12px"><span class="sr-num">{i}</span><div><b>{t}</b>' \
             f'<div class="sr-cap" style="font-size:.9rem">{d}</div></div></div>'
    md(h + "</div></div>")


def page_etudes() -> None:
    if ETUDES.empty:
        if BASE_OCCUPEE:
            st.info("Une collecte est en cours d'écriture dans la base : la liste des études s'affichera à la fin.",
                    icon=":material/hourglass_top:")
        accueil_vide()
        return
    g, d = st.columns([1.1, 1.45], vertical_alignment="bottom")
    with g:
        titre("Mes études", "Suivez vos concurrents : chaque étude part d'un objectif, de mots-clés ou de sites.")
    statuts = ETUDES.apply(lambda r: o.statut_etude(r)[0], axis=1)
    with d:
        rangee = st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="bottom", gap="small")
        q = rangee.text_input("Rechercher", placeholder="Rechercher une étude, un site…", label_visibility="collapsed",
                          key="q_etudes")
        n_cours, n_verif = int((statuts == "En cours").sum()), int(statuts.isin(["À vérifier", "Échec"]).sum())
        filtre = rangee.segmented_control("Filtre", [f"Toutes ({len(ETUDES)})", f"En cours ({n_cours})",
                                                 f"À vérifier ({n_verif})"], default=f"Toutes ({len(ETUDES)})",
                                      label_visibility="collapsed", key="filtre_etudes")
    if BASE_OCCUPEE or collecte_active():
        c = collecte_active() or st.session_state.collecte or {}
        b1, b2 = st.columns([5, 1], vertical_alignment="center")
        b1.info(f"Collecte en cours : {c.get('nom', 'étude')}. Les résultats s'afficheront à la fin.",
                icon=":material/sync:")
        if c:
            b2.button("Suivre", key="suivre_bandeau", on_click=aller, args=("collecte",), kwargs={"etude": c.get("nom")})

    sept = pd.Timestamp.now() - pd.Timedelta(days=7)
    recentes = COLS[COLS.date_debut >= sept]
    domaines = {o.nom_site(u) for us in COLS.urls.dropna() for u in us}
    articles = {o.nom_site(u) for n in ETUDES.nom for u in o.meta_etude(n).get("articles", [])}
    al7 = [a for a in ALERTES if pd.Timestamp(a["date"]) >= sept]
    baisses = sum(a["type"] == "baisse" for a in al7)
    acteurs = sum(a["type"] == "acteur" for a in al7)
    kpis([("Études actives", len(ETUDES), f"dont {n_cours} collecte en cours" if n_cours else "aucune collecte en cours"),
          ("Lignes extraites (7 jours)", o.nombre(recentes.lignes.sum()) if len(recentes) else "0",
           f"sur {int((recentes.resultat != 'En cours').sum())} collecte(s) terminée(s)"),
          ("Alertes (7 jours)", len(al7), f"{baisses} baisse(s) de prix, {acteurs} nouvel(s) acteur(s)",
           "rouge" if al7 else ""),
          ("Sources suivies", len(domaines | articles), f"{len(domaines - articles)} sites, {len(articles)} sources presse")])

    liste = ETUDES.assign(statut=statuts)
    if filtre and filtre.startswith("En cours"):
        liste = liste[liste.statut == "En cours"]
    elif filtre and filtre.startswith("À vérifier"):
        liste = liste[liste.statut.isin(["À vérifier", "Échec"])]
    if q.strip():
        texte = liste.apply(lambda r: " ".join([str(r.nom), str(r.objectif), " ".join(r.urls if r.urls is not None else []),
                                                " ".join(r.mots_cles if r.mots_cles is not None else [])]).lower(), axis=1)
        liste = liste[texte.str.contains(q.strip().lower(), regex=False)]

    g, d = st.columns([2.15, 1], gap="medium")
    with g.container(key="card_etudes"):
        md('<div class="sr-h2" style="margin-bottom:10px">Études récentes</div>')
        largeurs = [2.3, 1.6, 0.95, 1.2, 1.05, 1]
        h = st.columns(largeurs, vertical_alignment="center")
        for col, t in zip(h, ["Étude", "Résultats demandés", "Données", "Statut", "Mise à jour", ""]):
            col.markdown(f'<span class="sr-th">{t}</span>', unsafe_allow_html=True)
        if liste.empty:
            st.caption("Aucune étude ne correspond.")
        for i, r in liste.iterrows():
            meta = o.meta_etude(r.nom)
            sites = sorted({o.nom_site(u) for u in (r.urls if r.urls is not None else [])} - set(
                o.nom_site(a) for a in meta.get("articles", [])))
            sous = ", ".join(sites[:3]) + (f" +{len(sites) - 3}" if len(sites) > 3 else "") or "sites trouvés automatiquement"
            res = meta.get("resultats", {})
            lib_res = {"tableau": "Tableau", "dashboard": "tableau de bord", "pdf": "rapport PDF", "synthese": "synthèse",
                       "alerte": "alerte de prix"}
            demandes = ", ".join(v for k, v in lib_res.items() if res.get(k)) or "Tableau de données"
            statut, ton = o.statut_etude(r)
            with st.container(key=f"ligne_etude_{i}"):
                c = st.columns(largeurs, vertical_alignment="center")
                c[0].markdown(f"**{e(r.nom)}**<br><span style='color:{DOUX};font-size:.88rem'>{e(sous)}</span>",
                              unsafe_allow_html=True)
                c[1].markdown(f"<span style='font-size:.9rem'>{e(demandes[:1].upper() + demandes[1:])}</span>",
                              unsafe_allow_html=True)
                c[2].markdown(f"{int(r.lignes)} lignes" if r.lignes else "—")
                c[3].markdown(badge(statut, ton), unsafe_allow_html=True)
                c[4].markdown("En cours" if statut == "En cours" else o.il_y_a(r.date_debut))
                if statut == "En cours":
                    c[5].button("Suivre", key=f"suivre_{i}", on_click=aller, args=("collecte",), kwargs={"etude": r.nom},
                                width="stretch")
                else:
                    c[5].button("Ouvrir", key=f"ouvrir_{i}", on_click=aller, args=("etude",),
                                kwargs={"etude": r.nom, "collecte_vue": None}, width="stretch")
    with d.container(key="card_alertes"):
        md('<div class="sr-h2" style="margin-bottom:12px">Alertes récentes</div>')
        if not ALERTES:
            st.caption("Aucune alerte. Les alertes apparaissent quand un prix baisse ou qu'un nouvel acteur apparaît "
                       "entre deux collectes d'une même étude.")
        tuiles = {"baisse": ("trending_down", "rouge"), "acteur": ("person_search", "jaune"), "qualite": ("warning", "jaune")}
        voir_tout = st.session_state.get("toutes_alertes", False)
        for a in ALERTES[: (len(ALERTES) if voir_tout else 4)]:
            ic, cl = tuiles.get(a["type"], ("info", "gris"))
            md(f'<div style="display:flex;gap:12px;margin-bottom:16px"><span class="sr-tuile {cl}" style="width:36px;'
               f'height:36px">{mi(ic, 20)}</span><div><b>{e(a["titre"])}</b><div style="color:#374151;font-size:.9rem">'
               f'{e(a["texte"])}</div><div class="sr-cap" style="margin:2px 0 0 0">{e(a["etude"])} · '
               f'{e(o.il_y_a(a["date"]).lower())}</div></div></div>')
        if len(ALERTES) > 4:
            st.button("Voir moins" if voir_tout else "Voir toutes les alertes", key="lien_alertes",
                      on_click=lambda: st.session_state.update(toutes_alertes=not voir_tout))


# --------------------------------------------------------------------------- #
# Écran : Nouvelle étude
# --------------------------------------------------------------------------- #
CHOIX = [("tableau", "table_chart", "Tableau de données", "Une ligne par produit ou article, à exporter en CSV ou Excel."),
         ("dashboard", "bar_chart", "Tableau de bord", "Graphiques interactifs : prix, part de voix, présence."),
         ("pdf", "description", "Rapport PDF", "Document mis en page avec chiffres clés et graphiques."),
         ("synthese", "notes", "Synthèse rédigée", "Quelques paragraphes qui résument ce qu'il faut retenir."),
         ("alerte", "notifications", "Alerte", "Prévenir si un prix baisse ou si un nouvel acteur apparaît.")]


def estimation(nb_sites: int, pages: int, presse: bool, articles: int) -> tuple[int, int]:
    total = max(1, nb_sites) * pages + (articles if presse else 0)
    minutes = total * 17 / 60 / 2 + 1          # ~17 s par page, 2 sites en parallèle, + préparation
    return max(1, int(minutes * 0.8)), max(2, int(minutes * 1.25) + 1)


def page_nouvelle() -> None:
    gauche, droite = st.columns([2.55, 1], gap="large")
    with gauche:
        titre("Nouvelle étude", "Décrivez ce que vous voulez surveiller. Un seul écran, tout le reste a des valeurs par défaut.")
        with st.container(key="card_quoi"):
            a, b = st.columns([2, 1.3], vertical_alignment="bottom")
            a.markdown('<div class="sr-h2"><span class="n">1</span>Que voulez-vous surveiller ?</div>', unsafe_allow_html=True)
            b.markdown(f'<div style="text-align:right;color:{DOUX};font-size:.88rem">Remplissez au moins un des trois '
                       'champs</div>', unsafe_allow_html=True)
            st.text_input("Nom de l'étude", key="f_nom", placeholder="ex : PC portables au Maroc")
            st.text_area("Objectif", key="f_objectif", height=80,
                         placeholder="ex : Comparer les prix et la disponibilité des PC portables chez les revendeurs marocains.")
            st.caption("En une phrase. Sentinelle Radar s'en sert pour trouver les sites et choisir les colonnes. "
                       "Vous pouvez aussi y écrire vos options : « avec les cours de bourse », « sans vidéos », "
                       "« uniquement mes sources »…")
            lu = consigne_resume(st.session_state.f_objectif)
            if lu:
                md(f'<div class="sr-info" style="padding:10px 14px;margin:-4px 0 12px 0">{mi("auto_awesome", 18)} '
                   f'<b>Compris dans votre objectif :</b> {e(lu)}. Les cases ci-dessous l\'emportent si vous les changez.</div>')
            st.multiselect("Mots-clés", options=sorted(set(st.session_state.f_mots)), key="f_mots",
                           accept_new_options=True, placeholder="Ajouter un mot-clé")
            st.caption("Tapez un mot-clé puis Entrée pour l'ajouter. Les traductions FR/EN sont ajoutées automatiquement.")
            st.text_area("Sites à analyser (facultatif)", key="f_urls", height=80,
                         placeholder="https://www.site-concurrent-1.ma\nhttps://www.site-concurrent-2.com")
            st.caption("Une adresse par ligne. Sans adresse, Sentinelle Radar propose des sites et vous les fait valider "
                       "avant la collecte.")

        with st.container(key="card_resultats"):
            md('<div class="sr-h2"><span class="n">2</span>Quels résultats voulez-vous ?</div>'
               '<div class="sr-cap">Choisissez un ou plusieurs types. Vous pourrez en ajouter après la collecte.</div>')
            styles = ""
            for ligne in (CHOIX[:4], CHOIX[4:]):
                cols = st.columns(4)
                for col, (cle, ic, t, dsc) in zip(cols, ligne):
                    with col.container(key=f"choix_{cle}"):
                        h1, h2 = st.columns([3, 1])
                        h1.markdown(f'<span class="sr-tuile" style="width:38px;height:38px">{mi(ic, 20)}</span>',
                                    unsafe_allow_html=True)
                        h2.checkbox(t, key=f"f_{cle}", label_visibility="collapsed")
                        md(f'<div class="sr-choix-t">{t}</div><div class="sr-choix-d">{dsc}</div>')
                    if st.session_state[f"f_{cle}"]:
                        styles += f".st-key-choix_{cle} {{ border-color: {ACCENT} !important; background: #F4FBF9 !important; }}"
            md(f"<style>{styles}</style>")
            if st.session_state.f_alerte:
                with st.container(key="reglage_alerte"):
                    md('<b>Réglage de l\'alerte</b>')
                    a, b, c = st.columns([2.1, 0.7, 3], vertical_alignment="center")
                    a.checkbox("Prévenir si un prix baisse de plus de", key="f_alerte_prix")
                    b.number_input("Seuil", min_value=1, max_value=50, key="f_seuil", label_visibility="collapsed")
                    c.markdown("% par rapport à la collecte précédente")
                    st.checkbox("Prévenir si un nouvel acteur apparaît dans les sources", key="f_alerte_acteur")
                    st.caption("L'alerte compare chaque collecte à la précédente : relancez l'étude pour la mettre à jour.")

        with st.container(key="card_ou"):
            md('<div class="sr-h2"><span class="n">3</span>Où chercher ?</div>'
               '<div class="sr-cap">Les sites, la presse et les sources ci-dessous s\'ajoutent à ceux de l\'étape 1.</div>')
            a, b, c = st.columns(3)
            a.checkbox("Vidéos YouTube", key="f_youtube", help="Vidéos et commentaires. Nécessite une clé YouTube (voir Paramètres).")
            b.checkbox("Articles Wikipédia", key="f_wikipedia", help="Introduction et pages vues des articles.")
            c.checkbox("Données boursières des concurrents", key="f_finance",
                       help="Cours de bourse par Alpha Vantage. Nécessite une clé Alpha Vantage (voir Paramètres).")
            if st.session_state.f_finance:
                st.text_input("Entreprises cotées (facultatif)", key="f_finance_noms",
                              placeholder="ex : Tesla, Jumia — vide : l'IA propose les concurrents cotés")
                st.caption("La Bourse de Casablanca bloque les accès automatisés : ses cours ne sont pas disponibles.")
            biblio = bibliotheque()
            if biblio.sources:
                options = [TOUTES] + biblio.etiquettes()
                st.session_state.f_mes_sources = [x for x in st.session_state.f_mes_sources if x in options]
                a, b = st.columns([2.2, 1.2], vertical_alignment="bottom")
                a.multiselect("Ajouter mes sources", options, key="f_mes_sources",
                              placeholder="Choisir des étiquettes de ma bibliothèque",
                              help="Les sources enregistrées dans Sources > Mes sources.")
                b.checkbox("Utiliser uniquement mes sources", key="f_uniquement",
                           help="Ni sites proposés par l'IA, ni presse automatique, ni recherche YouTube ou Wikipédia "
                                "par mot-clé.")
                choisies = biblio.sources if TOUTES in st.session_state.f_mes_sources else \
                    biblio.lister(st.session_state.f_mes_sources) if st.session_state.f_mes_sources else []
                if choisies:
                    st.caption(f"{len(choisies)} source(s) de votre bibliothèque seront ajoutées à l'étude.")
            else:
                a, b = st.columns([3, 1.3], vertical_alignment="center")
                a.caption("Vous n'avez pas encore de bibliothèque de sources (sites, flux RSS, chaînes YouTube, PDF que "
                          "vous suivez régulièrement).")
                b.button("Ajouter mes sources", icon=":material/library_add:", key="aller_biblio", width="stretch",
                         on_click=aller, args=("sources",), kwargs={"onglet_sources": "mes"})

        with st.container(key="card_fichiers"):
            md(f'<div class="sr-h2">Joindre des fichiers <span style="font-weight:400;color:{DOUX}">· facultatif</span>'
               '</div><div class="sr-cap">PDF (rapports, études) lus comme des pages ; CSV et Excel importés comme '
               'tableaux de l\'étude, à interroger ensuite dans « Que voulez-vous savoir ou voir ? ».</div>')
            envoyes = st.file_uploader("Joindre des fichiers", type=list(o.EXTENSIONS_JOINTES),
                                       accept_multiple_files=True, key=f"f_televerses_{st.session_state.joints_v}",
                                       label_visibility="collapsed")
            if envoyes:  # sinon on garde les fichiers déjà joints (le champ se vide quand on change d'écran)
                joints = []
                for f in envoyes:
                    try:
                        joints.append(str(o.enregistrer_joint(f.name, f.getvalue(), f.file_id)))
                    except (ValueError, OSError) as exc:
                        st.warning(str(exc), icon=":material/warning:")
                st.session_state.f_documents = joints
            if st.session_state.f_documents:
                a, b = st.columns([3, 1.3], vertical_alignment="center")
                a.caption(f"{len(st.session_state.f_documents)} fichier(s) joint(s) : "
                          + ", ".join(o.nom_joint(c) for c in st.session_state.f_documents))
                b.button("Retirer les fichiers", icon=":material/delete:", key="retirer_joints", width="stretch",
                         on_click=retirer_joints)

        with st.expander("**Options avancées** — nombre de pages, presse, IA"):
            a, b, c = st.columns(3)
            a.checkbox("Chercher aussi dans la presse (RSS, GDELT)", key="f_presse")
            b.slider("Pages max par site", 1, 50, key="f_pages")
            c.slider("Profondeur d'exploration", 0, 3, key="f_prof", help="0 = seulement les pages indiquées")
            b.slider("Articles de presse max", 0, 20, key="f_articles")
            c.selectbox("IA d'extraction", ["auto", "gemini", "ollama", "aucune"], key="f_ia")
            a.checkbox("Navigateur visible (sites protégés)", key="f_visible")
            b.checkbox("Respecter robots.txt", key="f_robots")

        objectif, mots = st.session_state.f_objectif.strip(), st.session_state.f_mots
        urls = o.liste_urls(st.session_state.f_urls)
        vide = not (objectif or mots or urls or st.session_state.f_mes_sources)
        _, b1, b2 = st.columns([2.4, 1.3, 1.1])
        if b1.button("Enregistrer le brouillon", width="stretch"):
            reg = o.lire_registre()
            reg["brouillon"] = {k: st.session_state[k] for k in DEFAUTS_FORM}
            o.ecrire_registre(reg)
            st.toast("Brouillon enregistré.", icon=":material/check:")
        if b2.button("Continuer", icon=":material/arrow_forward:", icon_position="right", type="primary",
                     width="stretch", disabled=vide):
            st.session_state.prepa = None
            aller("verification")
            st.rerun()
        if vide:
            st.caption("Renseignez au moins un objectif, un mot-clé ou un site pour continuer.")
        brouillon = o.lire_registre().get("brouillon")
        if brouillon and vide:
            st.button("Reprendre le brouillon enregistré", icon=":material/history:", key="reprendre_brouillon",
                      on_click=ouvrir_nouvelle, kwargs=brouillon)

    with droite:
        md("<div style='height:74px'></div>")
        etapes = [("Découverte", "Sites, presse et colonnes proposés, que vous vérifiez avant de lancer."),
                  ("Collecte", "Visite des pages utiles de chaque site."),
                  ("Extraction", "L'IA choisit les colonnes et remplit le tableau."),
                  ("Résultats", "Tableau, rapport PDF et alerte, comme demandé.")]
        h = '<div class="sr-card"><div class="sr-h2" style="margin-bottom:12px">Ce qui va se passer</div>'
        for i, (t, d) in enumerate(etapes, 1):
            h += f'<div style="display:flex;gap:12px;margin-bottom:14px"><span class="sr-num clair">{i}</span><div>' \
                 f'<b>{t}</b><div class="sr-cap" style="margin:2px 0 0 0">{d}</div></div></div>'
        md(h + "</div>")
        n = len(urls) or 5
        mn, mx = estimation(n, st.session_state.f_pages, st.session_state.f_presse, st.session_state.f_articles)
        md(f'<div class="sr-info" style="margin-top:16px"><b>Durée estimée :</b> {mn} à {mx} minutes pour '
           f'{n} site(s){"" if urls else " proposés"}. Vous pouvez fermer la page, l\'étude continue.</div>')


# --------------------------------------------------------------------------- #
# Écran : Vérification avant la collecte
# --------------------------------------------------------------------------- #
def fil_etapes(actif: int) -> None:
    noms = ["Étude décrite", "Vérification", "Collecte", "Résultats"]
    h = '<div class="sr-fil-etapes">'
    for i, n in enumerate(noms, 1):
        if i < actif:
            h += f'<span class="ok">{mi("check", 18)} {n}</span>'
        elif i == actif:
            h += f'<span class="cur"><span class="sr-rond plein">{i}</span> {n}</span>'
        else:
            h += f'<span><span class="sr-rond">{i}</span> {n}</span>'
        if i < len(noms):
            h += "<span>—</span>"
    md(h + "</div>")


def preparer() -> dict:
    """Prépare la vérification : test des sites fournis, sites proposés par l'IA, presse, colonnes."""
    from sources import gdelt, gemini_sites, rss
    from sources.http import ClientPoli
    from radar.ia.llm import creer_client, definir_schema

    nom = st.session_state.f_nom.strip()
    objectif, mots, notes = o.completer_entrees(st.session_state.f_objectif.strip(), list(st.session_state.f_mots),
                                                o.liste_urls(st.session_state.f_urls))
    prepa = {"objectif": objectif, "mots": mots, "notes": notes, "sites": [], "articles": [], "mots_presse": [],
             "flux": [], "schema": None, "erreurs": [], "ia": None}
    off = set(o.lire_registre().get("sources_off", []))
    http = ClientPoli(delai_min=0, timeout=10)
    uniquement = st.session_state.f_uniquement or "uniquement mes sources" in consigne_resume(objectif)
    prepa["uniquement"] = uniquement
    with st.status("Préparation de l'étude…", expanded=True) as statut:
        st.write("Test d'accès aux sites fournis")
        for u in o.liste_urls(st.session_state.f_urls):
            ok, etat = gemini_sites.site_repond(u, http)
            prepa["sites"].append({"url": u, "domaine": o.nom_site(u), "origine": "Fourni par vous", "raison": "—",
                                   "etat": etat if ok else "injoignable", "coche": True})
        client = None
        if st.session_state.f_ia != "aucune":
            try:
                client = creer_client(st.session_state.f_ia)
            except RuntimeError as exc:
                prepa["erreurs"].append(f"IA indisponible : {exc}")
        prepa["ia"] = client.nom if client else None
        mots_ia, flux = [], []
        if client and not uniquement:
            st.write("L'IA propose des sites d'après votre objectif")
            sites, mots_ia, flux, err = gemini_sites.proposer(client, objectif, mots, max_sites=5, max_flux=4,
                                                              verifier=True, http=http)
            prepa["erreurs"] += err
            deja = {s["domaine"] for s in prepa["sites"]}
            for s in sites:
                dom = o.nom_site(s["url"])
                if dom in deja:
                    continue
                prepa["sites"].append({"url": s["url"], "domaine": dom, "origine": "Proposé", "raison": s.get("raison", ""),
                                       "etat": s.get("etat", "accessible"), "coche": dom not in off,
                                       "desactive": dom in off})
            prepa["flux"] = [f.get("nom", "") for f in flux]
        prepa["mots_presse"] = list(dict.fromkeys(mots + mots_ia))[:6]
        if st.session_state.f_presse and st.session_state.f_articles > 0 and prepa["mots_presse"] and not uniquement:
            st.write("Recherche d'articles de presse (RSS, GDELT)")
            arts, err = rss.chercher(prepa["mots_presse"], st.session_state.f_articles, ("fr", "en"), client=http)
            prepa["erreurs"] += err
            if len(arts) < st.session_state.f_articles:
                a2, err = gdelt.chercher(prepa["mots_presse"], st.session_state.f_articles - len(arts), ("fr", "en"))
                prepa["erreurs"] += err
                arts += a2
            if client and arts:
                arts, err = gemini_sites.trier_articles(client, objectif, prepa["mots_presse"], arts)
                prepa["erreurs"] += err
            prepa["articles"] = [a for a in arts if o.nom_site(a["url"]) not in off][: st.session_state.f_articles]
        if client:
            st.write("L'IA propose les colonnes du tableau")
            try:
                prepa["schema"] = definir_schema(client, nom, objectif, mots)
            except Exception as exc:  # quota, réponse invalide : les colonnes seront choisies au lancement
                prepa["erreurs"].append(f"Colonnes non proposées : {exc}")
        statut.update(label="Étude préparée", state="complete", expanded=False)
    return prepa


ETATS_ACCES = {"accessible": ("Accessible", "ok"), "injoignable": ("Injoignable", "erreur")}


def badge_acces(etat: str) -> str:
    if etat in ETATS_ACCES:
        return badge(*ETATS_ACCES[etat])
    if etat.startswith("existe"):
        return badge("Protégé (" + etat.split("HTTP ")[-1].rstrip(")") + ")", "alerte")
    if etat == "non testé":
        return badge("Non testé", "gris")
    return badge("Lent à répondre", "alerte")


def page_verification() -> None:
    fil_etapes(2)
    titre("Vérifiez avant de lancer la collecte",
          "Sentinelle Radar a préparé l'étude à partir de votre objectif. Décochez ce qui ne convient pas, ajoutez ce qui manque.")
    if st.session_state.prepa is None:
        st.session_state.prepa = preparer()
    p = st.session_state.prepa
    for n in p["notes"]:
        st.info(n, icon=":material/lightbulb:")
    if not p["ia"]:
        st.warning("IA indisponible : aucun site ni colonne proposé. La collecte utilisera les sites fournis, et les "
                   "colonnes seront choisies au lancement si l'IA répond.", icon=":material/warning:")

    # --- Sites
    with st.container(key="card_sites"):
        coches = sum(st.session_state.get(f"site_{i}", s["coche"]) for i, s in enumerate(p["sites"]))
        n_f = sum(s["origine"] == "Fourni par vous" for s in p["sites"])
        a, b, c = st.columns([3, 1.6, 0.6], vertical_alignment="center")
        a.markdown(f'<div class="sr-h2">Sites à analyser <span style="font-weight:400;color:{DOUX}">· {coches} sur '
                   f'{len(p["sites"])} cochés</span></div><div class="sr-cap" style="margin:0">{n_f} site(s) fourni(s) par '
                   f'vous, {len(p["sites"]) - n_f} proposé(s) d\'après votre objectif.</div>', unsafe_allow_html=True)
        nouv = b.text_input("Ajouter un site", placeholder="https://www.exemple.ma", label_visibility="collapsed",
                            key="nouveau_site")
        if c.button("Ajouter", icon=":material/add:", key="ajouter_site") and nouv.strip():
            u = o.liste_urls(nouv)[0]
            p["sites"].append({"url": u, "domaine": o.nom_site(u), "origine": "Fourni par vous", "raison": "—",
                               "etat": "non testé", "coche": True})
            st.rerun()
        largeurs = [0.35, 1.6, 1.1, 3.4, 1.2]
        h = st.columns(largeurs)
        for col, t in zip(h, ["", "Site", "Origine", "Pourquoi ce site", "Test d'accès"]):
            col.markdown(f'<span class="sr-th">{t}</span>', unsafe_allow_html=True)
        if not p["sites"]:
            st.caption("Aucun site : la collecte cherchera elle-même les sites de départ (IA, GDELT, RSS).")
        for i, s in enumerate(p["sites"]):
            c = st.columns(largeurs, vertical_alignment="center")
            c[0].checkbox("Garder", value=s["coche"], key=f"site_{i}", label_visibility="collapsed")
            c[1].markdown(f"**{e(s['domaine'])}**")
            c[2].markdown(badge(s["origine"], "gris" if s["origine"].startswith("Fourni") else "bleu", False),
                          unsafe_allow_html=True)
            raison = s["raison"] + (" (source désactivée dans Sources)" if s.get("desactive") else "")
            c[3].markdown(f"<span style='font-size:.92rem'>{e(raison)}</span>", unsafe_allow_html=True)
            c[4].markdown(badge_acces(s["etat"]), unsafe_allow_html=True)

    # --- Presse
    with st.container(key="card_presse"):
        a, b = st.columns([2.2, 1], gap="large")
        a.markdown('<div class="sr-h2">Presse et flux RSS</div><div class="sr-cap">Recherche d\'articles avec ces mots-clés, '
                   'en français et en anglais.</div>' + " ".join(badge(m, "ok", False) for m in p["mots_presse"]),
                   unsafe_allow_html=True)
        n_art = len(p["articles"])
        a.caption(f"{n_art} article(s) récent(s) trouvé(s) qui citent ces mots-clés." if st.session_state.f_presse
                  else "Recherche de presse désactivée dans les options avancées.")
        flux = ", ".join(x for x in p["flux"] if x) or "aucun flux spécialisé proposé"
        b.markdown(f"**{len(p['flux'])} flux spécialisé(s) proposé(s)**  \n<span style='color:{DOUX}'>{e(flux)}</span>",
                   unsafe_allow_html=True)
        b.checkbox("Inclure la presse dans l'étude", value=bool(n_art), key="inclure_presse", disabled=not n_art)

    # --- Colonnes
    schema = p.get("schema") or {}
    with st.container(key="card_colonnes"):
        cols = schema.get("colonnes", [])
        n_c = sum(st.session_state.get(f"col_{i}", True) for i in range(len(cols)))
        md(f'<div class="sr-h2">Colonnes du tableau <span style="font-weight:400;color:{DOUX}">· {n_c} sur {len(cols)} '
           f'cochées</span></div><div class="sr-cap">Proposées par l\'IA d\'après votre objectif. Gardez seulement des '
           f'informations visibles sur les pages des sites, sinon la colonne restera vide. Les colonnes décochées sont '
           f'masquées dans les résultats.</div>')
        if not cols:
            st.caption("Les colonnes seront décidées par l'IA au lancement de la collecte.")
        else:
            largeurs = [0.35, 1.8, 2.6, 1]
            h = st.columns(largeurs)
            for col, t in zip(h, ["", "Nom de la colonne", "Ce qu'elle contient", "Type"]):
                col.markdown(f'<span class="sr-th">{t}</span>', unsafe_allow_html=True)
            types = {"texte": "Texte", "nombre": "Nombre", "date": "Date", "booleen": "Oui / non"}
            for i, colonne in enumerate(cols):
                c = st.columns(largeurs, vertical_alignment="center")
                c[0].checkbox("Garder", value=True, key=f"col_{i}", label_visibility="collapsed")
                c[1].text_input("Nom", value=colonne["nom"], key=f"colnom_{i}", label_visibility="collapsed")
                c[2].markdown(f"<span style='font-size:.92rem'>{e(colonne.get('description', ''))}</span>",
                              unsafe_allow_html=True)
                c[3].markdown(types.get(colonne["type"], colonne["type"]))

    # --- Sources complémentaires (YouTube, Wikipédia, bourse, bibliothèque) et options lues dans l'objectif
    with st.container(key="card_complements"):
        md('<div class="sr-h2">Sources complémentaires</div><div class="sr-cap">Recherchées après la collecte des '
           'sites, par leurs API.</div>')
        f = st.session_state
        lignes = [("smart_display", "YouTube", "oui" if f.f_youtube else "non"),
                  ("menu_book", "Wikipédia", "oui" if f.f_wikipedia else "non"),
                  ("candlestick_chart", "Données boursières",
                   ("oui" + (f" ({f.f_finance_noms})" if f.f_finance_noms.strip() else " (concurrents proposés par l'IA)"))
                   if f.f_finance else "non")]
        if f.f_mes_sources:
            biblio = bibliotheque()
            choisies = biblio.sources if TOUTES in f.f_mes_sources else biblio.lister(f.f_mes_sources)
            from sources.bibliotheque import selection
            lignes.append(("library_books", "Mes sources", selection(choisies).resume()
                           + (" — uniquement celles-ci" if p.get("uniquement") else "")))
        h = '<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:14px">'
        for ic, nom, val in lignes:
            h += f'<div style="display:flex;gap:10px"><span class="sr-tuile" style="width:36px;height:36px">{mi(ic, 19)}' \
                 f'</span><div><b>{nom}</b><div class="sr-cap" style="margin:0">{e(val)}</div></div></div>'
        md(h + "</div>")
        lu = consigne_resume(p["objectif"])
        if lu:
            st.caption(f"Lu dans votre objectif : {lu}. Les cases que vous avez changées l'emportent.")

    if p["erreurs"]:
        with st.expander(f"Détails techniques ({len(p['erreurs'])} remarque(s))"):
            for x in p["erreurs"]:
                st.caption(x)

    sites = [s for i, s in enumerate(p["sites"]) if st.session_state.get(f"site_{i}", s["coche"])]
    presse = st.session_state.get("inclure_presse", False) and p["articles"]
    mn, mx = estimation(len(sites) or 5, st.session_state.f_pages, bool(presse), len(p["articles"]))
    a, b, c = st.columns([1.2, 3.6, 1.4], vertical_alignment="center")
    a.button("Modifier l'étude", on_click=aller, args=("nouvelle",), key="modifier_etude")
    b.markdown(f"<div style='text-align:right;color:#374151'>{len(sites) or 'Sites trouvés automatiquement'}"
               f"{' site(s)' if sites else ''} · {'presse incluse' if presse else 'sans presse'} · "
               f"{n_c if cols else 'colonnes au lancement'}{' colonnes' if cols else ''} · environ {mn}-{mx} minutes</div>",
               unsafe_allow_html=True)
    if c.button("Lancer la collecte", icon=":material/arrow_forward:", icon_position="right", type="primary",
                width="stretch"):
        lancer(p, sites, bool(presse))


def lancer(p: dict, sites: list[dict], presse: bool) -> None:
    nom = st.session_state.f_nom.strip() or (p["objectif"][:60] if p["objectif"] else "Étude")
    urls = [s["url"] for s in sites] + ([a["url"] for a in p["articles"]] if presse else [])
    o.JOURNAUX.mkdir(parents=True, exist_ok=True)
    ident = datetime.now().strftime("%Y%m%d-%H%M%S")
    journal = o.JOURNAUX / f"collecte-{ident}.log"
    cmd = [sys.executable, "-u", "-m", "radar.main",
           *o.commande_collecte(st.session_state, nom, p, urls, BIBLIOTHEQUE, TOUTES)]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    fichier = open(journal, "w", encoding="utf-8")
    processus()[ident] = subprocess.Popen(cmd, cwd=o.DOSSIER, env=env, stdout=fichier, stderr=subprocess.STDOUT)

    # préférences de l'étude (résultats demandés, alerte, colonnes masquées, origine des sources)
    schema = p.get("schema") or {}
    masquees = [c["nom"] for i, c in enumerate(schema.get("colonnes", [])) if not st.session_state.get(f"col_{i}", True)]
    renommage = {c["nom"]: st.session_state.get(f"colnom_{i}", c["nom"]).strip()
                 for i, c in enumerate(schema.get("colonnes", []))
                 if st.session_state.get(f"colnom_{i}", c["nom"]).strip() not in ("", c["nom"])}
    origines = {s["domaine"]: ("Fourni" if s["origine"].startswith("Fourni") else "Proposé") for s in sites}
    o.maj_meta_etude(nom, resultats={k: bool(st.session_state[f"f_{k}"]) for k, *_ in CHOIX},
                     seuil=st.session_state.f_seuil if st.session_state.f_alerte_prix else 1000,
                     alerte_acteur=st.session_state.f_alerte_acteur, masquees=masquees, renommage=renommage,
                     origines={**o.meta_etude(nom).get("origines", {}), **origines},
                     articles=[a["url"] for a in p["articles"]] if presse else [])
    reg = o.lire_registre()
    reg.setdefault("collectes", []).append({"id": ident, "nom": nom, "journal": str(journal),
                                            "debut": datetime.now().isoformat(timespec="seconds")})
    o.ecrire_registre(reg)
    st.session_state.collecte = {"id": ident, "nom": nom, "journal": str(journal), "debut": datetime.now(),
                                 "sites": [s["url"] for s in sites], "articles": len(p["articles"]) if presse else 0,
                                 "max_pages": st.session_state.f_pages, "origines": origines}
    st.session_state.prepa = None
    aller("collecte", etude=nom)
    st.rerun()


# --------------------------------------------------------------------------- #
# Écran : collecte en cours
# --------------------------------------------------------------------------- #
def page_collecte() -> None:
    c = st.session_state.collecte
    if not c:
        titre("Aucune collecte en cours")
        st.button("Retour aux études", on_click=aller, args=("etudes",))
        return
    suivi_collecte()


@st.fragment(run_every=2)
def suivi_collecte() -> None:
    c = st.session_state.collecte
    proc = processus().get(c["id"])
    try:
        texte = Path(c["journal"]).read_text(encoding="utf-8", errors="replace")
    except OSError:
        texte = ""
    etat = o.suivre_journal(texte, c["sites"], c["max_pages"])
    code = proc.poll() if proc else (0 if etat["termine"] else None)
    en_cours = code is None
    if etat["session_id"]:
        reg = o.lire_registre()
        for x in reg.get("collectes", []):
            if x["id"] == c["id"] and x.get("session_id") != etat["session_id"]:
                x["session_id"] = etat["session_id"]
                o.ecrire_registre(reg)

    if not en_cours and code == 0:
        st.cache_data.clear()  # la nouvelle étude doit apparaître tout de suite (liste et page de l'étude)
        aller("etude", etude=c["nom"], collecte_vue=None)
        st.rerun(scope="app")

    total = max(1, len(etat["sites"]) * c["max_pages"])
    ecoule = (datetime.now() - c["debut"]).total_seconds()
    if en_cours:
        pill = badge(f"En cours · démarrée à {c['debut']:%H:%M}", "encours")
        if etat["visitees"]:
            reste = ecoule / etat["visitees"] * max(0, total - etat["visitees"]) / 60
            sous = f"Environ {max(1, round(reste))} minute(s) restante(s). Vous pouvez quitter cette page, la collecte continue."
        else:
            sous = "Démarrage du navigateur de collecte… Vous pouvez quitter cette page, la collecte continue."
    else:
        pill = badge("Arrêtée" if code in (-15, 1, 15) and "arret" in c else "Échec", "erreur")
        sous = o.message_erreur(texte)
    a, b = st.columns([3, 1.2], vertical_alignment="bottom")
    a.markdown(pill, unsafe_allow_html=True)
    with a:
        titre(c["nom"], sous)
        if etat["consigne"]:
            st.caption(f"Options retenues : {etat['consigne']}")
    if en_cours:
        # contenu fixe : le fragment se rafraîchit toutes les 2 s sans relancer l'animation
        b.markdown(f'<div class="sr-radar"><span>Collecte en cours</span><div class="disque">{logo(44)}</div></div>',
                   unsafe_allow_html=True)
        if b.button("Arrêter la collecte", key="danger_arreter", width="stretch"):
            proc.terminate()
            c["arret"] = True
            st.rerun()
    else:
        b.button("Retour aux études", on_click=aller, args=("etudes",), width="stretch", key="retour_echec")

    # étapes
    phase = etat["phase"] if en_cours else (4 if code == 0 else etat["phase"])
    h = '<div class="sr-card" style="margin-bottom:22px"><div class="sr-etapes">'
    details = [f"{len(etat['sites'])} site(s)" + (f", {c['articles']} article(s)" if c["articles"] else ""),
               f"{etat['visitees']} page(s) sur {total}", "Pertinence, nettoyage",
               f"{etat['ia_faites']} page(s) sur {etat['ia_total']}" if etat["ia_total"] else "Colonnes et lignes",
               "Sentiment, passages (RAG)"]
    for i, (_, nom, _) in enumerate(o.PHASES):
        if i < phase:
            part, cl, ic = 1, "fait", mi("check", 18)
        elif i == phase and en_cours:
            part = etat["visitees"] / total if i == 1 else (etat["ia_faites"] / etat["ia_total"] if i == 3 and etat["ia_total"] else .35)
            cl, ic = "actif", mi("radio_button_checked", 16)
        else:
            part, cl, ic = 0, "", ""
        h += f'<div class="e {cl}">{barre(part)}<div class="t">{ic}{nom}</div><div class="d">{e(details[i])}</div></div>'
    md(h + "</div></div>")
    kpis([("Pages visitées", f"{etat['visitees']} <small>/ {total}</small>", ""),
          ("Pages retenues", etat["retenues"] or "—", "envoyées à l'IA"),
          ("Pages bloquées", etat["bloquees"], ""),
          ("Articles de presse", c["articles"], "inclus dans la collecte")])
    g, d = st.columns([2.05, 1], gap="medium")
    with g:
        n_f = sum(v == "Fourni" for v in c["origines"].values())
        h = (f'<div class="sr-wrap"><div class="tete"><span class="sr-h2">Sites analysés</span><span class="sr-cap" '
             f'style="margin:0">{n_f} fourni(s), {len(c["origines"]) - n_f} proposé(s) et validé(s)</span></div>'
             '<table class="sr-table"><tr><th>Site</th><th>Origine</th><th style="width:38%">Progression</th><th></th>'
             '<th>État</th></tr>')
        for dom, s in etat["sites"].items():
            part = s["pages"] / max(1, c["max_pages"])
            fini = s["etat"] == "Terminé" or (not en_cours and code == 0)
            ton = ACCENT if fini else (BLEU if s["etat"] == "En cours" else DOUX)
            h += (f'<tr><td><b>{e(dom)}</b></td><td>{e(c["origines"].get(dom, "Trouvé"))}</td>'
                  f'<td>{barre(1 if fini else part, "" if fini else "bleu")}</td><td class="num">{s["pages"]} / '
                  f'{c["max_pages"]}</td><td style="color:{ton};font-weight:600">{"Terminé" if fini else s["etat"]}</td></tr>')
        md(h + "</table></div>")
    with d:
        h = '<div class="sr-wrap"><div class="tete"><span class="sr-h2">Activité</span></div><div style="padding:8px 20px 14px 20px">'
        for heure, t in etat["activite"] or [("", "En attente des premières pages…")]:
            h += f'<div style="display:flex;gap:16px;padding:8px 0"><span style="color:{DOUX};width:44px">{e(heure)}</span>' \
                 f'<span>{e(t)}</span></div>'
        md(h + "</div></div>")
    with st.expander("Journal technique"):
        st.code("\n".join(texte.splitlines()[-30:]) or "(vide)", language="log")


# --------------------------------------------------------------------------- #
# Écran : une étude (Synthèse, Données, Graphiques, Sources, Qualité)
# --------------------------------------------------------------------------- #
def bars_html(serie: pd.Series, fmt=o.nombre, gris_index: str | None = None) -> str:
    if serie.empty:
        return f'<div class="sr-cap">Pas assez de données.</div>'
    mx = serie.max() or 1
    h = '<div class="sr-bars">'
    for k, v in serie.items():
        cl = "gris" if k == gris_index else ""
        h += f'<span>{e(k)}</span><div><div class="b {cl}" style="width:{v / mx * 100:.0f}%"></div></div>' \
             f'<span class="v">{fmt(v)}</span>'
    return h + "</div>"


def page_etude() -> None:
    nom = st.session_state.etude
    et = ETUDES[ETUDES.nom == nom] if not ETUDES.empty else ETUDES
    if et.empty:
        if BASE_OCCUPEE:
            st.info("La base est occupée par une collecte : réessayez dans un instant.", icon=":material/hourglass_top:")
        else:
            st.warning("Étude introuvable.")
        st.button("Retour aux études", on_click=aller, args=("etudes",))
        return
    et = et.iloc[0]
    sid = st.session_state.collecte_vue or int(et.session_id)
    cour = collecte(sid)
    if cour is None:
        st.info("Les résultats ne sont pas encore lisibles (collecte en cours d'écriture).", icon=":material/hourglass_top:")
        return
    prec_id = et.precedente if sid == int(et.session_id) else None
    prec = collecte(prec_id)
    meta = o.meta_etude(nom)
    s, schema, pages, donnees = cour["s"], cour["schema"], cour["pages"], cour["donnees"]
    pbs = o.problemes_qualite(cour, journal_de(int(sid)), meta.get("masquees", []))
    vue = masquer(donnees, meta)
    articles = set(meta.get("articles", []))
    n_art = int(pages.url_source.isin(articles).sum()) if not pages.empty else 0
    ok = pages[~pages.bloque & pages.erreur.isna()] if not pages.empty else pages

    # en-tête
    if pd.isna(s.date_fin):
        pill = badge("En cours", "encours")
    elif pbs:
        pill = badge(f"Terminée avec {len(pbs)} problème(s) · {o.jour(s.date_fin)}",
                     "erreur" if any(p["gravite"] == "erreur" for p in pbs) else "alerte")
    else:
        pill = badge(f"Terminée · {o.jour(s.date_fin)}", "ok")
    a, b = st.columns([1.1, 2], vertical_alignment="bottom")
    with a:
        md(pill)
        sous = f"{pages.domaine.nunique() if not pages.empty else 0} site(s) · {len(pages)} pages visitées · " \
               f"{len(donnees)} lignes extraites" + (f" · {n_art} articles de presse" if n_art else "")
        titre(nom, sous)
        if sid != int(et.session_id):
            st.caption(f"Collecte #{sid} du {o.jour(s.date_debut)} (ancienne collecte)")
    with b:
        c = st.columns([0.95, 1.55, 1.25, 1.95], vertical_alignment="center", gap="small")
        c[0].button("Relancer", icon=":material/refresh:", width="stretch",
                    on_click=lambda: ouvrir_nouvelle(**prefill_depuis(nom)))
        c[1].link_button("Ouvrir dans Superset", SUPERSET_URL, icon=":material/bar_chart:", width="stretch")
        c[2].download_button("Exporter CSV", vue.to_csv(index=False, sep=";").encode("utf-8-sig"),
                             f"{o.sans_accents(nom).replace(' ', '_')}.csv", "text/csv", icon=":material/download:",
                             width="stretch", disabled=vue.empty)
        points = o.constats({**cour, "donnees": masquer(donnees, meta)})
        try:
            pdf = o.rapport_pdf({**cour, "donnees": vue}, points, COULEURS_PDF)
            c[3].download_button("Télécharger le rapport PDF", pdf, f"{o.sans_accents(nom).replace(' ', '_')}.pdf",
                                 "application/pdf", icon=":material/picture_as_pdf:", type="primary", width="stretch")
        except Exception as exc:  # le PDF ne doit jamais bloquer l'affichage
            c[3].caption(f"PDF indisponible : {exc}")

    zone_demandes(int(sid), nom, s)

    onglets = st.tabs(["Synthèse", f"Données ({len(vue)})", "Graphiques", f"Sources ({pages.domaine.nunique() if not pages.empty else 0})",
                       f"Qualité ({len(pbs)})" if pbs else "Qualité"])
    with onglets[0]:
        synthese(cour, prec, meta, vue, points, pbs)
    with onglets[1]:
        onglet_donnees(vue, donnees, meta, schema)
    with onglets[2]:
        onglet_graphiques(cour, vue)
    with onglets[3]:
        onglet_sources(cour, meta)
    with onglets[4]:
        onglet_qualite(cour, meta, pbs, nom)


# --------------------------------------------------------------------------- #
# Demandes en langage naturel : « Que voulez-vous savoir ou voir ? »
# --------------------------------------------------------------------------- #
TYPES_DEMANDE = {"tableau": ("Tableau de bord", "bar_chart"), "question": ("Question", "help"),
                 "synthese": ("Synthèse", "notes"), "etude": ("Nouvelle étude", "travel_explore"),
                 "erreur": ("Impossible", "error")}


def exemples_demandes(s) -> list[str]:
    sites = sorted({o.nom_site(u) for u in (s.urls if s.urls is not None else [])})
    concurrent = sites[0].split(".")[0].capitalize() if sites else "le premier concurrent"
    return ["Prix moyen par site et répartition par marque", "Quel concurrent est le moins cher ?",
            f"Résume la position de {concurrent}", "Fais une analyse SWOT"]


def traiter_demande(texte: str, sid: int) -> dict:
    """Classe la demande puis la traite avec l'IA, sur les données de la collecte sid (jamais de SQL écrit par l'IA)."""
    from tableaux import SourceDuckDB, catalogue_etude, client_pour_demandes, generer, plan_par_defaut
    from tableaux.reponses import classer_sans_ia
    entree = {"texte": texte, "heure": datetime.now(), "type": None}
    client = client_pour_demandes()
    if client is None:
        type_ = classer_sans_ia(texte)
        entree["type"] = type_
        if type_ != "tableau" and type_ != "etude":
            entree.update(type="erreur", message="Aucune IA disponible : aucune clé Gemini n'est configurée. "
                                                 "Sans IA, seuls les tableaux de bord par défaut sont possibles.")
            return entree
    else:
        from radar.ia.tableaux import classer_demande
        type_ = classer_demande(client, texte, True)
        entree["type"] = type_
    if type_ == "etude":
        return entree
    with SourceDuckDB(o.DB) as source:
        if type_ == "tableau":
            catalogue = catalogue_etude(source, sid)
            if client is None:
                plan = plan_par_defaut(catalogue)
                entree["message"] = "Aucune IA disponible : voici la vue d'ensemble par défaut de l'étude."
            else:
                from radar.ia.tableaux import planifier_tableau
                plan = planifier_tableau(client, texte, catalogue)
            entree["tdb"] = generer(plan, source, sid)
        elif type_ == "question":
            from radar.ia.tableaux import repondre_question
            entree["rep"] = repondre_question(client, texte, catalogue_etude(source, sid), source)
        else:
            from radar.ia.tableaux import rediger_synthese
            from tableaux.faits import rassembler
            faits = rassembler(source, sid, demande=texte)
            entree["faits"], entree["syn"] = faits, rediger_synthese(client, texte, faits)
    return entree


def message_demande(exc: Exception) -> str:
    t = str(exc).lower()
    if "lock" in t:
        return "Une collecte écrit en ce moment dans la base : réessayez quand elle sera terminée."
    if "429" in t or "quota" in t or "resource_exhausted" in t:
        return "Le quota gratuit de Gemini est atteint. Réessayez dans quelques minutes."
    if "api key" in t or "api_key" in t or "401" in t or "403" in t:
        return "La clé Gemini est refusée. Contactez l'administrateur de l'application."
    if "timeout" in t or "timed out" in t:
        return "L'IA a mis trop de temps à répondre. Réessayez, ou reformulez la demande plus simplement."
    return f"La demande n'a pas pu être traitée : {exc}"


def zone_demandes(sid: int, nom: str, s) -> None:
    from tableaux.figures import afficher, afficher_reponse, afficher_synthese, en_html
    historique = st.session_state.demandes.setdefault(sid, [])
    with st.container(key="card_demande"):
        md(f'<div class="sr-h2">{mi("auto_awesome", 20, ACCENT)} Que voulez-vous savoir ou voir ?</div>'
           '<div class="sr-cap">Un tableau de bord, une question, une synthèse ou une nouvelle étude : l\'IA répond '
           'à partir des données collectées pour cette étude, sans rien inventer.</div>')
        with st.form(key=f"form_demande_{sid}", clear_on_submit=True, border=False):
            a, b = st.columns([6, 1.1], vertical_alignment="bottom")
            texte = a.text_input("Votre demande", label_visibility="collapsed",
                                 placeholder="ex : Prix moyen par marque et sentiment des avis · Quel concurrent est le "
                                             "moins cher ? · Fais une analyse SWOT")
            envoyer = b.form_submit_button("Demander", icon=":material/send:", type="primary", width="stretch")
        exemples = exemples_demandes(s)
        choix = st.pills("Exemples", exemples, key=f"exemples_{sid}_{len(historique)}", label_visibility="collapsed")
        demande = (texte or "").strip() if envoyer else (choix or "")
        if demande:
            with st.spinner("L'IA prépare la réponse…"):
                try:
                    historique.append(traiter_demande(demande, sid))
                except Exception as exc:  # quota, réseau, base occupée : un message clair, l'application continue
                    historique.append({"texte": demande, "heure": datetime.now(), "type": "erreur",
                                       "message": message_demande(exc)})
            st.rerun()

    if not historique:
        return
    a, b = st.columns([5, 1], vertical_alignment="center")
    a.markdown(f'<div class="sr-cap" style="margin:6px 0 0 0">{len(historique)} demande(s) pendant cette session · '
               'la plus récente en premier</div>', unsafe_allow_html=True)
    b.button("Effacer", icon=":material/delete_sweep:", key=f"effacer_demandes_{sid}", width="stretch",
             on_click=lambda: st.session_state.demandes.update({sid: []}))
    for i, d in reversed(list(enumerate(historique))):
        lib, ic = TYPES_DEMANDE.get(d["type"], ("Demande", "chat"))
        ton = "erreur" if d["type"] == "erreur" else ("bleu" if d["type"] == "etude" else "ok")
        with st.container(key=f"card_rep_{sid}_{i}"):
            md(f'<div style="display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:6px">'
               f'<div style="display:flex;gap:10px;align-items:center"><span class="sr-tuile" style="width:34px;height:34px">'
               f'{mi(ic, 18)}</span><b style="font-size:1.02rem">« {e(d["texte"])} »</b></div>'
               f'<div style="white-space:nowrap">{badge(lib, ton, False)} <span class="sr-cap">{d["heure"]:%H:%M}</span></div></div>')
            if d.get("message"):
                (st.error if d["type"] == "erreur" else st.info)(d["message"])
            if d["type"] == "tableau" and d.get("tdb") is not None:
                afficher(d["tdb"], st)
                st.download_button("Télécharger le tableau de bord (HTML)", en_html(d["tdb"]).encode("utf-8"),
                                   f"tableau_de_bord_{sid}_{i + 1}.html", "text/html", icon=":material/download:",
                                   key=f"dl_tdb_{sid}_{i}")
            elif d["type"] == "question" and d.get("rep"):
                afficher_reponse(d["rep"], st)
            elif d["type"] == "synthese" and d.get("syn"):
                afficher_synthese(d["syn"], d["faits"], st)
                texte_md = f"# {d['syn'].get('titre') or 'Synthèse'}\n\n{d['syn'].get('texte', '')}\n"
                st.download_button("Télécharger la synthèse (Markdown)", texte_md.encode("utf-8"),
                                   f"synthese_{sid}_{i + 1}.md", "text/markdown", icon=":material/download:",
                                   key=f"dl_syn_{sid}_{i}")
            elif d["type"] == "etude":
                st.markdown("Cette demande correspond à une **nouvelle collecte**. Le formulaire est prérempli avec votre "
                            "texte : les options écrites dedans (bourse, vidéos, période…) sont lues automatiquement.")
                st.button("Préparer cette nouvelle étude", icon=":material/arrow_forward:", type="primary",
                          key=f"etude_{sid}_{i}", on_click=lambda t=d["texte"]: ouvrir_nouvelle(f_objectif=t))


def synthese(cour, prec, meta, vue, points, pbs) -> None:
    s, schema, pages, donnees = cour["s"], cour["schema"], cour["pages"], cour["donnees"]
    col = o.colonne_prix(donnees, schema)
    dev = o.devise(donnees)
    g, d = st.columns([2.45, 1], gap="medium")
    with g.container(key="card_retenir"):
        a, b = st.columns([3, 1.3])
        a.markdown('<div class="sr-h2">Ce qu\'il faut retenir</div>', unsafe_allow_html=True)
        b.markdown(f'<div style="text-align:right">{badge("Calculé sur les données", "gris", False)}</div>',
                   unsafe_allow_html=True)
        if points:
            st.markdown("\n".join(f"- {p}" for p in points))
        else:
            st.caption("Pas encore de constat : aucune donnée extraite. Voir l'onglet Qualité.")
        if meta.get("resultats", {}).get("synthese"):
            st.caption("Pour une synthèse rédigée par l'IA, écrivez « Fais une synthèse » dans la zone de demande "
                       "ci-dessus.")
    with d:
        moy = pd.to_numeric(donnees[col], errors="coerce").mean() if col else None
        entite = schema.get("entite", "élément")
        pluriel = entite if entite.endswith(("s", "x")) else entite + "s"
        lib_moy = f"{col.replace('_', ' ').capitalize()} moyen" if col else "Valeur moyenne"
        md(f"""<div style="display:grid;grid-template-columns:1fr 1fr;gap:14px">
            <div class="sr-kpi"><div class="l">{e(lib_moy)}</div>
            <div class="v" style="font-size:1.6rem">{o.nombre(moy)} <small>{e(dev)}</small></div></div>
            <div class="sr-kpi"><div class="l">{e(pluriel.capitalize())} suivi(e)s</div>
            <div class="v" style="font-size:1.6rem">{len(donnees)}</div></div>
            <div class="sr-kpi"><div class="l">Concurrents analysés</div><div class="v" style="font-size:1.6rem">
            {pages.domaine.nunique() if not pages.empty else 0}</div></div>
            <div class="sr-kpi"><div class="l">Lignes complètes</div><div class="v" style="font-size:1.6rem">
            {o.lignes_completes(vue, {'colonnes': [c for c in schema.get('colonnes', []) if c['nom'] in vue]}) * 100:.0f} %</div></div>
            </div>""")
    st.write("")
    c1, c2, c3 = st.columns(3, gap="medium")
    with c1.container(key="card_prix_site"):
        moy_site = o.moyenne_par_site(donnees, col).sort_values(ascending=False) if col else pd.Series(dtype=float)
        md(f'<div class="sr-h2">{e(col.replace("_", " ").capitalize() + " moyen" if col else "Moyenne")} par site</div>'
           f'<div class="sr-cap">{e(dev or "Moyenne des lignes extraites")}</div>' + bars_html(moy_site))
    with c2.container(key="card_voix"):
        sites = sorted(pages.domaine.dropna().unique()) if not pages.empty else []
        voix = o.part_de_voix(pages, sites)
        if len(voix):
            pct = voix / voix.sum() * 100
            md('<div class="sr-h2">Part de voix</div><div class="sr-cap">Mentions de chaque concurrent dans les pages '
               'collectées</div>' + bars_html(pct, lambda v: f"{v:.0f} %"))
        else:
            part = donnees.domaine.value_counts(normalize=True) * 100 if not donnees.empty else pd.Series(dtype=float)
            md('<div class="sr-h2">Part de présence</div><div class="sr-cap">Part des lignes extraites par site</div>'
               + bars_html(part, lambda v: f"{v:.0f} %"))
    with c3.container(key="card_ton"):
        sent = cour.get("sentiment", pd.DataFrame())
        total = int(sent.n.sum()) if not sent.empty else 0
        if total:
            parts = {k: int(sent[sent.sentiment == k].n.sum()) / total for k in ("positif", "neutre", "negatif")}
            coul = {"positif": ACCENT, "neutre": "#9CA3AF", "negatif": ROUGE}
            barre_ton = "".join(f'<div style="flex:{v};background:{coul[k]}"></div>' for k, v in parts.items() if v)
            legende = "".join(f'<span style="display:inline-flex;align-items:center;gap:6px;margin-right:14px">'
                              f'<span style="width:10px;height:10px;border-radius:3px;background:{coul[k]}"></span>'
                              f'{"Négatif" if k == "negatif" else k.capitalize()} {v * 100:.0f} %</span>'
                              for k, v in parts.items())
            md(f'<div class="sr-h2">Ton des textes</div><div class="sr-cap">{total} texte(s) analysé(s) : pages, '
               f'articles, commentaires</div><div style="display:flex;height:22px;border-radius:6px;overflow:hidden;'
               f'margin:6px 0 14px 0">{barre_ton}</div><div style="font-size:.88rem">{legende}</div>')
        else:
            md('<div class="sr-h2">Ton des textes</div><div class="sr-cap">Analyse de sentiment</div>'
               '<div style="display:flex;height:22px;border-radius:6px;overflow:hidden;margin:6px 0 14px 0">'
               '<div style="flex:1;background:#E5E7EB"></div></div><div class="sr-cap" style="font-size:.9rem">Aucun '
               'texte analysé pour cette collecte (collecte ancienne, ou textes trop courts).</div>')

    # évolution
    st.write("")
    with st.container(key="card_evolution"):
        seuil = float(meta.get("seuil", 5))
        a, b = st.columns([4, 1], vertical_alignment="center")
        a.markdown('<div class="sr-h2">Évolution depuis la collecte précédente</div>', unsafe_allow_html=True)
        with b.popover("Modifier l'alerte", width="stretch"):
            nv = st.number_input("Alerte si le prix baisse de plus de (%)", 1, 50, int(min(seuil, 50)))
            if st.button("Enregistrer", key="enr_seuil"):
                o.maj_meta_etude(st.session_state.etude, seuil=nv)
                st.rerun()
        evo = o.evolution(prec, cour, seuil)
        if prec is None:
            st.caption("Relancez l'étude pour comparer cette collecte à la suivante : évolution des prix et "
                       "nouveaux acteurs.")
        elif evo.empty:
            st.caption("Pas de prix comparable entre les deux collectes.")
        else:
            st.caption(f"{col or 'Valeur'} moyen · collecte du {pd.Timestamp(prec['s'].date_debut):%d/%m} comparée à "
                       f"celle du {pd.Timestamp(s.date_debut):%d/%m} · seuil d'alerte : baisse de plus de {seuil:.0f} %")
            h = (f'<table class="sr-table"><tr><th>Site</th><th class="num">{pd.Timestamp(prec["s"].date_debut):%d/%m}</th>'
                 f'<th class="num">{pd.Timestamp(s.date_debut):%d/%m}</th><th>Écart</th></tr>')
            for r in evo.itertuples():
                coul = ACCENT if r.ecart < 0 else (ORANGE if r.ecart > 0 else TEXTE)
                ec = f"{r.ecart:+.1f} %".replace(".", ",")
                cell = badge(f"{ec} · alerte", "erreur", False) if r.alerte else f'<span style="color:{coul};font-weight:600">{ec}</span>'
                h += f'<tr><td>{e(r.site)}</td><td class="num" style="color:{DOUX}">{o.nombre(r.avant)}</td>' \
                     f'<td class="num"><b>{o.nombre(r.apres)}</b></td><td>{cell}</td></tr>'
            md(h + "</table>")
        nouveaux = o.nouveaux_acteurs(prec, cour)
        if nouveaux:
            st.markdown(badge("Nouvel acteur", "alerte") + " " + ", ".join(nouveaux), unsafe_allow_html=True)

    # aperçu des données
    st.write("")
    if not vue.empty:
        cols = [c for c in vue.columns if c not in ("domaine", "url_source")][:4]
        h = (f'<div class="sr-wrap"><div class="tete"><span class="sr-h2">Aperçu des données</span>'
             f'<span class="sr-cap" style="margin:0">{len(vue)} lignes : voir l\'onglet Données</span></div>'
             '<table class="sr-table"><tr>' + "".join(f"<th>{e(c)}</th>" for c in cols[:1]) + "<th>Site</th>"
             + "".join(f"<th>{e(c)}</th>" for c in cols[1:]) + "<th>Source</th></tr>")
        for _, r in vue.head(5).iterrows():
            val = lambda c: "—" if pd.isna(r[c]) or str(r[c]).strip() in ("", "None") else e(r[c])
            h += "<tr>" + "".join(f"<td>{val(c)}</td>" for c in cols[:1]) + f"<td>{e(r.domaine)}</td>" \
                 + "".join(f"<td>{val(c)}</td>" for c in cols[1:]) \
                 + f'<td><a href="{e(r.url_source)}" target="_blank">Voir la page</a></td></tr>'
        h += "</table>"
        rem = o.remplissage(vue, {"colonnes": [{"nom": c} for c in cols]})
        manque = rem[rem.part < 1]
        if not manque.empty:
            r = manque.sort_values("part").iloc[0]
            n = round((1 - r.part) * len(vue))
            h += f'<div class="sr-bandeau">{mi("warning", 18)} {n} ligne(s) sans « {e(r.colonne)} » : l\'information ' \
                 f'n\'apparaît pas sur certaines pages. Voir l\'onglet Qualité.</div>'
        md(h + "</div>")


def onglet_donnees(vue, donnees, meta, schema) -> None:
    if donnees.empty:
        st.info("Aucune ligne extraite pour cette collecte. Voir l'onglet Qualité.", icon=":material/info:")
        return
    a, b = st.columns([3, 1.2], vertical_alignment="bottom")
    sites = sorted(donnees.domaine.unique())
    choix = a.multiselect("Concurrents", sites, default=sites, key="f_donnees_sites")
    tout = b.toggle("Afficher les colonnes masquées", key="toutes_cols", disabled=not meta.get("masquees"))
    df = masquer(donnees, meta, tout)
    df = df[df.domaine.isin(choix)]
    st.dataframe(df, width="stretch", hide_index=True, height=520,
                 column_config={"url_source": st.column_config.LinkColumn("source", display_text="Voir la page"),
                                "domaine": st.column_config.TextColumn("site")})
    st.caption(f"1 ligne = 1 {schema.get('entite', 'élément')} · critères : {schema.get('criteres', '')}")


def onglet_graphiques(cour, vue) -> None:
    pages, schema = cour["pages"], cour["schema"]
    if vue.empty and pages.empty:
        st.info("Pas de données pour cette collecte.")
        return
    nombres = [c for c in o.colonnes_nombres(vue, schema) if c in vue]
    couleur = alt.Color("domaine:N", title="Site", scale=alt.Scale(range=PALETTE))
    for col in nombres[:3]:
        df = vue.assign(_v=pd.to_numeric(vue[col], errors="coerce")).dropna(subset=["_v"])
        g, d = st.columns(2, gap="medium")
        with g.container(key=f"card_g1_{col}"):
            md(f'<div class="sr-h2">Distribution de {e(col)}</div>')
            st.altair_chart(alt.Chart(df).mark_bar(color=ACCENT, cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
                alt.X("_v:Q", bin=alt.Bin(maxbins=15), title=col), alt.Y("count()", title="Lignes")).properties(height=260),
                width="stretch")
        with d.container(key=f"card_g2_{col}"):
            md(f'<div class="sr-h2">{e(col)} par site</div>')
            st.altair_chart(alt.Chart(df).mark_boxplot(size=26, color=ACCENT).encode(
                alt.X("domaine:N", title=None), alt.Y("_v:Q", title=col), couleur).properties(height=260), width="stretch")
    if not pages.empty:
        ok = pages[~pages.bloque & pages.erreur.isna()]
        presence = ok.assign(mot=ok.mots_cles_trouves.apply(lambda m: list(m) if m is not None else [])).explode("mot") \
            .dropna(subset=["mot"])
        if not presence.empty:
            carte = presence.groupby(["domaine", "mot"]).size().reset_index(name="pages")
            with st.container(key="card_presence"):
                md('<div class="sr-h2">Présence des mots-clés par site</div><div class="sr-cap">Nombre de pages de chaque '
                   'site où le mot-clé apparaît</div>')
                base = alt.Chart(carte)
                rect = base.mark_rect(cornerRadius=4).encode(
                    alt.X("mot:N", title=None, axis=alt.Axis(labelAngle=0, orient="top")), alt.Y("domaine:N", title=None),
                    alt.Color("pages:Q", scale=alt.Scale(range=[ACCENT_CLAIR, ACCENT]), legend=None),
                    tooltip=["domaine", "mot", "pages"])
                txt = base.mark_text(fontWeight="bold").encode(alt.X("mot:N"), alt.Y("domaine:N"), text="pages:Q",
                                                               color=alt.value(TEXTE))
                st.altair_chart((rect + txt).properties(height=60 * carte.domaine.nunique() + 40), width="stretch")


def onglet_sources(cour, meta) -> None:
    pages = cour["pages"]
    if pages.empty:
        st.info("Aucune page visitée.")
        return
    articles = set(meta.get("articles", []))
    synth = pages.groupby("domaine").agg(pages=("id", "count"), bloquees=("bloque", "sum"),
                                         pertinence=("score", "mean")).reset_index()
    lignes = cour["donnees"].domaine.value_counts() if not cour["donnees"].empty else pd.Series(dtype=int)
    presse = {o.nom_site(u) for u in articles}
    h = ('<div class="sr-wrap"><table class="sr-table"><tr><th>Site</th><th>Type</th><th>Origine</th><th class="num">Pages'
         '</th><th class="num">Bloquées</th><th class="num">Lignes</th><th style="width:22%">Pertinence moyenne</th>'
         '<th>État</th></tr>')
    for r in synth.itertuples():
        typ = "Presse" if r.domaine in presse else "Site"
        orig = meta.get("origines", {}).get(r.domaine, "Registre" if typ == "Presse" else "Fourni")
        etat = badge("Protégé", "alerte") if r.bloquees == r.pages else badge("Accessible", "ok")
        h += (f'<tr><td><b>{e(r.domaine)}</b></td><td>{typ}</td><td>{badge(orig, "bleu" if orig == "Proposé" else "gris", False)}'
              f'</td><td class="num">{r.pages}</td><td class="num">{int(r.bloquees)}</td><td class="num">'
              f'{int(lignes.get(r.domaine, 0))}</td><td>{barre(r.pertinence / 100)}</td><td>{etat}</td></tr>')
    md(h + "</table></div>")
    with st.expander("Toutes les pages visitées"):
        st.dataframe(pages[["domaine", "score", "titre", "statut_http", "url_source"]], width="stretch", hide_index=True,
                     column_config={"url_source": st.column_config.LinkColumn("url"),
                                    "score": st.column_config.ProgressColumn("pertinence", min_value=0, max_value=100,
                                                                             format="%.0f")})


def onglet_qualite(cour, meta, pbs, nom) -> None:
    if pbs:
        md('<div class="sr-h2" style="margin:6px 0 10px 0">À corriger</div>')
    else:
        st.success("Aucun problème détecté sur cette collecte.", icon=":material/check_circle:")
    for i, p in enumerate(pbs):
        with st.container(key=f"pb_{p['gravite']}_{i}"):
            ic = mi("error", 22, ROUGE) if p["gravite"] == "erreur" else mi("warning", 22, ORANGE)
            md(f'<div class="sr-pb">{ic}<div><b>{e(p["titre"])}</b><p>{e(p["texte"])}</p></div></div>')
            a, b, _ = st.columns([1.1, 1.3, 4])
            if p["action"] == "masquer":
                if a.button("Masquer ces colonnes", type="primary", key=f"pb_act_{i}"):
                    o.maj_meta_etude(nom, masquees=sorted(set(meta.get("masquees", [])) | set(p["colonnes"])))
                    st.rerun()
                with b.popover("Voir une page d'exemple"):
                    ok = cour["pages"][~cour["pages"].bloque]
                    if not ok.empty:
                        st.caption(ok.url_source.iloc[0])
                        st.markdown((ok.contenu_markdown.iloc[0] or "")[:3000])
            elif p["action"] == "relancer":
                a.button("Relancer l'étude", type="primary", key=f"pb_act_{i}",
                         on_click=lambda: ouvrir_nouvelle(**prefill_depuis(nom)))
                b.button("Changer de clé API", key=f"pb_cle_{i}", on_click=aller, args=("parametres",))
            elif p["action"] == "mots":
                a.button("Modifier les mots-clés", key=f"pb_act_{i}", on_click=lambda: ouvrir_nouvelle(**prefill_depuis(nom)))
            elif p["action"] == "options":
                a.button("Ajuster et relancer", key=f"pb_act_{i}", on_click=lambda: ouvrir_nouvelle(**prefill_depuis(nom)))
    if meta.get("masquees"):
        a, b = st.columns([4, 1.2], vertical_alignment="center")
        a.caption("Colonnes masquées dans les résultats : " + ", ".join(meta["masquees"]))
        if b.button("Tout réafficher", key="reafficher"):
            o.maj_meta_etude(nom, masquees=[])
            st.rerun()
    rem = o.remplissage(cour["donnees"], cour["schema"])
    if not rem.empty:
        st.write("")
        h = (f'<div class="sr-wrap"><div class="tete" style="display:block"><span class="sr-h2">Remplissage des colonnes'
             f'</span><div class="sr-cap" style="margin:2px 0 0 0">Part des {len(cour["donnees"])} lignes où la colonne a une '
             'valeur.</div></div><table class="sr-table"><tr><th style="width:30%">Colonne</th><th>Lignes remplies</th>'
             '<th class="num" style="width:80px"></th></tr>')
        for r in rem.itertuples():
            h += f'<tr><td>{e(r.colonne)}</td><td>{barre(r.part, "rouge" if r.part < 0.2 else "")}</td>' \
                 f'<td class="num">{r.part * 100:.0f} %</td></tr>'
        md(h + "</table></div>")


# --------------------------------------------------------------------------- #
# Écran : Sources (sources suivies, historique des collectes)
# --------------------------------------------------------------------------- #
def sources_suivies() -> pd.DataFrame:
    reg = o.lire_registre()
    off = set(reg.get("sources_off", []))
    lignes: dict[str, dict] = {}
    for r in COLS.itertuples():
        meta = o.meta_etude(r.nom)
        presse = {o.nom_site(u) for u in meta.get("articles", [])}
        for u in (r.urls if r.urls is not None else []):
            dom = o.nom_site(u)
            x = lignes.setdefault(dom, {"source": dom, "type": "Presse" if dom in presse else "Site", "etudes": set(),
                                        "origine": meta.get("origines", {}).get(dom, "Registre" if dom in presse else "Fourni"),
                                        "derniere": r.date_debut, "session": r.session_id})
            x["etudes"].add(r.nom)
            if r.date_debut > x["derniere"]:
                x["derniere"], x["session"] = r.date_debut, r.session_id
    df = pd.DataFrame(lignes.values())
    if df.empty:
        return df
    etats = []
    for x in df.itertuples():
        c = collecte(x.session)
        if x.source in off:
            etats.append(("Désactivée", "gris"))
        elif c and not c["pages"].empty and (sp := c["pages"][c["pages"].domaine == x.source]).shape[0] and sp.bloque.all():
            etats.append(("Protégée", "alerte"))
        else:
            etats.append(("Active", "ok"))
    df["etat"], df["ton"] = [a for a, _ in etats], [b for _, b in etats]
    return df.sort_values("derniere", ascending=False)


NOMS_PERIMETRE = {"site": "Tout le site", "page": "Cette page seulement", "motif": "Pages dont l'adresse contient…"}
TONS_ETAT = {"accessible": "ok", "inaccessible": "erreur", "non testée": "gris"}


def mes_sources(biblio) -> None:
    """Écran « Ajouter vos sources » : bibliothèque de l'utilisateur (sources/bibliotheque.py)."""
    from sources.bibliotheque import NOMS_TYPES, tester
    g, d = st.columns([1.7, 1], gap="medium")
    with g.container(key="card_ajout_sources"):
        md('<div class="sr-h2">Ajouter vos sources</div><div class="sr-cap">Sites, flux RSS, chaînes ou vidéos YouTube, '
           'PDF, articles Wikipédia : le type est reconnu d\'après l\'adresse. Chaque lien est testé à l\'ajout.</div>')
        with st.form("form_sources", clear_on_submit=True, border=False):
            liens = st.text_area("Liens (un par ligne)", height=110,
                                 placeholder="https://www.ultrapc.ma/ordinateurs-portables\nhttps://www.hespress.com/economie/feed"
                                             "\nhttps://www.youtube.com/@ChaineTechMaroc")
            a, b = st.columns(2)
            etiquettes = a.multiselect("Étiquettes", biblio.etiquettes(), accept_new_options=True,
                                       placeholder="ex : presse, informatique")
            perimetre = b.selectbox("Pages à suivre (sites)", list(NOMS_PERIMETRE), format_func=NOMS_PERIMETRE.get)
            motif = st.text_input("Motif (si « Pages dont l'adresse contient… »)", placeholder="/ordinateurs-portables")
            ok = st.form_submit_button("Ajouter et tester", icon=":material/library_add:", type="primary")
        if ok:
            urls = [x.strip() for x in liens.splitlines() if x.strip()]
            if not urls:
                st.warning("Collez au moins un lien.")
            else:
                try:
                    with st.spinner("Test d'accès aux sources…"):
                        ajoutees, erreurs = biblio.ajouter(urls, etiquettes, perimetre, motif)
                    biblio.enregistrer()
                    st.toast(f"{len(ajoutees)} source(s) enregistrée(s).", icon=":material/check:")
                    for x in erreurs:
                        st.warning(x)
                    if not erreurs:
                        st.rerun()
                except ValueError as exc:
                    st.warning(str(exc))
    with d:
        md('<div class="sr-card"><div class="sr-h2" style="margin-bottom:8px">Comment elles sont utilisées</div>'
           '<div class="sr-cap" style="font-size:.9rem;line-height:1.55">Dans <b>Nouvelle étude</b>, « Ajouter mes '
           'sources » ajoute toute la bibliothèque ou seulement certaines étiquettes. La case « Utiliser uniquement mes '
           'sources » écarte les sites proposés par l\'IA et la presse automatique.<br><br>Une source inaccessible est '
           'gardée mais pas collectée : « Retester » la vérifie à nouveau.</div></div>')
    if not biblio.sources:
        st.caption("Votre bibliothèque est vide.")
        return
    st.write("")
    a, b = st.columns([3, 1], vertical_alignment="bottom")
    filtre = a.multiselect("Filtrer par étiquette", biblio.etiquettes(), key="filtre_biblio",
                           placeholder="Toutes les étiquettes")
    if b.button("Tout retester", icon=":material/refresh:", width="stretch", key="retester_biblio"):
        with st.spinner("Test d'accès aux sources…"):
            for x in biblio.sources:
                tester(x)
            biblio.enregistrer()
        st.rerun()
    with st.container(key="card_biblio"):
        largeurs = [2.6, 1.2, 1.4, 1.4, 1.1, 0.9]
        h = st.columns(largeurs)
        for col, t in zip(h, ["Source", "Type", "Étiquettes", "Pages suivies", "État", ""]):
            col.markdown(f'<span class="sr-th">{t}</span>', unsafe_allow_html=True)
        for i, x in enumerate(biblio.lister(filtre)):
            c = st.columns(largeurs, vertical_alignment="center")
            c[0].markdown(f"**{e(x.nom or x.domaine)}**<br><span style='color:{DOUX};font-size:.84rem'>{e(x.url[:70])}"
                          "</span>", unsafe_allow_html=True)
            c[1].markdown(NOMS_TYPES.get(x.type, x.type))
            c[2].markdown(" ".join(badge(t, "gris", False) for t in x.etiquettes) or "—", unsafe_allow_html=True)
            c[3].markdown(("—" if x.type != "site" else NOMS_PERIMETRE.get(x.perimetre, x.perimetre).replace("…", "")
                           + (f" « {e(x.motif)} »" if x.perimetre == "motif" else "")), unsafe_allow_html=True)
            c[4].markdown(badge(x.etat.capitalize(), TONS_ETAT.get(x.etat, "gris")), unsafe_allow_html=True,
                          help=x.message or None)
            if c[5].button("Retirer", key=f"retirer_src_{i}", width="stretch"):
                biblio.retirer(x.url)
                biblio.enregistrer()
                st.rerun()


def basculer_source(dom: str) -> None:
    reg = o.lire_registre()
    off = set(reg.get("sources_off", []))
    off.symmetric_difference_update({dom})
    reg["sources_off"] = sorted(off)
    o.ecrire_registre(reg)


def page_sources() -> None:
    a, b = st.columns([2.2, 1.3], vertical_alignment="bottom")
    with a:
        titre("Sources", "Les sites et flux surveillés par vos études, et le détail de chaque collecte.")
    with b:
        c1, c2 = st.columns(2)
        c1.button("Réglages de collecte", width="stretch", on_click=aller, args=("parametres",))
        with c2.popover("Ajouter une source", icon=":material/add:", width="stretch"):
            u = st.text_input("Adresse (site, flux RSS, chaîne YouTube, PDF…)", placeholder="https://www.exemple.ma")
            if st.button("Ajouter à mes sources", type="primary", disabled=not u.strip(), key="ajout_rapide"):
                b_ = bibliotheque()
                with st.spinner("Test d'accès…"):
                    _, err = b_.ajouter([u.strip()])
                b_.enregistrer()
                st.toast(err[0] if err else "Source ajoutée à votre bibliothèque.", icon=":material/check:")
                st.rerun()
            if st.button("Créer une étude avec ce site", disabled=not u.strip(), key="etude_rapide"):
                ouvrir_nouvelle(f_urls=u.strip())
                st.rerun()
    df = sources_suivies()
    biblio = bibliotheque()
    if st.session_state.onglet_sources == "mes":
        st.info("Ajoutez vos sources dans l'onglet « Mes sources » ci-dessous.", icon=":material/arrow_downward:")
        st.session_state.onglet_sources = None
    t1, t3, t2 = st.tabs([f"Sources suivies ({len(df)})", f"Mes sources ({len(biblio.sources)})",
                          "Historique des collectes"])
    with t3:
        mes_sources(biblio)
    with t1:
        if df.empty:
            st.info("Aucune source pour l'instant : lancez une première étude.", icon=":material/info:")
        else:
            a, b = st.columns([2, 1.3], vertical_alignment="center")
            n_site, n_presse = int((df.type == "Site").sum()), int((df.type == "Presse").sum())
            filtre = a.segmented_control("Type", [f"Toutes ({len(df)})", f"Sites ({n_site})", f"Presse ({n_presse})"],
                                         default=f"Toutes ({len(df)})", label_visibility="collapsed", key="filtre_sources")
            q = b.text_input("Rechercher", placeholder="Rechercher une source", label_visibility="collapsed", key="q_src")
            vue = df
            if filtre and filtre.startswith("Sites"):
                vue = vue[vue.type == "Site"]
            elif filtre and filtre.startswith("Presse"):
                vue = vue[vue.type == "Presse"]
            if q.strip():
                vue = vue[vue.source.str.contains(q.strip(), case=False, regex=False)]
            tout = st.session_state.get("toutes_sources", False)
            with st.container(key="card_sources"):
                largeurs = [1.6, 0.8, 0.9, 2.4, 1.1, 1.1, 1]
                h = st.columns(largeurs)
                for col, t in zip(h, ["Source", "Type", "Origine", "Utilisée dans", "Dernière collecte", "État", ""]):
                    col.markdown(f'<span class="sr-th">{t}</span>', unsafe_allow_html=True)
                for i, x in enumerate(vue.head(len(vue) if tout else 8).itertuples()):
                    c = st.columns(largeurs, vertical_alignment="center")
                    c[0].markdown(f"**{e(x.source)}**")
                    c[1].markdown(x.type)
                    c[2].markdown(badge(x.origine, "bleu" if x.origine == "Proposé" else "gris", False), unsafe_allow_html=True)
                    c[3].markdown(f"<span style='font-size:.92rem'>{e(', '.join(sorted(x.etudes)))}</span>",
                                  unsafe_allow_html=True)
                    c[4].markdown(o.il_y_a(x.derniere))
                    c[5].markdown(badge(x.etat, x.ton), unsafe_allow_html=True)
                    c[6].button("Réactiver" if x.etat == "Désactivée" else "Désactiver", key=f"src_{i}",
                                on_click=basculer_source, args=(x.source,))
                if len(vue) > 8:
                    a, b = st.columns([3, 1])
                    a.caption(f"{min(len(vue), 8) if not tout else len(vue)} sources affichées sur {len(vue)}")
                    b.button("Voir moins" if tout else "Voir tout", key="lien_toutes_sources",
                             on_click=lambda: st.session_state.update(toutes_sources=not tout))
            st.caption("Une source désactivée n'est plus proposée ni cochée par défaut lors de la vérification d'une étude.")
    with t2:
        historique()


def historique() -> None:
    if COLS.empty:
        st.info("Aucune collecte pour l'instant.", icon=":material/info:")
        return
    sept = COLS[COLS.date_debut >= pd.Timestamp.now() - pd.Timedelta(days=7)]
    finies = COLS[COLS.date_fin.notna() & (COLS.visitees > 0)]
    par_page = finies.duree_s.sum() / max(1, finies.visitees.sum()) if len(finies) else None
    kpis([("Collectes (7 jours)", len(sept)), ("Pages visitées", int(sept.visitees.sum())),
          ("Pages bloquées", int(sept.bloquees.sum())), ("Durée moyenne par page", o.duree(par_page) if par_page else "—")])
    with st.container(key="card_historique"):
        largeurs = [1, 2, 0.8, 0.8, 0.8, 0.7, 0.8, 1, 1.9]
        h = st.columns(largeurs)
        for col, t in zip(h, ["Date", "Étude", "Visitées", "Retenues", "Bloquées", "Lignes", "Durée", "Résultat", "Détail"]):
            col.markdown(f'<span class="sr-th">{t}</span>', unsafe_allow_html=True)
        for i, r in enumerate(COLS.head(30).itertuples()):
            c = st.columns(largeurs, vertical_alignment="center")
            c[0].markdown(f"{pd.Timestamp(r.date_debut):%d/%m %H:%M}")
            c[1].markdown(f"**{e(r.nom)}**")
            c[2].markdown(str(r.visitees))
            c[3].markdown(str(r.retenues))
            c[4].markdown(str(r.bloquees))
            c[5].markdown(str(r.lignes) if r.resultat != "En cours" else "—")
            c[6].markdown(o.duree(r.duree_s))
            c[7].markdown(badge(r.resultat, TONS_STATUT.get(r.resultat, "gris")), unsafe_allow_html=True)
            if r.resultat == "En cours":
                c[8].button("Suivre", key=f"lien_h_{i}", on_click=aller, args=("collecte",), kwargs={"etude": r.nom})
            else:
                detail = ""
                if not r.avec_ia:
                    detail = "L'IA n'a pas répondu"
                elif r.lignes == 0:
                    detail = "Aucune ligne extraite"
                elif r.visitees <= 1:
                    detail = "Une seule page explorée"
                d1, d2 = c[8].columns([2.2, 1]) if detail else (None, c[8])
                if d1:
                    d1.markdown(f"<span style='font-size:.88rem'>{detail}</span>", unsafe_allow_html=True)
                d2.button("Voir", key=f"lien_hv_{i}", on_click=aller, args=("etude",),
                          kwargs={"etude": r.nom, "collecte_vue": int(r.session_id)})


# --------------------------------------------------------------------------- #
# Écrans : Analyses, Rapports, Paramètres
# --------------------------------------------------------------------------- #
def choisir_etude(cle: str) -> str | None:
    if ETUDES.empty:
        st.info("Aucune étude pour l'instant.", icon=":material/info:")
        st.button("Créer une étude", type="primary", on_click=ouvrir_nouvelle, key=f"creer_{cle}")
        return None
    noms = list(ETUDES.nom)
    defaut = noms.index(st.session_state.etude) if st.session_state.etude in noms else 0
    return st.selectbox("Étude", noms, index=defaut, key=f"etude_{cle}")


def page_analyses() -> None:
    a, b = st.columns([2.2, 1], vertical_alignment="bottom")
    with a:
        titre("Analyses", "Comparer les concurrents d'une étude et suivre leur évolution d'une collecte à l'autre.")
    with b:
        nom = choisir_etude("analyses")
    if not nom:
        return
    et = ETUDES[ETUDES.nom == nom].iloc[0]
    cour = collecte(et.session_id)
    if cour is None:
        st.info("Collecte en cours d'écriture.")
        return
    meta = o.meta_etude(nom)
    vue = masquer(cour["donnees"], meta)
    t1, t2, t3 = st.tabs(["Profil des concurrents", "Graphiques", "Évolution entre collectes"])
    with t1:
        pages = cour["pages"]
        if pages.empty:
            st.info("Aucune page.")
        else:
            profil = pages.groupby("domaine").agg(pages=("id", "count"), pertinence=("score", "mean"))
            col = o.colonne_prix(cour["donnees"], cour["schema"])
            if not cour["donnees"].empty:
                profil["lignes"] = cour["donnees"].groupby("domaine").size()
                if col:
                    profil[f"{col} moyen"] = o.moyenne_par_site(cour["donnees"], col)
            profil = profil.fillna(0).round(1).reset_index().rename(columns={"domaine": "concurrent"})
            g, d = st.columns([2.2, 1], gap="medium")
            with g.container(key="card_profil"):
                md('<div class="sr-h2" style="margin-bottom:8px">Profil des concurrents</div>')
                st.dataframe(profil, width="stretch", hide_index=True,
                             column_config={"pertinence": st.column_config.ProgressColumn(
                                 "pertinence", min_value=0, max_value=100, format="%.0f")})
            with d.container(key="card_part"):
                base = "lignes" if "lignes" in profil and profil.lignes.sum() > 0 else "pages"
                md(f'<div class="sr-h2">Part de présence ({base})</div>')
                st.altair_chart(alt.Chart(profil).mark_arc(innerRadius=55).encode(
                    theta=f"{base}:Q", color=alt.Color("concurrent:N", scale=alt.Scale(range=PALETTE)),
                    tooltip=["concurrent", base]).properties(height=240), width="stretch")
    with t2:
        onglet_graphiques(cour, vue)
    with t3:
        toutes = COLS[(COLS.nom == nom) & COLS.date_fin.notna()].sort_values("session_id")
        if len(toutes) < 2:
            st.info("Une seule collecte pour cette étude : relancez-la pour suivre l'évolution.", icon=":material/info:")
            st.button("Relancer l'étude", on_click=lambda: ouvrir_nouvelle(**prefill_depuis(nom)), key="relancer_an")
        else:
            series = []
            for r in toutes.itertuples():
                c = collecte(r.session_id)
                col = o.colonne_prix(c["donnees"], c["schema"]) if c else None
                if col:
                    m = o.moyenne_par_site(c["donnees"], col)
                    series += [{"date": pd.Timestamp(r.date_debut), "site": k, "valeur": v} for k, v in m.items()]
            if not series:
                st.caption("Pas de valeur numérique comparable entre les collectes.")
            else:
                with st.container(key="card_evo_an"):
                    md('<div class="sr-h2">Valeur moyenne par site, collecte après collecte</div>')
                    st.altair_chart(alt.Chart(pd.DataFrame(series)).mark_line(point=True).encode(
                        alt.X("date:T", title=None), alt.Y("valeur:Q", title="Moyenne"),
                        alt.Color("site:N", scale=alt.Scale(range=PALETTE)), tooltip=["site", "date", "valeur"]
                    ).properties(height=320), width="stretch")


def page_rapports() -> None:
    titre("Rapports", "Les livrables de chaque étude : rapport PDF, données CSV et tableaux de bord.")
    if ETUDES.empty:
        choisir_etude("rapports")
        return
    with st.container(key="card_rapports"):
        largeurs = [2.2, 1.2, 1, 1.1, 1.3, 1.6]
        h = st.columns(largeurs)
        for col, t in zip(h, ["Étude", "Dernière collecte", "Lignes", "Statut", "", ""]):
            col.markdown(f'<span class="sr-th">{t}</span>', unsafe_allow_html=True)
        for i, r in ETUDES.iterrows():
            c = st.columns(largeurs, vertical_alignment="center")
            statut, ton = o.statut_etude(r)
            c[0].markdown(f"**{e(r.nom)}**")
            c[1].markdown(o.il_y_a(r.date_debut))
            c[2].markdown(str(r.lignes))
            c[3].markdown(badge(statut, ton), unsafe_allow_html=True)
            c[4].button("Ouvrir l'étude", key=f"rap_o_{i}", on_click=aller, args=("etude",),
                        kwargs={"etude": r.nom, "collecte_vue": None})
            if c[5].button("Préparer le PDF", key=f"rap_p_{i}", icon=":material/picture_as_pdf:"):
                st.session_state.pdf_pret = r.nom
            if st.session_state.get("pdf_pret") == r.nom:
                cour = collecte(r.session_id)
                if cour:
                    meta = o.meta_etude(r.nom)
                    vue = masquer(cour["donnees"], meta)
                    pdf = o.rapport_pdf({**cour, "donnees": vue}, o.constats({**cour, "donnees": vue}), COULEURS_PDF)
                    st.download_button(f"Télécharger le rapport « {r.nom} »", pdf,
                                       f"{o.sans_accents(r.nom).replace(' ', '_')}.pdf", "application/pdf",
                                       type="primary", icon=":material/download:", key=f"rap_d_{i}")
    st.write("")
    with st.container(key="card_superset"):
        a, b = st.columns([3, 1], vertical_alignment="center")
        a.markdown('<div class="sr-h2">Tableaux de bord Superset</div><div class="sr-cap" style="margin:0">Indicateurs '
                   'filtrables par étude et par concurrent, sur la machine centrale du projet.</div>', unsafe_allow_html=True)
        b.link_button("Ouvrir Superset", SUPERSET_URL, icon=":material/bar_chart:", width="stretch")


ARCHITECTURE = [
    ("Sources et acquisition", [("Sites web", "ok"), ("Flux RSS et GDELT", "ok"), ("Découverte par l'IA", "ok"),
                                ("YouTube et Wikipédia", "ok"), ("Documents PDF", "ok"), ("Données boursières", "ok"),
                                ("Bibliothèque de sources", "ok")]),
    ("Ingestion et traitement", [("Crawler furtif", "ok"), ("HTML → Markdown", "ok"), ("Pertinence BM25", "ok"),
                                 ("Nettoyage", "ok"), ("Langue et sentiment", "ok")]),
    ("Stockage", [("DuckDB", "ok"), ("HDFS (pages brutes)", "ok"), ("PostgreSQL", "ok"), ("MongoDB", "ok")]),
    ("IA et analyses", [("Colonnes par l'IA", "ok"), ("Extraction en tableau", "ok"), ("Évolution et alertes", "ok"),
                        ("Questions et synthèses (RAG)", "ok"), ("Tableaux de bord à la demande", "ok"),
                        ("Superset", "ok")]),
]


def page_parametres() -> None:
    titre("Paramètres", "Intelligence artificielle, valeurs par défaut des collectes et tableaux de bord.")
    g, d = st.columns(2, gap="medium")
    with g.container(key="card_ia"):
        md('<div class="sr-h2" style="margin-bottom:10px">Intelligence artificielle</div>')
        if os.environ.get("GEMINI_API_KEY"):
            md(badge(f"Gemini configuré · modèle {os.environ.get('GEMINI_MODEL', 'flash')}", "ok"))
        else:
            md(badge("Aucune clé Gemini", "erreur"))
        st.caption("La clé est configurée par l'administrateur de l'application. Elle n'est jamais affichée ici.")
        md('<div style="margin-top:14px"><b>Sources par API</b></div>')
        for var, nom in (("YOUTUBE_API_KEY", "YouTube"), ("ALPHAVANTAGE_API_KEY", "Données boursières (Alpha Vantage)")):
            ok = bool(os.environ.get(var, "").strip())
            md(f'<div style="margin:6px 0">{badge(f"{nom} : " + ("clé configurée" if ok else "pas de clé, source ignorée"), "ok" if ok else "gris")}</div>')
        st.caption("Sources facultatives : sans clé, elles sont simplement ignorées.")
    with d.container(key="card_defauts"):
        md('<div class="sr-h2" style="margin-bottom:10px">Collecte par défaut</div>')
        reg = o.lire_registre()
        dft = reg.get("defauts", {})
        a, b = st.columns(2)
        pages = a.slider("Pages max par site", 1, 50, int(dft.get("f_pages", 10)))
        prof = b.slider("Profondeur", 0, 3, int(dft.get("f_prof", 1)))
        presse = a.checkbox("Chercher dans la presse", value=bool(dft.get("f_presse", True)))
        if st.button("Enregistrer", type="primary", key="enr_defauts"):
            reg["defauts"] = {"f_pages": pages, "f_prof": prof, "f_presse": presse}
            o.ecrire_registre(reg)
            st.toast("Valeurs par défaut enregistrées.", icon=":material/check:")
    st.write("")
    with st.container(key="card_archi"):
        md('<div class="sr-h2">Architecture de la plateforme</div><div class="sr-cap">Collecter · traiter · analyser · '
           'restituer : état des briques du projet.</div>')
        cols = st.columns(4)
        lib = {"ok": ("Opérationnel", "ok"), "encours": ("En cours", "alerte"), "prevu": ("Prévu", "gris")}
        for col, (couche, briques) in zip(cols, ARCHITECTURE):
            h = f'<div style="font-weight:700;margin-bottom:8px">{e(couche)}</div>'
            for nom, et in briques:
                h += f'<div style="display:flex;justify-content:space-between;gap:8px;padding:6px 0;border-bottom:1px ' \
                     f'solid #F0F1F3;font-size:.9rem"><span>{e(nom)}</span>{badge(*lib[et])}</div>'
            col.markdown(h, unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# Aiguillage
# --------------------------------------------------------------------------- #
barre_haut()
{"etudes": page_etudes, "nouvelle": page_nouvelle, "verification": page_verification, "collecte": page_collecte,
 "etude": page_etude, "analyses": page_analyses, "rapports": page_rapports, "sources": page_sources,
 "parametres": page_parametres}.get(st.session_state.page, page_etudes)()
