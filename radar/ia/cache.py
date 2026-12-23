"""
cache.py
========
Cache des réponses de l'IA et plafond d'appels (responsable : Abdellah).

* Cache : la même consigne n'est envoyée qu'une fois ; la réponse est gardée dans data/ia/cache/ (un fichier JSON
  par consigne). Relancer une collecte sur les mêmes pages ne consomme donc presque plus de quota Gemini.
* Plafond : au-delà de IA_MAX_APPELS appels réels (défaut 100) par client, une erreur claire est levée, au lieu
  de vider le quota. Une réponse déjà en cache reste disponible après le plafond.

Réglages dans .env : IA_CACHE=0 pour désactiver le cache ; IA_MAX_APPELS=nombre.
Vider le cache : supprimer le dossier data/ia/cache.
"""
from __future__ import annotations

import functools
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

DOSSIER_CACHE = Path("data/ia/cache")
MAX_APPELS_DEFAUT = 100


class PlafondAppelsIA(RuntimeError):
    """Le nombre maximal d'appels réels à l'IA est atteint pour cette exécution."""


def cache_actif() -> bool:
    return os.environ.get("IA_CACHE", "1").strip().lower() not in ("0", "non", "false", "no")


def plafond() -> int:
    try:
        return int(os.environ.get("IA_MAX_APPELS", MAX_APPELS_DEFAUT))
    except ValueError:
        return MAX_APPELS_DEFAUT


def _fichier(client, consigne: str) -> Path:
    cle = hashlib.sha256((type(client).__name__ + "\n" + consigne).encode("utf-8")).hexdigest()
    return DOSSIER_CACHE / f"{cle}.json"


def _lire(fichier: Path):
    try:
        return json.loads(fichier.read_text(encoding="utf-8"))["reponse"]
    except (OSError, ValueError, KeyError):
        return None


def _ecrire(fichier: Path, reponse: Any) -> None:
    try:
        fichier.parent.mkdir(parents=True, exist_ok=True)
        temporaire = fichier.with_suffix(".tmp")
        temporaire.write_text(json.dumps({"reponse": reponse}, ensure_ascii=False), encoding="utf-8")
        temporaire.replace(fichier)
    except (OSError, TypeError) as exc:      # un cache qui ne s'écrit pas ne doit jamais faire échouer la collecte
        log.warning("Cache de l'IA non écrit : %s", exc)


def avec_cache_et_plafond(generer_json: Callable) -> Callable:
    """Enveloppe la méthode generer_json(self, consigne) d'un client IA."""
    @functools.wraps(generer_json)
    def enveloppe(self, consigne: str) -> Any:
        fichier = _fichier(self, consigne) if cache_actif() else None
        if fichier is not None:
            reponse = _lire(fichier)
            if reponse is not None:
                self.reponses_en_cache = getattr(self, "reponses_en_cache", 0) + 1
                log.info("IA : réponse trouvée en cache (aucun appel)")
                return reponse
        appels = getattr(self, "appels_reels", 0)
        if appels >= plafond():
            raise PlafondAppelsIA(f"Plafond de {plafond()} appels à l'IA atteint pour cette exécution "
                                  "(réglable avec IA_MAX_APPELS dans .env)")
        self.appels_reels = appels + 1          # un échec compte aussi : il a consommé du quota
        reponse = generer_json(self, consigne)
        if fichier is not None and reponse is not None:
            _ecrire(fichier, reponse)           # une erreur lève avant : rien n'est mémorisé
        return reponse
    return enveloppe