"""Questions et synthèses écrites sur les données d'une étude, sans rien inventer.

Question (« quel concurrent est le moins cher ? ») :
    1. l'IA écrit un petit plan (consigne_question) : un chiffre ou un tableau qui contient la réponse ;
    2. le code le vérifie et le calcule (tableaux.generer) ;
    3. l'IA formule la réponse à partir des résultats seuls (consigne_reponse, resultats_en_texte).

Synthèse (« résume la position de Jumia », « fais une analyse SWOT ») :
    1. le code rassemble le dossier de faits de l'étude (tableaux.faits.rassembler) ;
    2. l'IA rédige à partir du dossier seul, en citant les extraits par leur numéro (consigne_synthese).

Dans les deux cas, chiffres_non_verifies() signale les nombres de la réponse absents des données calculées.
Les appels à l'IA sont faits par radar/ia/tableaux.py (Abdellah) ; ce module fournit les consignes de
référence et les contrôles.
"""
from __future__ import annotations

import json
import re
import unicodedata

import pandas as pd

from .plan import EXEMPLE, FORMAT

MAX_LIGNES_RESULTAT = 30
TYPES_DEMANDE = ("etude", "tableau", "question", "synthese")


# --------------------------------------------------------------------------- classement de la demande
def _cle(texte: str) -> str:
    t = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode().lower()
    return " " + re.sub(r"[^a-z0-9?]+", " ", t).strip() + " "


INDICES = {
    "tableau": [r" (tableau|tableaux) de bord", r" dashboard", r" graphiques?", r" courbes?", r" camemberts?",
                r" diagrammes?", r" histogrammes?", r" visualis", r" trace ", r" montre moi", r" affiche",
                r" evolution", r" repartition", r" chart", r" plot"],
    "synthese": [r" resume", r" synthese", r" swot", r" recommand", r" bilan", r" points? forts?",
                 r" points? faibles?", r" conseill", r" strategie", r" summar",
                 r" (fais|faire|redige|rediger|ecris|ecrire|genere|generer|produis|prepare) (moi )?(un|une|le|la) "
                 r"(rapport|note|resume|synthese|analyse|compte rendu)"],
    "question": [r"\?", r"^ (quel|quelle|quels|quelles|combien|qui|ou|quand|pourquoi|comment|est ce|lequel|"
                 r"laquelle|what|which|how|who|is|are|does) "],
    "etude": [r" (collecte|collecter|cherche|chercher|trouve|trouver|recherche|scrape|crawl|surveille|"
              r"surveiller|lance|lancer|nouvelle etude|etudie|compare les prix|veille)"],
}


def classer_sans_ia(texte: str) -> str:
    """Type de demande par mots-clés, quand l'IA n'est pas disponible (ou pour la contrôler).
    Ordre de priorité : tableau de bord, synthèse, question, étude (défaut)."""
    t = _cle(texte)
    for type_ in ("tableau", "synthese", "question", "etude"):
        if any(re.search(m, t) for m in INDICES[type_]):
            return type_
    return "etude"


def consigne_classement(texte: str, etude_existante: bool = True) -> str:
    return f"""Un utilisateur d'une application de veille concurrentielle écrit : « {texte} »
{"Une étude (données collectées) est ouverte." if etude_existante else "Aucune étude n'est encore ouverte."}

Classe sa demande parmi :
- "etude" : lancer une nouvelle collecte de données (sites, presse, vidéos, bourse…) sur un sujet ;
- "tableau" : voir des graphiques ou un tableau de bord sur les données de l'étude ;
- "question" : une question précise dont la réponse est dans les données (un chiffre, un nom, une liste) ;
- "synthese" : un texte rédigé (résumé, analyse SWOT, recommandations, rapport) à partir des données.
S'il n'y a pas d'étude ouverte, seule "etude" est possible.

Réponds UNIQUEMENT en JSON : {{"type": "...", "raison": "une phrase"}}"""


# --------------------------------------------------------------------------- questions
def consigne_question(question: str, catalogue) -> str:
    return (f"Un utilisateur pose une question sur les données d'une étude de veille concurrentielle.\n\n"
            f"QUESTION : {question}\n\nCATALOGUE DES DONNÉES DISPONIBLES :\n{catalogue.decrire()}\n"
            "Écris le plan d'1 à 3 graphiques dont les résultats permettent de répondre à la question : de "
            "préférence un \"chiffre\" (un nombre), un \"tableau\" ou des \"barres\" triées avec une petite "
            "limite (pour « le moins cher », « le plus cité »…). Si la question ne peut pas être traitée avec ce "
            "catalogue, renvoie {\"graphiques\": [], \"remarque\": \"ce qui manque\"}.\n\n"
            f"{FORMAT}\nExemple de plan (pour une autre étude) :\n{json.dumps(EXEMPLE, ensure_ascii=False)}\n")


