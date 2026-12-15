"""Choix des pages et des liens (radar/traitement) : sans réseau ni IA réelle."""
from datetime import datetime

import pytest

from radar.config import PageScrapee
from radar.traitement.notions import Elargissement, construire_notions, elargir
from radar.traitement.relevance import ScoreurPertinence, choisir_pages


class FausseIA:
    nom = "simulée"

    def __init__(self, reponse):
        self.reponse, self.consignes = reponse, []

    def generer_json(self, prompt):
        self.consignes.append(prompt)
        if isinstance(self.reponse, Exception):
            raise self.reponse
        return self.reponse


REPONSE = {"notions": [
    {"mot": "voiture électrique", "synonymes": ["véhicule électrique"], "traductions": ["electric car", "سيارة كهربائية"]},
    {"mot": "Maroc", "synonymes": [], "traductions": ["Morocco"]}],
    "concurrents": ["Tesla", "BYD"]}


def page(titre, texte, **champs):
    return PageScrapee(url_source=f"https://site.ma/{titre}", url_racine="https://site.ma", domaine="site.ma",
                       profondeur=1, date_scraping=datetime(2026, 12, 13), titre=titre, contenu_markdown=texte, **champs)


def scores(pages, objectif, mots, **options):
    ScoreurPertinence(objectif, mots, **options).scorer(pages)
    return [p.score_pertinence_objectif for p in pages]


REMPLISSAGE = "Le conseil communal a voté hier le budget des écoles de la ville. " * 8


# ---------------- langues, synonymes, formes ---------------- #
def test_page_anglaise_retenue_pour_un_mot_cle_francais():
    pages = [page("EV sales", "Electric cars are selling fast in Morocco. " + REMPLISSAGE),
             page("Budget", "Au Maroc, " + REMPLISSAGE)]
    objectif, mots = "Suivre le marché au Maroc", ["voiture électrique"]
    assert scores(pages, objectif, mots)[0] < 5                       # sans l'IA, la page est ignorée
    avec = scores(pages, objectif, mots, elargissement=elargir(FausseIA(REPONSE), "", objectif, mots))
    assert avec[0] > 90 and avec[1] < 5
    assert pages[0].mots_cles_trouves == ["voiture électrique"]       # compté sous le mot saisi


def test_page_arabe_retenue():
    pages = [page("أخبار", "وصلت السيارات الكهربائية الجديدة إلى السوق المغربية"), page("Budget", REMPLISSAGE)]
    elarg = elargir(FausseIA(REPONSE), "", "", ["voiture électrique"])
    assert scores(pages, "", ["voiture électrique"], elargissement=elarg)[0] > 90


def test_mots_cles_de_presse_utilisables_sans_synonymes():
    pages = [page("EV", "New electric car unveiled today. " + REMPLISSAGE), page("Budget", REMPLISSAGE)]
    a, b = scores(pages, "", ["voiture électrique"], mots_presse=["voiture électrique", "electric car"])
    assert a >= 70 and b == 0


@pytest.mark.parametrize("texte", ["Nos voitures électriques", "voitures 100 % électriques", "VOITURE-ELECTRIQUE"])
def test_formes_d_un_mot_cle(texte):
    assert ScoreurPertinence("", ["voiture électrique"]).compter_mots_cles(texte) == {"voiture électrique": 1}


def test_deux_formes_au_meme_endroit_comptent_une_fois():
    elarg = Elargissement(formes={"prix": (["prix", "prix public"], ["price"])}, libelles={"prix": "prix"})
    assert ScoreurPertinence("", ["prix"], elargissement=elarg).compter_mots_cles("Prix public : 10. Price: 12.") == {"prix": 2}


def test_mot_contenu_dans_un_autre_non_compte():
    assert ScoreurPertinence("", ["orange", "c220"]).compter_mots_cles("orangeraie, C2200, c220s") == {"c220": 1}


def test_mot_cle_fait_d_un_mot_vide():
    """« or » (le métal) est aussi un mot vide anglais : il reste cherché."""
    assert ScoreurPertinence("", ["or"]).compter_mots_cles("Le cours de l'or monte") == {"or": 1}


def test_faute_de_frappe_corrigee_avec_les_mots_des_pages():
    pages = [page("Ultrabook", "Ultrabook léger à 9 000 DH. " + REMPLISSAGE), page("Budget", REMPLISSAGE)]
    a, b = scores(pages, "", ["ultrabok"])
    assert a >= 70 and b == 0


# ---------------- score ---------------- #
def test_page_sans_aucun_mot_cle_n_est_pas_envoyee_a_l_ia():
    """Cas Hespress : « Maroc » est partout, cela ne suffit pas."""
    pages = [page(f"Actu {i}", f"Au Maroc, la voiture du ministre numéro {i}. " + REMPLISSAGE) for i in range(5)]
    assert max(scores(pages, "Le marché au Maroc", ["voiture électrique"])) < 5
    assert choisir_pages(pages, 5.0, 15) == []


def test_mot_cle_en_partie_present_page_gardee():
    """Cas Hespress : l'article écrit « véhicules électriques », jamais « voiture électrique », et l'IA n'est pas là."""
    article = page("Le virage de l'électrique", "La production de véhicules électriques progresse au Maroc. " * 6 + REMPLISSAGE)
    autres = [page(f"Actu {i}", f"Au Maroc, {REMPLISSAGE}") for i in range(4)]
    s = scores([article, *autres], "Suivre l'actualité au Maroc", ["voiture électrique"])
    assert s[0] > 25 and max(s[1:]) < 5
    assert [p.titre for p in choisir_pages([article, *autres], 5, 15)] == ["Le virage de l'électrique"]


