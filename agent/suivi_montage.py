"""Suivi d'une demande de montage du Mac, sans bloquer la file locale."""
import json
import re
from datetime import datetime, timezone, timedelta


class EnCours(Exception):
    """Le passage est connu. Attendre sans consommer d'essai ni relancer."""


def suivre(ctx, p):
    cle = "passage:" + str(p["_tache"])
    rid = ctx.base.lire_etat(cle)
    code = "repos/" + ctx.cfg["github_code"]
    if not rid:
        opts = ""
        if p.get("passage"):
            debut, fin = p["passage"].split("-", 1)
            opts = f"--debut {debut} --fin {fin}"
        inputs = dict(mode=p.get("mode", "son"), source=p["source"], artiste=p["artiste"],
                      titre=p.get("titre", ""), nb_clips="1", duree=p.get("duree", "30-45"),
                      texte="paroles", visuels="artiste", options=opts)
        # Une interruption entre envoi et réception ne doit pas produire un deuxième POST.
        ctx.base.ecrire_etat(cle, "incertain")
        try:
            rep = ctx.gh("api", "-X", "POST", code+"/actions/workflows/musique.yml/dispatches",
                         "-H", "X-GitHub-Api-Version: 2026-03-10", "--input", "-",
                         entree=json.dumps({"ref":"main", "inputs":inputs}))
            numero = json.loads(rep)["workflow_run_id"]
            if type(numero) is not int or numero <= 0:
                raise ValueError()
        except Exception:
            raise RuntimeError("ENVOI_INCERTAIN : vérifier le passage GitHub avant toute relance") from None
        rid = str(numero)
        ctx.base.ecrire_etat(cle, rid)
    if not re.fullmatch("[1-9][0-9]*", rid):
        raise RuntimeError("ENVOI_INCERTAIN : vérifier le passage GitHub avant toute relance")
    chemin = code+"/actions/runs/"+rid
    r = json.loads(ctx.gh("api", chemin))
    if str(r.get("id")) != rid or r.get("path") != ".github/workflows/musique.yml":
        raise RuntimeError("PASSAGE_INCOHERENT : contrôle nécessaire")
    if r.get("status") != "completed":
        raise EnCours()
    if r.get("conclusion") != "success":
        raise RuntimeError("MONTAGE_ECHOUE : passage "+rid)
    depot = ctx.cfg["github_donnees"]
    # Le Mac utilise une archive synchronisée. Aucun git pull dans ce dossier.
    ctx.mettre_a_jour(ctx.donnees, depot)
    passages = json.loads((ctx.donnees/"data"/"passages.json").read_text(encoding="utf-8"))
    matches = [x for x in passages if str(x.get("id")) == rid]
    if not matches:
        jobs = json.loads(ctx.gh("api", chemin+"/jobs"))
        steps = [s for j in jobs["jobs"] for s in j["steps"]]
        if (any(s["name"] == "Vérifier les montages récents" and s["conclusion"] == "success" for s in steps)
                and any("Analyse du morceau" in s["name"] and s["conclusion"] == "skipped" for s in steps)):
            return {"passage":rid, "codes":[], "doublon":True}
        raise RuntimeError("Passage absent du registre synchronisé")
    codes = matches[0].get("codes") or []
    if len(matches) != 1 or not codes or any(not re.fullmatch("M[0-9]{4,}", c) for c in codes):
        raise RuntimeError("PASSAGE_INCOHERENT : résultat incomplet")
    return {"passage":rid, "codes":list(dict.fromkeys(codes))}


def reporter(base, identifiant):
    prochain = (datetime.now(timezone.utc)+timedelta(minutes=2)).isoformat(timespec="seconds")
    base.c.execute("UPDATE taches SET statut='attente', prochain=? WHERE id=? AND statut='en_cours'",
                   (prochain, identifiant))
