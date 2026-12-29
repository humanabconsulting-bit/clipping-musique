"""Profil « neon_rouge » → néon ORANGE V2 (28/12, demande du propriétaire) — modèle vidéo du propriétaire :
UN mot (ou un petit groupe de 2 mots courts) à la fois, au centre, sur une seule ligne ; mots forts en néon
orange (cœur lumineux NET + liseré orange net, néon proche et halo extérieur flous DERRIÈRE la lettre),
petits mots en blanc ; jamais un mot écrit sur un autre ; légère impulsion 95 % → 103 % → 100 % à l'apparition.
Couches (de l'arrière vers l'avant) : 0 ombre noire de séparation · 1 halo extérieur · 2 néon proche · 3 lettre nette.
Le flou n'est JAMAIS appliqué à la couche 3."""
from __future__ import annotations

from .kinetique import PETITS, _ass_couleur, _maj, _nettoie, _norm, _t, choisir_forts

# variantes de l'essai A / B / C (B = recommandée). Opacités en % ; flous en px (1080p).
VARIANTES = {
    "A": {"coeur": "#FF9442", "orange": "#FF7A20", "neon": "#FF5E00", "halo2": "#FF4500",
          "neon_op": 40, "neon_flou": 3, "halo_op": 15, "halo_flou": 10, "taille": 62, "taille_forte": 97},
    # A2 (28/12) : style M0137 VALIDÉ, avec un orange PUR et uniforme dans la lettre (aucun blanc / beige / jaune)
    "A2": {"coeur": "#FF7900", "orange": "#FF7900", "neon": "#FF6600", "halo2": "#FF5100",
           "neon_op": 40, "neon_flou": 3, "halo_op": 15, "halo_flou": 10, "taille": 62, "taille_forte": 97},
    # A3/A4/A5 (28/12) : A2 avec un orange plus profond et électrique (seule la couleur change)
    "A3": {"coeur": "#FF6600", "orange": "#FF6600", "neon": "#FF5500", "halo2": "#FF4800",
           "neon_op": 40, "neon_flou": 3, "halo_op": 15, "halo_flou": 10, "taille": 62, "taille_forte": 97},
    "A4": {"coeur": "#FF5900", "orange": "#FF5900", "neon": "#FF4C00", "halo2": "#FF4000",
           "neon_op": 40, "neon_flou": 3, "halo_op": 15, "halo_flou": 10, "taille": 62, "taille_forte": 97},
    "A5": {"coeur": "#FF4D00", "orange": "#FF4D00", "neon": "#FF4000", "halo2": "#FF3300",
           "neon_op": 40, "neon_flou": 3, "halo_op": 15, "halo_flou": 10, "taille": 62, "taille_forte": 97},
    # A6 (28/12, ESSAI — A5 n'est pas modifié) : les couleurs de A5 + les qualités du texte de référence M0176
    # (calligraphie rose) : taille mesurée avec la VRAIE police (le mot remplit sa place, jamais coupé), halo visible
    # en deux couches (grand halo doux + halo serré) derrière une lettre nette, petite apparition 107 % → 100 % en
    # 80 ms sur TOUS les mots (blancs compris), liseré de lettre 1,6.
    "A6": {"coeur": "#FF4D00", "orange": "#FF4D00", "neon": "#FF4000", "halo2": "#FF3300",
           "neon_op": 47, "neon_flou": 4, "neon_bord": 4, "halo_op": 22, "halo_flou": 20, "halo_bord": 10,
           "taille": 84, "taille_forte": 140, "largeur_max": 860, "mesure": True, "apparition_tous": True,
           "lettre_bord": 1.6, "centre": True, "largeur_max_centre": 820},
    "B": {"coeur": "#FFB066", "orange": "#FF7A20", "neon": "#FF5E00", "halo2": "#FF4500",
          "neon_op": 50, "neon_flou": 4, "halo_op": 20, "halo_flou": 13, "taille": 65, "taille_forte": 101},
    "C": {"coeur": "#FFC88E", "orange": "#FF7A20", "neon": "#FF5E00", "halo2": "#FF4500",
          "neon_op": 55, "neon_flou": 5, "halo_op": 25, "halo_flou": 16, "taille": 65, "taille_forte": 101},
}
DEFAUT = {"police": "Montserrat ExtraBold", "couleur": "#FFFFFF", "variante": "B", **VARIANTES["B"],
          "espacement": 4, "ombre_op": 45, "y": 940, "frequence": 0.45, "ecart_min": 0.55, "fondu_ms": 70,
          "largeur_max": 918}           # 85 % de 1080


def _a(op: float) -> str:
    """opacité % → alpha ASS (00 opaque, FF transparent)"""
    return f"&H{int(round(255 * (1 - max(0, min(100, op)) / 100))):02X}&"


def styles(r: dict) -> list[str]:
    s = f"Style: Neon,{r['police']},{r['taille']},&H00FFFFFF,&H00FFFFFF,&H00000000,&HFF000000,0,0,0,0,100,100," \
        f"{r['espacement']},0,1,0,0,5,40,40,0,1"
    return [s]


def _petit(m: str) -> bool:
    n = _norm(m)
    return n in PETITS or len(n) <= 2


POLICE_FICHIER = __import__("pathlib").Path(__file__).resolve().parent.parent / "polices" / "Montserrat-ExtraBold.ttf"
RATIO_LIBASS = 0.65     # mesuré le 28/12 : largeur dessinée par libass ≈ 0,65 × largeur PIL à la même taille


