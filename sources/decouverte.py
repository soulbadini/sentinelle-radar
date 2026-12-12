"""Solution de secours quand aucune URL n'est fournie : trouver les URL de départ du crawler.

1. L'IA propose les sites à explorer, des mots-clés de presse (français et anglais) et des flux RSS
   spécialisés du thème ; chaque site et chaque flux proposé est vérifié.
2. Les flux RSS (registre + flux spécialisés) et GDELT fournissent des articles récents qui citent les mots-clés.
3. L'IA écarte les articles qui n'ont rien à voir avec l'objectif (mots-clés ambigus).
4. Les URL trouvées deviennent les URL de départ : sites d'abord, articles ensuite.

Si des URL sont fournies par l'utilisateur, cette étape n'est pas appelée.
Chaque source peut échouer sans bloquer les autres : les erreurs sont listées dans le résultat.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import gdelt, gemini_sites, rss

log = logging.getLogger(__name__)


@dataclass
class Decouverte:
    objectif: str
    mots_cles: list[str]
    mots_cles_presse: list[str] = field(default_factory=list)
    sites: list[dict] = field(default_factory=list)
    flux_specialises: list[dict] = field(default_factory=list)
    articles: list[dict] = field(default_factory=list)
    articles_ecartes: list[dict] = field(default_factory=list)     # écartés par le tri de l'IA (pour contrôle)
    erreurs: list[str] = field(default_factory=list)
    date: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))

    def urls(self) -> list[str]:
        """URL de départ du crawler, sans doublon : sites d'abord, articles ensuite."""
        return list(dict.fromkeys([s["url"] for s in self.sites] + [a["url"] for a in self.articles]))

    def resume(self) -> str:
        origines: dict[str, int] = {}
        for x in self.sites + self.articles:
            origines[x["origine"]] = origines.get(x["origine"], 0) + 1
        detail = ", ".join(f"{n} {o}" for o, n in origines.items()) or "aucune"
        return f"{len(self.urls())} URL de départ ({detail}), {len(self.erreurs)} erreur(s)"


def _fusionner_mots(*listes: list[str], maximum: int = 10) -> list[str]:
    mots: list[str] = []
    for liste in listes:
        for m in liste or []:
            m = (m or "").strip()
            if m and m.lower() not in (x.lower() for x in mots):
                mots.append(m)
    return mots[:maximum]


def decouvrir(objectif: str = "", mots_cles: list[str] | None = None, max_sites: int = 6, max_articles: int = 10,
              langues: tuple[str, ...] = ("fr", "en"), client_ia=None, verifier_sites: bool = True,
              avec_presse: bool = True, http=None, max_flux: int = 4, trier_articles: bool = True) -> Decouverte:
    """Cherche les URL de départ à partir d'un objectif et/ou de mots-clés.

    client_ia : client de radar.ia.llm (Gemini ou Ollama) ; None = pas de sites proposés par l'IA.
    """
    mots_cles = [m.strip() for m in (mots_cles or []) if m and m.strip()]
    res = Decouverte(objectif=(objectif or "").strip(), mots_cles=mots_cles)
    if not res.objectif and not mots_cles:
        res.erreurs.append("Ni objectif ni mot-clé : impossible de chercher des URL de départ")
        return res

    # 1) Sites, mots-clés de presse et flux RSS spécialisés proposés par l'IA
    mots_ia: list[str] = []
    flux_proposes: list[dict] = []
    if client_ia is not None:
        res.sites, mots_ia, flux_proposes, erreurs = gemini_sites.proposer(
            client_ia, res.objectif, mots_cles, max_sites, max_flux, verifier=verifier_sites, http=http)
        res.erreurs.extend(erreurs)
        if avec_presse and flux_proposes:
            if verifier_sites:
                res.flux_specialises, erreurs = rss.valider_flux(flux_proposes, http)
                res.erreurs.extend(erreurs)
            else:
                res.flux_specialises = flux_proposes
    else:
        res.erreurs.append("IA indisponible : aucun site proposé (vérifier GEMINI_API_KEY dans .env)")

    # 2) Articles de presse : RSS (récents, français et anglais) puis GDELT
    res.mots_cles_presse = _fusionner_mots(mots_cles, mots_ia)
    if avec_presse and max_articles > 0:
        if not res.mots_cles_presse:
            res.erreurs.append("Aucun mot-clé pour chercher des articles de presse")
        else:
            # On cherche deux fois plus d'articles que nécessaire : le tri par l'IA en écartera une partie
            arts_rss, err_rss = rss.chercher(res.mots_cles_presse, max_articles, langues, client=http,
                                             flux_en_plus=res.flux_specialises)
            arts_gdelt, err_gdelt = gdelt.chercher(res.mots_cles_presse, max_articles, langues)
            res.erreurs.extend(err_rss + err_gdelt)
            vus: set[str] = set()
            candidats = []
            for a in arts_rss + arts_gdelt:
                if a["url"] not in vus:
                    vus.add(a["url"])
                    candidats.append(a)
            if client_ia is not None and trier_articles:
                gardes, erreurs = gemini_sites.trier_articles(client_ia, res.objectif, res.mots_cles_presse,
                                                              candidats)
                urls_gardees = {a["url"] for a in gardes}
                res.articles_ecartes = [a for a in candidats if a["url"] not in urls_gardees]
                candidats = gardes
                res.erreurs.extend(erreurs)
            # Équilibre entre les sources : on alterne RSS et GDELT jusqu'au maximum
            par_source = [[a for a in candidats if a["origine"] == o] for o in ("rss", "gdelt")]
            while len(res.articles) < max_articles and any(par_source):
                for liste in par_source:
                    if liste and len(res.articles) < max_articles:
                        res.articles.append(liste.pop(0))

    log.info("découverte : %s", res.resume())
    return res


def enregistrer(res: Decouverte, dossier: str | Path = "data/decouverte") -> Path:
    """Garde une trace de la découverte (d'où vient chaque URL) dans un fichier JSON."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"decouverte-{res.date.replace(':', '').replace('+0000', 'Z')[:17]}.json"
    chemin.write_text(json.dumps(asdict(res), ensure_ascii=False, indent=2), encoding="utf-8")
    return chemin
