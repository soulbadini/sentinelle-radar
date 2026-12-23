"""Fichiers de données de l'utilisateur : CSV et Excel (ventes, prix relevés, enquête, export d'un outil…).

Chaque tableau (un CSV, ou une feuille d'un classeur Excel) devient un **jeu de données de l'étude**, à côté de
ceux qui viennent de la collecte : l'utilisateur fait ses demandes dessus comme sur le reste (« un graphique des
ventes par mois », « quel produit a la plus forte marge ? »). Le type de chaque colonne (texte, nombre, date,
booleen) est reconnu, y compris les nombres écrits à la française (« 1 234,50 DH ») et les dates jj/mm/aaaa.

Rangement (même principe que le tableau extrait par l'IA, lisible par DuckDB comme par PostgreSQL) :
- fichiers_importes        : un tableau par ligne (jeu, fichier, feuille, colonnes et leurs types) ;
- fichiers_importes_lignes : une ligne du tableau par ligne, ses valeurs en JSON.

Garde-fous : 20 Mo, 20 000 lignes, 50 colonnes et 5 feuilles au plus ; e-mails et téléphones masqués dans les
cellules ; seul le nom du fichier apparaît dans les journaux.

    python -m sources.fichiers ventes.xlsx releves.csv          # aperçu : colonnes et types reconnus
    python -m sources.fichiers ventes.xlsx --session 9          # ajout à une étude existante
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from sources.youtube import _TELEPHONE, masquer

EXTENSIONS = (".csv", ".tsv", ".txt", ".xlsx", ".xlsm")
MAX_MO = float(os.getenv("FICHIER_MAX_MO", 20))
MAX_LIGNES = int(os.getenv("FICHIER_MAX_LIGNES", 20000))
MAX_COLONNES = 50
MAX_FEUILLES = 5
MAX_CARACTERES = 500            # par cellule de texte
PART_MINI = 0.9                 # part des valeurs qui doivent se lire comme un nombre (ou une date) : sinon texte
PREFIXE = "fichier_"            # nom des jeux de données : fichier_ventes, fichier_releves_2025_feuil2…

VRAI = {"oui", "vrai", "true", "yes", "o", "x"}
FAUX = {"non", "faux", "false", "no", "n"}
_MONNAIES = re.compile(r"(?i)\s*(?:mad|dhs?|dh|eur|euros?|usd|fcfa|xof|€|\$|£)\s*")


class FichierIllisible(ValueError):
    """Le fichier ne peut pas servir à l'étude (format, taille, vide…)."""


@dataclass
class Tableau:
    jeu: str                                  # nom du jeu de données dans l'étude
    fichier: str
    feuille: str
    colonnes: list[dict]                      # [{"nom", "type"}]
    lignes: list[dict]                        # valeurs converties (nombre, date ISO, booléen, texte masqué)
    tronque: bool = False                     # plus de MAX_LIGNES lignes : la suite n'est pas lue
    remarques: list[str] = field(default_factory=list)


@dataclass
class ResultatFichiers:
    tableaux: list[Tableau] = field(default_factory=list)
    erreurs: list[str] = field(default_factory=list)

    def resume(self) -> str:
        texte = (f"{len(self.tableaux)} tableau(x) importé(s), "
                 f"{sum(len(t.lignes) for t in self.tableaux)} ligne(s)")
        return texte + (f", {len(self.erreurs)} fichier(s) non lu(s)" if self.erreurs else "")


# --------------------------------------------------------------------------- valeurs
def nombre(texte) -> float | None:
    """« 1 234,50 DH » -> 1234.5 ; « 1,234.50 » -> 1234.5 ; « 12 % » -> 12.0 ; sinon None."""
    if isinstance(texte, bool):
        return None
    if isinstance(texte, (int, float)):
        return None if texte != texte else float(texte)
    if _TELEPHONE.fullmatch(str(texte).strip()):
        return None                                 # un numéro de téléphone n'est pas un nombre (et sera masqué)
    t = _MONNAIES.sub("", str(texte).strip()).replace("\u00a0", " ").replace("\u202f", " ").rstrip("%").strip()
    t = t.replace(" ", "").replace("'", "")
    if not re.fullmatch(r"[+-]?[\d.,]*\d[\d.,]*", t):
        return None
    if "," in t and "." in t:                      # le dernier signe est la virgule décimale
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif t.count(",") == 1:
        t = t.replace(",", ".")
    elif t.count(",") > 1 or t.count(".") > 1:     # séparateurs de milliers seulement
        t = t.replace(",", "").replace(".", "")
    try:
        return float(t)
    except ValueError:
        return None


