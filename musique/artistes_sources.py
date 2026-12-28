"""Artistes AUTORISÉS par morceau et artistes PRÉSENTS dans chaque fichier source (28/12, audit Gims).

Erreur d'origine : la banque `banque-lecrime` contient le clip « RED FLAG » (Lecrime feat. Gims) et un TikTok
de teasing de ce feat. Le moteur prenait TOUTE la banque de l'artiste principal pour n'importe lequel de ses
morceaux : Gims est donc apparu dans des montages de « DAY-DATE » (Lecrime × Niaks).

Règle : pour un morceau, artistes autorisés = artiste principal + invités du titre / de la campagne.
Un fichier source dont on SAIT qu'il montre un autre artiste (clip ou teaser d'un autre morceau en featuring)
est exclu de la sélection automatique. Les artistes d'un fichier sont connus par, dans l'ordre :
  1. une annotation validée (data/sources_artistes.json, écrite par Claude ou depuis Clipping Studio) ;
  2. son usage passé comme vidéo de BASE d'un morceau (ses artistes = ceux de ce morceau) ;
  3. le titre d'un autre morceau de l'artiste écrit dans le nom du fichier (« lecrime_red-flag.mp4 »).
Aucune reconnaissance faciale (pas de biométrie) : un passage « Lecrime sans Gims » d'un clip en featuring ne
peut être réutilisé que s'il a été annoté à la main (champ `passages_ok`).
"""
from __future__ import annotations

import re
import unicodedata

from .commun import DATA, lire

ANNOTATIONS = DATA / "sources_artistes.json"


def slug(t: str) -> str:
    n = unicodedata.normalize("NFKD", (t or "").lower())
    return "".join(ch for ch in n if ch.isalnum())


def noms_du_titre(texte: str) -> list[str]:
    """« LECRIME FEAT GIMS - RED FLAG » → [lecrime, gims] ; « RED FLAG (feat. Gims) » → [gims]."""
    t = texte or ""
    gauche = t.split(" - ")[0] if " - " in t else ""
    out = []
    for morceau in (gauche, *re.findall(r"\((?:feat|ft)\.?\s*([^)]*)\)", t, flags=re.I)):
        for nom in re.split(r"(?i)\s*(?:,|&|\bx\b|\bet\b|\bft\b\.?|\bfeat\b\.?|\bfeaturing\b|\bavec\b)\s*", morceau):
            if slug(nom):
                out.append(slug(nom))
    return list(dict.fromkeys(out))


def titre_du_son(texte: str) -> str:
    t = texte or ""
    t = t.split(" - ", 1)[1] if " - " in t else t
    return slug(re.sub(r"\((?:feat|ft)[^)]*\)", "", t, flags=re.I))


def morceaux_connus(clips: list[dict], campagnes: dict) -> dict:
    """{slug du titre: set d'artistes} d'après les campagnes et les titres des vidéos déjà faites."""
    m: dict = {}
    for c in (campagnes or {}).values():
        ti = str(c.get("titre") or "")
        if titre_du_son(ti):
            m.setdefault(titre_du_son(ti), set()).update(noms_du_titre(ti))
    for c in clips or []:
        ti = str(c.get("titre_son") or "")
        if titre_du_son(ti):
            s = m.setdefault(titre_du_son(ti), set())
            s.add(slug(c.get("artiste")))
            s.update(noms_du_titre(ti))
    return m


def autorises(cle: str, titre: str, morceaux: dict, invites: list[str] | None = None) -> set:
    a = {slug(cle)} | {slug(x) for x in invites or []} | set(noms_du_titre(titre))
    a |= morceaux.get(titre_du_son(titre), set())
    return {x for x in a if x}


