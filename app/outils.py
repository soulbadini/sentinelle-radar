"""
outils.py : logique de l'interface Sentinelle Radar, sans Streamlit
===================================================================
Lecture de la base, regroupement des collectes en études, alertes, contrôle qualité,
historique des collectes, suivi d'une collecte lancée en arrière-plan, rapport PDF.
Ce module ne dépend pas de Streamlit : il peut être testé seul (tests/test_interface.py).

Vocabulaire de l'interface :
  - une COLLECTE = une exécution du pipeline (une ligne de sessions_scraping) ;
  - une ÉTUDE = toutes les collectes qui portent le même nom ; la plus récente fait foi,
    la précédente sert à calculer l'évolution (prix, nouveaux acteurs).
"""
from __future__ import annotations

import io
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import duckdb
import pandas as pd

DOSSIER = Path(__file__).resolve().parent.parent          # racine du dépôt
DB = DOSSIER / "data" / "scraping.duckdb"
REGISTRE = DOSSIER / "data" / "interface.json"             # réglages de l'interface (hors base)
JOURNAUX = DOSSIER / "data" / "collectes"                  # journaux des collectes lancées depuis l'interface
JOINTS = DOSSIER / "data" / "joints"                      # fichiers joints depuis « Nouvelle étude »
EXTENSIONS_JOINTES = ("pdf", "csv", "tsv", "txt", "xlsx", "xlsm")  # lus par sources/documents et sources/fichiers


