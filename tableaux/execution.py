"""Exécution d'un plan vérifié : une requête SQL par graphique, construite ici à partir du catalogue.

Les noms de colonnes viennent du catalogue (jamais de l'IA) et les valeurs des filtres sont passées en
paramètres : la requête ne peut ni lire autre chose que la session, ni modifier la base (ouverte en lecture).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .catalogue import citer, construire
from .plan import libelle_valeur, verifier

UNITES = {"jour": "day", "semaine": "week", "mois": "month", "annee": "year"}


@dataclass
class Resultat:
    graphique: dict
    donnees: object = None          # DataFrame : colonnes x, [couleur], valeur (ou colonnes du tableau)
    message: str | None = None      # « aucune donnée », erreur d'exécution…

    @property
    def titre(self) -> str:
        return self.graphique["titre"]


@dataclass
class TableauDeBord:
    titre: str
    session_id: int
    resultats: list[Resultat] = field(default_factory=list)
    erreurs: list[str] = field(default_factory=list)            # graphiques écartés par la vérification
    avertissements: list[str] = field(default_factory=list)
    remarque: str = ""                                          # ce que l'IA n'a pas pu faire, selon elle


# --------------------------------------------------------------------------- SQL
def _agregat(g: dict, source) -> str:
    y = citer(g["y"]) if g.get("y") else None
    calcul = g["calcul"]
    if calcul == "compte":
        return "COUNT(*)" if y is None else f"COUNT({y})"
    if calcul == "compte_distinct":
        return f"COUNT(DISTINCT {y})"
    if calcul == "mediane":
        return source.mediane(y)
    return {"somme": "SUM", "moyenne": "AVG", "min": "MIN", "max": "MAX"}[calcul] + f"({y})"


def _filtres(g: dict) -> tuple[list[str], list]:
    conditions, params = [], []
    for f in g["filtres"]:
        col, op, v = citer(f["colonne"]), f["operateur"], f["valeur"]
        if op == "contient":
            conditions.append(f"CAST({col} AS VARCHAR) ILIKE ?")
            params.append(f"%{v}%")
        elif op == "dans":
            conditions.append(f"{col} IN ({', '.join('?' for _ in v)})")
            params.extend(v)
        else:
            conditions.append(f"{col} {'<>' if op == '!=' else op} ?")
            params.append(v)
    return conditions, params


def construire_sql(g: dict, sql_jeu: str, session_id: int, source) -> tuple[str, list]:
    """Requête d'un graphique vérifié. Retourne (sql, paramètres)."""
    conditions, params_filtres = _filtres(g)
    base = f"WITH jeu AS ({sql_jeu}) "
    params = [session_id]
    type_ = g["type"]

    if type_ == "chiffre":
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        return base + f"SELECT {_agregat(g, source)} AS valeur FROM jeu{where}", params + params_filtres

    if type_ == "nuage":
        cols = [citer(g["x"]), citer(g["y"])] + ([citer(g["couleur"])] if g.get("couleur") else [])
        where = conditions + [f"{citer(g['x'])} IS NOT NULL", f"{citer(g['y'])} IS NOT NULL"]
        return (base + f"SELECT {', '.join(cols)} FROM jeu WHERE {' AND '.join(where)} LIMIT {int(g['limite'])}",
                params + params_filtres)

    if type_ == "tableau" and not g.get("x"):
        cols = ", ".join(citer(c) for c in g["colonnes"])
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        ordre = ""
        if g.get("y") and g["tri"] != "aucun":
            ordre = f" ORDER BY {citer(g['y'])} {'DESC' if g['tri'] == 'decroissant' else 'ASC'} NULLS LAST"
        return base + f"SELECT {cols} FROM jeu{where}{ordre} LIMIT {int(g['limite'])}", params + params_filtres

    # barres, barres horizontales, camembert, courbe, tableau groupé
    x = citer(g["x"])
    x_expr = source.tronquer_date(x, UNITES[g["periode"]]) if g.get("periode") else x
    agg = _agregat(g, source)
    where = " AND ".join(conditions + [f"{x} IS NOT NULL"])
    if g["tri"] == "aucun" or type_ == "courbe":
        ordre = "x ASC" if type_ == "courbe" or g["tri"] == "aucun" else "valeur DESC"
    else:
        ordre = f"valeur {'DESC' if g['tri'] == 'decroissant' else 'ASC'} NULLS LAST"
    limite = int(g["limite"])

    if not g.get("couleur"):
        sql = (f"SELECT {x_expr} AS x, {agg} AS valeur FROM jeu WHERE {where} "
               f"GROUP BY 1 ORDER BY {ordre} LIMIT {limite}")
        return base + sql, params + params_filtres

    # Avec séries : on garde les « limite » catégories les plus fortes, puis toutes leurs séries
    coul = citer(g["couleur"])
    top = (f"SELECT {x_expr} AS x, {agg} AS valeur FROM jeu WHERE {where} GROUP BY 1 "
           f"ORDER BY {ordre if type_ != 'courbe' else 'x ASC'} LIMIT {limite}")
    sql = (f", haut AS ({top}) "
           f"SELECT {x_expr} AS x, {coul} AS serie, {agg} AS valeur FROM jeu "
           f"WHERE {where} AND {x_expr} IN (SELECT x FROM haut) GROUP BY 1, 2 ORDER BY 1, 2")
    return base + sql, params + params_filtres + params_filtres


# --------------------------------------------------------------------------- exécution
def executer(plan_verifie: dict, catalogue, requetes: dict, source) -> list[Resultat]:
    resultats = []
    for g in plan_verifie["graphiques"]:
        res = Resultat(g)
        try:
            sql, params = construire_sql(g, requetes[g["donnees"]], catalogue.session_id, source)
            df = source.executer(sql, params)
            df = _renommer(df, g)
            if df.empty or (g["type"] == "chiffre" and pd.isna(df.iloc[0, 0])):
                res.message = "Aucune donnée ne correspond à cette demande pour cette étude."
            res.donnees = df
        except Exception as exc:                                   # un graphique raté n'arrête pas les autres
            res.message = f"Graphique impossible à calculer : {exc}"
        resultats.append(res)
    return resultats


def _renommer(df, g: dict):
    """Noms lisibles pour l'affichage : x → nom de la colonne, valeur → « moyenne de prix »…"""
    if g["type"] in ("nuage",) or (g["type"] == "tableau" and not g.get("x")):
        return df
    noms = {"x": g["x"] + (f" ({g['periode']})" if g.get("periode") else "") if g.get("x") else "x",
            "serie": g.get("couleur") or "serie", "valeur": libelle_valeur(g)}
    return df.rename(columns=noms)


def generer(plan: dict, source, session_id: int | None = None) -> TableauDeBord:
    """Vérifie le plan contre le catalogue de l'étude, puis calcule chaque graphique."""
    catalogue, requetes = construire(source, session_id)
    verif = verifier(plan, catalogue)
    tdb = TableauDeBord(verif.plan.get("titre") or "Tableau de bord", catalogue.session_id,
                        erreurs=verif.erreurs, avertissements=verif.avertissements,
                        remarque=verif.plan.get("remarque", ""))
    if verif.valide:
        tdb.resultats = executer(verif.plan, catalogue, requetes, source)
    return tdb
