"""
llm.py
======
Couche "intelligence" GÉNÉRIQUE : rien n'est écrit pour un sujet particulier.

1. `definir_schema()`  : l'IA lit Sujet + Objectif + Mots-clés et DÉCIDE elle-même
                         les colonnes du tableau à produire.
       « prix des Mercedes C220 2016 »   -> modele | annee | prix | kilometrage | ville
       « formations data et leur durée » -> formation | ecole | duree | prix
2. `extraire_lignes()` : l'IA lit le Markdown d'une page et REMPLIT ce tableau
                         (une ligne par annonce / produit / formation / ...).

Fournisseurs supportés (choix automatique) :
* Gemini (Google)  : clé dans le fichier .env  -> GEMINI_API_KEY=...
* Ollama (local)   : aucun compte, tourne sur le PC (http://localhost:11434)
* aucun            : l'application fonctionne quand même (pages + scores BM25),
                     seule l'extraction en tableau est désactivée.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests

log = logging.getLogger(__name__)

DOSSIER = Path(__file__).resolve().parents[2]  # racine du dépôt (où se trouve .env)
TYPES_VALIDES = ("texte", "nombre", "date", "booleen")


# --------------------------------------------------------------------------- #
# Configuration (.env)
# --------------------------------------------------------------------------- #
def charger_env(chemin: Path = DOSSIER / ".env") -> None:
    """Charge un fichier .env simple (CLE=valeur) sans dépendance externe."""
    if not chemin.exists():
        return
    for ligne in chemin.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        cle, valeur = ligne.split("=", 1)
        os.environ.setdefault(cle.strip(), valeur.strip().strip('"').strip("'"))


def _extraire_json(texte: str) -> Any:
    """Parse la réponse du modèle, même entourée de ```json ... ```."""
    texte = texte.strip()
    texte = re.sub(r"^```(?:json)?\s*|\s*```$", "", texte)
    try:
        return json.loads(texte)
    except json.JSONDecodeError:
        m = re.search(r"(\{.*\}|\[.*\])", texte, re.DOTALL)
        if m:
            return json.loads(m.group(1))
        raise


# --------------------------------------------------------------------------- #
# Clients IA
# --------------------------------------------------------------------------- #
class ClientIA:
    nom = "aucun"

    def generer_json(self, prompt: str) -> Any:  # pragma: no cover - interface
        raise NotImplementedError


class ClientGemini(ClientIA):
    """API REST Gemini (offre gratuite) : sortie JSON forcée, retries sur quota."""

    URL = "https://generativelanguage.googleapis.com/v1beta/models/{modele}:generateContent"

    MEMOIRE = Path("data/ia/modele_gemini.json")   # dernier modèle qui a répondu (partagé entre les commandes)
    MEMOIRE_DUREE_S = 6 * 3600

    def __init__(self, cle: str, modele: str = "gemini-flash-latest", intervalle_min_s: float = 4.5,
                 memoire=True):
        self.cle = cle
        # Fichier du dernier modèle qui a répondu ; None : pas de mémoire. Les demandes de l'interface ont
        # leur propre fichier (tableaux.client_pour_demandes) : elles n'utilisent pas les mêmes modèles.
        self.memoire = self.MEMOIRE if memoire is True else memoire
        # Délai d'attente d'une réponse, au-delà on passe au modèle suivant (GEMINI_TIMEOUT dans .env).
        # 75 s pour la collecte (longues pages) ; les demandes de l'interface utilisent un délai plus court
        # (tableaux.client_pour_demandes).
        self.timeout_s = float(os.environ.get("GEMINI_TIMEOUT", "75"))
        # Modèles de secours (surcharge 503, quota 429, modèle retiré 404). Le dernier modèle qui a répondu
        # passe en tête : une demande ne réattend pas un modèle qui vient d'échouer.
        self.modeles = list(dict.fromkeys([m for m in [
            self._modele_memorise(), modele, "gemini-3.5-flash", "gemini-flash-latest", "gemini-flash-lite-latest",
            "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.1-flash-lite",
        ] if m]))
        self.intervalle_min_s = intervalle_min_s       # ~13 requêtes/min max (quota gratuit)
        self._dernier_appel = 0.0
        self.nom = f"gemini ({modele})"

    def _modele_memorise(self) -> Optional[str]:
        try:
            m = json.loads(Path(self.memoire).read_text(encoding="utf-8"))
            return m["modele"] if time.time() - m["instant"] < self.MEMOIRE_DUREE_S else None
        except Exception:
            return None

    def _memoriser(self, modele: str) -> None:
        if not self.memoire:
            return
        try:
            Path(self.memoire).parent.mkdir(parents=True, exist_ok=True)
            Path(self.memoire).write_text(json.dumps({"modele": modele, "instant": time.time()}), encoding="utf-8")
        except OSError:
            pass                                    # mémoire facultative (dossier en lecture seule...)

    def _attendre_quota(self):
        attente = self.intervalle_min_s - (time.monotonic() - self._dernier_appel)
        if attente > 0:
            time.sleep(attente)
        self._dernier_appel = time.monotonic()

    def generer_json(self, prompt: str) -> Any:
        corps = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
        }
        derniere_erreur = None
        for tour in range(2):                       # 2 tours complets de la liste de modèles
            if tour:
                log.warning("Tous les modèles Gemini sont saturés -> pause de 20s")
                time.sleep(20)
            for modele in list(self.modeles):
                try:
                    resultat = self._appeler(modele, corps)
                except _ModeleIndisponible as exc:
                    derniere_erreur = exc
                    log.warning("Gemini %s indisponible (%s) -> modèle suivant", modele, exc)
                    continue
                if modele != self.modeles[0]:       # on garde le modèle qui répond en tête
                    self.modeles.remove(modele)
                    self.modeles.insert(0, modele)
                    self.nom = f"gemini ({modele})"
                self._memoriser(modele)
                return resultat
        raise RuntimeError(f"Gemini indisponible : {derniere_erreur}")

    def _appeler(self, modele: str, corps: dict) -> Any:
        """Un modèle donné. Lève _ModeleIndisponible pour passer au modèle suivant."""
        for tentative in range(2):
            self._attendre_quota()
            try:
                r = requests.post(self.URL.format(modele=modele), json=corps, timeout=(10, self.timeout_s),
                                  headers={"x-goog-api-key": self.cle})
            except requests.RequestException as exc:
                raise _ModeleIndisponible(f"réseau : {exc}")
            if r.status_code == 200:
                donnees = r.json()
                try:
                    parts = donnees["candidates"][0]["content"]["parts"]
                except (KeyError, IndexError):
                    raise _ModeleIndisponible(f"réponse vide : {str(donnees)[:200]}")
                try:
                    return _extraire_json("".join(p.get("text", "") for p in parts))
                except json.JSONDecodeError:
                    raise _ModeleIndisponible("JSON invalide")
            if r.status_code == 429 and tentative == 0:   # quota/minute : on patiente une fois
                log.warning("Quota Gemini atteint (%s) -> pause de 20s", modele)
                time.sleep(20)
                continue
            if r.status_code in (404, 429, 500, 503):     # retiré / quota / surchargé
                raise _ModeleIndisponible(f"HTTP {r.status_code}")
            # 400 / 401 / 403 : clé invalide ou requête refusée -> inutile d'insister
            raise RuntimeError(f"Gemini HTTP {r.status_code} : {r.text[:300]}")
        raise _ModeleIndisponible("quota épuisé")


class _ModeleIndisponible(Exception):
    """Erreur passagère propre à un modèle : on essaie le suivant."""


class ClientOllama(ClientIA):
    def __init__(self, modele: str = "qwen2.5:7b", url: str = "http://localhost:11434"):
        self.modele, self.url = modele, url.rstrip("/")
        self.nom = f"ollama ({modele})"

    def generer_json(self, prompt: str) -> Any:
        r = requests.post(f"{self.url}/api/generate", timeout=600, json={
            "model": self.modele, "prompt": prompt, "stream": False, "format": "json",
            "options": {"temperature": 0.1, "num_ctx": 16384},
        })
        r.raise_for_status()
        return _extraire_json(r.json().get("response", ""))


# Cache des réponses et plafond d'appels (radar/ia/cache.py), ajoutés aux deux clients sans toucher à leur code
from radar.ia.cache import avec_cache_et_plafond  # noqa: E402

ClientGemini.generer_json = avec_cache_et_plafond(ClientGemini.generer_json)
ClientOllama.generer_json = avec_cache_et_plafond(ClientOllama.generer_json)

def creer_client(fournisseur: str = "auto") -> Optional[ClientIA]:
    """auto : Gemini si une clé existe, sinon Ollama s'il répond, sinon aucun."""
    charger_env()
    if fournisseur in ("auto", "gemini"):
        cle = os.environ.get("GEMINI_API_KEY", "").strip()
        if cle:
            return ClientGemini(cle, os.environ.get("GEMINI_MODEL", "gemini-flash-latest"))
        if fournisseur == "gemini":
            raise RuntimeError("GEMINI_API_KEY absente du fichier .env")
    if fournisseur in ("auto", "ollama"):
        url = os.environ.get("OLLAMA_URL", "http://localhost:11434")
        try:
            requests.get(f"{url}/api/tags", timeout=3).raise_for_status()
            return ClientOllama(os.environ.get("OLLAMA_MODEL", "qwen2.5:7b"), url)
        except requests.RequestException:
            if fournisseur == "ollama":
                raise RuntimeError(f"Ollama injoignable sur {url}")
    return None


