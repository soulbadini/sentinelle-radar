"""Catalogue des données d'une étude : ce qu'un tableau de bord a le droit d'utiliser.

Chaque jeu de données est une requête sur la base (DuckDB aujourd'hui), filtrée sur une session. Le catalogue
donne ses colonnes, leur type (texte, nombre, date, booleen), le nombre de lignes et, pour les colonnes texte
peu variées, les valeurs présentes : l'IA s'en sert pour choisir des filtres qui existent vraiment.

Jeux de données :
- lignes      : le tableau extrait par l'IA (colonnes décidées pour l'étude) + domaine et url_source ;
- pages       : les pages collectées (site, YouTube, Wikipédia, bourse), score de pertinence, nombre de mots… ;
- sentiment   : langue et sentiment des textes (articles, avis, vidéos) ;
- concurrents : concurrents cités et nombre de mentions ;
- mots_cles   : occurrences des mots-clés par site ;
- series      : séries datées (pages vues Wikipédia, vues YouTube, cours de bourse…) ;
- fichier_…   : un jeu par tableau importé par l'utilisateur (CSV, feuille Excel : sources/fichiers.py).
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

TYPES = ("texte", "nombre", "date", "booleen")
MAX_VALEURS = 12            # valeurs listées pour une colonne texte (au-delà : colonne trop variée)


@dataclass
class Colonne:
    nom: str
    type: str
    description: str = ""
    valeurs: list = field(default_factory=list)     # valeurs présentes si elles sont peu nombreuses


@dataclass
class JeuDeDonnees:
    nom: str
    description: str
    colonnes: list[Colonne]
    nb_lignes: int = 0

    def colonne(self, nom: str) -> Colonne | None:
        return next((c for c in self.colonnes if c.nom == nom), None)


@dataclass
class Catalogue:
    session_id: int
    objectif: str
    entite: str
    jeux: dict[str, JeuDeDonnees]

    def jeu(self, nom: str) -> JeuDeDonnees | None:
        return self.jeux.get(nom)

    def en_dict(self) -> dict:
        return {"session_id": self.session_id, "objectif": self.objectif, "entite": self.entite,
                "jeux": {n: asdict(j) for n, j in self.jeux.items()}}

    def decrire(self) -> str:
        """Description texte, à mettre dans la consigne de l'IA."""
        lignes = [f"Étude n°{self.session_id} : {self.objectif}", ""]
        for j in self.jeux.values():
            if not j.nb_lignes:
                continue
            lignes.append(f'Jeu de données "{j.nom}" ({j.nb_lignes} lignes) : {j.description}')
            for c in j.colonnes:
                detail = f' - "{c.nom}" ({c.type})'
                if c.description:
                    detail += f" : {c.description}"
                if c.valeurs:
                    detail += " ; valeurs : " + ", ".join(json.dumps(v, ensure_ascii=False) for v in c.valeurs)
                lignes.append(detail)
            lignes.append("")
        vides = [j.nom for j in self.jeux.values() if not j.nb_lignes]
        if vides:
            lignes.append("Jeux de données vides pour cette étude (ne pas les utiliser) : " + ", ".join(vides))
        return "\n".join(lignes).strip() + "\n"


# --------------------------------------------------------------------------- définition des jeux de données
def _source(col: str = "p.moteur") -> str:
    return f"CASE WHEN {col} LIKE 'api-%' THEN substr({col}, 5) ELSE 'site' END"


