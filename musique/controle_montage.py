"""Contrôle sous le verrou musique-donnees, après chargement du dépôt privé."""
import hashlib
import json
import os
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
                    or d.get("opposition") or d.get("statut") == "rejete"):
                break
        else:
            return True
    return False


def executer(action, env, maintenant):
    data = Path(env["DONNEES"]) / "data"
    empreinte = cle(env)
    if action == "verifier":
        deja = doublon(data, empreinte, maintenant)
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
