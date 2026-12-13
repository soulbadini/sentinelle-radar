"""
notions.py
==========
De la demande de l'utilisateur aux « notions » recherchées dans les pages.

Une notion = une idée de la demande et toutes les façons de l'écrire :

    « voiture électrique »  ->  voiture électrique | electric car | véhicule électrique | VE

* les formes d'un même mot (pluriel, conjugaison) sont réunies par racinisation,
  en français ET en anglais (et en arabe pour les mots arabes) ;
* les synonymes et les traductions sont proposés par l'IA, en un seul appel par étude ;
* sans IA, chaque notion garde le mot saisi : l'application fonctionne quand même.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from typing import FrozenSet, List, Sequence, Tuple

import snowballstemmer

log = logging.getLogger(__name__)

# Mots vides français et anglais, plus les verbes de consigne (« comparer les prix... »).
# « car » n'y est pas : c'est aussi « voiture » en anglais.
MOTS_VIDES = frozenset("""
    a au aux avec ce ces cet cette dans de des du elle en et eux il ils je la le les
    leur leurs lui ma mais me meme mes moi mon ne nos notre nous on ou par pas pour
    qu que qui sa se ses son sur ta te tes toi ton tu un une vos votre vous c d j l
    m n s t y est sont etre avoir ai as avons avez ont etait fait faire plus moins
    tres tout tous toute toutes trouver chercher information informations quel quels
    quelle quelles comment ainsi aussi donc si sans sous entre vers chez
    an the and or of to in for with by from at is are was were be been being
    this that these those it its into about over under find search how
    what which who whom do does did not no yes can could should would will your our
    comparer suivre analyser collecter surveiller identifier lister recuperer obtenir
    compare track analyze analyse collect monitor identify list get
""".split())

Jeton = FrozenSet[str]                 # les racines d'un mot : {"f:electr", "e:electr"}

POIDS_TRADUCTION = 1.0
POIDS_SYNONYME = 0.8
POIDS_MOT_PROCHE = 0.6                 # faute de frappe corrigée d'après le vocabulaire des pages
MAX_FORMES_IA = 6                      # par notion, pour les synonymes et pour les traductions
MAX_NOTIONS_OBJECTIF = 6

_RACINES = {nom: snowballstemmer.stemmer(nom) for nom in ("french", "english", "arabic")}
_ARABE = re.compile("[؀-ۿ]")


# --------------------------------------------------------------------------- #
# Texte -> jetons
# --------------------------------------------------------------------------- #
def sans_accents(texte: str) -> str:
    texte = unicodedata.normalize("NFKD", texte)
    return "".join(c for c in texte if not unicodedata.combining(c))


def mots_de(texte: str) -> List[str]:
    """Mots en minuscules et sans accents, dans toutes les écritures."""
    return re.findall(r"[^\W_]+", sans_accents(texte.lower()))


@lru_cache(maxsize=100_000)
def jeton(mot: str) -> Jeton:
    """Racines d'un mot. Deux mots sont équivalents s'ils ont une racine commune dans la même langue."""
    if _ARABE.search(mot):
        return frozenset({"a:" + _RACINES["arabic"].stemWord(mot)})
    return frozenset({"f:" + _RACINES["french"].stemWord(mot), "e:" + _RACINES["english"].stemWord(mot)})


def mots_utiles(texte: str) -> List[str]:
    """Mots sans les mots vides ni les lettres seules."""
    return [m for m in mots_de(texte) if len(m) > 1 and m not in MOTS_VIDES]


# --------------------------------------------------------------------------- #
# Notions
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Forme:
    """Une façon d'écrire la notion."""
    texte: str
    poids: float
    jetons: Tuple[Jeton, ...]


@dataclass
class Notion:
    libelle: str                       # le mot saisi par l'utilisateur
    poids: float                       # mot-clé = 2, terme de l'objectif = 1
    mot_cle: bool                      # compte dans la couverture et dans `mots_cles_trouves`
    ouvre: bool                        # sa présence suffit à rendre une page intéressante
    formes: List[Forme] = field(default_factory=list)

    def ajouter(self, texte: str, poids: float) -> None:
        # Un mot-clé fait seulement de mots vides (« or », « IT ») est gardé tel quel.
        mots = mots_utiles(texte) or (mots_de(texte) if poids == 1.0 and not self.formes else [])
        jetons = tuple(jeton(m) for m in mots)
        if jetons and all(f.jetons != jetons for f in self.formes):
            self.formes.append(Forme(texte.strip(), poids, jetons))


@dataclass
class Elargissement:
    """Réponse de l'IA, vérifiée : {mot normalisé: (synonymes, traductions)} et concurrents probables."""
    formes: dict = field(default_factory=dict)
    libelles: dict = field(default_factory=dict)      # {mot normalisé: mot tel qu'écrit par l'IA}
    concurrents: List[str] = field(default_factory=list)


def cle(texte: str) -> str:
    return " ".join(mots_de(texte))