# --------------------------------------------------------------------------- #
# 1) Définition automatique des colonnes
# --------------------------------------------------------------------------- #
def _nom_colonne(nom: str) -> str:
    nom = re.sub(r"[^a-z0-9_]+", "_", nom.lower().strip())
    return nom.strip("_")[:40] or "valeur"


def definir_schema(client: ClientIA, sujet: str, objectif: str, mots_cles: List[str]) -> Dict:
    prompt = f"""Tu es un analyste de données. Un utilisateur veut collecter des données sur le web.
SUJET DU PROJET : {sujet}
OBJECTIF : {objectif}
MOTS-CLÉS : {", ".join(mots_cles)}

Conçois le tableau de données qui répond le mieux à cet objectif.
- "entite" : ce que représente UNE ligne (ex : "annonce", "produit", "formation", "article", "offre d'emploi").
- "colonnes" : 3 à 8 colonnes utiles à l'analyse BI. Noms courts en snake_case, sans accents.
  type parmi : "texte", "nombre", "date", "booleen".
  Pour un prix, prévois une colonne "nombre" pour le montant ET une colonne "devise" si utile.
  Commence par la colonne qui identifie l'élément (nom, titre, modèle...).
- Aucune donnée personnelle : pas de nom de personne, de téléphone, d'e-mail ni d'adresse de particulier.
- "criteres" : une phrase qui dit quels éléments garder (ex : "uniquement des Mercedes C220 de 2016").

Réponds UNIQUEMENT en JSON :
{{"entite": "...", "criteres": "...", "colonnes": [{{"nom": "...", "type": "...", "description": "..."}}]}}"""
    brut = client.generer_json(prompt)
    colonnes, vus = [], set()
    for c in brut.get("colonnes", []):
        nom = _nom_colonne(str(c.get("nom", "")))
        if nom in vus or nom in ("url", "url_source", "concurrent") or est_colonne_personnelle(nom):
            continue
        vus.add(nom)
        type_ = str(c.get("type", "texte")).lower()
        colonnes.append({"nom": nom, "type": type_ if type_ in TYPES_VALIDES else "texte",
                         "description": str(c.get("description", ""))[:200]})
    if not colonnes:
        raise RuntimeError(f"Schéma invalide renvoyé par l'IA : {brut}")
    return {"entite": str(brut.get("entite", "élément")), "criteres": str(brut.get("criteres", objectif)),
            "colonnes": colonnes[:8]}


