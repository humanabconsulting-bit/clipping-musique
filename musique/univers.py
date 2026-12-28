"""Cohérence des univers cinématographiques (règle du propriétaire du 28/12).

Une vidéo = UN seul univers de série ou de film, gardé jusqu'à la fin. Compositions autorisées :
  A artiste + série Snowfall + lifestyle · B artiste + lifestyle · C artiste + MobLand + lifestyle
  D artiste + Snowfall · E artiste + MobLand · F clip officiel seul · G vidéos perso de l'artiste seules
  H artiste + football · I football intégral
Interdits : deux séries / films dans un même montage ; football + lifestyle ; football + série.
Une série déjà prise par une variante d'un morceau n'est pas reprise pour un autre montage de ce morceau.
Matière insuffisante → on complète avec l'artiste ou le lifestyle (si la composition le prévoit), JAMAIS
avec une deuxième série.

Contrôle n° 1 (avant montage) : `filtrer` ne laisse dans les plans proposés qu'une seule série (réservée).
Contrôle n° 2 (après production, avant la salle) : `controle` (appelé par controles.avant_salle)."""
from __future__ import annotations

import hashlib
import re

from .commun import DATA, lire

# Séries / films connus : préfixe du nom de fichier → (série, personnages)
SERIES = {
    "snowfall": {"nom": "Snowfall", "prefixes": ("snow-fall", "snowfall"), "personnages": []},
    "mobland": {"nom": "MobLand", "prefixes": ("harry-da-so", "mobland", "mob-land"), "personnages": ["Harry Da Souza"]},
}
COMPOSITIONS = {
    "A": {"artiste", "serie:snowfall", "lifestyle"}, "B": {"artiste", "lifestyle"},
    "C": {"artiste", "serie:mobland", "lifestyle"}, "D": {"artiste", "serie:snowfall"},
    "E": {"artiste", "serie:mobland"}, "F": {"artiste"}, "G": {"artiste"},
    "H": {"artiste", "football"}, "I": {"football"},
}


def serie_du_nom(nom: str, fiche: dict | None = None) -> str | None:
    fiche = fiche or {}
    if fiche.get("serie"):
        return str(fiche["serie"]).lower()
    if fiche.get("univers") in SERIES:
        return fiche["univers"]
    n = (fiche.get("source") or nom or "").lower().split("/")[-1]
    for cle, s in SERIES.items():
        if n.startswith(s["prefixes"]):
            return cle
    return None


def categorie(p: dict) -> str:
    """artiste / lifestyle / football / serie:<cle>, pour un plan du montage."""
    if p.get("joueur") or p.get("banque") == "banque-football" or p.get("origine") == "football":
        return "football"
    s = serie_du_nom(p.get("nom", ""), p)
    if s:
        return "serie:" + s
    if p.get("origine") in ("generale", "pexels", "rallonge", "lifestyle"):
        return "lifestyle"
    return "artiste"      # base, clip officiel, banque de l'artiste, react de l'artiste


def composition(cats: set[str]) -> str | None:
    """Lettre de la composition autorisée qui correspond, sinon None."""
    for lettre, permis in COMPOSITIONS.items():
        if cats and cats <= permis and (cats == permis or lettre in "BFGI" or (cats - {"lifestyle"}) == (permis - {"lifestyle"})):
            return lettre
    return None


def motifs(cats: set[str]) -> list[str]:
    series = sorted(c[6:] for c in cats if c.startswith("serie:"))
    m = []
    if len(series) > 1:
        m.append("deux séries dans la même vidéo (" + " + ".join(SERIES.get(s, {}).get("nom", s) for s in series) + ")")
    if "football" in cats and "lifestyle" in cats:
        m.append("football mélangé avec du lifestyle")
    if "football" in cats and series:
        m.append("football mélangé avec une série")
    if not m and cats and composition(cats) is None:
        m.append("composition non autorisée (" + ", ".join(sorted(cats)) + ")")
    return m


