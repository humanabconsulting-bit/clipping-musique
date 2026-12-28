"""Formats artistiques (28/12, prompt général du propriétaire).

  A  artiste + série X + lifestyle      B1 alternance artiste × lifestyle   B2 intro artiste puis lifestyle
  C  artiste + série Z + lifestyle      D  artiste + série X                E  artiste + série Z
  F  clip officiel seul                 G  vidéos perso de l'artiste seules
  H1 intro artiste puis football (M0065)   H2 alternance artiste × football (M0066)   I football intégral
Les séries X / Z sont des univers choisis dynamiquement parmi ceux de la banque (voir univers.py), jamais codés ici.
Règle : AUCUNE vidéo sans l'artiste, sauf le football intégral (I). Sans image utilisable de l'artiste → statut
EN_ATTENTE_VISUEL_ARTISTE (pas de montage non conforme). Aucune durée fixe : les plans suivent les segments
musicaux calculés par le moteur (phrases, mesures) ; ici on décide seulement QUI apparaît sur chaque segment."""
from __future__ import annotations

import hashlib

FORMATS = ("A", "B1", "B2", "C", "D", "E", "F", "G", "H1", "H2", "I")
FOOTBALL = {"H1": "A1", "H2": "A2", "I": "B"}          # correspondance avec les formats football du moteur
ATTENTE_ARTISTE = "EN_ATTENTE_VISUEL_ARTISTE"
ORIGINES_ARTISTE = ("artiste", "base", "clip", "clip_artiste")


from .visuels import VisuelsRefuses


class VisuelArtisteManquant(VisuelsRefuses):
    """Aucune image utilisable de l'artiste : la production attend une ressource conforme."""


def normaliser(fmt: str) -> str:
    f = (fmt or "").strip().upper()
    return {"A1": "H1", "A2": "H2", "B": "B1"}.get(f, f) if f not in FORMATS else f


def a_l_artiste(c: dict) -> bool:
    if not c.get("plans") or c.get("essai_lifestyle_ancien"):
        return True              # pas de détail des plans (ancienne fiche) : rien à juger ici
    if any(p.get("joueur") for p in c["plans"]) and all(p.get("origine") == "football" or p.get("joueur")
                                                       for p in c["plans"]):
        return True              # football intégral (I) : seule exception
    if c.get("mode") in ("clip", "video", "react") or str(c.get("format_montage", "")).endswith("_B"):
        return True
    return any(p.get("origine") in ORIGINES_ARTISTE for p in c.get("plans") or [])


def _plan_artiste(p: dict, a: float, b: float) -> dict:
    d = b - a
    dep = round(max(0.0, (p.get("duree", d) - d) / 2), 3)
    return {"nom": p["nom"], "plan": p, "depart": dep, "duree": round(d, 3), "origine": "artiste"}


