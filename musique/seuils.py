"""Critère d'entrée commun aux quatre formats."""
from math import isfinite


def budget_positif(montant):
    return type(montant) in (int, float) and isfinite(montant) and montant > 0