FIXES = {
    "pages": ("pages collectées et leur pertinence pour l'objectif", [
        Colonne("source", "texte", "site, youtube, wikipedia ou finance"),
        Colonne("domaine", "texte", "site d'origine"),
        Colonne("titre", "texte", "titre de la page"),
        Colonne("url_source", "texte", "adresse de la page"),
        Colonne("score", "nombre", "pertinence pour l'objectif, de 0 à 100"),
        Colonne("nb_mots", "nombre", "longueur du texte"),
        Colonne("profondeur", "nombre", "nombre de clics depuis l'adresse de départ"),
        Colonne("statut_http", "nombre", "code de réponse du site"),
        Colonne("en_echec", "booleen", "page bloquée ou en erreur"),
        Colonne("date", "date", "jour de la collecte"),
    ], f"""SELECT {_source()} AS source, p.domaine AS domaine, p.titre AS titre, p.url_source AS url_source,
              p.score_pertinence_objectif AS score, p.nb_mots AS nb_mots, p.profondeur AS profondeur,
              p.statut_http AS statut_http, (p.bloque OR p.erreur IS NOT NULL) AS en_echec,
              CAST(p.date_scraping AS DATE) AS date
       FROM pages p WHERE p.session_id = ?"""),
    "sentiment": ("langue et sentiment des textes collectés (articles, avis, vidéos)", [
        Colonne("sentiment", "texte", "positif, neutre ou negatif"),
        Colonne("note_sentiment", "nombre", "de -1 (très négatif) à 1 (très positif)"),
        Colonne("langue", "texte", "code de langue (fr, en, ar…)"),
        Colonne("source", "texte", "site, youtube, wikipedia ou finance"),
        Colonne("domaine", "texte", "site d'origine"),
        Colonne("titre", "texte", "titre du texte"),
        Colonne("methode", "texte", "ia ou lexique"),
    ], f"""SELECT a.sentiment AS sentiment, a.note_sentiment AS note_sentiment, a.langue AS langue,
              {_source()} AS source, a.domaine AS domaine, p.titre AS titre, a.methode_sentiment AS methode
       FROM analyse_textes a LEFT JOIN pages p ON p.id = a.page_id
       WHERE a.session_id = ? AND a.sentiment IS NOT NULL"""),
    "concurrents": ("concurrents cités dans les pages collectées", [
        Colonne("concurrent", "texte", "nom du concurrent"),
        Colonne("occurrences", "nombre", "nombre de mentions dans une page"),
        Colonne("domaine", "texte", "site où il est cité"),
    ], """SELECT c.concurrent AS concurrent, c.occurrences AS occurrences, c.domaine AS domaine
       FROM concurrents_cites c WHERE c.session_id = ?"""),
    "mots_cles": ("occurrences des mots-clés de l'étude dans les pages", [
        Colonne("mot_cle", "texte", "mot-clé de l'étude"),
        Colonne("occurrences", "nombre", "nombre d'apparitions dans une page"),
        Colonne("domaine", "texte", "site"),
    ], """SELECT o.mot_cle AS mot_cle, o.occurrences AS occurrences, o.domaine AS domaine
       FROM occurrences_mots_cles o WHERE o.session_id = ?"""),
    "series": ("séries datées : pages vues Wikipédia par jour, vues et j'aime des vidéos YouTube, "
               "cours de bourse", [
        Colonne("source", "texte", "wikipedia, youtube, alpha_vantage…"),
        Colonne("nom", "texte", "entreprise, article ou vidéo suivie"),
        Colonne("indicateur", "texte", "pages_vues, vues, likes, nb_commentaires, cours_cloture, cours, "
                                      "variation_pct, capitalisation"),
        Colonne("date", "date", "jour de la mesure"),
        Colonne("valeur", "nombre", "valeur de l'indicateur"),
        Colonne("langue", "texte", "langue de l'article ou de la recherche"),
    ], """SELECT s.source AS source, s.nom AS nom, s.indicateur AS indicateur, s.date AS date,
              s.valeur AS valeur, s.langue AS langue
       FROM series_indicateurs s WHERE s.session_id = ?"""),
}
TABLE_DU_JEU = {"lignes": "donnees_extraites", "pages": "pages", "sentiment": "analyse_textes",
                "concurrents": "concurrents_cites", "mots_cles": "occurrences_mots_cles",
                "series": "series_indicateurs"}
_CONVERSION = {"nombre": "DOUBLE", "date": "DATE", "booleen": "BOOLEAN"}


def colonnes_lignes(schema: dict) -> list[Colonne]:
    """Colonnes du tableau extrait : celles décidées par l'IA pour l'étude, puis le site et l'adresse."""
    cols = [Colonne(c["nom"], c.get("type") if c.get("type") in TYPES else "texte", c.get("description", ""))
            for c in (schema or {}).get("colonnes", []) if c.get("nom")]
    noms = {c.nom for c in cols}
    cols.append(Colonne("domaine" if "domaine" not in noms else "site_source", "texte", "site d'origine"))
    cols.append(Colonne("url_source" if "url_source" not in noms else "adresse_source", "texte",
                        "page d'où vient la ligne"))
    return cols


def requete_lignes(colonnes: list[Colonne], source) -> str:
    """Une colonne SQL par colonne du schéma, lue dans le JSON de chaque ligne et convertie selon son type."""
    champs = []
    for c in colonnes[:-2]:
        brut = source.json_texte("d.donnees", c.nom)
        champs.append(f'{source.convertir(brut, _CONVERSION[c.type]) if c.type in _CONVERSION else brut} '
                      f'AS {citer(c.nom)}')
    champs.append(f"d.domaine AS {citer(colonnes[-2].nom)}")
    champs.append(f"d.url_source AS {citer(colonnes[-1].nom)}")
    return f"SELECT {', '.join(champs)} FROM donnees_extraites d WHERE d.session_id = ?"


def citer(nom: str) -> str:
    """Identifiant SQL entre guillemets (les noms viennent du catalogue, jamais directement de l'IA)."""
    return '"' + str(nom).replace('"', '""') + '"'