def profil_fichier(nom: str, cle: str, clips: list[dict], morceaux: dict, annotations: dict) -> dict:
    """{"artistes": set, "titre": slug, "origine": annotation|base|nom|inconnu}."""
    a = annotations.get(nom)
    if a:
        return {"artistes": {slug(x) for x in a.get("artistes", [])}, "titre": slug(a.get("titre", "")),
                "origine": "annotation", "passages_ok": a.get("passages_ok") or [],
                "passages": a.get("passages") or []}
    for c in clips or []:
        if c.get("mode") == "base" and str(c.get("source") or "").endswith(nom):
            t = titre_du_son(c.get("titre_son", ""))
            return {"artistes": morceaux.get(t, set()) | {slug(c.get("artiste"))} | set(noms_du_titre(c.get("titre_son", ""))),
                    "titre": t, "origine": "base"}
    n = slug(nom)
    for t, arts in morceaux.items():
        if len(t) >= 4 and t in n and slug(cle) in arts:
            return {"artistes": set(arts), "titre": t, "origine": "nom"}
    return {"artistes": set(), "titre": "", "origine": "inconnu"}


def passages_permis(profil: dict, permis: set) -> list[tuple[float, float]]:
    """28/12 — annotations faites dans Clipping Studio, passage par passage (« Lecrime seul », « Gims seul »,
    « les deux », « aucun artiste », « à exclure ») : seuls les passages dont TOUS les artistes sont permis pour ce
    morceau (ou sans artiste) et non exclus sont utilisables."""
    out = []
    for x in profil.get("passages") or []:
        if x.get("exclure") or x.get("contenu") == "exclure":
            continue
        if {slug(a) for a in x.get("artistes") or []} <= permis:
            out.append((float(x["debut"]), float(x["fin"])))
    out += [(float(a), float(b)) for a, b in profil.get("passages_ok") or []]
    return sorted(out)


def exclu(profil: dict, permis: set) -> str:
    """Raison d'exclusion ("" = autorisé)."""
    if profil.get("passages"):        # annoté passage par passage : utilisable seulement dans ses passages permis
        return "" if passages_permis(profil, permis) else "aucun passage autorisé pour ce morceau (annotations)"
    etrangers = profil["artistes"] - permis
    if etrangers and not profil.get("passages_ok"):
        return "montre " + ", ".join(sorted(etrangers)) + (f" (source « {profil['titre']} »)" if profil.get("titre") else "")
    return ""


def contexte(cle: str, titre: str, invites: list[str] | None = None) -> tuple[set, dict, list, dict]:
    clips = lire(DATA / "clips.json", []) or []
    camp = (lire(DATA / "campagnes.json", {}) or {}).get("campagnes") or {}
    morceaux = morceaux_connus(clips, camp)
    return autorises(cle, titre, morceaux, invites), morceaux, clips, lire(ANNOTATIONS, {}) or {}


def controle(c: dict) -> list[str]:
    """Contrôle avant la salle : aucune source montrant un artiste étranger au morceau."""
    permis, morceaux, clips, ann = contexte(c.get("artiste", ""), c.get("titre_son", ""))
    out = []
    for nom in dict.fromkeys(p.get("nom", "").split("#")[0] for p in c.get("plans") or []):
        if not nom or not nom.startswith(slug(c.get("artiste")) + "_") and nom not in ann:
            continue   # lifestyle / football : pas d'artiste
        prof = profil_fichier(nom, c.get("artiste", ""), clips, morceaux, ann)
        r = exclu(prof, permis)
        if r:
            out.append(f"artiste étranger au morceau : {nom} {r}")
        elif prof.get("passages"):       # chaque plan doit tomber DANS un passage permis
            ok = passages_permis(prof, permis)
            for p in c.get("plans") or []:
                if p.get("nom", "").split("#")[0] != nom:
                    continue
                a = float(p.get("debut_source", p.get("depart") or 0))
                b = a + float(p.get("duree") or 0)
                if not any(x - 0.05 <= a and b <= y + 0.05 for x, y in ok):
                    out.append(f"artiste étranger au morceau : {nom} {a:.1f}–{b:.1f} s hors des passages autorisés")
                    break
    return out
