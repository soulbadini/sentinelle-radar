"""Plan d'un tableau de bord : ce que l'IA écrit, et sa vérification avant toute requête.

L'IA ne touche jamais la base : elle décrit les graphiques voulus dans un plan JSON, et verifier() le contrôle
contre le catalogue de l'étude (jeux de données, colonnes, types, calculs, filtres). Un graphique incorrect est
écarté avec une explication ; les autres sont gardés. Aucun SQL ne vient de l'IA.

Format (voir FORMAT, à mettre dans la consigne de l'IA) :

{"titre": "Prix et sentiment des concurrents",
 "graphiques": [
   {"titre": "Prix moyen par marque", "type": "barres", "donnees": "lignes",
    "x": "marque", "y": "prix", "calcul": "moyenne", "couleur": null,
    "filtres": [{"colonne": "devise", "operateur": "=", "valeur": "MAD"}],
    "tri": "decroissant", "limite": 15, "periode": null, "colonnes": null}
 ]}
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

TYPES_GRAPHIQUE = ("barres", "barres_horizontales", "courbe", "camembert", "nuage", "tableau", "chiffre")
CALCULS = ("compte", "compte_distinct", "somme", "moyenne", "mediane", "min", "max")
OPERATEURS = ("=", "!=", ">", ">=", "<", "<=", "contient", "dans")
TRIS = ("decroissant", "croissant", "aucun")
PERIODES = ("jour", "semaine", "mois", "annee")
MAX_GRAPHIQUES = 8
LIMITE_DEFAUT = {"camembert": 8, "courbe": 1000, "nuage": 500, "tableau": 50}

SYNONYMES = {
    "type": {"bar": "barres", "barre": "barres", "histogramme": "barres", "colonnes": "barres",
             "barh": "barres_horizontales", "barres_horizontale": "barres_horizontales",
             "line": "courbe", "ligne": "courbe", "lignes": "courbe", "evolution": "courbe", "courbes": "courbe",
             "pie": "camembert", "donut": "camembert", "secteurs": "camembert", "anneau": "camembert",
             "scatter": "nuage", "nuage_de_points": "nuage", "points": "nuage",
             "table": "tableau", "liste": "tableau", "kpi": "chiffre", "indicateur": "chiffre",
             "nombre": "chiffre", "metrique": "chiffre", "chiffre_cle": "chiffre"},
    "calcul": {"count": "compte", "nombre": "compte", "comptage": "compte", "count_distinct": "compte_distinct",
               "sum": "somme", "total": "somme", "avg": "moyenne", "mean": "moyenne", "average": "moyenne",
               "median": "mediane", "minimum": "min", "maximum": "max"},
    "tri": {"desc": "decroissant", "descendant": "decroissant", "asc": "croissant", "ascendant": "croissant",
            "none": "aucun"},
    "periode": {"day": "jour", "jours": "jour", "week": "semaine", "month": "mois", "year": "annee",
                "an": "annee"},
    "operateur": {"==": "=", "egal": "=", "<>": "!=", "different": "!=", "like": "contient",
                  "contains": "contient", "in": "dans", "parmi": "dans"},
}


@dataclass
class Verification:
    plan: dict                                          # plan corrigé : seulement les graphiques valides
    erreurs: list[str] = field(default_factory=list)    # graphiques écartés (ou plan entier) et pourquoi
    avertissements: list[str] = field(default_factory=list)

    @property
    def valide(self) -> bool:
        return bool(self.plan.get("graphiques"))


def _cle(texte) -> str:
    t = unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode().lower().strip()
    return re.sub(r"[^a-z0-9<>=!]+", "_", t).strip("_")


def _choix(valeur, autorises, synonymes) -> str | None:
    if valeur is None:
        return None
    v = _cle(valeur) if not str(valeur).strip() in OPERATEURS else str(valeur).strip()
    v = synonymes.get(v, v)
    return v if v in autorises else None


def _trouver_colonne(jeu, nom):
    """Colonne du jeu, sans tenir compte des majuscules, accents et espaces."""
    if nom in (None, ""):
        return None
    cible = _cle(nom)
    return next((c for c in jeu.colonnes if _cle(c.nom) == cible), None)


def verifier(plan, catalogue) -> Verification:
    """Contrôle un plan proposé par l'IA ; retourne le plan corrigé, les erreurs et les avertissements."""
    if not isinstance(plan, dict) or not isinstance(plan.get("graphiques"), list):
        return Verification({"titre": "", "graphiques": []},
                            ["Plan illisible : un objet JSON avec une liste « graphiques » est attendu."])
    res = Verification({"titre": str(plan.get("titre") or "Tableau de bord")[:120], "graphiques": []})
    if plan.get("remarque"):
        res.plan["remarque"] = str(plan["remarque"])[:400]
    graphiques = plan["graphiques"]
    if len(graphiques) > MAX_GRAPHIQUES:
        res.avertissements.append(f"{len(graphiques)} graphiques demandés : seuls les {MAX_GRAPHIQUES} premiers "
                                  "sont gardés.")
    for i, g in enumerate(graphiques[:MAX_GRAPHIQUES], 1):
        nom = (g or {}).get("titre") if isinstance(g, dict) else None
        etiquette = f"Graphique {i}" + (f" « {nom} »" if nom else "")
        try:
            res.plan["graphiques"].append(_verifier_graphique(g, catalogue, res.avertissements, etiquette))
        except ValueError as exc:
            res.erreurs.append(f"{etiquette} écarté : {exc}")
    if not res.plan["graphiques"] and not res.erreurs:
        res.erreurs.append("Le plan ne contient aucun graphique.")
    return res