def construire(source, session_id: int | None = None) -> tuple[Catalogue, dict[str, str]]:
    """Catalogue d'une session (la dernière si None) et requête SQL de chaque jeu de données."""
    if session_id is None:
        session_id = source.derniere_session()
        if session_id is None:
            raise LookupError("Aucune étude dans la base.")
    info = source.session(session_id)
    if info is None:
        raise LookupError(f"Étude n°{session_id} introuvable.")
    schema = info.get("schema") or {}
    tables = source.tables()

    requetes: dict[str, str] = {}
    jeux: dict[str, JeuDeDonnees] = {}
    cols_lignes = colonnes_lignes(schema)
    definitions = {"lignes": (f"tableau extrait par l'IA : une ligne = un(e) {schema.get('entite', 'élément')}"
                              + (f" ({schema['criteres']})" if schema.get("criteres") else ""),
                              cols_lignes, requete_lignes(cols_lignes, source)), **FIXES}
    for nom, (description, colonnes, sql) in definitions.items():
        colonnes = [Colonne(**asdict(c)) for c in colonnes]          # copies : les valeurs varient par session
        jeu = JeuDeDonnees(nom, description, colonnes)
        jeux[nom] = jeu
        if TABLE_DU_JEU[nom] not in tables or (nom == "lignes" and not schema.get("colonnes")):
            continue
        requetes[nom] = sql
        jeu.nb_lignes = int(source.executer(f"SELECT COUNT(*) AS n FROM ({sql}) t", [session_id]).iloc[0, 0])
        if jeu.nb_lignes:
            _valeurs(source, sql, session_id, jeu)
    if "fichiers_importes" in tables and "fichiers_importes_lignes" in tables:
        for nom, description, colonnes, sql in jeux_importes(source, session_id):
            jeu = JeuDeDonnees(nom, description, colonnes)
            jeux[nom], requetes[nom] = jeu, sql
            jeu.nb_lignes = int(source.executer(f"SELECT COUNT(*) AS n FROM ({sql}) t", [session_id]).iloc[0, 0])
            if jeu.nb_lignes:
                _valeurs(source, sql, session_id, jeu)
    return Catalogue(session_id, info.get("objectif") or "", schema.get("entite", "élément"), jeux), requetes


RE_JEU_IMPORTE = re.compile(r"^fichier_[a-z0-9_]{1,48}$")       # noms produits par sources/fichiers.py


def jeux_importes(source, session_id: int) -> list[tuple[str, str, list[Colonne], str]]:
    """Tableaux importés par l'utilisateur pour cette étude : (nom, description, colonnes, requête)."""
    df = source.executer("SELECT jeu, fichier, feuille, colonnes_json FROM fichiers_importes "
                         "WHERE session_id = ? ORDER BY jeu", [session_id])
    jeux = []
    for r in df.itertuples():
        if not RE_JEU_IMPORTE.match(str(r.jeu)):          # le nom va dans la requête : seulement s'il est sûr
            continue
        try:
            brutes = json.loads(r.colonnes_json or "[]")
        except ValueError:
            continue
        colonnes = [Colonne(str(c["nom"]), c.get("type") if c.get("type") in TYPES else "texte")
                    for c in brutes if isinstance(c, dict) and c.get("nom")]
        if not colonnes:
            continue
        champs = []
        for c in colonnes:
            brut = source.json_texte("f.donnees", c.nom)
            champs.append(f"{source.convertir(brut, _CONVERSION[c.type]) if c.type in _CONVERSION else brut} "
                          f"AS {citer(c.nom)}")
        sql = (f"SELECT {', '.join(champs)} FROM fichiers_importes_lignes f "
               f"WHERE f.session_id = ? AND f.jeu = '{r.jeu}'")
        origine = f"« {r.fichier} »" + (f", feuille « {r.feuille} »" if r.feuille else "")
        jeux.append((str(r.jeu), f"tableau importé par l'utilisateur ({origine})", colonnes, sql))
    return jeux


def _valeurs(source, sql: str, session_id: int, jeu: JeuDeDonnees) -> None:
    for c in jeu.colonnes:
        if c.type not in ("texte", "booleen") or c.nom in ("titre", "url_source", "adresse_source"):
            continue
        df = source.executer(f"SELECT DISTINCT {citer(c.nom)} AS v FROM ({sql}) t "
                             f"WHERE {citer(c.nom)} IS NOT NULL LIMIT {MAX_VALEURS + 1}", [session_id])
        if 0 < len(df) <= MAX_VALEURS:
            c.valeurs = sorted((v.item() if hasattr(v, "item") else v for v in df["v"]), key=str)