def _taille_mesuree(texte: str, base: int, esp: float, largeur: int) -> int:
    """Plus grande taille ≤ base pour que le texte tienne dans `largeur` px, mesurée avec la vraie police."""
    try:
        from PIL import Image, ImageDraw, ImageFont
        d = ImageDraw.Draw(Image.new("L", (10, 10)))
        n = int(base)
        while n > 40:
            w = RATIO_LIBASS * d.textlength(texte, font=ImageFont.truetype(str(POLICE_FICHIER), n)) \
                + esp * max(0, len(texte) - 1)
            if w <= largeur:
                return n
            n -= 2
        return n
    except Exception:  # noqa: BLE001
        return _taille(texte, base, esp, largeur)


def _taille(texte: str, base: int, esp: float, largeur: int) -> int:
    # largeur approx. Montserrat ExtraBold majuscules ≈ 0,74 × taille par lettre (+ espacement)
    n = max(1, len(texte))
    return int(min(base, (largeur - esp * n) / (n * 0.74)))


def evenements(mots: list[dict], duree: float, reglage: dict | None = None, energie=None, x: int = 540) -> list[str]:
    r = {**DEFAUT, **VARIANTES.get((reglage or {}).get("variante", "B"), {}), **(reglage or {})}
    if r.get("centre"):     # 29/12 (A6) : paroles au centre EXACT de l'image, plus de décalage vers la gauche ;
        x = 540             # largeur réduite pour ne jamais toucher les boutons TikTok à droite
        r["largeur_max"] = min(r["largeur_max"], r.get("largeur_max_centre", 820))
    ms = []
    for w in mots:
        m = _nettoie(w.get("mot", ""))
        if m and w["fin"] > 0 and w["debut"] < duree and not w.get("cache"):
            ms.append({**w, "mot": m})
    if not ms:
        return []
    forts = choisir_forts(ms, energie, r["frequence"], r["ecart_min"])
    groupes, i = [], 0
    while i < len(ms):
        g = [i]
        if i not in forts and _petit(ms[i]["mot"]) and i + 1 < len(ms) and ms[i + 1]["debut"] - ms[i]["fin"] < 0.25 \
                and len(ms[i]["mot"]) + len(ms[i + 1]["mot"]) <= 14:
            g.append(i + 1)
        groupes.append(g)
        i = g[-1] + 1
    f = int(r["fondu_ms"])
    C = {k: _ass_couleur(r[k]) for k in ("coeur", "orange", "neon", "halo2", "couleur")}
    lignes = []
    for k, g in enumerate(groupes):
        deb = ms[g[0]]["debut"]
        suivant = ms[groupes[k + 1][0]]["debut"] if k + 1 < len(groupes) else duree
        fin = min(suivant, max(ms[g[-1]]["fin"] + 0.30, deb + 0.40), duree)
        if fin - deb < 0.06:
            continue
        seul_fort = len(g) == 1 and g[0] in forts
        parts = [(_maj(ms[j]["mot"]), j in forts or (len(g) > 1 and not _petit(ms[j]["mot"]))) for j in g]
        texte = " ".join(p for p, _ in parts)
        taille = (_taille_mesuree if r.get("mesure") else _taille)(
            texte, r["taille_forte"] if seul_fort else r["taille"], r["espacement"], r["largeur_max"])
        orange = any(o for _, o in parts)
        # impulsion : 95 % → 103 % → 100 % en ~140 ms (mots orange seulement), apparition / disparition douces
        anim = "\\fscx95\\fscy95\\t(0,70,\\fscx103\\fscy103)\\t(70,140,\\fscx100\\fscy100)" if orange else \
            ("\\fscx107\\fscy107\\t(0,80,\\fscx100\\fscy100)" if r.get("apparition_tous") else "")
        base = f"\\an5\\pos({x},{r['y']})\\fs{taille}\\fsp{r['espacement']}" \
               f"\\fad({f},{min(f, int((fin - deb) * 300))}){anim}"

        def ligne(couche: int, tags: str, mot_tag) -> str:
            corps = " ".join(f"{{{mot_tag(o)}}}{p}" for p, o in parts)
            return f"Dialogue: {couche},{_t(deb)},{_t(fin)},Neon,,0,0,0,,{{{base}{tags}}}{corps}"

        cache = "\\alpha&HFF&"
        # 0 — séparation du fond : ombre noire douce derrière TOUT le texte
        lignes.append(ligne(0, f"\\bord5\\blur8\\c&H000000&\\3c&H000000&",
                            lambda o: f"\\1a{_a(r['ombre_op'])}\\3a{_a(r['ombre_op'])}"))
        if orange:
            # 1 — halo extérieur (très flou, discret) ; impulsion lumineuse à l'apparition
            ha, hb = _a(min(100, r['halo_op'] * 1.6)), _a(r['halo_op'])
            lignes.append(ligne(1, f"\\bord{r.get('halo_bord') or max(4, r['halo_flou'] // 2)}\\blur{r['halo_flou']}"
                                   f"\\c{C['halo2']}\\3c{C['halo2']}",
                                lambda o: (f"\\1a{ha}\\3a{ha}\\t(0,180,\\1a{hb}\\3a{hb})" if o else cache)))
            # 2 — néon proche (flou court)
            na = _a(r['neon_op'])
            lignes.append(ligne(2, f"\\bord{r.get('neon_bord', 3)}\\blur{r['neon_flou']}\\c{C['neon']}\\3c{C['neon']}",
                                lambda o: (f"\\1a{na}\\3a{na}" if o else cache)))
        # 3 — lettre NETTE : cœur lumineux + fin liseré orange net (aucun flou)
        lignes.append(ligne(3, f"\\bord{r.get('lettre_bord', 1.4)}\\blur0",
                            lambda o: (f"\\1a&H00&\\3a&H00&\\c{C['coeur']}\\3c{C['orange']}" if o
                                       else f"\\1a&H00&\\3a&HFF&\\c{C['couleur']}")))
    return lignes