def _verifier_graphique(g, catalogue, avertissements, etiquette) -> dict:
    if not isinstance(g, dict):
        raise ValueError("ce n'est pas un objet JSON")
    type_ = _choix(g.get("type"), TYPES_GRAPHIQUE, SYNONYMES["type"])
    if not type_:
        raise ValueError(f"type « {g.get('type')} » inconnu (types possibles : {', '.join(TYPES_GRAPHIQUE)})")
    nom_jeu = _cle(g.get("donnees"))
    jeu = catalogue.jeu(nom_jeu)
    if jeu is None:
        raise ValueError(f"jeu de données « {g.get('donnees')} » inconnu (possibles : {', '.join(catalogue.jeux)})")
    if not jeu.nb_lignes:
        raise ValueError(f"le jeu de données « {jeu.nom} » est vide pour cette étude")

    def colonne(cle, obligatoire=False, types=None):
        brut = g.get(cle)
        if brut in (None, ""):
            if obligatoire:
                raise ValueError(f"« {cle} » est obligatoire pour un graphique de type {type_}")
            return None
        c = _trouver_colonne(jeu, brut)
        if c is None:
            raise ValueError(f"colonne « {brut} » absente de « {jeu.nom} » "
                             f"(colonnes : {', '.join(c.nom for c in jeu.colonnes)})")
        if types and c.type not in types:
            raise ValueError(f"la colonne « {c.nom} » est de type {c.type}, il faut : {' ou '.join(types)}")
        return c

    sortie = {"titre": str(g.get("titre") or "").strip()[:120], "type": type_, "donnees": jeu.nom,
              "x": None, "y": None, "calcul": None, "couleur": None, "filtres": [], "tri": "decroissant",
              "limite": LIMITE_DEFAUT.get(type_, 20), "periode": None, "colonnes": None}
    calcul = _choix(g.get("calcul"), CALCULS, SYNONYMES["calcul"])
    if g.get("calcul") and not calcul:
        raise ValueError(f"calcul « {g.get('calcul')} » inconnu (possibles : {', '.join(CALCULS)})")

    if type_ == "nuage":
        x = colonne("x", True, ("nombre", "date"))
        y = colonne("y", True, ("nombre",))
        coul = colonne("couleur")
        sortie.update(x=x.nom, y=y.nom, couleur=coul.nom if coul else None, tri="aucun")
    elif type_ == "chiffre":
        y = colonne("y")
        calcul = calcul or ("compte" if y is None else "moyenne")
        _controler_calcul(calcul, y)
        sortie.update(y=y.nom if y else None, calcul=calcul, tri="aucun", limite=1)
    elif type_ == "tableau" and not g.get("x"):
        noms = g.get("colonnes") or [c.nom for c in jeu.colonnes][:8]
        if not isinstance(noms, list):
            raise ValueError("« colonnes » doit être une liste de noms")
        cols = []
        for n in noms[:12]:
            c = _trouver_colonne(jeu, n)
            if c is None:
                raise ValueError(f"colonne « {n} » absente de « {jeu.nom} »")
            cols.append(c.nom)
        y = colonne("y")                                   # colonne de tri
        if y is None and _choix(g.get("tri"), TRIS, SYNONYMES["tri"]) in ("croissant", "decroissant"):
            y = colonne_de_tri(jeu, cols, g.get("filtres"))  # tri demandé sans colonne : on la déduit
            if y is not None:
                avertissements.append(f"{etiquette} : tableau trié sur « {y.nom} » (colonne de tri non précisée).")
        sortie.update(colonnes=cols, y=y.nom if y else None, tri=_tri(g, "decroissant" if y else "aucun"))
    else:                                                  # barres, courbe, camembert, tableau groupé
        types_x = ("date", "nombre") if type_ == "courbe" else None
        x = colonne("x", True, types_x)
        y = colonne("y")
        calcul = calcul or ("compte" if y is None else ("somme" if type_ == "camembert" else "moyenne"))
        _controler_calcul(calcul, y)
        coul = colonne("couleur") if type_ != "camembert" else None
        if g.get("couleur") and type_ == "camembert":
            avertissements.append(f"{etiquette} : « couleur » ignorée pour un camembert.")
        if coul is not None and coul.nom == x.nom:
            coul = None
        periode = _choix(g.get("periode"), PERIODES, SYNONYMES["periode"])
        if periode and x.type != "date":
            avertissements.append(f"{etiquette} : « periode » ignorée, « {x.nom} » n'est pas une date.")
            periode = None
        sortie.update(x=x.nom, y=y.nom if y else None, calcul=calcul, couleur=coul.nom if coul else None,
                      periode=periode, tri="croissant" if type_ == "courbe" else _tri(g, "decroissant"))

    limite = g.get("limite")
    if limite not in (None, "") and type_ != "chiffre":
        try:
            sortie["limite"] = max(1, min(int(limite), 1000))
        except (TypeError, ValueError):
            avertissements.append(f"{etiquette} : limite « {limite} » ignorée.")
    sortie["filtres"] = [_verifier_filtre(f, jeu) for f in (g.get("filtres") or [])[:10]]
    if not sortie["titre"]:
        sortie["titre"] = titre_par_defaut(sortie)
    return sortie


