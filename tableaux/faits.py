"""Dossier de faits d'une étude : chiffres calculés sur la base et extraits des textes collectés.

C'est la seule matière donnée à l'IA pour rédiger une synthèse (résumé, SWOT, recommandations) : elle n'écrit
que ce qui est dans le dossier, et les chiffres de sa réponse sont ensuite comparés à ceux du dossier
(tableaux.reponses.chiffres_non_verifies).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .catalogue import citer, construire

MAX_LIGNES = 30         # lignes du tableau extrait recopiées dans le dossier
MAX_EXTRAITS = 8        # pages les plus pertinentes citées
TAILLE_EXTRAIT = 500    # caractères par extrait


@dataclass
class Faits:
    session_id: int
    objectif: str
    entite: str
    sections: dict[str, list[str]] = field(default_factory=dict)    # titre → lignes de texte
    nombres: set[float] = field(default_factory=set)                # tous les chiffres du dossier
    sources: list[dict] = field(default_factory=list)               # pages citées (titre, url)
    recherche: str = ""                                             # mode de recherche des passages (RAG)
    remarques: list[str] = field(default_factory=list)

    def en_texte(self) -> str:
        blocs = [f"ÉTUDE n°{self.session_id} : {self.objectif}"]
        for titre, lignes in self.sections.items():
            if lignes:
                blocs.append(f"## {titre}\n" + "\n".join(lignes))
        return "\n\n".join(blocs) + "\n"


def _n(v, faits: Faits, decimales: int = 2) -> str:
    """Nombre formaté à la française (1 234,5), et retenu pour le contrôle des chiffres."""
    if v is None or (isinstance(v, float) and v != v):
        return "inconnu"
    v = round(float(v), decimales)
    faits.nombres.add(v)
    if v == int(v):
        return f"{int(v):,}".replace(",", " ")
    return f"{v:,.{decimales}f}".rstrip("0").replace(",", " ").replace(".", ",")


def _est_nombre(v) -> bool:
    return pd.api.types.is_number(v) and not pd.api.types.is_bool(v)


def _cellule(v, faits: Faits) -> str:
    if _est_nombre(v):
        return _n(v, faits)
    if isinstance(v, pd.Timestamp) and v == v.normalize():
        return v.strftime("%Y-%m-%d")                 # une date, sans « 00:00:00 »
    return str(v)


def _pct(part, total, faits: Faits) -> str:
    return _n(100 * part / total, faits, 1) + " %" if total else "0 %"


def _resume_tableau(source, f: Faits, q, colonnes, premiere: int = 0, avec_dates: bool = False) -> list[str]:
    """Statistiques d'un tableau (nombres, répartitions, évolution par mois) et ses premières lignes.
    `q(select)` exécute une requête sur le tableau, nommé « jeu »."""
    nombres = [c.nom for c in colonnes if c.type == "nombre"]
    nombres = nombres[:6] if avec_dates else nombres
    groupes = [c.nom for c in colonnes[premiere:] if c.type == "texte" and 2 <= len(c.valeurs) <= 12]
    dates = [c.nom for c in colonnes if c.type == "date"]
    sec = []
    for col in nombres:
        s = q(f"SELECT COUNT({citer(col)}) AS n, AVG({citer(col)}) AS moy, MIN({citer(col)}) AS mini, "
              f"MAX({citer(col)}) AS maxi, {source.mediane(citer(col))} AS med, SUM({citer(col)}) AS total FROM jeu").iloc[0]
        sec.append(f"- {col} : {_n(s.n, f)} valeurs, moyenne {_n(s.moy, f)}, médiane {_n(s.med, f)}, "
                   f"min {_n(s.mini, f)}, max {_n(s.maxi, f)}" + (f", total {_n(s.total, f)}" if avec_dates else ""))
        for g in groupes[:2]:
            par = q(f"SELECT {citer(g)} AS g, COUNT(*) AS n, AVG({citer(col)}) AS moy FROM jeu "
                    f"WHERE {citer(g)} IS NOT NULL GROUP BY 1 ORDER BY 3 DESC NULLS LAST")
            sec.append(f"  - {col} moyen par {g} : " + " ; ".join(
                f"{r.g} {_n(r.moy, f)} ({_n(r.n, f)} él.)" for r in par.itertuples()))
    for g in groupes[:3]:
        par = q(f"SELECT {citer(g)} AS g, COUNT(*) AS n FROM jeu WHERE {citer(g)} IS NOT NULL "
                "GROUP BY 1 ORDER BY 2 DESC")
        total = par.n.sum()
        sec.append(f"- répartition par {g} : " + " ; ".join(
            f"{r.g} {_n(r.n, f)} ({_pct(r.n, total, f)})" for r in par.itertuples()))
    if avec_dates and dates and nombres:
        d, col = citer(dates[0]), citer(nombres[0])
        par = q(f"SELECT {source.tronquer_date(d, 'month')} AS mois, SUM({col}) AS total FROM jeu "
                f"WHERE {d} IS NOT NULL GROUP BY 1 ORDER BY 1 LIMIT 24")
        if not par.empty:
            sec.append(f"- {nombres[0]} par mois ({dates[0]}) : " + " ; ".join(
                f"{str(r.mois)[:7]} {_n(r.total, f)}" for r in par.itertuples()))
    cols = [c.nom for c in colonnes][:8]
    tab = q(f"SELECT {', '.join(citer(c) for c in cols)} FROM jeu LIMIT {MAX_LIGNES}")
    if not tab.empty:
        sec.append(f"- {min(len(tab), MAX_LIGNES)} premières lignes ({' | '.join(cols)}) :")
        for r in tab.itertuples(index=False):
            sec.append("  - " + " | ".join(_cellule(v, f) for v in r))
    return sec


def rassembler(source, session_id: int | None = None, demande: str | None = None, mode: str | None = None,
               embeddeur=None) -> Faits:
    """Dossier de faits d'une étude. Avec une demande, les extraits sont les passages retrouvés pour elle (RAG :
    BM25, FAISS ou les deux, voir tableaux.rag) ; sans demande, ce sont les pages les plus pertinentes."""
    catalogue, requetes = construire(source, session_id)
    sid = catalogue.session_id
    f = Faits(sid, catalogue.objectif, catalogue.entite)

    def q(jeu: str, select: str) -> pd.DataFrame:
        return source.executer(f"WITH jeu AS ({requetes[jeu]}) {select}", [sid])

    # Vue d'ensemble
    lignes = [f"- Élément étudié : {catalogue.entite}"]
    for nom, libelle in (("lignes", "éléments extraits"), ("pages", "pages collectées"),
                         ("sentiment", "textes analysés"), ("series", "mesures datées")):
        if nom in requetes:
            lignes.append(f"- {libelle} : {_n(catalogue.jeux[nom].nb_lignes, f)}")
    if "pages" in requetes:
        par_source = q("pages", "SELECT source, COUNT(*) AS n, COUNT(DISTINCT domaine) AS sites FROM jeu "
                                "GROUP BY 1 ORDER BY 2 DESC")
        lignes += [f"- source {r.source} : {_n(r.n, f)} pages, {_n(r.sites, f)} sites" for r in par_source.itertuples()]
    f.sections["Vue d'ensemble"] = lignes

    # Tableau extrait
    if "lignes" in requetes:
        f.sections[f"Tableau extrait (1 ligne = 1 {catalogue.entite})"] = _resume_tableau(
            source, f, lambda sql: q("lignes", sql), catalogue.jeux["lignes"].colonnes, premiere=1)

    # Tableaux importés par l'utilisateur (CSV, Excel)
    for nom, jeu in catalogue.jeux.items():
        if nom.startswith("fichier_") and nom in requetes and jeu.nb_lignes:
            sec = [f"- {jeu.description} : {_n(jeu.nb_lignes, f)} lignes"]
            sec += _resume_tableau(source, f, lambda sql, nom=nom: q(nom, sql), jeu.colonnes, avec_dates=True)
            f.sections[f"Tableau importé « {nom} »"] = sec

    # Sentiment
    if "sentiment" in requetes:
        rep = q("sentiment", "SELECT sentiment, COUNT(*) AS n, AVG(note_sentiment) AS note FROM jeu GROUP BY 1 "
                             "ORDER BY 2 DESC")
        total = rep.n.sum()
        sec = [f"- {r.sentiment} : {_n(r.n, f)} textes ({_pct(r.n, total, f)})" for r in rep.itertuples()]
        moy = q("sentiment", "SELECT AVG(note_sentiment) AS m FROM jeu").iloc[0, 0]
        sec.append(f"- note moyenne (de -1 à 1) : {_n(moy, f)}")
        par = q("sentiment", "SELECT source, COUNT(*) AS n, AVG(note_sentiment) AS m FROM jeu GROUP BY 1 ORDER BY 2 DESC")
        sec += [f"- source {r.source} : {_n(r.n, f)} textes, note moyenne {_n(r.m, f)}" for r in par.itertuples()]
        f.sections["Sentiment des textes"] = sec

    # Concurrents
    if "concurrents" in requetes:
        conc = q("concurrents", "SELECT concurrent, SUM(occurrences) AS n, COUNT(DISTINCT domaine) AS sites "
                                "FROM jeu GROUP BY 1 ORDER BY 2 DESC LIMIT 10")
        total = q("concurrents", "SELECT SUM(occurrences) FROM jeu").iloc[0, 0] or 0
        f.sections["Concurrents cités (part de voix)"] = [
            f"- {r.concurrent} : {_n(r.n, f)} mentions ({_pct(r.n, total, f)}), sur {_n(r.sites, f)} sites"
            for r in conc.itertuples()]

    # Mots-clés
    if "mots_cles" in requetes:
        mots = q("mots_cles", "SELECT mot_cle, SUM(occurrences) AS n FROM jeu GROUP BY 1 ORDER BY 2 DESC LIMIT 10")
        f.sections["Mots-clés les plus présents"] = [f"- {r.mot_cle} : {_n(r.n, f)}" for r in mots.itertuples()]

    # Séries datées
    if "series" in requetes:
        ser = q("series", """SELECT nom, indicateur, COUNT(*) AS n, MIN(date) AS debut, MAX(date) AS fin,
                                    arg_min(valeur, date) AS premiere, arg_max(valeur, date) AS derniere,
                                    MIN(valeur) AS mini, MAX(valeur) AS maxi, SUM(valeur) AS total
                             FROM jeu WHERE valeur IS NOT NULL GROUP BY 1, 2 ORDER BY 2, 1 LIMIT 30""")
        sec = []
        for r in ser.itertuples():
            ligne = f"- {r.nom} · {r.indicateur} : "
            if r.n > 1:
                var = (100 * (r.derniere - r.premiere) / r.premiere) if r.premiere else None
                ligne += (f"du {str(r.debut)[:10]} au {str(r.fin)[:10]}, de {_n(r.premiere, f)} à {_n(r.derniere, f)}"
                          + (f" ({'+' if var >= 0 else ''}{_n(var, f, 1)} %)" if var is not None else "")
                          + f", min {_n(r.mini, f)}, max {_n(r.maxi, f)}, total {_n(r.total, f)}")
            else:
                ligne += f"{_n(r.derniere, f)} le {str(r.fin)[:10]}"
            sec.append(ligne)
        f.sections["Séries datées (pages vues, vidéos, bourse)"] = sec

    # Passages retrouvés pour la demande (RAG)
    if demande and "pages" in requetes:
        from .rag import retrouver
        rech = retrouver(source, sid, demande, k=MAX_EXTRAITS, mode=mode, embeddeur=embeddeur)
        f.recherche, f.remarques = rech.mode, rech.remarques
        sec = []
        from .reponses import nombres_du_texte
        for i, p in enumerate(rech.passages, 1):
            sec.append(f"[{i}] {p.titre} ({p.url}) : {p.texte}")
            f.sources.append({"numero": i, "titre": p.titre, "url": p.url})
            f.nombres.update(round(v, 2) for _, v in nombres_du_texte(p.texte))   # chiffres cités des pages
        f.sections[f"Passages retrouvés pour la demande (recherche {rech.mode}, à citer par leur numéro)"] = sec
        return f

    # Extraits des pages les plus pertinentes (texte brut, pour les citations)
    if "pages" in requetes:
        ext = source.executer(
            "SELECT titre, url_source, domaine, score_pertinence_objectif AS score, contenu_markdown FROM pages "
            "WHERE session_id = ? AND NOT COALESCE(bloque, FALSE) AND erreur IS NULL AND contenu_markdown IS NOT NULL "
            f"ORDER BY score_pertinence_objectif DESC NULLS LAST LIMIT {MAX_EXTRAITS}", [sid])
        sec = []
        for i, r in enumerate(ext.itertuples(), 1):
            texte = " ".join(str(r.contenu_markdown).split())[:TAILLE_EXTRAIT]
            sec.append(f"[{i}] {r.titre or r.domaine} ({r.url_source}) : {texte}")
            f.sources.append({"numero": i, "titre": r.titre or r.domaine, "url": r.url_source})
        f.sections["Extraits des pages les plus pertinentes (à citer par leur numéro)"] = sec
    return f
