"""Simulation du chef d'agence V2 sur une COPIE des données (chantier 1). N'écrit rien, ne lance rien, aucun réseau.
Usage : DONNEES=<copie> python3 outils/simulation_chantier1.py --assets inventaire.json [--connexions-ok] [--sortie x.json]
"""
import argparse
import copy
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from musique import agence, chef, exploitation  # noqa: E402
from musique.commun import DATA, lire, reglages  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--assets", required=True)
    p.add_argument("--connexions-ok", action="store_true", help="les deux connexions viennent d'être vérifiées à part")
    p.add_argument("--maintenant", default="")
    p.add_argument("--sortie", default="")
    a = p.parse_args()
    now = datetime.fromisoformat(a.maintenant) if a.maintenant else datetime.now(timezone.utc)
    cfg = reglages()
    cfg.setdefault("agence", {})["chef_v2"] = True
    lu = lambda n, d: lire(DATA / n, d)  # noqa: E731
    clips, dec, etat, camps = lu("clips.json", []), lu("decisions.json", {}), lu("agence.json", {}), lu("campagnes.json", {})["campagnes"]
    reg, assets = lu("medias.json", {"medias": {}}), json.loads(Path(a.assets).read_text())
    vrai_lire = exploitation.lire
    if a.connexions_ok:
        import musique.commun as commun
        ok = {c["nom"]: {"ok": True, "etat": "ok", "le": now.isoformat()} for c in cfg["chaines"] if c.get("actif")}
        original = commun.lire
        commun.lire = lambda f, d: ok if Path(f).name == "comptes_buffer.json" else original(f, d)
    sons = [n for t in ("sons", "entrees") for n in assets.get(t, [])
            if Path(n).suffix.lower() in {".mp3", ".wav", ".m4a", ".flac", ".aac", ".mp4", ".mov", ".m4v", ".webm"}]
    avant = json.dumps([clips, dec, camps], sort_keys=True)
    ancien = {c["code"]: agence.etat_stock(c, dec) for c in clips}
    lances = []
    etat_sim = copy.deepcopy(etat)
    res = agence.cycle(cfg, camps, clips, dec, etat_sim, sons, now, ecrire=False, lancer_montage=lances.append, reg=reg,
                       assets=assets, banque=lu("banque.json", {}), tracklist=None, commandes=agence.charger_commandes(),
                       passages=lu("passages.json", []))
    assert not lances and avant == json.dumps([clips, dec, camps], sort_keys=True), "la simulation ne doit rien modifier"
    t = exploitation.tableau(cfg, clips, dec, camps, lu("archives_salle.json", {}), assets,
                             ok if a.connexions_ok else lu("comptes_buffer.json", {}), now, lu("buffer_file.json", {}),
                             __import__("musique.albums", fromlist=["x"]).tracklists(camps, etat.get("tracklists")))
    r = res["chef"]
    out = {"maintenant": now.isoformat(), "ancien_stock": dict(Counter(ancien.values())),
           "etats": dict(Counter(v["etat"] for v in t["videos"].values())), "categories": t["categories"],
           "videos": {k: v for k, v in t["videos"].items() if v["categorie"] in ("a_examiner", "validees_disponibles", "programmees")},
           "chef": chef.pour_studio(r), "refus": r["refus"], "montages": res["montages"],
           "evaluations": {k: {x: v.get(x) for x in ("decision", "motifs", "statut_production", "bloque")} for k, v in res["evaluations"].items()}}
    if a.sortie:
        Path(a.sortie).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
