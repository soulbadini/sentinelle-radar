"""Sources de Sentinelle Radar (responsable : Souleymane).

- decouverte : solution de secours quand aucune URL n'est fournie (IA, flux RSS, GDELT) ;
- complements : YouTube et Wikipédia, interrogés par API et ajoutés aux pages du crawler.
"""
from .complements import Complements
from .complements import collecter as collecter_complements
from .decouverte import Decouverte, decouvrir, enregistrer

__all__ = ["Complements", "Decouverte", "collecter_complements", "decouvrir", "enregistrer"]
