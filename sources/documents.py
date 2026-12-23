"""Documents PDF : rapports annuels, études de marché, catalogues… lus sans navigateur.

Deux origines :
- les PDF de la bibliothèque de l'utilisateur (type « Document PDF », par leur adresse) : téléchargés ;
- les fichiers déposés par l'utilisateur (`--documents fichier.pdf dossier/`, par défaut data/documents/).

Chaque PDF devient une page de l'étude (moteur « document-pdf ») dont le texte est rangé par page du document
(« ## Page 12 »). Il passe ensuite par le même chemin que les autres pages : nettoyage, pertinence, stockage,
extraction en tableau, dossier de faits et passages du RAG (BM25 et FAISS).

Garde-fous : taille et nombre de pages limités, e-mails et téléphones masqués, chemin local jamais journalisé
(seul le nom du fichier). Un PDF scanné (une image par page, sans texte) est signalé : pas de reconnaissance de
caractères ici.

    python -m sources.documents rapport.pdf data/documents/ https://exemple.ma/catalogue.pdf
"""
from __future__ import annotations

import argparse
import io
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

from sources.youtube import masquer

log = logging.getLogger(__name__)
logging.getLogger("pypdf").setLevel(logging.ERROR)      # avertissements de structure sans intérêt pour l'étude

MOTEUR = "document-pdf"
DOSSIER_PAR_DEFAUT = "data/documents"
MAX_MO = float(os.getenv("PDF_MAX_MO", 20))             # taille maximale d'un PDF
MAX_PAGES = int(os.getenv("PDF_MAX_PAGES", 30))         # pages lues par document (la suite est ignorée) : un
                                                        # rapport de 30 pages fait déjà ~100 passages RAG
MOTS_MIN = 20                                           # en dessous : PDF scanné ou vide


class DocumentIllisible(ValueError):
    """Le fichier n'est pas un PDF lisible (protégé, scanné, abîmé, trop gros…)."""


@dataclass
class Document:
    source: str                       # adresse du PDF, ou « document://nom.pdf » pour un fichier déposé
    nom: str                          # nom du fichier
    titre: str
    pages: list[str]                  # texte de chaque page lue (index 0 = page 1)
    nb_pages_total: int
    tronque: bool = False             # plus de MAX_PAGES pages : la suite n'est pas lue

    @property
    def nb_mots(self) -> int:
        return sum(len(t.split()) for t in self.pages)


@dataclass
class ResultatDocuments:
    documents: list[Document] = field(default_factory=list)
    erreurs: list[str] = field(default_factory=list)

    def resume(self) -> str:
        mots = sum(d.nb_mots for d in self.documents)
        texte = f"{len(self.documents)} PDF lu(s), {mots} mot(s)"
        return texte + (f", {len(self.erreurs)} non lu(s)" if self.erreurs else "")


# --------------------------------------------------------------------------- lecture
def _nettoyer(texte: str) -> str:
    """Recolle les mots coupés en fin de ligne et les lignes d'un même paragraphe."""
    texte = (texte or "").replace("\x00", "").replace("\r", "\n")
    texte = re.sub(r"(\w)-\n(\w)", r"\1\2", texte)              # « concur-\nrence » -> « concurrence »
    texte = re.sub(r"[ \t]+", " ", texte)
    texte = re.sub(r" *\n *", "\n", texte)
    texte = re.sub(r"(?<!\n)\n(?!\n)", " ", texte)              # retour à la ligne simple : même paragraphe
    return re.sub(r"\n{3,}", "\n\n", texte).strip()