def test_sans_mot_cle_l_objectif_suffit():
    pages = [page("Lait", "Le prix du lait augmente. " + REMPLISSAGE), page("Budget", REMPLISSAGE)]
    a, b = scores(pages, "Suivre le prix du lait", [])
    assert a == 70 and b == 0


def test_mot_cle_present_partout_compte_encore():
    """Cas UltraPC : « PC portable » est sur toutes les pages, « prix » sur l'accueil seulement (ailleurs : « DH »).
    Les pages de PC portables ne doivent pas tomber au niveau d'une page sans rapport."""
    produits = "PC portable Asus 15 pouces, 8 Go, 5 999 DH. PC portable Lenovo, 16 Go, 7 499 DH. "
    pages = [page(f"PC portable {i} | Boutique", produits * 15) for i in range(4)] + \
            [page("Accueil | Meilleur prix", "Bienvenue. Nos PC portable et écrans. " * 5)]
    s = scores(pages, "Comparer les prix des PC portables au Maroc", ["pc portable", "prix"])
    assert min(s[:4]) > 35          # 17,8 avant la correction


def test_section_utile_dans_une_longue_page():
    longue = page("Accueil", REMPLISSAGE * 10 + "Abonnement : tarif 99 DH par mois. " + REMPLISSAGE * 10)
    evoque = page("Blog", "Un tarif. " + REMPLISSAGE * 3)
    a, b = scores([longue, evoque], "", ["tarif", "abonnement"])
    assert a > b


def test_pages_vides_ou_bloquees():
    pages = [page("Vide", ""), page("Bloquée", "voiture électrique", bloque=True)]
    assert scores(pages, "x", ["voiture électrique"]) == [0, 0]
    assert choisir_pages(pages, 0, 15) == []
    assert ScoreurPertinence("", ["a"]).scorer([]) == []


def test_choisir_pages_ordre_plafond_et_doublons():
    pages = [page(str(i), t, score_pertinence_objectif=s) for i, (t, s) in enumerate(
        [("même texte", 80), ("Même  texte", 90), ("autre", 50), ("encore", 40), ("hors sujet", 2)])]
    assert [p.titre for p in choisir_pages(pages, 5, 2)] == ["1", "2"]
    assert [p.titre for p in choisir_pages(pages, 5, 15)] == ["1", "2", "3"]


def test_meme_liste_dans_un_autre_ordre_envoyee_une_fois():
    """Cas UltraPC : ?order=product.price.asc et ?order=product.price.desc."""
    lignes = ["PC Zen : 4 999 DH", "PC Pro : 7 999 DH", "PC Max : 9 999 DH"]
    pages = [page("asc", "\n".join(lignes), score_pertinence_objectif=60),
             page("desc", "\n".join(reversed(lignes)), score_pertinence_objectif=50)]
    assert [p.titre for p in choisir_pages(pages, 5, 15)] == ["asc"]


# ---------------- liens ---------------- #
def test_score_des_liens():
    s = ScoreurPertinence("Trouver les informations de tarification", ["prix", "abonnement"])
    assert s.score_lien("https://a.com/fr/nos-prix", "Nos abonnements") == 4
    assert s.score_lien("https://a.com/tarifs", "Tarifs") == 1
    assert s.score_lien("https://a.com/blog", "Blog") == 0
    jetons = s.jetons_lien("https://a.com/prix/x", "")
    assert s.score_lien("https://a.com/prix/x", "", frozenset(jetons)) == 0


def test_lien_dans_une_autre_langue():
    elarg = elargir(FausseIA(REPONSE), "", "", ["voiture électrique"])
    s = ScoreurPertinence("", ["voiture électrique"], elargissement=elarg)
    assert s.score_lien("https://a.com/electric-cars", "") == 4
    assert s.score_lien("https://a.com/contact", "") == 0


# ---------------- réponse de l'IA ---------------- #
def test_un_seul_appel_et_concurrents_lus():
    ia = FausseIA(REPONSE)
    assert elargir(ia, "EV", "Le marché au Maroc", ["voiture électrique"]).concurrents == ["Tesla", "BYD"]
    assert len(ia.consignes) == 1 and "voiture électrique" in ia.consignes[0]


@pytest.mark.parametrize("reponse", [RuntimeError("quota"), None, [], "texte", {"notions": "x"}, {"notions": [None, {}]},
                                     {"notions": [{"mot": 3}, {"mot": "prix", "synonymes": "cher", "traductions": [1, None]}]}])
def test_reponse_inutilisable_la_recherche_continue(reponse):
    elarg = elargir(FausseIA(reponse), "", "", ["prix"])
    assert ScoreurPertinence("", ["prix"], elargissement=elarg).compter_mots_cles("les prix") == {"prix": 1}


def test_ia_trop_bavarde_est_bornee():
    reponse = {"notions": [{"mot": f"idée {i}", "synonymes": [f"mot {j}" for j in range(50)]} for i in range(50)]}
    elarg = elargir(FausseIA(reponse), "", "", ["prix"])
    assert len(elarg.libelles) == 6 and all(len(s) == 6 for s, _ in elarg.formes.values())


def test_objectif_sans_repeter_les_mots_cles():
    libelles = [n.libelle for n in construire_notions("Comparer les prix des PC portables au Maroc", ["prix", "pc portable"])]
    assert libelles == ["prix", "pc portable", "maroc"]
