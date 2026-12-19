"""
tableaux.py
===========
Appels à l'IA pour les demandes en langage naturel (responsable : Abdellah).

Les consignes de référence et les contrôles viennent du paquet `tableaux/` (Souleymane) :
ici, on appelle Gemini, on vérifie ce qu'il répond et on retombe sur un plan B si l'IA échoue.

* classer_demande   : « tableau », « question », « synthese » ou « etude »
* planifier_tableau : demande -> plan de graphiques (2e essai si le plan contient des erreurs)
* repondre_question : question -> petit plan calculé -> réponse rédigée à partir des résultats
* rediger_synthese  : dossier de faits -> texte en Markdown (SWOT, résumé...)

Au plus 2 appels à l'IA par demande (quota gratuit de Gemini).
"""
from __future__ import annotations

import logging
from typing import Any, Dict

from tableaux import consigne_ia, generer, verifier
from tableaux.rag import passages_en_texte, retrouver
from tableaux.reponses import (TYPES_DEMANDE, chiffres_non_verifies, classer_sans_ia, consigne_classement,
                               consigne_question, consigne_reponse, consigne_synthese, nombres_des_passages,
                               resultats_en_texte)

log = logging.getLogger(__name__)


def _dict(valeur: Any) -> Dict:
    """Une réponse d'IA qui n'est pas un objet JSON est traitée comme vide."""
    return valeur if isinstance(valeur, dict) else {}


def classer_demande(client, texte: str, etude_existante: bool = True) -> str:
    """'etude' | 'tableau' | 'question' | 'synthese' ; classer_sans_ia(texte) si l'IA échoue."""
    if not etude_existante:
        return "etude"                       # sans étude ouverte, seule une nouvelle collecte est possible
    try:
        reponse = _dict(client.generer_json(consigne_classement(texte, etude_existante)))
    except Exception as exc:
        log.warning("Classement par l'IA impossible (%s) : classement par mots-clés", exc)
        return classer_sans_ia(texte)
    type_ = str(reponse.get("type", "")).strip().lower().replace("è", "e")
    return type_ if type_ in TYPES_DEMANDE else classer_sans_ia(texte)


def planifier_tableau(client, demande: str, catalogue) -> Dict:
    """Plan JSON des graphiques. Si le plan contient des erreurs, un 2e essai avec la liste des erreurs."""
    consigne = consigne_ia(demande, catalogue)
    plan = _dict(client.generer_json(consigne))
    verification = verifier(plan, catalogue)
    if not verification.erreurs:
        return plan
    log.info("Plan de l'IA corrigé en 2e essai : %s", verification.erreurs)
    consigne2 = (consigne + "\nTa réponse précédente contenait des erreurs :\n"
                 + "\n".join(f"- {e}" for e in verification.erreurs)
                 + "\nCorrige-les et renvoie le plan complet, en JSON.")
    plan2 = _dict(client.generer_json(consigne2))
    return plan2 if verifier(plan2, catalogue).valide else plan


def repondre_question(client, question: str, catalogue, source) -> Dict:
    """Plan -> calcul -> réponse rédigée à partir des résultats et des passages retrouvés (RAG)."""
    plan = _dict(client.generer_json(consigne_question(question, catalogue)))
    tdb = generer(plan, source, catalogue.session_id)
    texte, nombres = resultats_en_texte(tdb)
    try:
        passages = retrouver(source, catalogue.session_id, question, k=6).passages
    except Exception as exc:                 # la recherche ne doit jamais faire échouer la réponse
        log.warning("Recherche de passages impossible : %s", exc)
        passages = []
    rep = _dict(client.generer_json(consigne_reponse(question, texte, passages_en_texte(passages))))
    reponse = str(rep.get("reponse") or "Je n'ai pas pu formuler de réponse à partir des données.")
    connus = nombres | nombres_des_passages(passages)      # un chiffre repris d'un passage n'est pas inventé
    return {"reponse": reponse,
            "complete": bool(rep.get("complete", False)),
            "sources": rep.get("sources") or [],
            "passages": passages,
            "tableau": tdb,
            "a_verifier": chiffres_non_verifies(reponse, connus, question)}


def rediger_synthese(client, demande: str, faits) -> Dict:
    """Texte Markdown rédigé à partir du dossier de faits ; les chiffres inconnus sont signalés."""
    syn = _dict(client.generer_json(consigne_synthese(demande, faits)))
    texte = str(syn.get("texte") or "Le dossier ne permet pas de rédiger cette synthèse.")
    return {"titre": str(syn.get("titre") or "Synthèse"),
            "texte": texte,
            "sources": syn.get("sources") or [],
            "a_verifier": chiffres_non_verifies(texte, faits.nombres, demande)}
