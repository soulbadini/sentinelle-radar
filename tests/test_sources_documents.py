"""Documents PDF (sources/documents.py) : lecture, garde-fous, pages de l'étude et branchement dans radar.main."""
import logging
from types import SimpleNamespace

import pytest

pytest.importorskip("pypdf")

from sources import documents as D  # noqa: E402


def pdf(pages, titre=None) -> bytes:
    """Petit PDF valide : une ligne de texte (Helvetica) par élément de `pages`."""
    objets = ["<< /Type /Catalog /Pages 2 0 R >>", None,
              "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for texte in pages:
        brut = texte.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        flux = f"BT /F1 10 Tf 40 800 Td ({brut}) Tj ET"
        objets.append(f"<< /Length {len(flux)} >>\nstream\n{flux}\nendstream")
        objets.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                      f"/Resources << /Font << /F1 3 0 R >> >> /Contents {len(objets)} 0 R >>")
        kids.append(f"{len(objets)} 0 R")
    objets[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    if titre:
        objets.append(f"<< /Title ({titre}) >>")
    sortie, positions = b"%PDF-1.4\n", []
    for i, o in enumerate(objets, start=1):
        positions.append(len(sortie))
        sortie += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(sortie)
    sortie += f"xref\n0 {len(objets) + 1}\n0000000000 65535 f \n".encode()
    sortie += "".join(f"{p:010d} 00000 n \n" for p in positions).encode()
    info = f" /Info {len(objets)} 0 R" if titre else ""
    sortie += f"trailer\n<< /Size {len(objets) + 1} /Root 1 0 R{info} >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return sortie


PAGE1 = ("Rapport annuel 2025 du marche marocain des ordinateurs portables. Les ventes en ligne progressent "
         "de 18 pour cent et la livraison en 24 a 48 heures devient la norme chez les e-commercants.")
PAGE2 = "Contact presse : presse@exemple.ma ou 06 12 34 56 78. Part de voix : HP 17 pour cent, Lenovo 14 pour cent."


def test_extraire_texte_par_page_titre_et_masquage():
    d = D.extraire(pdf([PAGE1, PAGE2], titre="Etude marche PC 2025"), "etude.pdf")
    assert d.titre == "Etude marche PC 2025" and d.nb_pages_total == 2 and not d.tronque
    assert "livraison en 24 a 48 heures" in d.pages[0]
    assert "presse@exemple.ma" not in d.pages[1] and "[e-mail masqué]" in d.pages[1]
    assert "[téléphone masqué]" in d.pages[1] and "HP 17 pour cent" in d.pages[1]
    assert d.source == "document://etude.pdf"


def test_titre_par_defaut_nom_du_fichier():
    assert D.extraire(pdf([PAGE1]), "rapport_annuel-2025.pdf").titre == "rapport annuel 2025"


@pytest.mark.parametrize("contenu, motif", [
    (b"<html>pas un pdf</html>", "ce n'est pas un PDF"),
    (pdf(["   "]), "aucun texte lisible"),                     # PDF scanné : pas de texte
    (b"%PDF-1.4\n garbage", "illisible"),
])
def test_pdf_refuses(contenu, motif):
    with pytest.raises(D.DocumentIllisible, match=motif):
        D.extraire(contenu, "x.pdf")


def test_taille_et_nombre_de_pages_limites(monkeypatch):
    monkeypatch.setattr(D, "MAX_MO", 0.0001)
    with pytest.raises(D.DocumentIllisible, match="plus de"):
        D.extraire(pdf([PAGE1]), "gros.pdf")
    monkeypatch.setattr(D, "MAX_MO", 20)
    monkeypatch.setattr(D, "MAX_PAGES", 2)
    d = D.extraire(pdf([PAGE1, PAGE1, PAGE2]), "long.pdf")
    assert d.tronque and d.nb_pages_total == 3 and len(d.pages) == 2
    assert "2 premières lues" in D.markdown_document(d)


def test_nettoyer_recolle_mots_et_paragraphes():
    assert D._nettoyer("la concur-\nrence est\nforte\n\nNouveau  paragraphe") == \
        "la concurrence est forte\n\nNouveau paragraphe"


def test_collecter_fichiers_dossier_et_erreurs(tmp_path):
    (tmp_path / "a.pdf").write_bytes(pdf([PAGE1]))
    (tmp_path / "B.PDF").write_bytes(pdf([PAGE2 + " " + PAGE1]))
    (tmp_path / "scan.pdf").write_bytes(pdf([""]))
    (tmp_path / "notes.txt").write_text("ignoré")
    res = D.collecter(chemins=[tmp_path, tmp_path / "absent.pdf"])
    assert sorted(d.nom for d in res.documents) == ["B.PDF", "a.pdf"]
    assert any("absent.pdf : introuvable" in e for e in res.erreurs)
    assert any(e.startswith("scan.pdf") for e in res.erreurs)
    assert str(tmp_path) not in " ".join(res.erreurs)               # jamais le chemin complet
    assert "2 PDF lu(s)" in res.resume()


def test_telecharger_par_le_client_poli():
    class Client:
        def __init__(self):
            self.appels = []

        def get(self, url, timeout=None):
            self.appels.append(url)
            return SimpleNamespace(content=pdf([PAGE1]))

    c = Client()
    res = D.collecter(urls=["https://x.ma/docs/Rapport%202025.pdf", "https://x.ma/docs/Rapport%202025.pdf"], client=c)
    assert c.appels == ["https://x.ma/docs/Rapport%202025.pdf"]           # doublon téléchargé une fois
    d = res.documents[0]
    assert d.nom == "Rapport 2025.pdf" and d.source == "https://x.ma/docs/Rapport%202025.pdf"


def test_vers_pages_une_page_par_document():
    res = D.ResultatDocuments(documents=[
        D.extraire(pdf([PAGE1, PAGE2]), "etude.pdf"),
        D.extraire(pdf([PAGE1]), "c.pdf", source="https://www.ultrapc.ma/c.pdf")])
    pages = D.vers_pages(res)
    assert [p.moteur for p in pages] == ["document-pdf", "document-pdf"]
    assert pages[0].domaine == "documents" and pages[1].domaine == "www.ultrapc.ma"
    md = pages[0].contenu_markdown
    assert md.startswith("# etude") and "## Page 1" in md and "## Page 2" in md
    from radar.main import pages_pour_extraction
    assert len(pages_pour_extraction(pages)) == 2          # un catalogue PDF peut fournir des lignes au tableau


def test_main_option_documents_et_pdf_de_la_bibliotheque(tmp_path, monkeypatch):
    from radar.main import construire_parser, pages_documents
    base = ["--objectif", "o", "--mots-cles", "pc"]
    p = construire_parser()
    assert p.parse_args(base).documents is None
    assert p.parse_args(base + ["--documents"]).documents == []
    (tmp_path / "a.pdf").write_bytes(pdf([PAGE1]))
    log = logging.getLogger("test")
    assert pages_documents(p.parse_args(base), None, log) == []                     # rien demandé
    assert len(pages_documents(p.parse_args(base + ["--documents", str(tmp_path)]), None, log)) == 1
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data" / "documents").mkdir(parents=True)
    (tmp_path / "data" / "documents" / "b.pdf").write_bytes(pdf([PAGE2 + " " + PAGE1]))
    assert len(pages_documents(p.parse_args(base + ["--documents"]), None, log)) == 1   # dossier par défaut

    vus = []
    monkeypatch.setattr(D, "telecharger", lambda url, client=None: vus.append(url) or D.extraire(pdf([PAGE1]), "c.pdf", url))
    sel = SimpleNamespace(pdfs=["https://x.ma/c.pdf"])
    pages = pages_documents(p.parse_args(base), sel, log)
    assert vus == ["https://x.ma/c.pdf"] and pages[0].url_source == "https://x.ma/c.pdf"


def test_passages_rag_citent_la_page_du_pdf():
    from tableaux.rag import morceaux, page_de_base, regrouper_sources
    page = D.vers_pages(D.ResultatDocuments(documents=[
        D.extraire(pdf([PAGE1, PAGE2]), "c.pdf", source="https://x.ma/c.pdf")]))[0]
    m = morceaux(page.contenu_markdown, page.url_source)
    assert [n for n, _ in m] == [1, 2] and "24 a 48 heures" in m[0][1] and "## Page" not in m[1][1]
    assert morceaux("# Titre\n\n## Page 2\n\ntexte", "https://site.ma/") == \
        [(None, "# Titre ## Page 2 texte")]                       # une page web n'est pas découpée par page
    assert page_de_base("https://x.ma/c.pdf#page=12") == "x.ma/c.pdf#page=12"
    assert page_de_base("https://x.ma/a?order=1#haut") == "x.ma/a"
    sources = [{"numero": 1, "titre": "C, p. 1", "url": "https://x.ma/c.pdf#page=1"},
               {"numero": 2, "titre": "C, p. 2", "url": "https://x.ma/c.pdf#page=2"}]
    assert len(regrouper_sources(sources)) == 2                    # deux pages du document : deux citations


def test_passages_etude_d_un_pdf():
    pytest.importorskip("pandas")
    from tableaux.rag import passages_etude

    class Source:
        def executer(self, sql, params):
            import pandas as pd
            page = D.vers_pages(D.ResultatDocuments(documents=[
                D.extraire(pdf([PAGE1, PAGE2], titre="Rapport 2025"), "r.pdf")]))[0]
            return pd.DataFrame([{"id": 7, "titre": page.titre, "url_source": page.url_source, "domaine": "documents",
                                  "score": 3.0, "contenu_markdown": page.contenu_markdown}])

    ps = passages_etude(Source(), 1)
    assert [(p.titre, p.url) for p in ps] == [("Rapport 2025, p. 1", "document://r.pdf#page=1"),
                                              ("Rapport 2025, p. 2", "document://r.pdf#page=2")]