RE_PRIX = re.compile(r"prix|price|montant|tarif|cout|co[uû]t|valeur|amount")


def colonne_de_tri(jeu, colonnes: list[str], filtres) -> "object | None":
    """Colonne numérique sur laquelle trier un tableau quand l'IA demande un tri sans la nommer (« le moins
    cher ») : d'abord celle d'un filtre numérique (« prix > 49 »), puis une colonne qui ressemble à un prix,
    puis la première colonne numérique affichée."""
    nombres = [c for c in jeu.colonnes if c.type == "nombre"]
    for f in filtres or []:
        c = _trouver_colonne(jeu, f.get("colonne")) if isinstance(f, dict) else None
        if c is not None and c.type == "nombre":
            return c
    affichees = [c for c in nombres if c.nom in colonnes]
    for c in affichees + nombres:
        if RE_PRIX.search(_cle(c.nom)):
            return c
    return affichees[0] if affichees else None


def _tri(g, defaut):
    t = _choix(g.get("tri"), TRIS, SYNONYMES["tri"])
    return t or defaut


def _controler_calcul(calcul, y):
    if calcul in ("somme", "moyenne", "mediane", "min", "max"):
        if y is None:
            raise ValueError(f"le calcul « {calcul} » demande une colonne « y »")
        if y.type != "nombre" and not (calcul in ("min", "max") and y.type == "date"):
            raise ValueError(f"le calcul « {calcul} » demande une colonne nombre, « {y.nom} » est de type {y.type}")
    if calcul == "compte_distinct" and y is None:
        raise ValueError("le calcul « compte_distinct » demande une colonne « y »")


def _verifier_filtre(f, jeu) -> dict:
    if not isinstance(f, dict):
        raise ValueError("un filtre doit être un objet {colonne, operateur, valeur}")
    c = _trouver_colonne(jeu, f.get("colonne"))
    if c is None:
        raise ValueError(f"filtre sur la colonne « {f.get('colonne')} », absente de « {jeu.nom} »")
    op = _choix(f.get("operateur", "="), OPERATEURS, SYNONYMES["operateur"])
    if not op:
        raise ValueError(f"opérateur « {f.get('operateur')} » inconnu (possibles : {', '.join(OPERATEURS)})")
    valeur = f.get("valeur")
    if op == "dans":
        valeur = valeur if isinstance(valeur, list) else [valeur]
        if not valeur or len(valeur) > 50:
            raise ValueError("« dans » demande une liste de 1 à 50 valeurs")
        valeur = [_valeur(v, c) for v in valeur]
    elif op == "contient":
        valeur = str(valeur)
    else:
        if op in (">", ">=", "<", "<=") and c.type in ("texte", "booleen"):
            raise ValueError(f"« {op} » n'a pas de sens sur la colonne {c.type} « {c.nom} »")
        valeur = _valeur(valeur, c)
    return {"colonne": c.nom, "operateur": op, "valeur": valeur}