def resultats_en_texte(tdb) -> tuple[str, set[float]]:
    """Résultats calculés d'un tableau de bord, en texte pour l'IA, et les nombres qu'ils contiennent."""
    nombres: set[float] = set()
    blocs = []
    for r in tdb.resultats:
        g = r.graphique
        filtres = "; ".join(f"{f['colonne']} {f['operateur']} {f['valeur']}" for f in g["filtres"])
        entete = f"### {r.titre} (données : {g['donnees']}{', filtres : ' + filtres if filtres else ''})"
        if r.message:
            blocs.append(f"{entete}\n{r.message}")
            continue
        df = r.donnees.head(MAX_LIGNES_RESULTAT)
        lignes = [entete, " | ".join(map(str, df.columns))]
        for ligne in df.itertuples(index=False):
            cellules = []
            for v in ligne:
                if pd.api.types.is_number(v) and not pd.api.types.is_bool(v) and not pd.isna(v):
                    v = round(float(v), 2)
                    nombres.add(v)
                    cellules.append(f"{int(v)}" if v == int(v) else f"{v}")
                else:
                    cellules.append("" if v is None or (not isinstance(v, str) and pd.isna(v)) else str(v)[:80])
            lignes.append(" | ".join(cellules))
        if len(r.donnees) > MAX_LIGNES_RESULTAT:
            lignes.append(f"(… {len(r.donnees) - MAX_LIGNES_RESULTAT} lignes de plus)")
        blocs.append("\n".join(lignes))
    if tdb.remarque:
        blocs.append(f"Remarque : {tdb.remarque}")
    return "\n\n".join(blocs) + "\n", nombres


def consigne_reponse(question: str, resultats: str, passages: str = "") -> str:
    bloc = (f"\nPASSAGES DES PAGES COLLECTÉES, RETROUVÉS POUR CETTE QUESTION (à citer par leur numéro [n]) :\n"
            f"{passages}\n") if passages else ""
    return f"""QUESTION DE L'UTILISATEUR : {question}

RÉSULTATS CALCULÉS SUR LES DONNÉES DE SON ÉTUDE :
{resultats}{bloc}
Réponds à la question en français, en 1 à 4 phrases, UNIQUEMENT à partir de ces résultats{" et passages" if passages else ""} :
- reprends les nombres tels qu'ils apparaissent (tu peux arrondir, sans calcul nouveau) ;
- quand tu t'appuies sur un passage, cite son numéro entre crochets, ex. [2] ;
- si les résultats ne suffisent pas, dis-le clairement et ce qu'il faudrait collecter ;
- pas de connaissance extérieure, pas de supposition.

Réponds UNIQUEMENT en JSON : {{"reponse": "...", "complete": true, "sources": [numéros cités]}}
(complete = false si la réponse est partielle ou impossible)"""


# --------------------------------------------------------------------------- synthèses
def consigne_synthese(demande: str, faits) -> str:
    return f"""Tu es analyste en intelligence concurrentielle. Rédige ce que demande l'utilisateur.

DEMANDE : {demande}

DOSSIER DE FAITS (seule source autorisée) :
{faits.en_texte()}
Règles :
- utilise UNIQUEMENT le dossier : aucun chiffre, nom ou fait qui n'y figure pas ;
- reprends les nombres tels qu'ils sont écrits (pas de nouveaux calculs) ;
- cite les extraits par leur numéro entre crochets, ex. [2], quand tu t'appuies sur eux ;
- si le dossier ne permet pas de traiter une partie de la demande, dis-le dans la section concernée ;
- structure le texte en Markdown (titres ##, listes), 150 à 500 mots, en français ;
- pour une analyse SWOT : sections Forces, Faiblesses, Opportunités, Menaces. Les autres concurrents cités
  (part de voix), le sentiment et les tendances (mots-clés, séries datées) du dossier nourrissent les
  Opportunités et les Menaces : ne laisse une section vide que si le dossier n'a vraiment rien.

Réponds UNIQUEMENT en JSON : {{"titre": "...", "texte": "... (Markdown)", "sources": [numéros cités]}}"""


# --------------------------------------------------------------------------- contrôle des chiffres
_NOMBRE = re.compile(r"(?<![\w.,])[-+]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?(?![\w])|(?<![\w.,])[-+]?\d+(?:[.,]\d+)?(?![\w])")


def nombres_du_texte(texte: str) -> list[tuple[str, float]]:
    """Nombres écrits dans un texte (« 1 234,5 », « 8999 », « 12.5 % »), avec leur valeur."""
    trouves = []
    for m in _NOMBRE.finditer(texte or ""):
        brut = m.group(0)
        try:
            trouves.append((brut, float(re.sub(r"[ \u00a0\u202f]", "", brut).replace(",", "."))))
        except ValueError:
            continue
    return trouves


def nombres_des_passages(passages) -> set[float]:
    """Nombres écrits dans des passages de pages (RAG) : « 24 à 48 h », « 0 % sur 12 mois »… Une réponse qui
    les reprend ne les invente pas."""
    return {round(v, 2) for p in passages or [] for _, v in nombres_du_texte(getattr(p, "texte", str(p)))}


def chiffres_non_verifies(texte: str, nombres_connus: set[float], ignorer: str = "") -> list[str]:
    """Nombres de la réponse de l'IA qu'on ne retrouve pas dans les données calculées (à 1 % près).

    Sont ignorés : les années (1900 à 2100), les numéros d'extraits [n], les nombres de la demande (`ignorer`)
    et les nombres de 0 à 10 (énumérations : « 3 points forts »)."""
    texte = re.sub(r"\[\d+(?:\s*,\s*\d+)*\]", " ", texte or "")
    demandes = {v for _, v in nombres_du_texte(ignorer)}
    douteux = []
    for brut, v in nombres_du_texte(texte):
        if (v == int(v) and 1900 <= v <= 2100) or 0 <= v <= 10 or v in demandes:
            continue
        if any(abs(abs(v) - abs(n)) <= max(0.01 * abs(n), 0.05) for n in nombres_connus):   # « baisse de 33 % »
            continue
        if brut not in douteux:
            douteux.append(brut)
    return douteux