def extraire(contenu: bytes, nom: str = "document.pdf", source: str = "") -> Document:
    """Texte d'un PDF, page par page. Lève DocumentIllisible si le fichier ne peut pas servir à l'étude."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:                                   # image Docker pas encore reconstruite
        raise DocumentIllisible("pypdf n'est pas installé (docker compose build radar)") from exc
    if len(contenu) > MAX_MO * 1024 * 1024:
        raise DocumentIllisible(f"{nom} : plus de {MAX_MO:g} Mo")
    if not contenu.lstrip()[:5].startswith(b"%PDF"):
        raise DocumentIllisible(f"{nom} : ce n'est pas un PDF")
    try:
        lecteur = PdfReader(io.BytesIO(contenu))
        if lecteur.is_encrypted and not lecteur.decrypt(""):     # protégé par un mot de passe
            raise DocumentIllisible(f"{nom} : PDF protégé par un mot de passe")
        total = len(lecteur.pages)
        pages = []
        for page in lecteur.pages[:MAX_PAGES]:
            try:
                pages.append(masquer(_nettoyer(page.extract_text() or "")))
            except Exception:                                    # une page abîmée n'empêche pas les autres
                pages.append("")
        meta = lecteur.metadata or {}
        titre = str(meta.get("/Title") or "").strip()
    except DocumentIllisible:
        raise
    except Exception as exc:                                     # structure abîmée, chiffrement inconnu…
        raise DocumentIllisible(f"{nom} : PDF illisible ({type(exc).__name__})") from exc
    doc = Document(source=source or f"document://{nom}", nom=nom,
                   titre=masquer(titre) if len(titre) > 3 else Path(nom).stem.replace("_", " ").replace("-", " "),
                   pages=pages, nb_pages_total=total, tronque=total > MAX_PAGES)
    if doc.nb_mots < MOTS_MIN:
        raise DocumentIllisible(f"{nom} : aucun texte lisible (document scanné ? pas de reconnaissance "
                                "de caractères)")
    return doc


def lire_fichier(chemin: str | os.PathLike) -> Document:
    chemin = Path(chemin)
    if chemin.stat().st_size > MAX_MO * 1024 * 1024:
        raise DocumentIllisible(f"{chemin.name} : plus de {MAX_MO:g} Mo")
    return extraire(chemin.read_bytes(), chemin.name)


def nom_depuis_url(url: str) -> str:
    nom = unquote(Path(urlsplit(url).path).name) or "document.pdf"
    return nom if nom.lower().endswith(".pdf") else nom + ".pdf"


def telecharger(url: str, client=None) -> Document:
    """Télécharge un PDF par le client poli des sources (délai par hôte, reprises, robot identifié)."""
    from sources.http import ClientPoli, SourceIndisponible
    client = client or ClientPoli(delai_min=1.0, reprises=1)
    try:
        rep = client.get(url, timeout=60)
    except SourceIndisponible as exc:
        raise DocumentIllisible(f"{nom_depuis_url(url)} : non téléchargé ({exc})") from exc
    return extraire(rep.content, nom_depuis_url(url), source=url)


def fichiers_pdf(chemins) -> list[Path]:
    """Fichiers .pdf désignés : fichiers donnés et PDF des dossiers donnés (sans les sous-dossiers)."""
    trouves = []
    for c in chemins:
        p = Path(c)
        if p.is_dir():
            trouves += sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() == ".pdf")
        elif p.is_file() and p.suffix.lower() == ".pdf":           # CSV, Excel : sources/fichiers.py
            trouves.append(p)
    return list(dict.fromkeys(trouves))


def collecter(urls=(), chemins=(), client=None) -> ResultatDocuments:
    res = ResultatDocuments()
    for url in dict.fromkeys(urls or []):
        try:
            res.documents.append(telecharger(url, client))
        except DocumentIllisible as exc:
            res.erreurs.append(str(exc))
    chemins = list(chemins or [])
    for c in chemins:
        if not Path(c).exists():
            res.erreurs.append(f"{Path(c).name} : introuvable")
    for f in fichiers_pdf(chemins):
        try:
            res.documents.append(lire_fichier(f))
        except (DocumentIllisible, OSError) as exc:
            res.erreurs.append(str(exc) if isinstance(exc, DocumentIllisible) else f"{f.name} : {type(exc).__name__}")
    return res


# --------------------------------------------------------------------------- vers les pages de l'étude
def markdown_document(doc: Document) -> str:
    lignes = [f"# {doc.titre}", "",
              f"Document PDF « {doc.nom} », {doc.nb_pages_total} page(s)"
              + (f", {MAX_PAGES} premières lues" if doc.tronque else "") + ".", ""]
    for i, texte in enumerate(doc.pages, start=1):
        if texte:
            lignes += [f"## Page {i}", "", texte, ""]
    return "\n".join(lignes).strip()


def vers_pages(res: ResultatDocuments, maintenant: datetime | None = None) -> list:
    """Une PageScrapee par PDF, à ajouter aux pages du crawler avant le traitement."""
    from radar.config import PageScrapee
    maintenant = maintenant or datetime.now()
    pages = []
    for d in res.documents:
        md = markdown_document(d)
        domaine = urlsplit(d.source).netloc if d.source.startswith("http") else "documents"
        p = PageScrapee(url_source=d.source, url_racine=d.source, domaine=domaine, profondeur=0,
                        date_scraping=maintenant, titre=d.titre, contenu_markdown=md, statut_http=200,
                        moteur=MOTEUR)
        if hasattr(p, "markdown_brut"):            # copie brute pour HDFS, si le champ existe
            p.markdown_brut = md
        pages.append(p)
    return pages


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="python -m sources.documents", description="Lire des PDF (test)")
    p.add_argument("sources", nargs="*", default=[DOSSIER_PAR_DEFAUT],
                   help="Fichiers PDF, dossiers ou adresses https://…pdf (défaut : data/documents/)")
    p.add_argument("--texte", action="store_true", help="Afficher le début du texte de chaque PDF")
    a = p.parse_args(argv)
    urls = [s for s in a.sources if s.startswith(("http://", "https://"))]
    res = collecter(urls, [s for s in a.sources if s not in urls])
    for d in res.documents:
        print(f"- {d.titre} ({d.nom}) : {d.nb_pages_total} page(s), {d.nb_mots} mot(s)"
              + (" [tronqué]" if d.tronque else ""))
        if a.texte:
            print("  " + " ".join(" ".join(d.pages).split()[:60]) + " …")
    for e in res.erreurs:
        print(f"! {e}")
    print(res.resume())
    return 0 if res.documents else 1


if __name__ == "__main__":
    raise SystemExit(main())
