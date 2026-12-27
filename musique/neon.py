"""Profil « neon_rouge » (28/12) — copie fidèle du modèle vidéo du propriétaire :
UN mot (ou un petit groupe de 2 mots courts) à la fois, au centre de l'image, sur une seule ligne ;
mots forts en ROUGE NÉON (#E8281A, halo rouge doux) et en plus grand ; petits mots en blanc, plus petits ;
apparition / disparition douces ; jamais un mot écrit sur un autre (chaque texte s'efface avant le suivant)."""
from __future__ import annotations

from .kinetique import PETITS, _ass_couleur, _maj, _nettoie, _norm, _t, choisir_forts

DEFAUT = {"police": "Montserrat ExtraBold", "couleur": "#FFFFFF", "couleur_forte": "#E8281A",
          "halo": "#C81408", "taille": 54, "taille_forte": 84, "y": 940, "frequence": 0.45,
          "ecart_min": 0.55, "fondu_ms": 70}


def styles(r: dict) -> list[str]:
    noir = _ass_couleur("#000000", "80")
    return [f"Style: NeonBlanc,{r['police']},{r['taille']},{_ass_couleur(r['couleur'])},{_ass_couleur(r['couleur'])},"
            f"&H00000000,{noir},0,0,0,0,100,100,0.5,0,1,0,1,5,40,40,0,1",
            f"Style: NeonHalo,{r['police']},{r['taille_forte']},{_ass_couleur(r['halo'], '30')},"
            f"{_ass_couleur(r['halo'], '30')},{_ass_couleur(r['halo'], '30')},&HFF000000,0,0,0,0,100,100,0.5,0,1,5,0,5,40,40,0,1"]


def _petit(m: str) -> bool:
    n = _norm(m)
    return n in PETITS or len(n) <= 2


def _taille(mot: str, base: int) -> int:
    return int(min(base, 900 / max(1, len(mot) * 0.72)))       # un long mot reste dans l'image


def evenements(mots: list[dict], duree: float, reglage: dict | None = None, energie=None, x: int = 540) -> list[str]:
    r = {**DEFAUT, **(reglage or {})}
    ms = []
    for w in mots:
        m = _nettoie(w.get("mot", ""))
        if m and w["fin"] > 0 and w["debut"] < duree and not w.get("cache"):
            ms.append({**w, "mot": m})
    if not ms:
        return []
    forts = choisir_forts(ms, energie, r["frequence"], r["ecart_min"])
    # groupes : un mot fort part seul ; un petit mot s'accroche au mot suivant (« LE RESTE ») si rien ne les sépare
    groupes, i = [], 0
    while i < len(ms):
        g = [i]
        if i not in forts and _petit(ms[i]["mot"]) and i + 1 < len(ms) and ms[i + 1]["debut"] - ms[i]["fin"] < 0.25 \
                and len(ms[i]["mot"]) + len(ms[i + 1]["mot"]) <= 14:
            g.append(i + 1)
        groupes.append(g)
        i = g[-1] + 1
    f = int(r["fondu_ms"])
    rouge, blanc = _ass_couleur(r["couleur_forte"]), _ass_couleur(r["couleur"])
    lignes = []
    for k, g in enumerate(groupes):
        deb = ms[g[0]]["debut"]
        suivant = ms[groupes[k + 1][0]]["debut"] if k + 1 < len(groupes) else duree
        fin = min(suivant, max(ms[g[-1]]["fin"] + 0.30, deb + 0.40), duree)
        if fin - deb < 0.06:
            continue
        seul_fort = len(g) == 1 and g[0] in forts
        pos = f"\\an5\\pos({x},{r['y']})\\fad({f},{min(f, int((fin - deb) * 300))})"
        if seul_fort:
            mot = _maj(ms[g[0]]["mot"])
            t = _taille(mot, r["taille_forte"])
            # halo (couche 0, flou) + lettre nette (couche 1) : rouge néon comme le modèle
            lignes.append(f"Dialogue: 0,{_t(deb)},{_t(fin)},NeonHalo,,0,0,0,,{{{pos}\\fs{t}\\blur9}}{mot}")
            lignes.append(f"Dialogue: 1,{_t(deb)},{_t(fin)},NeonBlanc,,0,0,0,,{{{pos}\\fs{t}\\c{rouge}\\3c{rouge}"
                          f"\\bord0}}{mot}")
        else:
            # 28/12 : TOUT mot rouge a son halo, aussi dans un groupe (couche 0 : seuls les mots rouges, floutés)
            nets, halos = [], []
            for j in g:
                mot = _maj(ms[j]["mot"])
                est_rouge = j in forts or (len(g) > 1 and not _petit(ms[j]["mot"]))
                nets.append(f"{{\\c{rouge if est_rouge else blanc}}}{mot}")
                halos.append(f"{{\\alpha&H00&}}{mot}" if est_rouge else f"{{\\alpha&HFF&}}{mot}")
            if any(j in forts or (len(g) > 1 and not _petit(ms[j]["mot"])) for j in g):
                lignes.append(f"Dialogue: 0,{_t(deb)},{_t(fin)},NeonHalo,,0,0,0,,{{{pos}\\fs{r['taille']}\\blur7}}"
                              + " ".join(halos))
            lignes.append(f"Dialogue: 1,{_t(deb)},{_t(fin)},NeonBlanc,,0,0,0,,{{{pos}}}" + " ".join(nets))
    return lignes