# --------------------------------------------------------------------------- #
# 2) Extraction des lignes d'une page
# --------------------------------------------------------------------------- #
def convertir_nombre(valeur: Any) -> Optional[float]:
    """'185 000 DH' -> 185000.0 ; '1,299.00' -> 1299.0 ; '4,5/5' -> 4.5."""
    if valeur is None or isinstance(valeur, bool):
        return None
    if isinstance(valeur, (int, float)):
        return float(valeur)
    m = re.search(r"-?\d[\d\s \xa0.,']*", str(valeur))
    if not m:
        return None
    s = re.sub(r"[\s \xa0']", "", m.group(0)).rstrip(".,")

    def milliers(texte: str, sep: str) -> bool:
        """Vrai si `sep` sépare des milliers : 185,000 / 1.299.000 (groupes de 3 chiffres)."""
        parts = texte.split(sep)
        return 1 <= len(parts[0]) <= 3 and all(len(p) == 3 for p in parts[1:])

    if "," in s and "." in s:                       # 1.299,00 ou 1,299.00
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:                                  # 4,5 (décimal) ou 185,000 (milliers)
        s = s.replace(",", "") if milliers(s, ",") else s.replace(",", ".")
    elif "." in s and milliers(s, "."):             # 185.000 (milliers)
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None

