"""Client HTTP « poli » des sources de découverte (GDELT, flux RSS, vérification des sites).

- robot identifié par USER_AGENT (avec un contact) ;
- délai minimal entre deux requêtes vers un même hôte ;
- reprise limitée sur 429 et erreurs 5xx, en respectant l'en-tête Retry-After ;
- aucune clé ni paramètre sensible dans les journaux.
"""
from __future__ import annotations

import logging
import os
import time
from urllib.parse import urlsplit

import requests

log = logging.getLogger(__name__)

UA_PAR_DEFAUT = "SentinelleRadar/0.1 (projet etudiant INPT)"


class SourceIndisponible(RuntimeError):
    """La source n'a pas répondu correctement après les reprises autorisées."""

    def __init__(self, message: str, statut: int | None = None, corps: str = ""):
        super().__init__(message)
        self.statut = statut
        self.corps = corps          # début de la réponse d'erreur (motif de refus, par exemple)


class ClientPoli:
    def __init__(self, delai_min: float | None = None, reprises: int = 3, timeout: float = 60.0,
                 reprises_timeout: int = 1,
                 session: requests.Session | None = None, dormir=time.sleep, horloge=time.monotonic):
        self.delai_min = float(delai_min if delai_min is not None else os.getenv("DELAI_REQUETES", 3))
        self.reprises = reprises
        self.reprises_timeout = reprises_timeout   # une source qui ne répond pas : on n'insiste pas longtemps
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = os.getenv("USER_AGENT", UA_PAR_DEFAUT)
        self._dormir = dormir
        self._horloge = horloge
        self._derniere: dict[str, float] = {}

    def _attendre_tour(self, hote: str, delai: float) -> None:
        precedent = self._derniere.get(hote)
        if precedent is not None:
            reste = delai - (self._horloge() - precedent)
            if reste > 0:
                self._dormir(reste)
        self._derniere[hote] = self._horloge()

    @staticmethod
    def _retry_after(reponse) -> float | None:
        valeur = reponse.headers.get("Retry-After")
        try:
            return float(valeur) if valeur is not None else None
        except ValueError:
            return None

    def get(self, url: str, params: dict | None = None, delai_min: float | None = None,
            timeout: float | None = None, reprises: int | None = None):
        """GET avec délai par hôte et reprises ; renvoie la réponse (statut 2xx) ou lève SourceIndisponible."""
        hote = urlsplit(url).netloc
        delai = self.delai_min if delai_min is None else delai_min
        derniere_erreur = ""
        dernier_statut = None
        dernier_corps = ""
        delais_depasses = 0
        nb_reprises = self.reprises if reprises is None else reprises
        for tentative in range(nb_reprises + 1):
            self._attendre_tour(hote, delai)
            try:
                rep = self.session.get(url, params=params, timeout=timeout or self.timeout)
            except requests.RequestException as e:
                # Délai dépassé, erreur SSL, connexion refusée : la source ne répond pas, on n'insiste pas longtemps
                derniere_erreur = type(e).__name__
                delais_depasses += 1
                if delais_depasses > self.reprises_timeout:
                    break
                attente = delai * (2 ** tentative)
            else:
                if rep.status_code < 400:
                    return rep
                derniere_erreur = f"HTTP {rep.status_code}"
                dernier_statut = rep.status_code
                dernier_corps = (getattr(rep, "text", "") or "")[:500]
                if rep.status_code != 429 and rep.status_code < 500:
                    break  # 4xx autre que 429 : inutile d'insister
                attente = self._retry_after(rep) or delai * (2 ** tentative)
            if tentative < nb_reprises:
                log.warning("%s : %s, nouvel essai dans %.0f s", hote, derniere_erreur, attente)
                self._dormir(attente)
        raise SourceIndisponible(f"{hote} : {derniere_erreur}", statut=dernier_statut, corps=dernier_corps)


# --------------------------------------------------------------------------- chaîne de certificats incomplète
# Certains sites (Bourse de Casablanca, par exemple) n'envoient pas leur certificat intermédiaire. Un navigateur
# le télécharge à l'adresse indiquée dans le certificat du site (« Authority Information Access ») ; Python non,
# d'où « unable to get local issuer certificate ». On fait comme le navigateur : on télécharge l'intermédiaire
# et on l'ajoute aux autorités de confiance habituelles (certifi). La vérification reste entière : la chaîne doit
# toujours remonter à une autorité racine reconnue, sinon la connexion est refusée.
import re as _re
import ssl as _ssl

_AIA = _re.compile(rb"https?://[\x21-\x7e]+?\.(?:crt|cer|der|p7c)", _re.I)


def adresses_intermediaire(der: bytes) -> list[str]:
    """Adresses « CA Issuers » trouvées dans un certificat (format DER)."""
    return list(dict.fromkeys(m.group().decode("ascii") for m in _AIA.finditer(der)))


def completer_chaine(hote: str, dossier: str | os.PathLike = "data/certificats", port: int = 443,
                     lire_certificat=None, telecharger=None) -> str | None:
    """Fichier d'autorités (certifi + intermédiaire manquant de l'hôte), ou None si impossible.

    lire_certificat, telecharger : remplaçables pour les tests.
    """
    import certifi
    from pathlib import Path

    try:
        pem = (lire_certificat or (lambda h, p: _ssl.get_server_certificate((h, p), timeout=20)))(hote, port)
        adresses = adresses_intermediaire(_ssl.PEM_cert_to_DER_cert(pem))
        if not adresses:
            log.warning("%s : certificat sans adresse d'intermédiaire, chaîne impossible à compléter", hote)
            return None
        brut = (telecharger or (lambda u: requests.get(u, timeout=20).content))(adresses[0])
        intermediaire = brut.decode("ascii") if brut.lstrip().startswith(b"-----BEGIN") \
            else _ssl.DER_cert_to_PEM_cert(brut)
    except (OSError, ValueError, requests.RequestException) as e:
        log.warning("%s : chaîne de certificats impossible à compléter (%s)", hote, type(e).__name__)
        return None
    chemin = Path(dossier) / f"{hote}.pem"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(Path(certifi.where()).read_text(encoding="ascii") + "\n" + intermediaire, encoding="ascii")
    log.info("%s : certificat intermédiaire ajouté (%s)", hote, adresses[0])
    return str(chemin)
