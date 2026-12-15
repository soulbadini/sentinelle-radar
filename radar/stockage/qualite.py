"""Contrôles de qualité des lignes extraites (doublons, lignes vides, valeurs mal formées)."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Dict, List, Optional, Tuple


def _vide(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _bien_forme(valeur, type_: str) -> bool:
    if type_ == "nombre":
        return isinstance(valeur, (int, float)) and not isinstance(valeur, bool)
    if type_ == "booleen":
        return isinstance(valeur, bool)
    if type_ == "date":
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y"):
            try:
                datetime.strptime(str(valeur).strip(), fmt)
                return True
            except ValueError:
                pass
        return False
    return True


def analyser(lignes: List[Tuple[str, dict]], schema: Optional[dict] = None) -> Dict:
    """`lignes` = liste de (url_source, données). Retourne le rapport de qualité."""
    types = {c["nom"]: c["type"] for c in (schema or {}).get("colonnes", [])}
    rapport = {"total": len(lignes), "vides": 0, "doublons": 0, "incompletes": 0,
               "mal_formees": 0, "sans_provenance": 0, "manquants_par_colonne": {}}
    vues = set()
    for url, donnees in lignes:
        if not url:
            rapport["sans_provenance"] += 1
        if all(_vide(v) for v in donnees.values()):
            rapport["vides"] += 1
            continue
        cle = json.dumps({k: str(v).strip().lower() for k, v in donnees.items()}, sort_keys=True)
        if cle in vues:
            rapport["doublons"] += 1
        vues.add(cle)
        manquantes = [k for k in (types or donnees) if _vide(donnees.get(k))]
        if manquantes:
            rapport["incompletes"] += 1
            for k in manquantes:
                rapport["manquants_par_colonne"][k] = rapport["manquants_par_colonne"].get(k, 0) + 1
        if any(not _vide(donnees.get(k)) and not _bien_forme(donnees[k], t) for k, t in types.items()):
            rapport["mal_formees"] += 1
    return rapport