# --------------------------------------------------------------------------- #
# Validation des réponses de l'IA
# --------------------------------------------------------------------------- #
# Mots qui, dans un nom de colonne, indiquent une donnée personnelle
COLONNES_PERSONNELLES = {"telephone", "tel", "phone", "email", "mail", "adresse", "cin", "cnie",
                         "passeport", "iban", "naissance", "prenom"}

DEVISES = {"mad": "MAD", "dh": "MAD", "dhs": "MAD", "dirham": "MAD", "dirhams": "MAD",
           "€": "EUR", "eur": "EUR", "euro": "EUR", "euros": "EUR",
           "$": "USD", "usd": "USD", "dollar": "USD", "dollars": "USD",
           "£": "GBP", "gbp": "GBP"}


def est_colonne_personnelle(nom: str) -> bool:
    """'email_client' ou 'adresse_livraison' -> True ; 'prix' -> False."""
    return any(mot in COLONNES_PERSONNELLES for mot in nom.split("_"))


def normaliser_devise(valeur: Any) -> Optional[str]:
    """'DH' -> 'MAD', '€' -> 'EUR' : une seule écriture par devise."""
    if valeur is None:
        return None
    texte = str(valeur).strip()
    return DEVISES.get(texte.lower().rstrip("."), texte.upper()[:10] or None)


def concurrent_de(url: str) -> str:
    """'https://www.ultrapc.ma/150-pc' -> 'ultrapc.ma' : le site d'où vient la ligne."""
    domaine = urlparse(url).netloc.lower()
    return domaine[4:] if domaine.startswith("www.") else domaine


def extraire_lignes(client: ClientIA, schema: Dict, objectif: str, titre: str, url: str,
                    markdown: str, max_caracteres: int = 40_000) -> List[Dict]:
    description = "\n".join(f'- "{c["nom"]}" ({c["type"]}) : {c["description"]}' for c in schema["colonnes"])
    prompt = f"""Tu extrais des données structurées d'une page web.
OBJECTIF : {objectif}
CHAQUE LIGNE = un(e) {schema["entite"]}. CRITÈRES : {schema["criteres"]}
COLONNES :
{description}

Règles :
- Extrais TOUS les éléments de la page qui respectent les critères (il peut y en avoir 0 ou des dizaines).
- N'invente rien : si une information est absente, mets null.
- Colonnes "nombre" : un nombre seul, sans unité ni devise ni espace (ex : 185000).
- Ignore menus, publicités et éléments hors sujet.

PAGE : {titre}
URL : {url}
CONTENU (Markdown) :
{markdown[:max_caracteres]}

Réponds UNIQUEMENT en JSON : {{"elements": [{{...une entrée par élément...}}]}}"""
    brut = client.generer_json(prompt)
    elements = brut.get("elements", []) if isinstance(brut, dict) else brut
    lignes = []
    for el in elements or []:
        if not isinstance(el, dict):
            continue
        ligne = {}
        for c in schema["colonnes"]:
            v = el.get(c["nom"])
            if c["type"] == "nombre":
                v = convertir_nombre(v)
                if v is not None and v < 0 and "prix" in c["nom"]:
                    v = None                         # un prix négatif n'a pas de sens
            elif c["type"] == "booleen" and v is not None:
                v = str(v).lower() in ("true", "1", "oui", "yes", "vrai")
            elif v is not None:
                v = str(v).strip()[:500] or None
            if c["nom"].startswith("devise"):
                v = normaliser_devise(v)
            ligne[c["nom"]] = v
        if any(v not in (None, "") for v in ligne.values()):
            ligne["concurrent"] = concurrent_de(url)
            lignes.append(ligne)
    return lignes
