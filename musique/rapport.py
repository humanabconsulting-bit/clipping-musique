"""Rapport quotidien sur Telegram (24/12) : nouvelles campagnes, vidéos produites, publications programmées,
performances, gains, blocages — sur les dernières 24 h, d'après les fichiers du dépôt de données PRIVÉ.

Gratuit (API Bot de Telegram). N'envoie RIEN et n'affiche rien de privé si le jeton manque.
- jeton : secret GitHub TELEGRAM_BOT_TOKEN (jamais écrit dans un fichier ni dans un journal) ;
- destinataire : data/telegram.json → {"chat_id": …} du dépôt privé ; s'il manque, il est trouvé une fois avec
  getUpdates (le propriétaire envoie d'abord « /start » à son bot) puis enregistré.
Le journal du workflow (public) n'affiche que « rapport envoyé » / « non envoyé : <raison courte> ».

Usage : python -m musique.rapport [--envoyer] [--heures 24]    (sans --envoyer : texte affiché ici, rien envoyé)
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

DONNEES = Path(os.environ.get("DONNEES", "donnees"))
PARIS = ZoneInfo("Europe/Paris")


def lire(p: Path, defaut):
    try:
        return json.loads(p.read_text())
    except Exception:  # noqa: BLE001
        return defaut


def _date(s) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def construire(campagnes: dict, clips: list[dict], decisions: dict, agence: dict, publications: dict,
               stats: dict, maintenant: datetime, heures: int = 24) -> str:
    depuis = maintenant - timedelta(hours=heures)
    recent = lambda s: (t := _date(s)) is not None and t >= depuis  # noqa: E731
    lignes = [f"🟦 Rapport du {maintenant.astimezone(PARIS):%d/%m à %H h %M} (dernières {heures} h)"]

    nouv = [c for c in campagnes.values() if recent(c.get("decouverte_le"))]
    evals = agence.get("evaluations") or {}
    lignes.append(f"\n📣 Nouvelles campagnes : {len(nouv)}")
    for c in nouv[:8]:
        ev = evals.get(c.get("id"), {})
        lignes.append(f"• {c.get('titre', '?')} → {ev.get('decision', c.get('statut', '?'))}")
    rej = [c for c in campagnes.values() if c.get("statut") == "REJOINTE" or
           recent((c.get("autorisation_participation") or {}).get("le"))]
    if rej:
        lignes.append(f"Campagnes rejointes en cours : {', '.join(c.get('titre', '?') for c in rej[:8])}")

    faits = [c for c in clips if recent(c.get("traite_le"))]
    lignes.append(f"\n🎬 Vidéos produites : {len(faits)}")
    for c in faits[:10]:
        lignes.append(f"• {c.get('code')} {c.get('artiste_nom') or c.get('artiste')} — {c.get('titre_son', '')}")

    prog = sorted(((d["prevu_le"], cid) for cid, d in decisions.items()
                   if (t := _date(d.get("prevu_le"))) and t >= maintenant), key=lambda x: x[0])
    code = {c["id"]: c.get("code") for c in clips}
    lignes.append(f"\n🗓 Publications programmées : {len(prog)}")
    for quand, cid in prog[:8]:
        lignes.append(f"• {code.get(cid, cid)} le {_date(quand).astimezone(PARIS):%d/%m %H h %M}")

    pub = [(cid, d) for cid, d in decisions.items() if recent(d.get("lien_verifie_le"))]
    lignes.append(f"\n✅ Publiées (lien TikTok vérifié) : {len(pub)}")
    soum = [p for p in (publications.get("publications") or {}).values() if recent(p.get("soumise_le"))]
    file_ = [cid for cid, d in decisions.items() if d.get("soumission_2424") == "A_SOUMETTRE"]
    lignes.append(f"📤 Soumises sur 2424 : {len(soum)} · en attente de soumission : {len(file_)}")

    rel = stats.get("releves") or []
    vues = sum(int(r.get("vues") or 0) for r in rel if recent(r.get("le")))
    gains = sum(float(r.get("gains") or 0) for r in rel if recent(r.get("le")))
    total = sum(float(r.get("gains") or 0) for r in rel)
    lignes.append(f"\n📈 Performances : {vues} vues relevées · 💶 gains : {gains:.2f} € (total relevé {total:.2f} €)"
                  if rel else "\n📈 Performances / 💶 gains : aucun relevé pour l'instant")

    bloc = []
    for cid, ev in evals.items():
        if ev.get("bloque"):
            bloc.append(f"• {campagnes.get(cid, {}).get('titre', cid)} : {ev['bloque']}")
        elif ev.get("decision") == "A_EXAMINER":
            bloc.append(f"• {campagnes.get(cid, {}).get('titre', cid)} à examiner : {', '.join(ev.get('motifs', [])[:2])}")
    for cid, d in decisions.items():
        for k, txt in (("echec_publication", "échec de publication"), ("doublon", "doublon"),
                       ("lien_manquant", "lien TikTok non récupéré")):
            if d.get(k):
                bloc.append(f"• {code.get(cid, cid)} : {txt}")
    lignes.append(f"\n⚠️ Blocages : {len(bloc)}" + ("" if bloc else " — rien à signaler"))
    lignes += bloc[:12]
    return "\n".join(lignes)[:4000]       # limite d'un message Telegram : 4096 caractères


def chat_id(jeton: str, http) -> str | None:
    f = DONNEES / "data" / "telegram.json"
    cid = lire(f, {}).get("chat_id")
    if cid:
        return str(cid)
    r = http.get(f"https://api.telegram.org/bot{jeton}/getUpdates", timeout=20).json()
    for u in reversed(r.get("result") or []):
        chat = ((u.get("message") or {}).get("chat") or {})
        if chat.get("type") == "private" and chat.get("id"):
            f.write_text(json.dumps({"chat_id": chat["id"], "trouve_le": datetime.now(timezone.utc).isoformat()}, indent=2))
            return str(chat["id"])
    return None


def envoyer(texte: str, http=None) -> str:
    """Retourne un statut court, sans aucune donnée privée (affichable dans un journal public)."""
    jeton = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not jeton:
        return "non envoyé : secret TELEGRAM_BOT_TOKEN absent"
    import requests
    http = http or requests
    try:
        cid = chat_id(jeton, http)
        if not cid:
            return "non envoyé : écris d'abord /start à ton bot Telegram"
        r = http.post(f"https://api.telegram.org/bot{jeton}/sendMessage",
                      json={"chat_id": cid, "text": texte, "disable_web_page_preview": True}, timeout=20)
        return "rapport envoyé" if r.status_code == 200 else f"non envoyé : Telegram a répondu {r.status_code}"
    except Exception as e:  # noqa: BLE001 — jamais le message d'erreur brut (il peut contenir l'adresse avec le jeton)
        return f"non envoyé : {type(e).__name__}"


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--envoyer", action="store_true")
    p.add_argument("--heures", type=int, default=24)
    a = p.parse_args(argv)
    d = DONNEES / "data"
    texte = construire(lire(d / "campagnes.json", {}).get("campagnes", {}), lire(d / "clips.json", []),
                       lire(d / "decisions.json", {}), lire(d / "agence.json", {}),
                       lire(d / "publications_2424.json", {}), lire(d / "stats_2424.json", {}),
                       datetime.now(timezone.utc), a.heures)
    if a.envoyer:
        print(envoyer(texte))            # journal public : statut seulement
    else:
        print(texte)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
