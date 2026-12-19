"""Demandes en langage naturel sur une étude : tableaux de bord, questions, synthèses (responsable : Souleymane).

Questions et synthèses : tableaux.reponses (consignes, contrôle des chiffres) et tableaux.faits (dossier de faits).

L'utilisateur écrit ce qu'il veut voir ; l'IA (radar/ia, Abdellah) traduit la demande en plan JSON ; ce module
vérifie le plan contre le catalogue de l'étude, calcule chaque graphique sur la base et l'affiche.

    from tableaux import SourceDuckDB, catalogue_etude, generer
    with SourceDuckDB("data/scraping.duckdb") as source:
        cat = catalogue_etude(source, session_id)        # à donner à l'IA : cat.decrire()
        tdb = generer(plan, source, session_id)          # plan = JSON écrit par l'IA
    # Streamlit : from tableaux.figures import afficher ; afficher(tdb, st)
    # Fichier   : from tableaux.figures import en_html  ; Path("tdb.html").write_text(en_html(tdb))

Voir docs/tableaux.md.
"""
from .base import SourceDuckDB
from .catalogue import Catalogue, construire
from .execution import Resultat, TableauDeBord, generer
from .plan import EXEMPLE, FORMAT, Verification, plan_par_defaut, verifier


def client_pour_demandes():
    """Client IA pour les demandes de l'interface (tableau, question, synthèse), qui doivent répondre vite :
    - modèle rapide en tête (GEMINI_MODEL_DEMANDES, gemini-flash-lite-latest par défaut) ;
    - délai d'attente court (GEMINI_TIMEOUT_DEMANDES, 30 s) avant de passer au modèle suivant ;
    - mémoire du dernier modèle qui a répondu, séparée de celle de la collecte.
    None si aucune IA n'est disponible."""
    import os
    from pathlib import Path

    from radar.ia.llm import ClientGemini, charger_env, creer_client
    charger_env()
    client = creer_client("auto")
    if isinstance(client, ClientGemini):
        client.timeout_s = float(os.environ.get("GEMINI_TIMEOUT_DEMANDES", "30"))
        client.memoire = Path("data/ia/modele_gemini_demandes.json")
        rapide = os.environ.get("GEMINI_MODEL_DEMANDES", "gemini-flash-lite-latest").strip()
        tete = [m for m in (client._modele_memorise(), rapide) if m]
        client.modeles = list(dict.fromkeys(tete + client.modeles))
    return client


def catalogue_etude(source, session_id: int | None = None) -> Catalogue:
    """Catalogue des données d'une étude (la dernière si session_id est None)."""
    return construire(source, session_id)[0]


def consigne_ia(demande: str, catalogue: Catalogue) -> str:
    """Consigne de référence pour l'IA : catalogue, format et exemple. Abdellah peut l'enrichir."""
    import json
    return (f"Tu prépares un tableau de bord pour une étude de veille concurrentielle.\n\n"
            f"DEMANDE DE L'UTILISATEUR : {demande}\n\nCATALOGUE DES DONNÉES DISPONIBLES :\n{catalogue.decrire()}\n"
            f"{FORMAT}\nExemple de réponse (pour une autre étude) :\n"
            f"{json.dumps(EXEMPLE, ensure_ascii=False)}\n")


__all__ = ["SourceDuckDB", "Catalogue", "catalogue_etude", "client_pour_demandes", "consigne_ia", "generer", "verifier", "Verification",
           "TableauDeBord", "Resultat", "FORMAT", "EXEMPLE", "plan_par_defaut"]