def _valeur(v, colonne):
    if v is None or isinstance(v, (dict, list)):
        raise ValueError(f"valeur de filtre invalide pour « {colonne.nom} »")
    if colonne.type == "nombre":
        try:
            return float(str(v).replace(" ", "").replace(",", "."))
        except ValueError:
            raise ValueError(f"« {v} » n'est pas un nombre (colonne « {colonne.nom} »)") from None
    if colonne.type == "booleen":
        if isinstance(v, bool):
            return v
        s = _cle(v)
        if s in ("true", "vrai", "oui", "1"):
            return True
        if s in ("false", "faux", "non", "0"):
            return False
        raise ValueError(f"« {v} » n'est pas vrai/faux (colonne « {colonne.nom} »)")
    if colonne.type == "date":
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)):
            raise ValueError(f"« {v} » : date attendue au format AAAA-MM-JJ (colonne « {colonne.nom} »)")
    return str(v)


NOMS_CALCULS = {"compte": "nombre", "compte_distinct": "nombre distinct de", "somme": "total de",
                "moyenne": "moyenne de", "mediane": "médiane de", "min": "minimum de", "max": "maximum de"}


def libelle_valeur(g: dict) -> str:
    if g["calcul"] == "compte" or not g.get("y"):
        return "nombre"
    return f"{NOMS_CALCULS[g['calcul']]} {g['y']}"


def titre_par_defaut(g: dict) -> str:
    if g["type"] == "nuage":
        return f"{g['y']} selon {g['x']}"
    if g["type"] == "chiffre":
        return libelle_valeur(g).capitalize()
    if g["type"] == "tableau" and not g.get("x"):
        return f"Données : {g['donnees']}"
    return f"{libelle_valeur(g).capitalize()} par {g['x']}"


FORMAT = """Réponds UNIQUEMENT par un objet JSON de cette forme :
{"titre": "...", "graphiques": [ {graphique}, ... ]}   (1 à 8 graphiques)

Chaque graphique :
- "titre" : court, en français ;
- "type" : "barres", "barres_horizontales", "courbe" (évolution dans le temps), "camembert" (répartition),
  "nuage" (deux nombres l'un selon l'autre), "tableau" ou "chiffre" (un seul nombre clé) ;
- "donnees" : le nom d'un jeu de données du catalogue (jamais un jeu vide) ;
- "x" : la colonne en abscisse ou les catégories (obligatoire sauf pour "chiffre" ; une date pour "courbe") ;
- "y" : la colonne à calculer (nombre), ou null pour compter les lignes ;
- "calcul" : "compte", "compte_distinct", "somme", "moyenne", "mediane", "min" ou "max" ;
- "couleur" : une colonne pour séparer les séries (facultatif ; pas pour "camembert") ;
- "filtres" : liste de {"colonne": "...", "operateur": "=", "!=", ">", ">=", "<", "<=", "contient" ou "dans",
  "valeur": ...} ; pour "dans", une liste de valeurs ; les dates au format AAAA-MM-JJ ;
- "tri" : "decroissant", "croissant" ou "aucun" ; "limite" : nombre maximal de barres ou de lignes ;
  pour trier un "tableau", mets la colonne de tri dans "y" (ex. "le moins cher" : "y": "prix", "tri": "croissant") ;
- "periode" : "jour", "semaine", "mois" ou "annee" pour regrouper une courbe par date (facultatif) ;
- "colonnes" : pour un "tableau" sans "x", la liste des colonnes à montrer.

Règles :
- n'utilise QUE les jeux de données et les colonnes du catalogue, avec leur nom exact ;
- pour filtrer une colonne texte, reprends une des valeurs listées dans le catalogue ;
- si la demande porte sur une donnée absente du catalogue, ne l'invente pas : fais les graphiques possibles
  et explique ce qui manque dans "remarque" (champ facultatif du plan) ;
- pour les séries (pages vues, cours de bourse…), filtre toujours sur "indicateur" ;
- les jeux dont le nom commence par "fichier_" sont des tableaux importés par l'utilisateur (CSV, Excel) :
  quand la demande parle de ses fichiers ou de données qui n'y sont pas ailleurs (ventes, stocks…), utilise-les.
"""