def construire_notions(objectif: str, mots_cles: Sequence[str], elargissement: Elargissement | None = None,
                       mots_presse: Sequence[str] = ()) -> List[Notion]:
    """Mots-clés (poids 2), puis idées de l'objectif et mots-clés de presse de `sources/` (poids 1)."""
    elarg = elargissement or Elargissement()
    notions: List[Notion] = []
    for mot in mots_cles:
        if mot.strip() and all(cle(mot) != cle(n.libelle) for n in notions):
            notions.append(Notion(mot.strip(), 2.0, mot_cle=True, ouvre=True))
    for mot in mots_presse:
        if mot.strip() and all(cle(mot) != cle(n.libelle) for n in notions):
            notions.append(Notion(mot.strip(), 1.0, mot_cle=False, ouvre=True))

    dits = {r for n in notions for m in mots_utiles(n.libelle) for r in jeton(m)}    # déjà dans un mot-clé
    for libelle in elarg.libelles.values():                          # idées de l'objectif, vues par l'IA
        jetons = [jeton(m) for m in mots_utiles(libelle)]
        if not all(j & dits for j in jetons):
            notions.append(Notion(libelle, 1.0, mot_cle=False, ouvre=False))
            dits.update(*jetons)
    for mot in mots_utiles(objectif):                                # le reste de l'objectif, mot à mot
        if not jeton(mot) & dits:
            notions.append(Notion(mot, 1.0, mot_cle=False, ouvre=False))
            dits |= jeton(mot)

    for n in notions:
        n.ajouter(n.libelle, 1.0)
        synonymes, traductions = elarg.formes.get(cle(n.libelle), ((), ()))
        for t in traductions:
            n.ajouter(t, POIDS_TRADUCTION)
        for s in synonymes:
            n.ajouter(s, POIDS_SYNONYME)
    return [n for n in notions if n.formes]


# --------------------------------------------------------------------------- #
# Synonymes et traductions proposés par l'IA
# --------------------------------------------------------------------------- #
CONSIGNE = """Tu prépares une recherche dans des pages web pour une étude concurrentielle.
SUJET : {sujet}
OBJECTIF : {objectif}
MOTS-CLÉS : {mots_cles}

1. "notions" : une entrée pour CHAQUE mot-clé (recopié à l'identique dans "mot"), puis au plus {max_objectif}
   idées importantes de l'objectif absentes des mots-clés (pas les verbes comme « comparer »).
   - "synonymes" : jusqu'à {max_formes} mots ou expressions courtes de même sens dans CE contexte.
     Pas de mot plus général ni simplement associé. Nom propre (marque, modèle) : seulement ses autres écritures.
   - "traductions" : en français et en anglais, et dans la langue des sites visés si elle est différente.
2. "concurrents" : jusqu'à 15 entreprises ou marques réelles du secteur, adaptées au pays demandé.
   Jamais de personnes. Liste vide si tu n'es pas sûr.

Réponds UNIQUEMENT en JSON :
{{"notions": [{{"mot": "...", "synonymes": ["..."], "traductions": ["..."]}}], "concurrents": ["..."]}}"""


def _textes(valeur, maximum: int) -> List[str]:
    """Liste de textes courts, quelle que soit la forme renvoyée par l'IA."""
    if not isinstance(valeur, list):
        return []
    propres = [" ".join(v.split()) for v in valeur if isinstance(v, str)]
    return list(dict.fromkeys(v for v in propres if 2 <= len(v) <= 60))[:maximum]


def elargir(client, sujet: str, objectif: str, mots_cles: Sequence[str]) -> Elargissement:
    """Un appel à l'IA. Toute erreur est signalée, et la recherche continue avec les mots saisis."""
    if client is None:
        return Elargissement()
    try:
        brut = client.generer_json(CONSIGNE.format(
            sujet=sujet, objectif=objectif, mots_cles=", ".join(mots_cles),
            max_formes=MAX_FORMES_IA, max_objectif=MAX_NOTIONS_OBJECTIF))
    except Exception as exc:
        log.warning("Synonymes indisponibles (%s) : recherche avec les mots saisis seulement", exc)
        return Elargissement()
    brut = brut if isinstance(brut, dict) else {}
    res = Elargissement(concurrents=_textes(brut.get("concurrents"), 15))
    attendus, idees = {cle(m) for m in mots_cles}, 0
    for n in brut.get("notions") if isinstance(brut.get("notions"), list) else []:
        mot = n.get("mot") if isinstance(n, dict) else None
        if not isinstance(mot, str) or not 2 <= len(mot.strip()) <= 60 or cle(mot) in res.formes:
            continue
        if cle(mot) not in attendus:
            if idees == MAX_NOTIONS_OBJECTIF:
                continue
            idees += 1
        res.libelles[cle(mot)] = mot.strip()
        res.formes[cle(mot)] = (_textes(n.get("synonymes"), MAX_FORMES_IA),
                                _textes(n.get("traductions"), MAX_FORMES_IA))
    return res