# --------------------------------------------------------------------------- #
# Registre de l'interface : préférences par étude, sources désactivées, brouillon
# --------------------------------------------------------------------------- #
def lire_registre() -> dict:
    try:
        return json.loads(REGISTRE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def ecrire_registre(reg: dict) -> None:
    REGISTRE.parent.mkdir(parents=True, exist_ok=True)
    REGISTRE.write_text(json.dumps(reg, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def meta_etude(nom: str) -> dict:
    return lire_registre().get("etudes", {}).get(nom, {})


def maj_meta_etude(nom: str, **valeurs) -> None:
    reg = lire_registre()
    reg.setdefault("etudes", {}).setdefault(nom, {}).update(valeurs)
    ecrire_registre(reg)


# --------------------------------------------------------------------------- #
# Base de données (lecture seule)
# --------------------------------------------------------------------------- #
class BaseOccupee(RuntimeError):
    """Une collecte écrit dans la base : la lecture est momentanément impossible."""


def requete(sql: str, params=None) -> pd.DataFrame:
    if not DB.exists():
        return pd.DataFrame()
    try:
        with duckdb.connect(str(DB), read_only=True) as con:
            return con.execute(sql, params or []).df()
    except duckdb.Error as exc:
        if "lock" in str(exc).lower():
            raise BaseOccupee(str(exc)) from exc
        raise


def collectes() -> pd.DataFrame:
    """Une ligne par collecte, avec ses compteurs."""
    df = requete("""
        SELECT s.session_id, COALESCE(NULLIF(s.sujet, ''), s.objectif) AS nom, s.objectif, s.mots_cles, s.urls,
               s.date_debut, s.date_fin, s.statut, s.fournisseur_ia, s.schema_json,
               (SELECT COUNT(*) FROM donnees_extraites d WHERE d.session_id = s.session_id) AS lignes,
               (SELECT COUNT(*) FROM pages p WHERE p.session_id = s.session_id) AS visitees,
               (SELECT COUNT(*) FROM pages p WHERE p.session_id = s.session_id AND p.bloque) AS bloquees,
               (SELECT COUNT(*) FROM pages p WHERE p.session_id = s.session_id AND NOT p.bloque
                  AND p.erreur IS NULL AND p.score_pertinence_objectif >= 5) AS retenues,
               (SELECT COUNT(DISTINCT domaine) FROM pages p WHERE p.session_id = s.session_id) AS sites
        FROM sessions_scraping s ORDER BY s.session_id DESC""")
    if df.empty:
        return df
    df["avec_ia"] = df.schema_json.notna()
    df["duree_s"] = (df.date_fin - df.date_debut).dt.total_seconds()
    df["resultat"] = df.apply(resultat_collecte, axis=1)
    return df


def resultat_collecte(c) -> str:
    if pd.isna(c.date_fin):
        return "En cours"
    if c.visitees == 0 or (not c.avec_ia and c.lignes == 0):
        return "Échec"
    if c.lignes == 0:
        return "Partielle"
    return "Réussie"


def charger_collecte(sid: int) -> dict | None:
    s = requete("SELECT * FROM sessions_scraping WHERE session_id = ?", [sid])
    if s.empty:
        return None
    s = s.iloc[0]
    schema = json.loads(s.schema_json) if isinstance(s.get("schema_json"), str) and s.schema_json else {}
    pages = requete("""SELECT id, domaine, profondeur, statut_http, bloque, erreur, score_pertinence_objectif AS score,
                              mots_cles_trouves, nb_mots, titre, url_source, contenu_markdown, date_scraping
                       FROM pages WHERE session_id = ? ORDER BY score DESC""", [sid])
    if not pages.empty:
        pages["bloque"] = pages["bloque"].fillna(False).astype(bool)
    brutes = requete("SELECT url_source, domaine, donnees FROM donnees_extraites WHERE session_id = ? ORDER BY id", [sid])
    donnees = pd.DataFrame()
    if not brutes.empty:
        donnees = pd.DataFrame([json.loads(d) for d in brutes.donnees])
        donnees["domaine"], donnees["url_source"] = brutes.domaine.values, brutes.url_source.values
    try:
        sentiment = requete("""SELECT sentiment, COUNT(*) AS n FROM analyse_textes
                               WHERE session_id = ? AND sentiment IS NOT NULL GROUP BY sentiment""", [sid])
    except duckdb.Error:                       # base créée avant l'analyse des textes
        sentiment = pd.DataFrame(columns=["sentiment", "n"])
    return {"s": s, "schema": schema, "pages": pages, "donnees": donnees, "sentiment": sentiment}


# --------------------------------------------------------------------------- #
# Études = collectes regroupées par nom
# --------------------------------------------------------------------------- #
def etudes(cols: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par étude : sa dernière collecte et l'identifiant de la précédente."""
    if cols.empty:
        return cols
    lignes = []
    for nom, g in cols.groupby("nom", sort=False):
        g = g.sort_values("session_id", ascending=False)
        derniere = g.iloc[0].to_dict()
        derniere["precedente"] = int(g.iloc[1].session_id) if len(g) > 1 else None
        derniere["nb_collectes"] = len(g)
        lignes.append(derniere)
    return pd.DataFrame(lignes).sort_values("session_id", ascending=False).reset_index(drop=True)


def statut_etude(e) -> tuple[str, str]:
    """(libellé, ton) : ton parmi ok, encours, alerte, erreur."""
    if pd.isna(e["date_fin"]):
        return "En cours", "encours"
    r = e["resultat"]
    if r == "Échec":
        return "Échec", "erreur"
    if r == "Partielle":
        return "À vérifier", "alerte"
    return "Terminée", "ok"


# --------------------------------------------------------------------------- #
# Indicateurs et analyses
# --------------------------------------------------------------------------- #
def nom_site(url: str) -> str:
    return (urlparse(url).netloc or url).removeprefix("www.")


def colonnes_nombres(df: pd.DataFrame, schema: dict) -> list[str]:
    return [c["nom"] for c in schema.get("colonnes", [])
            if c["type"] == "nombre" and c["nom"] in df and pd.to_numeric(df[c["nom"]], errors="coerce").notna().sum() >= 2]


def colonne_prix(df: pd.DataFrame, schema: dict) -> str | None:
    """La colonne numérique qui ressemble le plus à un prix (sinon la première numérique)."""
    nombres = colonnes_nombres(df, schema)
    for c in nombres:
        if re.search(r"prix|price|montant|tarif|cout", c):
            return c
    return nombres[0] if nombres else None


def devise(df: pd.DataFrame) -> str:
    for c in df.columns:
        if re.search(r"devise|currency|monnaie", str(c)):
            v = df[c].dropna().astype(str)
            if not v.empty:
                return v.mode().iloc[0]
    return ""


def moyenne_par_site(df: pd.DataFrame, col: str) -> pd.Series:
    if df.empty or not col:
        return pd.Series(dtype=float)
    return df.assign(_v=pd.to_numeric(df[col], errors="coerce")).groupby("domaine")["_v"].mean().dropna()


def remplissage(df: pd.DataFrame, schema: dict) -> pd.DataFrame:
    """Part des lignes où chaque colonne du schéma a une valeur."""
    cols = [c["nom"] for c in schema.get("colonnes", []) if c["nom"] in df] or \
        [c for c in df.columns if c not in ("domaine", "url_source")]
    if df.empty:
        return pd.DataFrame(columns=["colonne", "part"])
    parts = []
    for c in cols:
        rempli = df[c].map(lambda v: v is not None and not (isinstance(v, float) and v != v)
                           and str(v).strip().lower() not in ("", "none", "nan", "<na>"))
        parts.append({"colonne": c, "part": float(rempli.mean())})
    return pd.DataFrame(parts)


def lignes_completes(df: pd.DataFrame, schema: dict) -> float:
    cols = [c["nom"] for c in schema.get("colonnes", []) if c["nom"] in df]
    if df.empty or not cols:
        return 0.0
    rempli = df[cols].map(lambda v: v is not None and not (isinstance(v, float) and v != v)
                          and str(v).strip().lower() not in ("", "none", "nan", "<na>"))
    return float(rempli.all(axis=1).mean())


def part_de_voix(pages: pd.DataFrame, sites: list[str]) -> pd.Series:
    """Mentions de chaque concurrent (nom du site sans extension) dans le texte des pages qui ne sont pas les siennes."""
    if pages.empty or not sites:
        return pd.Series(dtype=float)
    noms = {s: s.split(".")[0] for s in sites}
    comptes = {}
    for s, n in noms.items():
        if len(n) < 3:
            continue
        motif = re.compile(rf"\b{re.escape(n)}\b", re.IGNORECASE)
        autres = pages[pages.domaine != s]
        comptes[s] = sum(len(motif.findall(str(t or ""))) for t in autres.contenu_markdown.tolist())
    serie = pd.Series(comptes, dtype=float)
    return serie[serie > 0].sort_values(ascending=False)


def evolution(prec: dict | None, cour: dict, seuil: float) -> pd.DataFrame:
    """Prix moyen par site entre la collecte précédente et la dernière, avec l'écart et l'alerte."""
    if not prec:
        return pd.DataFrame()
    col = colonne_prix(cour["donnees"], cour["schema"])
    col_prec = col if col and col in prec["donnees"] else colonne_prix(prec["donnees"], prec["schema"])
    if not col or not col_prec:
        return pd.DataFrame()
    a, b = moyenne_par_site(prec["donnees"], col_prec), moyenne_par_site(cour["donnees"], col)
    df = pd.DataFrame({"avant": a, "apres": b}).dropna()
    if df.empty:
        return df
    df["ecart"] = (df.apres - df.avant) / df.avant * 100
    df["alerte"] = df.ecart <= -abs(seuil)
    return df.reset_index(names="site")


def nouveaux_acteurs(prec: dict | None, cour: dict) -> list[str]:
    if not prec or prec["pages"].empty or cour["pages"].empty:
        return []
    return sorted(set(cour["pages"].domaine.dropna()) - set(prec["pages"].domaine.dropna()))


MOTS_FR = {"le", "la", "les", "des", "et", "pour", "avec", "dans", "une", "sur", "prix"}
MOTS_EN = {"the", "and", "for", "with", "in", "of", "to", "price", "stock", "book", "books"}


def langue_pages(pages: pd.DataFrame) -> str:
    texte = " ".join(pages.contenu_markdown.fillna("").head(10)).lower()
    mots = re.findall(r"[a-zà-ÿ]+", texte)
    fr = sum(m in MOTS_FR for m in mots)
    en = sum(m in MOTS_EN for m in mots)
    return "en" if en > 2 * fr and en > 20 else ("fr" if fr > 2 * en and fr > 20 else "?")


def mots_en_francais(mots: list[str]) -> bool:
    texte = " ".join(mots).lower()
    return bool(re.search(r"[éèêàçùô]", texte)) or any(m in MOTS_FR or m in {"livre", "note", "catégorie", "voiture"}
                                                        for m in texte.split())


def problemes_qualite(c: dict, journal: str = "", masquees: list[str] | None = None) -> list[dict]:
    """Problèmes détectés sur une collecte, du plus grave au moins grave.
    Chaque problème : {gravite: erreur|alerte, titre, texte, action}."""
    s, schema, pages, donnees = c["s"], c["schema"], c["pages"], c["donnees"]
    masquees = masquees or []
    pbs = []
    j = journal.lower()
    if not schema:
        quota = "429" in j or "quota" in j or "resource_exhausted" in j
        pbs.append({"gravite": "erreur",
                    "titre": "Extraction impossible : quota Gemini atteint" if quota else "L'IA n'a pas répondu",
                    "texte": ("La collecte a réussi, mais les pages n'ont pas été analysées par l'IA. "
                              + ("Le quota gratuit se recharge chaque jour." if quota else
                                 "Vérifiez la clé Gemini dans le fichier .env.")),
                    "action": "relancer"})
    elif "quota" in j or "429" in j:
        echecs = len(re.findall(r"\[ia \d+/\d+\] échec", j))
        if echecs:
            pbs.append({"gravite": "erreur", "titre": "Extraction arrêtée : quota Gemini atteint",
                        "texte": f"La collecte a réussi, mais {echecs} page(s) n'ont pas été analysées par l'IA. "
                                 "Le quota gratuit se recharge chaque jour.", "action": "relancer"})
    termine = pd.notna(getattr(s, "date_fin", None))
    if schema and donnees.empty and termine and not any(p["gravite"] == "erreur" for p in pbs):
        bloquees = int(pages.bloque.sum()) if not pages.empty and "bloque" in pages else 0
        if pages.empty:
            cause = "Aucune page n'a pu être lue : vérifiez les adresses des sites."
        elif bloquees == len(pages):
            cause = "Toutes les pages visitées étaient bloquées par un anti-robot."
        else:
            cause = ("Les pages visitées ne contiennent sans doute pas les informations demandées. Donnez l'adresse "
                     "d'une page de catégorie plutôt que la page d'accueil, ou ajustez les mots-clés.")
        pbs.append({"gravite": "erreur", "titre": "0 ligne extraite",
                    "texte": f"La collecte est terminée ({len(pages)} page(s) visitée(s)), mais l'IA n'a extrait "
                             f"aucune ligne. {cause}", "action": "options"})
    rem = remplissage(donnees, schema)
    vides = [r.colonne for r in rem.itertuples() if r.part < 0.2 and r.colonne not in masquees]
    if vides and not donnees.empty:
        pbs.append({"gravite": "alerte", "titre": f"{len(vides)} colonne(s) presque vide(s) : {', '.join(vides)}",
                    "texte": "Ces informations n'apparaissent pas sur les pages du site. L'IA les avait proposées "
                             "d'après l'objectif, mais elles ne peuvent pas être extraites.",
                    "action": "masquer", "colonnes": vides})
    if not pages.empty:
        bloquees = pages[pages.bloque]
        if len(bloquees):
            sites = ", ".join(sorted(bloquees.domaine.dropna().unique()))
            pbs.append({"gravite": "alerte", "titre": f"{len(bloquees)} page(s) bloquée(s) par un anti-robot",
                        "texte": f"Site(s) protégé(s) : {sites}. Essayez le navigateur visible dans les options "
                                 "avancées, ou retirez ces sites.", "action": "options"})
        if len(pages) <= 1:
            pbs.append({"gravite": "alerte", "titre": "Une seule page explorée",
                        "texte": "Le crawler n'a pas suivi de lien. Augmentez la profondeur d'exploration ou donnez "
                                 "l'adresse d'une page de catégorie.", "action": "options"})
        mots = list(s.mots_cles) if s.mots_cles is not None else []
        if langue_pages(pages) == "en" and mots_en_francais(mots):
            site = pages.domaine.dropna().iloc[0] if pages.domaine.notna().any() else "Le site"
            pbs.append({"gravite": "alerte", "titre": "Mots-clés en français sur un site en anglais",
                        "texte": f"{site} est en anglais. Les traductions automatiques ont été ajoutées, mais des "
                                 "mots-clés anglais précis donnent de meilleurs résultats.", "action": "mots"})
    return pbs


def alertes_etude(e, cour: dict | None, prec: dict | None, seuil: float = 5.0) -> list[dict]:
    """Alertes métier : baisses de prix au-delà du seuil, nouveaux acteurs."""
    if not cour:
        return []
    al = []
    evo = evolution(prec, cour, seuil)
    for r in evo[evo.alerte].itertuples() if not evo.empty else []:
        al.append({"type": "baisse", "titre": f"Baisse de prix de {abs(r.ecart):.0f} %",
                   "texte": f"Prix moyen chez {r.site}", "etude": e["nom"], "date": cour["s"].date_debut})
    for site in nouveaux_acteurs(prec, cour):
        al.append({"type": "acteur", "titre": "Nouvel acteur repéré", "texte": f"{site} apparaît dans les sources",
                   "etude": e["nom"], "date": cour["s"].date_debut})
    return al


# --------------------------------------------------------------------------- #
# Formats
# --------------------------------------------------------------------------- #
def nombre(x: float) -> str:
    """Nombre lisible à la française : 12 450 ou 19,8."""
    if x is None or pd.isna(x):
        return "—"
    if abs(x) >= 100:
        return f"{x:,.0f}".replace(",", "\u202f")
    return f"{x:.1f}".replace(".0", "").replace(".", ",")


def il_y_a(date) -> str:
    if date is None or pd.isna(date):
        return "—"
    s = (datetime.now() - pd.Timestamp(date).to_pydatetime()).total_seconds()
    if s < 60:
        return "À l'instant"
    if s < 3600:
        return f"Il y a {int(s // 60)} min"
    if s < 86400:
        return f"Il y a {int(s // 3600)} h"
    if s < 2 * 86400:
        return "Hier"
    return f"Il y a {int(s // 86400)} j"


def jour(date) -> str:
    if date is None or pd.isna(date):
        return "—"
    d = pd.Timestamp(date)
    aujourdhui = pd.Timestamp.now().normalize()
    if d.normalize() == aujourdhui:
        return f"aujourd'hui {d:%H:%M}"
    if d.normalize() == aujourdhui - pd.Timedelta(days=1):
        return f"hier {d:%H:%M}"
    return f"{d:%d/%m %H:%M}"


def duree(s: float) -> str:
    if s is None or pd.isna(s):
        return "en cours"
    return f"{s:.0f} s" if s < 60 else f"{s / 60:.0f} min"


# --------------------------------------------------------------------------- #
# Saisie : URL, mots-clés, champs manquants
# --------------------------------------------------------------------------- #
def liste_urls(texte: str) -> list[str]:
    urls = []
    for brut in (texte or "").replace(",", "\n").split():
        u = brut.strip()
        if u:
            urls.append(u if u.startswith(("http://", "https://")) else f"https://{u}")
    return list(dict.fromkeys(urls))


MOTS_VIDES = set("""le la les un une des du de d l au aux et ou en dans sur pour par avec sans ce ces cet cette
son sa ses leur leurs nos vos notre votre qui que quoi dont est sont être avoir plus moins tous toutes tout
comparer suivre trouver analyser chercher surveiller entre chaque vendus vendues ligne online the and for
with from into about of to in on by a an is are compare find track all their chez""".split())


def sans_accents(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte) if unicodedata.category(c) != "Mn")


def mots_depuis_objectif(objectif: str, maximum: int = 6) -> list[str]:
    mots = []
    for m in re.findall(r"[\wÀ-ÿ'-]+", objectif or ""):
        m = m.strip("'-")
        if len(m) >= 3 and sans_accents(m.lower()) not in MOTS_VIDES and m.lower() not in mots:
            mots.append(m.lower())
    return mots[:maximum]


def completer_entrees(objectif: str, mots: list[str], urls: list[str]) -> tuple[str, list[str], list[str]]:
    """Le pipeline attend un objectif et des mots-clés : on complète ce qui manque."""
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
    if not mots:
        mots = [objectif.strip()]
    return objectif, mots, notes


def message_erreur(journal: str) -> str:
    texte = journal[-6000:].lower()
    cas = [
        (("could not set lock", "conflicting lock"),
         "La base de données est déjà utilisée par une autre collecte. Attendez qu'elle se termine, puis relancez."),
        (("aucune url fournie, et la découverte",),
         "Aucun site de départ n'a été trouvé. Ajoutez une ou deux URL, ou précisez l'objectif et les mots-clés."),
        (("429", "resource_exhausted", "quota"),
         "Le quota gratuit de l'IA Gemini est atteint. Attendez quelques minutes puis relancez."),
        (("api key", "api_key", "permission_denied", "401"),
         "La clé Gemini est absente ou invalide. Vérifiez le fichier .env (GEMINI_API_KEY)."),
        (("executable doesn't exist", "playwright install", "patchright install"),
         "Le navigateur de collecte n'est pas installé. Lancez : py -m patchright install chromium"),
        (("modulenotfounderror",),
         "Une bibliothèque manque. Lancez : pip install -r requirements.txt (depuis la racine du dépôt)."),
    ]
    for motifs, message in cas:
        if any(m in texte for m in motifs):
            return message
    return "La collecte s'est arrêtée de façon inattendue. Le journal technique donne le détail."


# --------------------------------------------------------------------------- #
# Suivi d'une collecte à partir de son journal
# --------------------------------------------------------------------------- #
RE_HEURE = re.compile(r"^(\d\d:\d\d):\d\d \|")
RE_PAGE = re.compile(r"\| \S+\s*\| \[([^\]]+)\] p=\d+ \| (\S+) \| (\S+)")
RE_DEBUT_SITE = re.compile(r"=== Début du site (\S+) ===")
RE_FIN_SITE = re.compile(r"=== Fin du site (\S+) : (\d+) page")
RE_IA = re.compile(r"\[IA (\d+)/(\d+)\] (\d+) ligne\(s\) <- (\S+)")
RE_IA_ECHEC = re.compile(r"\[IA (\d+)/(\d+)\] échec sur (\S+)")
RE_RETENUES = re.compile(r"Extraction par l'IA sur (\d+) page")
RE_BLOQUE = re.compile(r"\[(\d)/(\d)\] .* sur (\S+) -> nouvelle identité")

PHASES = [("decouverte", "Découverte", "Sites, presse, colonnes"), ("collecte", "Collecte", "Pages, vidéos, documents"),
          ("traitement", "Traitement", "Pertinence, nettoyage"), ("extraction", "Extraction IA", "Colonnes et lignes"),
          ("resultats", "Analyse et index", "Sentiment, passages (RAG)")]
# ETAPE|0/5 découverte, 1/5 colonnes, 2/5 crawl et sources complémentaires, 3/5 pertinence, 4/5 extraction,
# 5/5 analyse des textes, « Index des passages… » (RAG), « Terminé »
PHASE_DE_ETAPE = {"0": 0, "1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "I": 4, "T": 4}


def suivre_journal(texte: str, sites: list[str], max_pages: int) -> dict:
    """Lit le journal d'une collecte et en tire l'avancement, les compteurs par site et l'activité récente."""
    etat = {"session_id": None, "phase": 0, "consigne": "", "complements": False, "visitees": 0, "retenues": 0, "lignes": 0, "ia_faites": 0, "ia_total": 0,
            "bloquees": 0, "termine": False, "activite": [],
            "sites": {nom_site(u): {"pages": 0, "etat": "En attente"} for u in sites}}
    heure = ""
    for ligne in texte.splitlines():
        if m := RE_HEURE.match(ligne):
            heure = m.group(1)
        if ligne.startswith("SESSION_ID="):
            etat["session_id"] = int(ligne.split("=", 1)[1])
        elif ligne.startswith("CONSIGNE|"):
            etat["consigne"] = ligne.split("|", 1)[1].strip()
        elif ligne.startswith("ETAPE|"):
            message = ligne.split("|", 1)[1].strip()
            num = message[:1]
            etat["phase"] = max(etat["phase"], PHASE_DE_ETAPE.get(num, etat["phase"]))
            if m := RE_RETENUES.search(ligne):
                etat["retenues"] = etat["ia_total"] = int(m.group(1))
            if "YouTube" in message or "Wikipédia" in message:
                etat["complements"] = True
                etat["activite"].append((heure, "Recherche YouTube, Wikipédia, PDF et bourse"))
            if message.startswith("Index"):
                etat["activite"].append((heure, "Calcul de l'index des passages (RAG)"))
            if message.startswith("Terminé"):
                etat["termine"] = True
        elif m := RE_DEBUT_SITE.search(ligne):
            dom = m.group(1).removeprefix("www.")
            etat["sites"].setdefault(dom, {"pages": 0, "etat": "En attente"})["etat"] = "En cours"
        elif m := RE_FIN_SITE.search(ligne):
            dom = m.group(1).removeprefix("www.")
            s = etat["sites"].setdefault(dom, {"pages": 0, "etat": "En cours"})
            s["etat"], s["pages"] = "Terminé", max(s["pages"], int(m.group(2)))
            etat["activite"].append((heure, f"{dom} terminé : {m.group(2)} page(s)"))
        elif m := RE_PAGE.search(ligne):
            dom = m.group(1).removeprefix("www.")
            s = etat["sites"].setdefault(dom, {"pages": 0, "etat": "En cours"})
            s["pages"] += 1
            s["etat"] = "En cours" if s["etat"] != "Terminé" else s["etat"]
            etat["visitees"] += 1
            etat["activite"].append((heure, f"Page visitée sur {dom}"))
        elif "Contenu dupliqué ignoré" in ligne:
            etat["activite"].append((heure, "Page en double écartée"))
        elif "robots.txt interdit" in ligne:
            etat["activite"].append((heure, "Page interdite par robots.txt, écartée"))
        elif m := RE_BLOQUE.search(ligne):
            etat["bloquees"] += 1
            etat["activite"].append((heure, f"Accès refusé, nouvel essai ({nom_site(m.group(3))})"))
        elif m := RE_IA.search(ligne):
            etat["ia_faites"] = int(m.group(1))
            etat["lignes"] += int(m.group(3))
            etat["activite"].append((heure, f"{m.group(3)} ligne(s) extraite(s) de {nom_site(m.group(4))}"))
        elif m := RE_IA_ECHEC.search(ligne):
            etat["ia_faites"] = int(m.group(1))
            etat["activite"].append((heure, f"Extraction impossible sur {nom_site(m.group(3))}"))
        elif "Découverte :" in ligne:
            etat["activite"].append((heure, "Sources de départ trouvées"))
    etat["activite"] = etat["activite"][-8:][::-1]
    etat["max_pages"] = max_pages
    return etat


# --------------------------------------------------------------------------- #
# Rapport PDF (matplotlib)
# --------------------------------------------------------------------------- #
def rapport_pdf(c: dict, points: list[str], couleurs: dict) -> bytes:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from textwrap import fill

    s, schema, df, pages = c["s"], c["schema"], c["donnees"], c["pages"]
    fonce, accent, clair = couleurs["fonce"], couleurs["accent"], couleurs["clair"]
    tampon = io.BytesIO()
    nettoyer = lambda t: re.sub(r"\*\*", "", t)
    with PdfPages(tampon) as pdf:
        fig = plt.figure(figsize=(8.27, 11.69))
        fig.text(.08, .94, "Sentinelle Radar", fontsize=11, color=accent, weight="bold")
        fig.text(.08, .905, fill(str(s.sujet or "Étude"), 55), fontsize=20, color=fonce, weight="bold", va="top")
        fig.text(.08, .85, f"Collecte #{s.session_id} · {pd.Timestamp(s.date_debut):%d/%m/%Y %H:%M}", fontsize=9,
                 color="#6B7280")
        y = .80
        fig.text(.08, y, "Objectif", fontsize=12, color=fonce, weight="bold"); y -= .03
        fig.text(.08, y, fill(str(s.objectif), 90), fontsize=10, va="top"); y -= .07
        ok = pages[~pages.bloque & pages.erreur.isna()] if not pages.empty else pages
        nb_sites = pages["domaine"].nunique() if not pages.empty else 0
        fig.text(.08, y, f"Sites : {nb_sites}    Pages collectées : {len(ok)}    Lignes extraites : {len(df)}",
                 fontsize=10, color=accent); y -= .05
        fig.text(.08, y, "Ce qu'il faut retenir", fontsize=12, color=fonce, weight="bold"); y -= .03
        for p in points or ["Aucune donnée extraite pour cette étude."]:
            bloc = fill("• " + nettoyer(p), 95)
            fig.text(.08, y, bloc, fontsize=9.5, va="top")
            y -= .022 * (bloc.count("\n") + 1) + .012
        pdf.savefig(fig); plt.close(fig)

        if not df.empty:
            cols = [x for x in df.columns if x != "url_source"][:6]
            extrait = df[cols].head(30).map(lambda v: "" if v is None or (isinstance(v, float) and v != v) else str(v)[:28])
            fig, ax = plt.subplots(figsize=(11.69, 8.27))
            ax.axis("off")
            ax.set_title(f"Extrait du tableau ({min(30, len(df))} / {len(df)} lignes)", color=fonce, weight="bold",
                         loc="left")
            t = ax.table(cellText=extrait.values, colLabels=cols, loc="upper left", cellLoc="left")
            t.auto_set_font_size(False); t.set_fontsize(7); t.scale(1, 1.25)
            for (r, _), cell in t.get_celld().items():
                if r == 0:
                    cell.set_facecolor(fonce); cell.set_text_props(color="white", weight="bold")
                elif r % 2 == 0:
                    cell.set_facecolor(clair)
            pdf.savefig(fig); plt.close(fig)

            for col in colonnes_nombres(df, schema)[:3]:
                v = df.assign(_v=pd.to_numeric(df[col], errors="coerce")).dropna(subset=["_v"])
                fig, (a1, a2) = plt.subplots(1, 2, figsize=(11.69, 5))
                a1.hist(v["_v"], bins=15, color=accent); a1.set_title(f"Distribution de {col}", color=fonce)
                moy = v.groupby("domaine")["_v"].mean().sort_values()
                a2.barh(moy.index, moy.values, color=fonce); a2.set_title(f"{col} moyen par site", color=fonce)
                fig.tight_layout(); pdf.savefig(fig); plt.close(fig)
    return tampon.getvalue()


def constats(c: dict) -> list[str]:
    """Points clés calculés sur les données (en attendant la synthèse rédigée par l'IA)."""
    df, schema, pages = c["donnees"], c["schema"], c["pages"]
    points = []
    entite = schema.get("entite", "éléments")
    if not df.empty:
        par_site = df["domaine"].value_counts()
        points.append(f"**{len(df)} {entite}(s)** relevé(s) sur **{par_site.size} site(s)** ; le plus fourni est "
                      f"**{par_site.index[0]}** ({par_site.iloc[0]} lignes).")
        col = colonne_prix(df, schema)
        if col:
            moy = moyenne_par_site(df, col)
            v = pd.to_numeric(df[col], errors="coerce")
            texte = f"**{col}** : de {nombre(v.min())} à {nombre(v.max())}, moyenne {nombre(v.mean())}"
            if len(moy) > 1:
                ecart = (moy.min() - v.mean()) / v.mean() * 100
                texte = (f"**{moy.idxmin()} est le moins cher** en moyenne ({nombre(moy.min())}, {ecart:+.0f} % par "
                         f"rapport à la moyenne) ; **{moy.idxmax()}** est le plus cher ({nombre(moy.max())}). " + texte)
            points.append(texte + ".")
        for col in [x["nom"] for x in schema.get("colonnes", [])[1:] if x["type"] in ("texte", "booleen")
                    and x["nom"] in df and 2 <= df[x["nom"]].astype(str).nunique() <= 30][:1]:
            top = df[col].astype(str).value_counts()
            points.append(f"**{col}** le plus fréquent : **{top.index[0]}** ({top.iloc[0]} sur {len(df)}).")
    if not pages.empty:
        bloques = pages.groupby("domaine")["bloque"].all()
        if bloques.any():
            points.append("Sites protégés (accès refusé) : " + ", ".join(bloques[bloques].index) + ".")
    return points


def commande_collecte(etat, nom: str, p: dict, urls: list[str], bibliotheque: Path, toutes: str) -> list[str]:
    """Arguments passés à « python -m radar.main » pour une collecte lancée depuis l'interface.

    `etat` est st.session_state (ou un simple dict dans les tests). La fonction ne lance rien :
    tests/test_app_commande.py vérifie que radar.main accepte chaque option produite ici.
    """
    cmd = ["--sujet", nom, "--objectif", p["objectif"],
           "--mots-cles", ",".join(p["mots"]), "--profondeur", str(etat["f_prof"]),
           "--max-pages", str(etat["f_pages"]), "--max-pages-ia", str(max(15, 2 * len(urls))), "--ia", etat["f_ia"],
           "--db", str(DB), "--rapport", "--export-csv"]
    if urls:
        cmd += ["--urls", ",".join(urls)]
    if etat["f_visible"]:
        cmd.append("--headful")
    if not etat["f_robots"]:
        cmd.append("--ignorer-robots")
    # Options complémentaires : passées seulement si l'utilisateur a changé la case (sinon la consigne décide)
    if not etat["f_youtube"]:
        cmd.append("--sans-youtube")
    if not etat["f_wikipedia"]:
        cmd.append("--sans-wikipedia")
    if etat["f_finance"]:
        cmd.append("--finance")
        noms = [x.strip() for x in etat["f_finance_noms"].split(",") if x.strip()]
        if noms:
            cmd += ["--finance-noms", ",".join(noms)]
    if etat["f_mes_sources"]:
        etiquettes = [x for x in etat["f_mes_sources"] if x != toutes]
        cmd += ["--mes-sources"] + ([] if toutes in etat["f_mes_sources"] or not etiquettes
                                    else [",".join(etiquettes)])
        cmd += ["--bibliotheque", str(bibliotheque)]
    if p.get("uniquement"):
        cmd.append("--uniquement-mes-sources")
    documents = [str(x) for x in (etat.get("f_documents") or [])]
    if documents:  # PDF lus comme des pages, CSV/Excel importés comme tableaux de l'étude
        cmd += ["--documents", *documents]
    return cmd


def enregistrer_joint(nom: str, contenu: bytes, ident: str = "", dossier: Path | None = None) -> Path:
    """Copie sur disque d'un fichier joint depuis l'interface, pour --documents ; renvoie son chemin.

    Le nom vient du navigateur : on n'en garde que la partie finale, sans accents ni caractères spéciaux.
    ValueError si l'extension n'est pas lue par radar.main."""
    dossier = Path(dossier) if dossier else JOINTS
    base = sans_accents(Path(str(nom).replace("\\", "/")).name)
    sur = re.sub(r"[^\w.\-]+", "_", base).strip("._") or "fichier"
    ext = Path(sur).suffix.lower().lstrip(".")
    if ext not in EXTENSIONS_JOINTES:
        raise ValueError(f"« {Path(str(nom)).name} » : format non pris en charge (PDF, CSV ou Excel .xlsx).")
    prefixe = re.sub(r"[^A-Za-z0-9\-]+", "", str(ident))[:12] or "joint"
    cible = dossier / f"{prefixe}__{sur}"  # préfixe : deux fichiers de même nom ne s'écrasent pas
    if not (cible.exists() and cible.stat().st_size == len(contenu)):  # pas de réécriture à chaque rafraîchissement
        dossier.mkdir(parents=True, exist_ok=True)
        cible.write_bytes(contenu)
    return cible


def nom_joint(chemin) -> str:
    """Nom affiché d'un fichier joint (sans le préfixe ajouté par enregistrer_joint)."""
    nom = Path(str(chemin)).name
    return nom.split("__", 1)[1] if "__" in nom else nom
