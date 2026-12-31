"""Paliers de qualité des extraits. Sans outil lourd : le chef d'agence (serveur sans numpy) s'en sert aussi."""
from __future__ import annotations

QUALITE_DEFAUT = {"hd_px": 720, "min_px": 480, "nettete_min": 8.0, "manuels": []}


def palier(p: dict, regles: dict | None = None) -> str:
    """« hd » (≥ 1080 ou 4K), « normal » (720), « reduit » (480–719, si l'image est exploitable), « manuel » (sous
    480 : seulement si le propriétaire l'a validée à la main), « refuse »."""
    r = {**QUALITE_DEFAUT, **(regles or {})}
    cote = min(p.get("largeur", 0), p.get("hauteur", 0))
    if p.get("origine") == "demo" or cote >= 1080:
        return "hd"
    if cote >= r["hd_px"]:
        return "normal"
    net = p.get("nettete")
    if cote >= r["min_px"]:
        return "reduit" if net is None or net >= r["nettete_min"] else "refuse"
    return "manuel" if p.get("nom") in (r.get("manuels") or []) else "refuse"
