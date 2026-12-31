"""Contrôle sous le verrou musique-donnees, après chargement du dépôt privé."""
import hashlib
import json
import os
import re
import shlex
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


def cle(env):
    if env.get("MODE_DEMO") == "true" or not env.get("I_SOURCE") or not env.get("I_ARTISTE"):
        return None
    champs = [env.get(k, "") for k in ("I_MODE", "I_SOURCE", "I_ARTISTE", "I_TITRE", "I_NB",
                                          "I_DUREE", "I_TEXTE", "I_VISUELS")]
    champs.append(shlex.split(env.get("OPTIONS_SUPP", "")))
    return hashlib.sha256(json.dumps(champs).encode()).hexdigest()


def lire(path, defaut):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else defaut


def doublon(data, empreinte, maintenant):
    if not empreinte:
        return False
    for p in reversed(lire(data / "passages.json", [])):
        if p.get("demande") != empreinte or p.get("statut") != "ok" or not p.get("codes"):
            continue
        age = maintenant - datetime.fromisoformat(p["fin"])
        if not timedelta() <= age < timedelta(minutes=15):
            continue
        clips = {c["code"]: c for c in lire(data / "clips.json", []) if c.get("code")}
        decisions = lire(data / "decisions.json", {})
        for code in p["codes"]:
            c = clips.get(code, {})
            d = decisions.get(c.get("id")) or {}
            if (not c or c.get("remplacee_par") or (c.get("video") or {}).get("type") != "release"
                    or d.get("opposition") or d.get("statut") == "rejete" or c.get("ecartee")):
                break
        else:
            return True
    return False


def empreinte_moteur(racine=None):
    """Version du moteur de montage : un correctif déployé redonne sa chance à un morceau arrêté."""
    racine = Path(racine or Path(__file__).resolve().parent)
    h = hashlib.sha256()
    for f in sorted(racine.glob("*.py")):
        h.update(f.name.encode() + f.read_bytes())
    return h.hexdigest()[:12]


def matiere(data, artiste):
    """Fichiers d'images disponibles pour cet artiste : de nouvelles images redonnent aussi sa chance au morceau."""
    b = lire(Path(data) / "banque.json", {})
    return sum(1 for k in ("banque-generale", f"banque-{artiste}") for n in (b.get(k) or {}) if "#" not in n)


def cause_echec(p, clips):
    """Cause d'un passage sans aucune vidéo utilisable, sans les nombres (« segment 9 » = « segment 12 »). "" = réussi."""
    if p.get("cause"):
        texte = p["cause"]
    elif not p.get("codes"):
        texte = next((x.get("msg", "") for x in reversed(p.get("journal") or []) if x.get("niveau") == "erreur"), "aucune vidéo produite")
    else:
        faits = [clips.get(x) or {} for x in p["codes"]]
        if not all(c.get("ecartee") for c in faits):
            return ""
        texte = "écartée : " + " ; ".join(m for c in faits for m in (c.get("controle_qualite") or {}).get("motifs", []))
    return re.sub(r"\d+(?:[.,]\d+)?", "#", texte).replace("✘", "").strip()[:200]


def echecs_repetes(passages, interruptions, clips, artiste, titre, moteur, nb_images, seuil=2,
                    source="", instant=None):
    """31/12 : cause des `seuil` DERNIERS essais du morceau s'ils ont tous échoué pareil, avec le même moteur et les
    mêmes images ; sinon "". Une réussite, un correctif, de nouvelles images ou un AUTRE fichier son remettent le compteur à zéro.
    Un arrêt GitHub (cause inconnue : panne, réseau) ne compte que 24 h."""
    from .agence import meme_titre
    par_code = {c.get("code"): c for c in clips}
    meme_son = lambda s: not source or not s or s == source  # noqa: E731
    lot = []
    for p in passages:
        x = p.get("params") or {}
        if not meme_son(x.get("source")):
            continue
        if x.get("artiste") == artiste and meme_titre(x.get("titre") or "", titre) and not x.get("refaire") and not x.get("identite"):
            lot.append(p)
    vus = {str(p.get("id")) for p in lot if p.get("id")}      # un même passage GitHub n'est compté qu'une fois
    recent = lambda x: instant is None or instant - datetime.fromisoformat(x["fin"]) < timedelta(hours=24)  # noqa: E731
    lot += [x for x in interruptions if str(x.get("id")) not in vus and meme_son(x.get("source")) and recent(x) and x.get("artiste") == artiste and meme_titre(x.get("titre") or "", titre)]
    lot = sorted(lot, key=lambda p: datetime.fromisoformat(p["fin"]))[-seuil:]
    if len(lot) < seuil or any(p.get("moteur") != moteur or p.get("matiere") != nb_images for p in lot):
        return ""
    causes = {cause_echec(p, par_code) for p in lot}
    return causes.pop() if len(causes) == 1 else ""


