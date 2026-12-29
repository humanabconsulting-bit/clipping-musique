"""Essai d'autonomie 2424media (72 h, décidé le 28/12) : compare la lecture faite par GitHub Actions avec celle
de la tâche Claude, et tient le relevé de l'essai.

LECTURE SEULE pour la production : lit data/campagnes.json (main, rempli par la tâche Claude) et n'écrit QUE dans
le dossier `essai/` de la branche `essai-2424` du dépôt de données (jamais dans data/, jamais sur main).

Usage : python3 outils/essai_2424.py <lu.json> <campagnes.json de main> <dossier essai/>
Journal public (dépôt public) : compteurs seulement, aucun titre, lien ni identifiant de campagne.
Code de sortie 1 quand il faut prévenir le propriétaire (session expirée, Cloudflare, échecs répétés) :
GitHub envoie alors son e-mail d'échec, et l'appli Studio lit essai/etat.json pour sa notification.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

DUREE_ESSAI = timedelta(hours=72)
OUVERTS = {"offre", "en_cours"}


def lire(p: Path, defaut):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return defaut


def date(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


def comparer(lu: dict, fichier: dict, maintenant: datetime) -> dict:
    claude = (fichier or {}).get("campagnes", {}) or {}
    gh = {c["id"]: c for c in lu.get("campagnes", []) if c.get("id")}
    gh_ouverts = {i for i, c in gh.items() if c.get("statut_site") in OUVERTS}
    cl_ouverts = {i for i, c in claude.items() if c.get("statut_site") in OUVERTS
                  and c.get("statut") not in ("TERMINEE", "IGNOREE")}
    verifs = [d for d in (date(c.get("derniere_verification")) for c in claude.values()) if d]
    derniere_claude = max(verifs) if verifs else None
    statut_diff = sorted(i for i in gh if i in claude and gh[i].get("statut_site") != claude[i].get("statut_site"))
    budget_diff = sorted(i for i in gh if i in claude
                         and gh[i].get("budget_restant") != claude[i].get("budget_restant"))
    return {
        "gh_ouvertes": len(gh_ouverts),
        "claude_ouvertes": len(cl_ouverts),
        "inconnues_de_claude": sorted(gh_ouverts - set(claude)),        # vues par GitHub, absentes du fichier Claude
        "absentes_chez_github": sorted(cl_ouverts - set(gh)),           # ouvertes chez Claude, pas vues par GitHub
        "statut_different": statut_diff,
        "budget_different": budget_diff,
        "derniere_lecture_claude": derniere_claude.isoformat() if derniere_claude else None,
        "age_lecture_claude_h": round((maintenant - derniere_claude).total_seconds() / 3600, 1) if derniere_claude else None,
    }


def diagnostic(lu: dict) -> str:
    """ok | cloudflare | session_expiree | reseau | autre"""
    if lu.get("ok"):
        return "ok"
    sonde = lu.get("sonde") or {}
    # Diagnostic explicite de la sonde (vrai navigateur, 4 états) — prioritaire sur l'ancienne déduction.
    direct = {"LECTURE_OK": "ok", "BLOQUE_CLOUDFLARE": "cloudflare",
              "SESSION_EXPIREE": "session_expiree", "ERREUR_RESEAU": "reseau"}.get(sonde.get("diagnostic"))
    if direct:
        # Un défi Cloudflare RÉSOLU puis session invalide est une vraie session expirée, pas un blocage.
        return direct
    if sonde.get("defi_cloudflare") or sonde.get("cf_mitigated") or sonde.get("statut") in (403, 429, 503):
        return "cloudflare"
    if lu.get("code") == "SESSION_EXPIREE" or (sonde.get("json") and not sonde.get("connecte")):
        return "session_expiree"
    if lu.get("code") == "RESEAU":
        return "reseau"
    return "autre"


def alerte(diag: str, etat: dict) -> dict | None:
    if diag == "session_expiree":
        return {"cle": "session", "titre": "🔑 Session 2424 expirée (essai GitHub)",
                "texte": "Renouvelle le secret SESSION_2424 dans GitHub (même étapes que la 1re fois)."}
    if diag == "cloudflare":
        return {"cle": "cloudflare", "titre": "🛡️ Cloudflare bloque GitHub (essai 2424)",
                "texte": "2424media refuse les serveurs de GitHub : passer à la solution de secours."}
    if diag != "ok" and etat.get("echecs_consecutifs", 0) >= 2:
        return {"cle": "echecs", "titre": "⚠️ Essai 2424 : échecs répétés",
                "texte": f"{etat['echecs_consecutifs']} échecs de suite ({diag})."}
    return None


def principal(chemin_lu: str, chemin_campagnes: str, dossier: str) -> int:
    maintenant = datetime.now(timezone.utc)
    d = Path(dossier)
    d.mkdir(parents=True, exist_ok=True)
    etat = lire(d / "etat.json", {})
    debut = date(etat.get("debut")) if etat.get("debut") else None
    if debut and maintenant - debut > DUREE_ESSAI:
        print("[essai] 72 h écoulées : essai terminé, rien de plus n'est relevé")
        return 0
    lu = lire(Path(chemin_lu), {"ok": False, "code": "SANS_RESULTAT"})
    diag = diagnostic(lu)
    comp = comparer(lu, lire(Path(chemin_campagnes), {}), maintenant) if diag == "ok" else None
    etat.setdefault("debut", maintenant.isoformat())
    etat["passages"] = etat.get("passages", 0) + 1
    etat["reussites"] = etat.get("reussites", 0) + (diag == "ok")
    etat["echecs_consecutifs"] = 0 if diag == "ok" else etat.get("echecs_consecutifs", 0) + 1
    # 1re fois qu'une campagne est vue par GitHub (pour mesurer qui la détecte en premier)
    vues = etat.setdefault("premiere_vue_github", {})
    for c in lu.get("campagnes", []):
        vues.setdefault(c["id"], maintenant.isoformat())
    ancienne, nouvelle = etat.get("alerte") or {}, alerte(diag, etat)
    if nouvelle:  # même alerte que le passage d'avant : même date « depuis » → une seule notification
        nouvelle["depuis"] = ancienne.get("depuis") if ancienne.get("cle") == nouvelle["cle"] else maintenant.isoformat()
    etat["alerte"] = nouvelle
    etat["dernier"] = {"le": maintenant.isoformat(), "diagnostic": diag, "duree_s": lu.get("duree_s")}
    releve = {"le": maintenant.isoformat(), "diagnostic": diag, "code": lu.get("code"), "duree_s": lu.get("duree_s"),
              "sonde": lu.get("sonde"), "nb_campagnes": len(lu.get("campagnes", [])),
              "cartes_incompletes": lu.get("cartes_incompletes"), "requetes_bloquees": lu.get("requetes_bloquees"),
              "cloudflare": lu.get("cloudflare"), "comparaison": comp}
    with open(d / "releves.jsonl", "a") as f:
        f.write(json.dumps(releve, ensure_ascii=False) + "\n")
    (d / "etat.json").write_text(json.dumps(etat, ensure_ascii=False, indent=2))
    # journal public : compteurs seulement
    print(f"[essai] diagnostic={diag} passages={etat['passages']} reussites={etat['reussites']}")
    if comp:
        print(f"[essai] ouvertes github={comp['gh_ouvertes']} claude={comp['claude_ouvertes']} "
              f"inconnues_de_claude={len(comp['inconnues_de_claude'])} absentes_chez_github={len(comp['absentes_chez_github'])} "
              f"statut_different={len(comp['statut_different'])} age_lecture_claude_h={comp['age_lecture_claude_h']}")
    return 1 if etat["alerte"] else 0


if __name__ == "__main__":
    sys.exit(principal(*sys.argv[1:4]))
