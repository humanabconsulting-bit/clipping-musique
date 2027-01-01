"""Catalogue par artiste (23/12) : UN petit fichier par artiste pour chercher vite, sans tout relire.

data/catalogue/<cle>.json (dépôt PRIVÉ) regroupe ce qui est éparpillé :
  sons      fichiers audio (« sons ») + sons extraits de clips, avec le titre normalisé
  videos    vidéos de l'artiste (banque-<cle>, entrees, ressources des campagnes) : source, droits,
            résolution, durée, ambiances, résumé des plans (data/sequences.json)
  plans     les plans exploitables (timecodes, cadrage, ambiance, netteté, nb d'utilisations)
  montages  vidéos déjà faites par titre (codes), pour l'équilibre des variantes
  titres    index inversé titre normalisé → {son, videos, montages} : LA recherche se fait ici
Les fichiers lourds restent dans les Releases privées ; seul ce catalogue est lu à chaque passage.
Il est reconstruit après chaque récupération / indexation (rapide : rien n'est téléchargé).

  python -m musique.catalogue construire [--artiste cle]     (écrit data/catalogue/*.json)
  python -m musique.catalogue chercher <cle> "<titre>"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

DONNEES = Path(os.environ.get("DONNEES", "."))
EXT_AUDIO = {".mp3", ".wav", ".m4a", ".flac", ".aac"}


def _simple(t) -> str:
    """Même artiste avec ou sans tiret (anciennes fiches du registre) : lettres et chiffres seulement."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", str(t or "").casefold()) if ch.isalnum())


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    t = re.split(r"[(\[]| feat\b| ft\b", t)[0]
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _lire(nom: str, defaut):
    f = DONNEES / "data" / nom
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return defaut


def titre_fichier(nom: str, cle: str) -> str:
    """genezio_la-cite_03.mp4 → « la cite » ; mousk_gandhi-clip-officiel.mp4 → « gandhi »."""
    t = Path(nom).stem
    t = t[len(cle) + 1:] if t.lower().startswith(cle + "_") else t
    t = re.sub(r"[_-](\d{1,2}|v\d+)$", "", t)
    t = re.sub(r"[-_ ](clip[-_ ]?officiel|official|clip|audio|lyrics?)\b.*$", "", t, flags=re.I)
    return norm(t.replace("-", " ").replace("_", " "))


