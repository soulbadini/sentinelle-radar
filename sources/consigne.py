"""Options d'une étude lues dans la consigne de l'utilisateur (l'objectif en langage naturel).

L'utilisateur peut tout demander en une phrase, sans cocher de case :

    « Compare le cours de bourse de Jumia et de ses concurrents au Maroc sur les 30 derniers jours, sans vidéos »

donne : données boursières activées, YouTube désactivé, région MA, période de 30 jours.

Ce qui est reconnu
------------------
- sources : données boursières, YouTube (vidéos), Wikipédia, bibliothèque de l'utilisateur (« mes sources »,
  « uniquement mes sources ») ; chacune peut être demandée (« avec », « inclure ») ou refusée (« sans »,
  « pas de », « ni », « hors », « sauf »…), en français ou en anglais ;
- pays : un nom de pays (« au Maroc », « en Côte d'Ivoire », « in France ») donne la région YouTube ;
- période : « les 30 derniers jours », « depuis 6 mois », « cette année », « last 2 weeks »…

Les cases et options passées explicitement (interface ou ligne de commande) restent prioritaires : la consigne
complète ce qui n'a pas été précisé. Détection par mots, sans appel à l'IA : rapide, gratuite et testable.

    python -m sources.consigne "Les avis sur Jumia au Maroc, sans YouTube, sur les 3 derniers mois"
"""
from __future__ import annotations

import re
import sys
import unicodedata
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- vocabulaire
SOURCES = {
    "finance": [r"bours\w*", r"cotations?", r"capitalisations?", r"cours de l action", r"cours des actions",
                r"cours de (?:l )?actions?", r"actions? cotees?", r"titres? cotes?", r"stock prices?",
                r"share prices?", r"stock market", r"stock exchange", r"market cap\w*", r"tickers?", r"nasdaq",
                r"nyse", r"masi", r"cac 40", r"dow jones", r"donnees financieres", r"financial data"],
    "youtube": [r"youtube\w*", r"videos?", r"chaines? youtube"],
    "wikipedia": [r"wikipedia", r"encyclopedie", r"pages? vues", r"page views?"],
    "mes_sources": [r"mes sources", r"ma bibliotheque", r"mes sites", r"mes liens", r"my sources", r"my library"],
}
NEGATIONS = {"sans", "pas", "aucun", "aucune", "ni", "hors", "sauf", "exclure", "exclus", "exclue", "ignorer",
             "without", "no", "not", "except", "excluding", "never", "jamais", "ne", "n", "don t"}
POSITIFS = {"avec", "inclure", "inclus", "incluant", "ajoute", "ajouter", "aussi", "egalement", "compris",
            "with", "include", "including", "also", "que", "only"}
FAUSSES_NEGATIONS = [r"sans oublier", r"sans compter", r"pas seulement", r"non seulement", r"not only",
                     r"pas uniquement", r"ne pas oublier", r"n oublie pas", r"don t forget"]
SEULEMENT = {"uniquement", "seulement", "exclusivement", "only", "just"}
COUPURES = r"[,.;:!?\n]| mais | but | par contre | en revanche "
FENETRE = 4         # mots regardés avant un terme pour trouver « sans », « pas de »…

PAYS = {
    "MA": ["maroc", "morocco", "marocaine?s?", "moroccan"], "FR": ["france"], "DZ": ["algerie", "algeria"],
    "TN": ["tunisie", "tunisia"], "SN": ["senegal"], "CI": ["cote d ivoire", "ivory coast", "ivoiriennes?",
                                                              "ivoiriens?"],
    "BE": ["belgique", "belgium"], "CH": ["suisse", "switzerland"], "CA": ["canada"],
    "US": ["etats unis", "usa", "united states"], "GB": ["royaume uni", "united kingdom", "angleterre"],
    "ES": ["espagne", "spain"], "DE": ["allemagne", "germany"], "IT": ["italie", "italy"], "PT": ["portugal"],
    "NL": ["pays bas", "netherlands"], "EG": ["egypte", "egypt"], "NG": ["nigeria"], "CM": ["cameroun", "cameroon"],
    "ML": ["mali"], "BF": ["burkina faso", "burkina"], "GA": ["gabon"], "BJ": ["benin"], "TG": ["togo"],
    "GN": ["guinee", "guinea"], "MR": ["mauritanie", "mauritania"], "IN": ["inde", "india"], "CN": ["chine", "china"],
    "JP": ["japon", "japan"], "BR": ["bresil", "brazil"], "MX": ["mexique", "mexico"],
    "AE": ["emirats arabes unis", "emirats", "dubai", "uae"], "SA": ["arabie saoudite", "saudi arabia"],
}
UNITES = {"jour": 1, "jours": 1, "day": 1, "days": 1, "semaine": 7, "semaines": 7, "week": 7, "weeks": 7,
          "mois": 30, "month": 30, "months": 30, "an": 365, "ans": 365, "annee": 365, "annees": 365,
          "year": 365, "years": 365}