def reserver(env, maintenant, git=None, essais=5):
    """Montages en PARALLÈLE (25/12) : chaque passage réserve ses numéros M0xxx dans le dépôt de données (commit
    poussé, rejeté si un autre passage a poussé avant → on recommence). Deux montages ne prennent jamais le même
    numéro, sans file d'attente GitHub qui annule les montages en attente."""
    import subprocess
    import time
    racine = Path(env["DONNEES"])
    etat_f = Path(env.get("ETAT_MONTAGE") or Path(__file__).resolve().parent.parent / "travail" / "etat.json")
    etat = lire(etat_f, {})
    if not etat.get("candidats") or etat.get("demo"):
        return []
    run = lambda *a: subprocess.run(["git", "-C", str(racine), *a], check=True, capture_output=True)  # noqa: E731
    git = git or run
    for i in range(essais):
        git("fetch", "-q", "origin", "main")
        git("reset", "-q", "--hard", "origin/main")
        data = racine / "data"
        resa_f = data / "reservations_codes.json"
        resas = [r for r in lire(resa_f, []) if maintenant - datetime.fromisoformat(r["le"]) < timedelta(hours=24)]
        pris = {c.get("code") for c in lire(data / "clips.json", [])} | {x for r in resas for x in r["codes"]}
        numero = max([int(str(x)[1:]) for x in pris if x and str(x)[1:].isdigit()] + [0])
        codes = []
        for c in etat["candidats"]:
            if c["code"] in pris or c["code"] in codes:
                numero += 1
                c["code"] = c["id"] = f"M{numero:04d}"
            numero = max(numero, int(c["code"][1:]))
            codes.append(c["code"])
        resas.append({"run": env.get("GITHUB_RUN_ID", ""), "codes": codes, "le": maintenant.isoformat(timespec="seconds")})
        resa_f.write_text(json.dumps(resas, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        git("add", "data/reservations_codes.json")
        git("commit", "-q", "-m", f"Montage {env.get('GITHUB_RUN_ID', '')} : numéros réservés {', '.join(codes)}")
        try:
            git("push", "-q", "origin", "HEAD:main")
        except subprocess.CalledProcessError:
            time.sleep(3 * (i + 1))
            continue
        etat_f.write_text(json.dumps(etat, ensure_ascii=False, indent=2), encoding="utf-8")
        return codes
    raise RuntimeError("numéros non réservés (dépôt de données occupé)")


def executer(action, env, maintenant):
    if action == "reserver":
        print("Numéros réservés :", ", ".join(reserver(env, maintenant)) or "—")
        return
    data = Path(env["DONNEES"]) / "data"
    empreinte = cle(env)
    if action == "verifier":
        from . import suspensions
        deja = doublon(data, empreinte, maintenant)
        if env.get("MODE_DEMO") != "true" and "production" in suspensions.charger(data):
            print("Production suspendue dans Clipping Studio : aucun montage")
            deja = True
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            print("monter=non" if deja else "monter=oui", file=f)
        return
    if action != "noter":
        raise ValueError("action inconnue")
    if not empreinte:
        return
    # Sauvegarde dans le même lot que les clips, jamais avant leur création.
    chemin = data / "passages.json"
    passages = lire(chemin, [])
    if not passages or str(passages[-1]["id"]) != env["GITHUB_RUN_ID"]:
        raise RuntimeError("passage non confirmé")
    p = passages[-1]
    if p.get("statut") == "ok" and p.get("codes") and len(p["codes"]) == int(env["I_NB"] or 4):
        p["demande"] = empreinte
        chemin.write_text(json.dumps(passages, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    executer(sys.argv[1], os.environ, datetime.now(timezone.utc))