def construire(cle: str, *, assets: dict[str, list[str]], banque: dict, medias: dict, sequences: dict,
               clips: list[dict]) -> dict:
    """Catalogue d'UN artiste à partir des index existants (aucun accès réseau)."""
    cat = {"artiste": cle, "construit_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "sons": [], "videos": [], "plans": [], "montages": {}, "titres": {}}

    def titre_de(k):
        return cat["titres"].setdefault(k, {"son": None, "videos": [], "montages": []})

    for nom in assets.get("sons", []) + assets.get("entrees", []):
        if not nom.lower().startswith(cle + "_"):
            continue
        k = titre_fichier(nom, cle)
        if Path(nom).suffix.lower() in EXT_AUDIO:
            cat["sons"].append({"release": "sons" if nom in assets.get("sons", []) else "entrees", "nom": nom, "titre": k})
            if not titre_de(k)["son"] or nom in assets.get("sons", []):
                titre_de(k)["son"] = nom
        else:
            cat["videos"].append({"release": "entrees", "nom": nom, "titre": k})
            titre_de(k)["videos"].append(nom)
    fiches_medias = {Path(e).name: m for m in (medias.get("medias") or {}).values() if _simple(m.get("artiste")) == _simple(cle)
                     for e in m.get("emplacements", [])}
    for nom, f in (banque.get(f"banque-{cle}") or {}).items():
        m = fiches_medias.get(nom, {})
        seq = (sequences.get("videos") or {}).get(f"banque-{cle}/{nom}", {})
        k = titre_fichier(nom, cle)
        cat["videos"].append({"release": f"banque-{cle}", "nom": nom, "titre": k, "duree": f.get("duree"),
                              "resolution": m.get("resolution") or (f"{min(f.get('largeur') or 0, f.get('hauteur') or 0)}p"),
                              "orientation": f.get("orientation"), "ambiances": f.get("tags_auto", []),
                              "source": (m.get("origines") or ["banque"])[0], "droits": m.get("autorisation", "banque du propriétaire"),
                              "plans": seq.get("resume")})
        titre_de(k)["videos"].append(nom)
        for p in seq.get("plans", []):
            if p.get("exploitable"):
                cat["plans"].append({"video": nom, "debut": p["debut"], "fin": p["fin"], "cadrage": p["cadrage"],
                                     "ambiance": p["ambiance"], "performance": p["performance"],
                                     "autre_morceau_ok": p["utilisable_autre_morceau"], "titre": k,
                                     "utilisations": sum(1 for u in seq.get("utilisations", []) if u.get("debut") == p["debut"])})
    connus = set((banque.get(f"banque-{cle}") or {}))
    for nom in assets.get(f"banque-{cle}", []):          # rangée mais pas encore analysée : on la voit quand même
        if nom not in connus:
            k = titre_fichier(nom, cle)
            cat["videos"].append({"release": f"banque-{cle}", "nom": nom, "titre": k, "non_indexee": True})
            titre_de(k)["videos"].append(nom)
    for c in clips:
        if c.get("artiste") == cle:
            k = norm(c.get("titre_son") or "")
            cat["montages"].setdefault(k, []).append(c.get("id") or c.get("code"))
            if k:
                titre_de(k)["montages"].append(c.get("id") or c.get("code"))
    return cat


def chercher(cat: dict, titre: str) -> dict:
    """Ce qu'on a déjà pour ce titre : son, vidéos du morceau, autres vidéos de l'artiste, plans, montages."""
    k = norm(titre)
    trouve = next((v for t, v in cat.get("titres", {}).items() if t and (t == k or k in t or t in k)), None) or \
        {"son": None, "videos": [], "montages": []}
    autres = [v["nom"] for v in cat.get("videos", []) if v["nom"] not in trouve["videos"]]
    plans_autres = [p for p in cat.get("plans", []) if p["titre"] != k and p["autre_morceau_ok"]]
    return {**trouve, "autres_videos_artiste": autres, "plans_utilisables": len(plans_autres)
            + sum(1 for p in cat.get("plans", []) if p["titre"] == k)}


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["construire", "chercher"])
    p.add_argument("cle", nargs="?")
    p.add_argument("titre", nargs="?")
    p.add_argument("--artiste")
    a = p.parse_args(argv)
    dossier = DONNEES / "data" / "catalogue"
    if a.action == "chercher":
        cat = json.loads((dossier / f"{a.cle}.json").read_text())
        print(json.dumps(chercher(cat, a.titre or ""), ensure_ascii=False, indent=1))
        return 0
    from .agence import releases_assets
    assets = releases_assets()
    cfg = _lire("../config/reglages.json", {}) or json.loads((DONNEES / "config" / "reglages.json").read_text())
    cles = [a.artiste] if a.artiste else [x["cle"] for x in cfg.get("artistes", []) if x.get("cle") != "demo"]
    banque, medias, seq, clips = _lire("banque.json", {}), _lire("medias.json", {}), _lire("sequences.json", {}), _lire("clips.json", [])
    dossier.mkdir(parents=True, exist_ok=True)
    for cle in cles:
        cat = construire(cle, assets=assets, banque=banque, medias=medias, sequences=seq, clips=clips)
        (dossier / f"{cle}.json").write_text(json.dumps(cat, ensure_ascii=False, indent=1))
        print(f"{cle}: {len(cat['sons'])} son(s), {len(cat['videos'])} vidéo(s), {len(cat['plans'])} plan(s), "
              f"{sum(len(v) for v in cat['montages'].values())} montage(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
