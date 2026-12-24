"""Agent local Mac — commandes :
  python -m agent demarrer         boucle en arrière-plan (LaunchAgent) + interface http://127.0.0.1:8766
  python -m agent une-fois         synchronise puis traite toute la file une fois (essais)
  python -m agent etat             résumé de la file
  python -m agent pause | reprise
  python -m agent monter --source <fichier dans « sons »> --artiste <cle> [--titre …] [--passage 0:28-1:10]
  python -m agent init             crée ~/ClippingMusique/agent.json (mode simulation)
"""
from __future__ import annotations

import argparse
import signal
import threading
import time
from datetime import datetime, timezone

from . import config, taches
from .base import Base


def ouvrir():
    cfg = config.charger()
    base = Base(config.DOSSIER / "agent.db")
    return cfg, base, taches.Contexte(cfg, base)


def synchro_due(base: Base, cfg: dict) -> bool:
    if base.lire_etat("synchro_demandee") == "1":
        base.ecrire_etat("synchro_demandee", "0")
        return True
    der = base.lire_etat("derniere_synchro")
    if not der:
        return True
    return (datetime.now(timezone.utc) - datetime.fromisoformat(der)).total_seconds() >= cfg["intervalle_synchro_min"] * 60


def tour(ctx: taches.Contexte, force_synchro: bool = False) -> int:
    """Une synchro si due, puis toutes les tâches prêtes. Retourne le nombre de tâches traitées."""
    import fcntl
    with ctx.base.verrou.open("a") as verrou:
        try:
            fcntl.flock(verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if force_synchro:
                ctx.base.ecrire_etat("synchro_demandee", "1")
            return 0
        ctx.base.reprendre_interrompues()
        return _traiter_tour(ctx, force_synchro)


def _traiter_tour(ctx, force_synchro):
    base, cfg = ctx.base, ctx.cfg
    if force_synchro or synchro_due(base, cfg):
        base.ajouter("synchroniser", f"synchroniser:{datetime.now(timezone.utc):%Y%m%d%H%M%S}", {})
    n = 0
    while not base.en_pause:
        t = base.prochaine()
        if not t:
            break
        taches.executer(ctx, dict(t))
        n += 1
        time.sleep(cfg.get("pause_entre_taches_s", 5) if ctx.reel else 0)
    return n


def demarrer(cfg, base, ctx) -> None:

    base.noter(f"agent démarré (mode {cfg['mode']})")
    srv = None
    try:
        from .interface import serveur
        srv = serveur(base, cfg)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    except OSError as e:
        base.noter(f"interface non démarrée : {e}", "alerte")
    stop = threading.Event()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.set())
    while not stop.is_set():
        if not base.en_pause:
            tour(ctx)
        stop.wait(30)
    base.noter("agent arrêté")
    if srv:
        srv.shutdown()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    for c in ("demarrer", "une-fois", "etat", "pause", "reprise", "init"):
        sub.add_parser(c)
    m = sub.add_parser("monter")
    m.add_argument("--source", required=True)
    m.add_argument("--artiste", required=True)
    m.add_argument("--titre", default="")
    m.add_argument("--passage", default="")
    m.add_argument("--duree", default="30-45")
    a = p.parse_args(argv)
    if a.cmd == "init":
        print(config.ecrire_defaut())
        return 0
    cfg, base, ctx = ouvrir()
    if a.cmd == "demarrer":
        demarrer(cfg, base, ctx)
    elif a.cmd == "une-fois":

        print(f"{tour(ctx, force_synchro=True)} tâche(s) traitée(s) — {base.compte()}")
    elif a.cmd == "pause":
        base.ecrire_etat("pause", "1")
    elif a.cmd == "reprise":
        base.ecrire_etat("pause", "0")
    elif a.cmd == "monter":
        params = {"mode": "son", "source": a.source, "artiste": a.artiste, "titre": a.titre,
                  "passage": a.passage, "duree": a.duree}
        cle = f"monter:{a.artiste}:{a.source}:{a.passage}:{datetime.now(timezone.utc):%Y%m%d%H%M}"
        print("ajoutée" if base.ajouter("monter", cle, params) else "déjà dans la file")
    else:
        print(f"mode {cfg['mode']} · {'EN PAUSE' if base.en_pause else 'actif'} · {base.compte()}")
        for t in base.liste(limite=15):
            print(f"  #{t['id']:<4} {t['type']:<12} {t['statut']:<9} {(t['erreur'] or '')[:80]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