EXEMPLE = {"titre": "Prix et réputation des concurrents", "graphiques": [
    {"titre": "Prix moyen par marque", "type": "barres", "donnees": "lignes", "x": "marque", "y": "prix",
     "calcul": "moyenne", "tri": "decroissant", "limite": 10},
    {"titre": "Sentiment des textes", "type": "camembert", "donnees": "sentiment", "x": "sentiment",
     "calcul": "compte"},
    {"titre": "Pages vues Wikipédia par jour", "type": "courbe", "donnees": "series", "x": "date",
     "y": "valeur", "calcul": "somme", "couleur": "nom",
     "filtres": [{"colonne": "indicateur", "operateur": "=", "valeur": "pages_vues"}]},
]}


def plan_par_defaut(catalogue) -> dict:
    """Tableau de bord proposé sans IA (essai, ou IA indisponible) : construit à partir du catalogue seul."""
    graphiques = []
    jeu = catalogue.jeu
    lignes = jeu("lignes")
    if lignes and lignes.nb_lignes:
        graphiques.append({"titre": f"Éléments extraits ({catalogue.entite})", "type": "chiffre", "donnees": "lignes"})
        nombres = [c for c in lignes.colonnes if c.type == "nombre"]
        groupes = [c for c in lignes.colonnes[1:] if c.type == "texte" and len(c.valeurs) >= 2]
        if nombres:
            par = groupes[0].nom if groupes else lignes.colonnes[-2].nom          # sinon par site
            graphiques.append({"type": "barres", "donnees": "lignes", "x": par, "y": nombres[0].nom,
                               "calcul": "moyenne", "limite": 15})
    if jeu("pages") and jeu("pages").nb_lignes:
        graphiques.append({"titre": "Pages collectées par site", "type": "barres_horizontales", "donnees": "pages",
                           "x": "domaine", "limite": 15})
    if jeu("sentiment") and jeu("sentiment").nb_lignes:
        graphiques.append({"titre": "Sentiment des textes", "type": "camembert", "donnees": "sentiment",
                           "x": "sentiment"})
    if jeu("concurrents") and jeu("concurrents").nb_lignes:
        graphiques.append({"titre": "Concurrents les plus cités", "type": "barres_horizontales",
                           "donnees": "concurrents", "x": "concurrent", "y": "occurrences", "calcul": "somme",
                           "limite": 10})
    series = jeu("series")
    if series and series.nb_lignes:
        indicateurs = series.colonne("indicateur").valeurs if series.colonne("indicateur") else []
        for ind, titre in (("pages_vues", "Pages vues Wikipédia par jour"), ("cours_cloture", "Cours de bourse")):
            if ind in indicateurs:
                graphiques.append({"titre": titre, "type": "courbe", "donnees": "series", "x": "date",
                                   "y": "valeur", "calcul": "somme", "couleur": "nom",
                                   "filtres": [{"colonne": "indicateur", "operateur": "=", "valeur": ind}]})
    for nom, j in catalogue.jeux.items():                  # tableaux importés par l'utilisateur
        if nom.startswith("fichier_") and j.nb_lignes:
            graphiques.append(graphique_par_defaut(nom, j))
    return {"titre": "Vue d'ensemble de l'étude", "graphiques": graphiques[:MAX_GRAPHIQUES]}


def graphique_par_defaut(nom: str, jeu) -> dict:
    """Un graphique simple pour un tableau importé : évolution, moyenne par catégorie, ou nombre de lignes."""
    nombres = [c.nom for c in jeu.colonnes if c.type == "nombre"]
    dates = [c.nom for c in jeu.colonnes if c.type == "date"]
    groupes = [c.nom for c in jeu.colonnes if c.type == "texte" and 2 <= len(c.valeurs) <= 12]
    if dates and nombres:
        return {"titre": f"{nombres[0]} par mois", "type": "courbe", "donnees": nom, "x": dates[0],
                "y": nombres[0], "calcul": "somme", "periode": "mois"}
    if groupes and nombres:
        return {"titre": f"{nombres[0]} moyen par {groupes[0]}", "type": "barres", "donnees": nom,
                "x": groupes[0], "y": nombres[0], "calcul": "moyenne", "tri": "decroissant", "limite": 12}
    if groupes:
        return {"titre": f"Lignes par {groupes[0]}", "type": "barres", "donnees": nom, "x": groupes[0],
                "calcul": "compte", "tri": "decroissant", "limite": 12}
    return {"titre": f"Lignes du tableau {nom.removeprefix('fichier_')}", "type": "chiffre", "donnees": nom}
