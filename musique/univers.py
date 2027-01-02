"""Cohérence des univers cinématographiques (règle du propriétaire du 28/12).

Une vidéo = UN seul univers de série ou de film, gardé jusqu'à la fin. Compositions autorisées :
  A artiste + série Snowfall + lifestyle · B artiste + lifestyle · C artiste + MobLand + lifestyle
  D artiste + Snowfall · E artiste + MobLand · F clip officiel seul · G vidéos perso de l'artiste seules
  H artiste + football · I football intégral
Interdits : deux séries / films dans un même montage ; football + lifestyle ; football + série.
Une série déjà prise par une variante d'un morceau n'est pas reprise pour un autre montage de ce morceau.
Matière insuffisante → on complète avec l'artiste ou le lifestyle (si la composition le prévoit), JAMAIS
avec une deuxième série.

Contrôle n° 1 (avant montage) : `choisir_variante` + `appliquer_variante` ne laissent qu'une seule série (réservée).
Contrôle n° 2 (après production, avant la salle) : `controle` (appelé par controles.avant_salle)."""
from __future__ import annotations

import re
import unicodedata

from . import strategie_prod
from .commun import DATA, lire

# Séries / films connus : préfixe du nom de fichier → (série, personnages)
SERIES = {
    "snowfall": {"nom": "Snowfall", "prefixes": ("snow-fall", "snowfall", "video-snow-fall"), "personnages": []},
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


# 31/12 (règles permanentes du propriétaire, voir docs/REGLES_ARTISTIQUES.md) : les séries servent surtout aux morceaux
# sombres / hardcore / énervés, ou quand les paroles parlent de leur univers. Au moins 2 mots DIFFÉRENTS sont exigés :
# un seul mot (« mon ennemi » dans une chanson d'amour) ne suffit pas.
MOTS_SOMBRES = set("""arme armes armee kalash glock gun calibre balle balles tirer tire tuer tue mort morts sang guerre
soldat soldats hitman venger vengeance ennemi ennemis haine seum rage traitre traitres trahison police keufs flics conde
condes prison cellule hagra drogue coke stup stups shit bicrave deal dealer trafic kilos plaquette gang mafia cartel braquage
cercueil enfer maudit cite tess quartier bendo rue ghetto valise frontiere cagoule otage menace""".split())


def paroles_sombres(paroles: str) -> list[str]:
    """Mots du passage qui collent à l'univers des séries (vide si moins de 2 mots différents)."""
    t = "".join(ch for ch in unicodedata.normalize("NFKD", (paroles or "").lower()) if not unicodedata.combining(ch))
    trouves = sorted(set(re.findall(r"[a-z]+", t)) & MOTS_SOMBRES)
    return trouves if len(trouves) >= 2 else []


VARIANTES = {"A": "artiste + une série + lifestyle", "B": "artiste + lifestyle en alternance",
             "C": "artiste + une autre série + lifestyle", "D": "artiste + une série seulement",
             "E": "intro artiste puis lifestyle", "F": "clip officiel seul"}


def choisir_variante(plans: list[dict], artiste: str, titre: str, paroles: str, clips: list[dict], force: str = "",
                     duree: float = 30.0, demandee: str = "", base: bool = False) -> dict:
    """Composition de CETTE vidéo. Change à chaque variante du morceau ; ce sont des possibilités, pas une obligation :
    faute de matière on revient à une composition plus simple. G (football) reste le moteur football.py."""
    k = _cle_morceau(artiste, titre)
    faits = [c for c in clips if not c.get("ecartee") and not c.get("remplacee_par") and not c.get("essai")
             and _cle_morceau(c.get("artiste", ""), c.get("titre_son", "")) == k]
    rang = len(faits)
    de_artiste = [p for p in plans if categorie(p) == "artiste"]
    dispo = sorted({categorie(p)[6:] for p in plans if categorie(p).startswith("serie:")})
    prises = series_prises(artiste, titre, clips) if titre else {}
    nouvelle = strategie_prod.active("compositions")
    # 02/01 : une même série peut resservir pour le morceau avec d'autres extraits (une seule série par montage)
    libres = sorted(dispo, key=lambda s: s in prises) if nouvelle else [s for s in dispo if s not in prises]
    if demandee in libres and not force:      # série demandée explicitement (--tags snow,fall) : elle passe avant le lexique
        libres, force = [demandee], "A"
    mots = paroles_sombres(paroles)
    r = {"serie": None, "mots": mots, "rang": rang}
    if force and force not in VARIANTES:
        raise ValueError(f"composition « {force} » inconnue ({', '.join(VARIANTES)})")
    if nouvelle and not force and (de_artiste or base):
        clip = re.sub(r"[^a-z0-9]+", "-", _cle_morceau(artiste, titre).split("|")[1]).strip("-")
        force, r["serie"] = composition_suivante(de_artiste, libres, prises, mots, faits, duree, clip)
        if force == "F":
            r["clip"] = clip
        r["variante"] = force
        return r
    # toutes les compositions du propriétaire contiennent l'artiste : pas de série sans image de l'artiste
    # (mode base : la vidéo de base montre déjà l'artiste)
    if libres and (de_artiste or base) and (force in ("A", "C", "D") or (not force and mots and rang % 2 == 0)):
        r["serie"] = libres[(rang // 2) % len(libres)]
        riche = sum(p.get("duree", 0) for p in de_artiste) >= duree and len(de_artiste) >= 6
        r["variante"] = force or ("D" if riche and rang % 4 == 2 else "C" if prises else "A")
    elif force == "F" and de_artiste:
        r["variante"] = "F"
    elif de_artiste and (force == "E" or (not force and rang % 4 == 3)):
        r["variante"] = "E"
    else:
        r["variante"] = "B"
    return r


def composition_suivante(de_artiste: list[dict], series: list[str], prises: dict, mots: list[str], faits: list[dict],
                         duree: float, titre_clip: str = "") -> tuple[str, str | None]:
    """02/01 : parmi les compositions que la matière permet, la moins utilisée pour ce morceau (A à F ; G = moteur
    football). Une composition peut revenir avec d'autres images. Séries : seulement si les paroles s'y prêtent."""
    riche = sum(p.get("duree", 0) for p in de_artiste) >= duree and len(de_artiste) >= 6
    clip = [p for p in de_artiste if titre_clip and titre_clip in str(p.get("nom") or "").lower()]      # clip de CE morceau
    possibles = ["B"] + (["E"] if de_artiste else [])
    if series and mots:
        possibles += ["A"] + (["D"] if riche else []) + (["C"] if prises and series[0] not in prises else [])
    if sum(p.get("duree", 0) for p in clip) >= 1.5 * duree:
        possibles.append("F")
    usage = [(c.get("composition") or {}).get("variante") or "B" for c in faits]
    v = min(possibles, key=lambda x: (usage.count(x), possibles.index(x)))
    return v, (series[0] if v in ("A", "C", "D") else None)


def appliquer_variante(plans: list[dict], v: dict) -> list[dict]:
    """Plans permis par la composition ; une seule série au plus, mise en avant (`vedette`)."""
    out = []
    for p in plans:
        cat = categorie(p)
        if cat.startswith("serie:"):
            if cat[6:] != v["serie"]:
                continue
            p = dict(p, vedette=True)
        elif cat == "lifestyle" and v["variante"] in ("D", "F"):
            continue
        elif cat == "artiste" and v.get("clip") and v["clip"] not in str(p.get("nom") or "").lower():
            continue
        out.append(p)
    return out


def controle(c: dict, clips: list[dict] | None = None) -> list[str]:
    """Contrôle n° 2, avant la salle de projection."""
    cats = {categorie(p) for p in c.get("plans") or []}
    m = motifs(cats)
    if c.get("corrige_de"):
        return m                                  # mêmes plans que l'original, volontairement (paroles corrigées)
    for s in (x[6:] for x in cats if x.startswith("serie:")):
        autre = series_prises(c.get("artiste", ""), c.get("titre_son", ""), clips, sauf=c.get("code", "")).get(s)
        if autre and not c.get("essai") and not strategie_prod.active("compositions"):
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
