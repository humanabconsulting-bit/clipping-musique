"""Un même montage peut être publié plusieurs fois (31/12, cas M0078) : une FICHE par publication, chacune avec son
compte, son lien TikTok, son post Buffer, sa soumission, ses statistiques et ses revenus.

La publication principale reste dans les champs habituels de la décision (lien_tiktok, soumission_2424…) ; les autres
sont dans decisions[id].publications[<compte>]. Ajouter une fiche ne remplace JAMAIS le lien principal et ne lance
aucune soumission : une fiche supplémentaire n'entre dans aucune file d'envoi."""
from __future__ import annotations

import re

RE_NUM = re.compile(r"tiktok\.com/(@[\w.]+)/video/(\d+)")


def lire_lien(url) -> tuple[str, str] | None:
    m = RE_NUM.search(str(url or ""))
    return (m[1].lower(), m[2]) if m else None


def noter(d: dict, compte: str, lien: str, post: str, publie_le: str | None, instant: str, preuve: str = "buffer") -> str:
    """Range le lien d'un post : « principal » (complète), « fiche » (publication supplémentaire), « refuse » (lien d'un autre
    compte, ou contradiction avec une fiche déjà prouvée) ou « connu »."""
    vu, compte = lire_lien(lien), str(compte or "").lower()
    principal = lire_lien(d.get("lien_tiktok"))
    if not vu or (principal and compte and vu[0] != compte and vu[1] != principal[1]):
        return "refuse"
    if principal and principal[1] == vu[1]:
        return "connu"
    if not principal or principal[0] == vu[0]:             # rien, ou ancien lien du MÊME compte : le relevé Buffer fait foi
        d["lien_tiktok"], d["lien_verifie_le"] = lien, instant
        return "principal"
    f = d.setdefault("publications", {}).get(vu[0])
    if f and lire_lien(f.get("lien"))[1] != vu[1]:
        return "refuse"
    if f:
        return "connu"
    d["publications"][vu[0]] = {"compte": vu[0], "lien": lien, "post": post, "publie_le": publie_le, "verifie_le": instant, "preuve": preuve}
    return "fiche"


def fiches(code: str, d: dict, registre: dict | None = None, revenus: dict | None = None) -> list[dict]:
    """Toutes les publications d'un montage, avec leurs données propres (registre 2424 et gains retrouvés par numéro)."""
    par_num = {}
    for lien, p in ((registre or {}).get("publications") or {}).items():
        if n := lire_lien(p.get("lien") or lien):
            par_num[n[1]] = p
    gains = {n: v for x in ((revenus or {}).get("campagnes") or {}).values() for n, v in (x.get("videos") or {}).items()}
    out = []
    lots = [{"lien": d.get("lien_tiktok"), "publie_le": d.get("publie_le"), "soumission": d.get("soumission_2424"),
             "soumise_le": d.get("soumise_le"), "principale": True}]
    lots += [{**f, "soumission": f.get("soumission_2424"), "principale": False} for f in (d.get("publications") or {}).values()]
    for f in lots:
        n = lire_lien(f.get("lien"))
        if not n:
            continue
        p = par_num.get(n[1]) or {}
        post = f.get("post") or next((b.get("post") for b in (d.get("buffer") or {}).values() if str(b.get("chaine")).lower() == n[0]), None)
        out.append({"code": code, "compte": n[0], "lien": f["lien"], "post": post, "publie_le": f.get("publie_le"),
                    "principale": f["principale"], "soumission": p.get("statut") or f.get("soumission"),
                    "soumise_le": p.get("soumise_le") or f.get("soumise_le"), "vues": p.get("vues"), "revenus": gains.get(n[1])})
    return out