_UNITE = r"(jours?|days?|semaines?|weeks?|mois|months?|ans?|annees?|years?)"
PERIODES = [
    (rf"(\d{{1,4}}) (?:derniers?|dernieres?|prochains?) {_UNITE}", 1, 2),
    (rf"(?:depuis|sur|pendant|durant|en|il y a|last|past|over the last|over the past|in the last|for) "
     rf"(?:les |the )?(\d{{1,4}}) {_UNITE}", 1, 2),
    (rf"(\d{{1,4}}) {_UNITE} (?:derniers?|dernieres?)", 1, 2),
]
PERIODES_MOTS = [(r"cette semaine|la derniere semaine|la semaine derniere|this week|last week|past week", 7),
                 (r"ce mois|le dernier mois|le mois dernier|this month|last month|past month", 30),
                 (r"cette annee|l annee derniere|la derniere annee|this year|last year|past year|un an", 365)]


# --------------------------------------------------------------------------- résultat
@dataclass
class Intentions:
    """None : la consigne n'en dit rien ; True : demandé ; False : refusé."""
    finance: bool | None = None
    youtube: bool | None = None
    wikipedia: bool | None = None
    mes_sources: bool | None = None
    uniquement_mes_sources: bool = False
    region: str | None = None
    jours: int | None = None
    indices: list[str] = field(default_factory=list)    # passages qui ont décidé, pour le journal

    def vide(self) -> bool:
        return all(v is None for v in (self.finance, self.youtube, self.wikipedia, self.mes_sources,
                                       self.region, self.jours)) and not self.uniquement_mes_sources

    def resume(self) -> str:
        noms = {"finance": "données boursières", "youtube": "YouTube", "wikipedia": "Wikipédia",
                "mes_sources": "mes sources"}
        parties = []
        for cle, nom in noms.items():
            v = getattr(self, cle)
            if v is not None:
                parties.append(f"{nom} {'oui' if v else 'non'}")
        if self.uniquement_mes_sources:
            parties.append("uniquement mes sources")
        if self.region:
            parties.append(f"région {self.region}")
        if self.jours:
            parties.append(f"période {self.jours} jours")
        return ", ".join(parties) or "aucune option détectée"


# --------------------------------------------------------------------------- analyse
def normaliser(texte: str) -> str:
    """Minuscules, sans accents ; apostrophes et tirets deviennent des espaces, la ponctuation est gardée."""
    t = re.sub(r"['’‘`´\-‐–—_/]", " ", texte or "")
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"([,.;:!?])", r" \1 ", t)
    return " " + re.sub(r"[ \t]+", " ", t).strip() + " "


def _sens(avant: str) -> bool | None:
    """Mots qui précèdent un terme dans sa proposition : False si une négation est la plus proche, True si c'est
    un mot comme « avec », None sinon."""
    for mot in reversed(avant.split()[-FENETRE:]):
        if mot in NEGATIONS:
            return False
        if mot in POSITIFS:
            return True
    return None


def _propositions(texte: str) -> list[str]:
    return [" " + p.strip() + " " for p in re.split(COUPURES, texte) if p.strip()]


def _chercher_source(props: list[str], motifs: list[str]) -> tuple[bool | None, str]:
    """Première décision trouvée : une mention refusée l'emporte sur une simple mention."""
    vu, indice = None, ""
    for prop in props:
        for motif in motifs:
            for m in re.finditer(rf"(?<=\s){motif}(?=\s)", prop):
                sens = _sens(prop[:m.start()])
                if sens is False:
                    return False, prop.strip()
                if vu is None:
                    vu, indice = True, prop.strip()
    return vu, indice


def _region(texte: str) -> tuple[str | None, str]:
    trouves = []
    for code, noms in PAYS.items():
        for nom in noms:
            m = re.search(rf"(?<=\s){nom}(?=\s)", texte)
            if m:
                trouves.append((m.start(), code, m.group(0)))
                break
    if not trouves:
        return None, ""
    trouves.sort()
    return trouves[0][1], trouves[0][2]


def _jours(texte: str) -> tuple[int | None, str]:
    for motif, g_nb, g_unite in PERIODES:
        m = re.search(motif, texte)
        if m:
            return max(1, int(m.group(g_nb)) * UNITES[m.group(g_unite)]), m.group(0).strip()
    for motif, jours in PERIODES_MOTS:
        m = re.search(motif, texte)
        if m:
            return jours, m.group(0)
    return None, ""


def analyser(consigne: str) -> Intentions:
    texte = normaliser(consigne)
    for motif in FAUSSES_NEGATIONS:                         # « sans oublier la bourse » n'est pas un refus
        texte = re.sub(motif, " avec ", texte)
    props = _propositions(texte)
    res = Intentions()
    for cle, motifs in SOURCES.items():
        valeur, indice = _chercher_source(props, motifs)
        setattr(res, cle, valeur)
        if valeur is not None:
            res.indices.append(f"{cle} : « {indice} »")
    if res.mes_sources:
        for prop in props:
            if any(re.search(rf"(?<=\s){m}(?=\s)", prop) for m in SOURCES["mes_sources"]) and \
                    any(f" {mot} " in prop for mot in SEULEMENT):
                res.uniquement_mes_sources = True
                break
    res.region, indice = _region(texte)
    if res.region:
        res.indices.append(f"région : « {indice} »")
    res.jours, indice = _jours(texte)
    if res.jours:
        res.indices.append(f"période : « {indice} »")
    return res


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 1
    res = analyser(" ".join(argv))
    print(res.resume())
    for i in res.indices:
        print("  -", i)
    return 0


if __name__ == "__main__":
    sys.exit(main())