_FORMATS_DATE = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%y", "%Y-%m-%d %H:%M:%S",
                 "%d/%m/%Y %H:%M", "%Y-%m", "%m/%Y")


def date_iso(texte) -> str | None:
    """Date reconnue (jour en premier, comme en France et au Maroc) -> « aaaa-mm-jj » ; sinon None."""
    if isinstance(texte, (datetime, date)):            # cellule date d'Excel, pandas.Timestamp
        return texte.strftime("%Y-%m-%d")
    t = str(texte).strip()
    if not re.search(r"\d{1,4}[-/.]\d{1,2}", t):
        return None
    for fmt in _FORMATS_DATE:
        try:
            return datetime.strptime(t, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def booleen(texte) -> bool | None:
    if isinstance(texte, bool):
        return texte
    t = str(texte).strip().lower()
    return True if t in VRAI else False if t in FAUX else None


MANQUANTS = {"", "-", "--", "—", "n/a", "na", "nd", "n.d.", "nan", "null", "?", "#n/a", "#value!", "#div/0!"}


def _vide(v) -> bool:
    return v is None or (isinstance(v, float) and v != v) or (isinstance(v, str) and v.strip().lower() in MANQUANTS)


def deviner_type(valeurs: list) -> str:
    """texte, nombre, date ou booleen, d'après les valeurs non vides d'une colonne."""
    pleines = [v for v in valeurs if not _vide(v)]
    if not pleines:
        return "texte"
    n = len(pleines)
    if all(isinstance(v, bool) for v in pleines) or \
            all(isinstance(v, str) and booleen(v) is not None for v in pleines):
        return "booleen"
    if sum(nombre(v) is not None for v in pleines) >= PART_MINI * n:
        return "nombre"
    if sum(date_iso(v) is not None for v in pleines) >= PART_MINI * n:
        return "date"
    return "texte"


def convertir(v, type_col: str):
    if _vide(v):
        return None
    if type_col == "nombre":
        return nombre(v)
    if type_col == "date":
        return date_iso(v)
    if type_col == "booleen":
        return booleen(v)
    if isinstance(v, float) and v == int(v):
        v = int(v)                                  # code postal, référence : pas de « 20000.0 »
    return masquer(str(v).strip())[:MAX_CARACTERES]


# --------------------------------------------------------------------------- noms
def _slug(texte: str) -> str:
    t = unicodedata.normalize("NFKD", str(texte)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")


def nom_de_jeu(fichier: str, feuille: str = "", pris: set | None = None) -> str:
    base = _slug(Path(fichier).stem) or "donnees"
    if feuille:
        base += "_" + (_slug(feuille) or "feuille")
    nom = (PREFIXE + base)[:len(PREFIXE) + 32].rstrip("_")
    pris = pris if pris is not None else set()
    final, i = nom, 2
    while final in pris:
        final, i = f"{nom}_{i}", i + 1
    pris.add(final)
    return final


def noms_de_colonnes(entetes: list) -> list[str]:
    noms, vus = [], set()
    for i, e in enumerate(entetes, 1):
        nom = " ".join(str(e).split()) if not _vide(e) and not str(e).startswith("Unnamed:") else f"colonne_{i}"
        nom = nom[:60]
        final, k = nom, 2
        while final.lower() in vus:
            final, k = f"{nom}_{k}", k + 1
        vus.add(final.lower())
        noms.append(final)
    return noms


# --------------------------------------------------------------------------- lecture
def _texte_csv(contenu: bytes) -> str:
    for encodage in ("utf-8-sig", "cp1252"):
        try:
            return contenu.decode(encodage)
        except UnicodeDecodeError:
            continue
    raise FichierIllisible("encodage inconnu (enregistrer le fichier en UTF-8)")


def _lignes_csv(contenu: bytes) -> list[list[str]]:
    texte = _texte_csv(contenu)
    echantillon = texte[:20000]
    try:
        dialecte = csv.Sniffer().sniff(echantillon, delimiters=";,\t|")
        separateur = dialecte.delimiter
    except csv.Error:
        separateur = max(";,\t|", key=echantillon.count)
    return [l for l in csv.reader(io.StringIO(texte), delimiter=separateur)]


def _feuilles_excel(contenu: bytes) -> list[tuple[str, list[list]]]:
    try:
        import openpyxl
    except ImportError as exc:
        raise FichierIllisible("openpyxl n'est pas installé (docker compose build radar)") from exc
    try:
        classeur = openpyxl.load_workbook(io.BytesIO(contenu), read_only=True, data_only=True)
    except Exception as exc:
        raise FichierIllisible(f"classeur Excel illisible ({type(exc).__name__})") from exc
    feuilles = []
    for ws in classeur.worksheets:
        if getattr(ws, "sheet_state", "visible") != "visible":
            continue
        lignes = []
        for ligne in ws.iter_rows(values_only=True):
            lignes.append(list(ligne))
            if len(lignes) > MAX_LIGNES + 1:
                break
        feuilles.append((ws.title, lignes))
    classeur.close()
    return feuilles


def tableau_depuis_lignes(lignes: list[list], fichier: str, feuille: str = "", pris: set | None = None) -> Tableau:
    """Première ligne non vide = en-têtes ; lignes et colonnes entièrement vides retirées."""
    lignes = [l for l in lignes if any(not _vide(v) for v in l)]
    if len(lignes) < 2:
        raise FichierIllisible("aucune ligne de données sous les en-têtes")
    largeur = max(len(l) for l in lignes)
    lignes = [list(l) + [None] * (largeur - len(l)) for l in lignes]
    utiles = [j for j in range(largeur) if any(not _vide(l[j]) for l in lignes)]
    remarques = []
    if len(utiles) > MAX_COLONNES:
        remarques.append(f"{len(utiles)} colonnes : les {MAX_COLONNES} premières sont gardées")
        utiles = utiles[:MAX_COLONNES]
    entetes = noms_de_colonnes([lignes[0][j] for j in utiles])
    donnees = [[l[j] for j in utiles] for l in lignes[1:]]
    tronque = len(donnees) > MAX_LIGNES
    if tronque:
        remarques.append(f"plus de {MAX_LIGNES} lignes : la suite n'est pas lue")
        donnees = donnees[:MAX_LIGNES]
    types = [deviner_type([l[j] for l in donnees]) for j in range(len(entetes))]
    valeurs = [{nom: convertir(l[j], t) for j, (nom, t) in enumerate(zip(entetes, types))} for l in donnees]
    return Tableau(nom_de_jeu(fichier, feuille, pris), fichier, feuille,
                   [{"nom": n, "type": t} for n, t in zip(entetes, types)], valeurs, tronque, remarques)


def lire(contenu: bytes, fichier: str, pris: set | None = None) -> list[Tableau]:
    """Tableaux d'un fichier CSV ou Excel. Lève FichierIllisible si rien n'est utilisable."""
    if len(contenu) > MAX_MO * 1024 * 1024:
        raise FichierIllisible(f"{fichier} : plus de {MAX_MO:g} Mo")
    extension = Path(fichier).suffix.lower()
    pris = pris if pris is not None else set()
    try:
        if extension in (".xlsx", ".xlsm"):
            feuilles = _feuilles_excel(contenu)
            tableaux, ignorees = [], []
            for nom, lignes in feuilles:
                if len(tableaux) == MAX_FEUILLES:
                    ignorees.append(nom)
                    continue
                try:
                    tableaux.append(tableau_depuis_lignes(lignes, fichier, nom if len(feuilles) > 1 else "", pris))
                except FichierIllisible:
                    continue                                 # feuille vide ou de mise en page
            if not tableaux:
                raise FichierIllisible("aucune feuille ne contient un tableau")
            if ignorees:
                tableaux[-1].remarques.append(f"feuilles non lues (plus de {MAX_FEUILLES}) : {', '.join(ignorees)}")
            return tableaux
        if extension in (".csv", ".tsv", ".txt"):
            return [tableau_depuis_lignes(_lignes_csv(contenu), fichier, "", pris)]
        if extension == ".xls":
            raise FichierIllisible("ancien format Excel .xls : l'enregistrer en .xlsx ou en .csv")
        raise FichierIllisible(f"format {extension or 'inconnu'} non pris en charge (CSV ou Excel .xlsx)")
    except FichierIllisible as exc:
        message = str(exc)
        raise FichierIllisible(message if message.startswith(fichier) else f"{fichier} : {message}") from None


def fichiers_de_donnees(chemins) -> list[Path]:
    """Fichiers CSV et Excel désignés : fichiers donnés et ceux des dossiers donnés (sans les sous-dossiers)."""
    trouves = []
    for c in chemins:
        p = Path(c)
        if p.is_dir():
            trouves += sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in EXTENSIONS
                              and not f.name.startswith("~$"))           # fichier de verrou d'Excel ouvert
        elif p.is_file() and p.suffix.lower() in EXTENSIONS + (".xls",):
            trouves.append(p)
    return list(dict.fromkeys(trouves))


def importer(chemins) -> ResultatFichiers:
    res, pris = ResultatFichiers(), set()
    for f in fichiers_de_donnees(chemins):
        try:
            res.tableaux += lire(f.read_bytes(), f.name, pris)
        except FichierIllisible as exc:
            res.erreurs.append(str(exc))
        except OSError as exc:
            res.erreurs.append(f"{f.name} : {type(exc).__name__}")
    return res


# --------------------------------------------------------------------------- base de l'étude
SQL_TABLES = (
    """CREATE TABLE IF NOT EXISTS fichiers_importes (
        session_id INTEGER, jeu VARCHAR, fichier VARCHAR, feuille VARCHAR, colonnes_json VARCHAR,
        nb_lignes INTEGER, date_import TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS fichiers_importes_lignes (
        session_id INTEGER, jeu VARCHAR, numero INTEGER, donnees VARCHAR)""",
)


def enregistrer(con, session_id: int, tableaux: list[Tableau]) -> int:
    """Range les tableaux dans la base de l'étude. Un tableau déjà importé (même nom de jeu) est remplacé.
    Retourne le nombre de lignes enregistrées."""
    for sql in SQL_TABLES:
        con.execute(sql)
    total = 0
    maintenant = datetime.now()
    for t in tableaux:
        con.execute("DELETE FROM fichiers_importes WHERE session_id = ? AND jeu = ?", [session_id, t.jeu])
        con.execute("DELETE FROM fichiers_importes_lignes WHERE session_id = ? AND jeu = ?", [session_id, t.jeu])
        con.execute("INSERT INTO fichiers_importes VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [session_id, t.jeu, t.fichier, t.feuille, json.dumps(t.colonnes, ensure_ascii=False),
                     len(t.lignes), maintenant])
        if t.lignes:
            con.executemany("INSERT INTO fichiers_importes_lignes VALUES (?, ?, ?, ?)",
                            [[session_id, t.jeu, i, json.dumps(l, ensure_ascii=False)]
                             for i, l in enumerate(t.lignes, 1)])
        total += len(t.lignes)
    return total


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="python -m sources.fichiers", description="Fichiers CSV et Excel de l'utilisateur")
    p.add_argument("fichiers", nargs="*", default=["data/documents"], help="Fichiers ou dossiers (défaut : data/documents/)")
    p.add_argument("--session", type=int, help="Ajouter les tableaux à cette étude (sinon : aperçu seulement)")
    p.add_argument("--db", default="data/scraping.duckdb")
    a = p.parse_args(argv)
    res = importer(a.fichiers)
    for t in res.tableaux:
        print(f"- {t.jeu} ({t.fichier}{' / ' + t.feuille if t.feuille else ''}) : {len(t.lignes)} ligne(s)")
        print("  " + ", ".join(f"{c['nom']} ({c['type']})" for c in t.colonnes))
        for r in t.remarques:
            print(f"  ! {r}")
    for e in res.erreurs:
        print(f"! {e}")
    print(res.resume())
    if a.session is not None and res.tableaux:
        import duckdb
        con = duckdb.connect(a.db)
        try:
            if con.execute("SELECT COUNT(*) FROM sessions_scraping WHERE session_id = ?", [a.session]).fetchone()[0] == 0:
                print(f"! Étude n°{a.session} introuvable")
                return 1
            print(f"{enregistrer(con, a.session, res.tableaux)} ligne(s) ajoutée(s) à l'étude n°{a.session}")
        finally:
            con.close()
    return 0 if res.tableaux else 1


if __name__ == "__main__":
    raise SystemExit(main())