def _cle_morceau(artiste: str, titre: str) -> str:
    t = re.sub(r"\s*[\(\[](feat|ft)\.?[^\)\]]*[\)\]]", "", titre or "", flags=re.I)
    return f"{(artiste or '').lower()}|{re.sub(r'[^a-z0-9]+', '-', t.lower()).strip('-')}"


def series_prises(artiste: str, titre: str, clips: list[dict] | None = None, sauf: str = "") -> dict[str, str]:
    """Série → code de la vidéo de ce morceau qui l'utilise déjà (vidéos écartées / remplacées ignorées)."""
    k = _cle_morceau(artiste, titre)
    prises = {}
    for c in clips if clips is not None else (lire(DATA / "clips.json", []) or []):
        if c.get("code") == sauf or c.get("ecartee") or c.get("remplacee_par") or c.get("essai"):
            continue
        if _cle_morceau(c.get("artiste", ""), c.get("titre_son", "")) != k:
            continue
        for p in c.get("plans") or []:
            cat = categorie(p)
            if cat.startswith("serie:"):
                prises.setdefault(cat[6:], c.get("code", "?"))
    return prises


def filtrer(plans: list[dict], artiste: str, titre: str, graine: str = "", clips: list[dict] | None = None,
            log=print) -> list[dict]:
    """Contrôle n° 1 : une seule série au plus dans les plans proposés au montage, jamais une série déjà prise
    par une autre variante de ce morceau. Les autres séries sont retirées (jamais utilisées en complément)."""
    dispo = sorted({categorie(p)[6:] for p in plans if categorie(p).startswith("serie:")})
    if not dispo:
        return plans
    prises = series_prises(artiste, titre, clips) if titre else {}
    libres = [s for s in dispo if s not in prises]
    garde = None
    if libres:   # choix stable mais différent selon la variante (graine = passage / compte / heure)
        garde = libres[int(hashlib.sha1(f"{titre}|{graine}".encode()).hexdigest(), 16) % len(libres)]
    out = [p for p in plans if not categorie(p).startswith("serie:") or categorie(p)[6:] == garde]
    log(f"Univers : {'série ' + SERIES.get(garde, {}).get('nom', garde) + ' réservée' if garde else 'aucune série libre'}"
        f" ; écartées : {', '.join(s for s in dispo if s != garde) or '-'}")
    return out


def controle(c: dict, clips: list[dict] | None = None) -> list[str]:
    """Contrôle n° 2, avant la salle de projection."""
    cats = {categorie(p) for p in c.get("plans") or []}
    m = motifs(cats)
    for s in (x[6:] for x in cats if x.startswith("serie:")):
        autre = series_prises(c.get("artiste", ""), c.get("titre_son", ""), clips, sauf=c.get("code", "")).get(s)
        if autre and not c.get("essai"):
            m.append(f"série {SERIES.get(s, {}).get('nom', s)} déjà utilisée pour ce morceau ({autre})")
    return m


def fiches(banque: dict, clips: list[dict]) -> int:
    """Complète les fiches des extraits de série : série, univers, personnages, émotion, type de scène,
    historique d'utilisation, droits (« a_valider » tant que le propriétaire n'a pas confirmé)."""
    usage: dict[str, list[str]] = {}
    for c in clips:
        for p in c.get("plans") or []:
            usage.setdefault(p.get("nom", ""), []).append(c.get("code", ""))
    n = 0
    for fichiers in banque.values():
        for nom, f in fichiers.items():
            s = serie_du_nom(nom, f)
            if not s:
                continue
            info = SERIES.get(s, {"nom": s, "personnages": []})
            f.update(serie=info["nom"], univers=s, personnages=f.get("personnages") or info["personnages"],
                     emotion_dominante=f.get("emotion") or f.get("emotion_dominante") or "à renseigner",
                     type_scene=f.get("type_scene") or ("nuit" if f.get("ambiance") == "nuit" else f.get("ambiance") or "à renseigner"),
                     historique=sorted(set(usage.get(nom, []))),
                     droits="valides" if f.get("droits_valides") else "a_valider")
            n += 1
    return n