def appliquer(fmt: str, choix: list[dict], plans: list[dict], segs: list[tuple], graine: str, log=print,
              ouvertures_prises: dict | None = None) -> list[dict]:
    """Place l'artiste selon le format (B1 / B2 ; les autres formats gardent le choix du moteur mais l'artiste
    doit y être). `choix` = un élément par segment (déjà choisi selon les paroles)."""
    fmt = normaliser(fmt) or "B1"
    artistes = [p for p in plans if p.get("origine") == "artiste"]
    if not artistes and not any(x.get("origine") in ORIGINES_ARTISTE for x in choix):
        raise VisuelArtisteManquant(f"{ATTENTE_ARTISTE} : aucune image utilisable de l'artiste")
    h = int(hashlib.sha1(graine.encode()).hexdigest(), 16)
    artistes.sort(key=lambda p: ((int(hashlib.sha1(p["nom"].encode()).hexdigest(), 16) ^ h) % 997))
    autres = [p for p in plans if p.get("origine") not in ORIGINES_ARTISTE]
    pris = {x["nom"] for x in choix}
    libres_a = [p for p in artistes if p["nom"] not in pris] or artistes
    libres_l = [p for p in autres if p["nom"] not in pris]
    out = list(choix)
    deja_a: set = set()
    # règle du 20/12 : un fichier déjà utilisé en OUVERTURE d'une vidéo du même son ne rouvre jamais une vidéo
    prises = set(ouvertures_prises or {})
    if prises and len([p for p in libres_a if p["nom"] not in prises]) >= 1:
        libres_a.sort(key=lambda p: p["nom"] in prises)

    def mettre_artiste(k, jusqu_a=None):
        """Plan d'artiste CONTINU (même fichier, sans coupe) du segment k jusqu'au temps `jusqu_a` ;
        renvoie l'indice du premier segment suivant. Jamais un fichier déjà vu tant qu'il en reste d'autres."""
        if not libres_a:
            return k + 1
        fin_k = k
        while jusqu_a is not None and fin_k + 1 < len(segs) and segs[fin_k][1] < jusqu_a - 0.05:
            fin_k += 1
        a, b = segs[k][0], segs[fin_k][1]
        neufs = [p for p in libres_a if p["nom"] not in deja_a] or libres_a
        longs = [p for p in neufs if (p.get("duree") or 0) >= b - a + 0.5] or neufs
        p = longs[0]
        libres_a.remove(p)
        libres_a.append(p)
        deja_a.add(p["nom"])
        dep = max(0.0, ((p.get("duree") or (b - a)) - (b - a)) / 2)
        for j in range(k, fin_k + 1):
            out[j] = {"nom": p["nom"], "plan": p, "depart": round(dep + segs[j][0] - a, 3),
                      "duree": round(segs[j][1] - segs[j][0], 3), "origine": "artiste", "continu": j > k}
        return fin_k + 1

    def mettre_lifestyle(k):
        if out[k].get("origine") not in ("artiste",) or not libres_l:
            return
        p = libres_l.pop(0)
        a, b = segs[k][0], segs[k][1]
        out[k] = {"nom": p["nom"], "plan": p, "depart": round(max(0.0, (p.get("duree", b - a) - (b - a)) / 2), 3),
                  "duree": round(b - a, 3), "origine": p.get("origine", "generale")}

    if fmt == "B2":      # intro artiste d'un seul tenant (~3–5 s, calée sur les segments), puis plus jamais l'artiste
        cible = 4.0 if segs and segs[0][2] < 0.6 else 3.2      # ouverture calme : on laisse plus de temps
        k = mettre_artiste(0, segs[0][0] + cible)
        for j in range(k, len(segs)):
            mettre_lifestyle(j)
    elif fmt == "B1":    # l'artiste ouvre puis revient régulièrement (sans pourcentage ni durée fixes)
        # plans d'artiste déjà choisis par le moteur (selon les paroles) : on les garde, mais jamais collés
        for k in range(1, len(segs)):
            if out[k].get("origine") == "artiste" and out[k - 1].get("origine") == "artiste":
                mettre_lifestyle(k)
        k = mettre_artiste(0, segs[0][0] + 2.5)
        depuis = 0.0
        while k < len(segs):
            a, b, e = segs[k]
            if out[k].get("origine") == "artiste":
                depuis = 0.0
                k += 1
                continue
            depuis += b - a
            # retour sur l'artiste après 6–10 s d'immersion, plus tôt sur un segment énergique (punchline) ;
            # il reste au moins ~2 s à l'écran (un seul plan continu), plus sur un passage fort
            if depuis >= 10.0 or (depuis >= 6.0 and e >= 0.6):
                k = mettre_artiste(k, a + (3.0 if e >= 0.6 else 2.0))
                depuis = 0.0
            else:
                k += 1
    if fmt == "B1":      # dernier passage : jamais deux plans d'artiste DIFFÉRENTS collés (un plan continu, oui)
        for k in range(1, len(out)):
            if (out[k].get("origine") == "artiste" and out[k - 1].get("origine") == "artiste"
                    and not out[k].get("continu")):
                mettre_lifestyle(k)
    if not any(x.get("origine") in ORIGINES_ARTISTE for x in out):
        mettre_artiste(0)
    n = sum(1 for x in out if x.get("origine") in ORIGINES_ARTISTE)
    log(f"   format {fmt} : artiste sur {n} plan(s) sur {len(out)}")
    return out
