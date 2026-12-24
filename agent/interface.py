"""Interface locale de l'agent : http://127.0.0.1:8766 (sur le Mac seulement, jamais ouverte au réseau).
État, tâches en cours / en attente, erreurs, fichiers récupérés, historique, boutons Pause / Reprise / Relancer."""
from __future__ import annotations

import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pathlib import Path
from urllib.parse import parse_qs

from . import centre, clips_2424
from .base import Base

STYLE = """body{font-family:-apple-system,system-ui,sans-serif;margin:24px;color:#1d1d1f;background:#fff}
h1{font-size:22px}h2{font-size:16px;margin-top:28px;border-bottom:2px solid #81D8D0;padding-bottom:4px}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:5px 8px;border-bottom:1px solid #eee;text-align:left;vertical-align:top}
.pastille{display:inline-block;padding:2px 10px;border-radius:12px;background:#81D8D0;color:#003b36;font-weight:600}
.pause{background:#ffd59e;color:#5a3700}.erreur{color:#b00020}button{font-size:14px;padding:6px 16px;margin-right:8px;
border-radius:8px;border:1px solid #81D8D0;background:#fff;cursor:pointer}button:hover{background:#e8f8f6}
.compte span{margin-right:18px}"""


def _ligne(t: dict, avec_bouton: bool = False) -> str:
    p = json.loads(t["params"])
    quoi = p.get("artiste", "") + (f" #{p['ressource']}" if "ressource" in p else "") + \
        (f" · {p.get('chemin', '').split('/')[-1]}" if t["type"] == "importer" else "") + \
        (f" · {p.get('banque', '')}" if t["type"] == "indexer" else "") + (f" {p.get('code', '')}" if t["type"] == "salle" else "")
    detail = t.get("erreur") or ""
    if not detail and t.get("resultat"):
        r = json.loads(t["resultat"])
        detail = r.get("message") or r.get("simulation") or ", ".join(r.get("qualite", []) or r.get("statuts", []) or [])
    bouton = (f"<form method=post action='/relancer/{t['id']}' style='display:inline'><button>Relancer</button></form>"
              if avec_bouton else "")
    return (f"<tr><td>{t['id']}</td><td>{html.escape(t['type'])}</td><td>{html.escape(quoi)}</td>"
            f"<td>{html.escape(t['statut'])} ({t['essais']} essai(s))</td><td>{html.escape(str(detail))[:200]}</td>"
            f"<td>{html.escape(t['maj'][:16].replace('T', ' '))} UTC</td><td>{bouton}</td></tr>")


def page(base: Base, cfg: dict) -> str:
    pause = base.en_pause
    c = base.compte()
    tab = lambda lignes: ("<table><tr><th>#</th><th>Type</th><th>Quoi</th><th>Statut</th><th>Détail</th><th>Mis à jour</th><th></th></tr>"  # noqa: E731
                          + "".join(lignes) + "</table>") if lignes else "<p>—</p>"
    en_cours = [_ligne(t) for t in base.liste("en_cours")]
    attente = [_ligne(t) for t in base.liste("attente")]
    erreurs = [_ligne(t, True) for t in base.liste("abandon")] + [_ligne(t, True) for t in base.liste("attente") if t["erreur"]]
    faites = [_ligne(t) for t in base.liste("faite", 50)]
    journal = "".join(f"<tr><td>{j['quand'][:16].replace('T', ' ')}</td><td class='{'erreur' if j['niveau'] == 'erreur' else ''}'>"
                      f"{html.escape(j['niveau'])}</td><td>{html.escape(j['message'])}</td></tr>" for j in base.journal(60))
    return f"""<!doctype html><html lang=fr><meta charset=utf-8><meta http-equiv=refresh content=15>
<title>Agent Clipping Musique</title><style>{STYLE}</style><body>
<h1>Agent Clipping Musique <span class='pastille {"pause" if pause else ""}'>{"EN PAUSE" if pause else "ACTIF"}</span>
 <span class=pastille>{html.escape(cfg.get('mode', 'simulation')).upper()}</span></h1>
<form method=post action='/{"reprise" if pause else "pause"}' style='display:inline'><button>{"▶ Reprendre" if pause else "⏸ Pause"}</button></form>
<form method=post action='/synchroniser' style='display:inline'><button>🔄 Synchroniser maintenant</button></form>
<p class=compte><span>En cours : <b>{c.get('en_cours', 0)}</b></span><span>En attente : <b>{c.get('attente', 0)}</b></span>
<span>Faites : <b>{c.get('faite', 0)}</b></span><span>Abandonnées : <b>{c.get('abandon', 0)}</b></span>
<span>Dernière synchro : {html.escape(base.lire_etat('derniere_synchro', '—')[:16].replace('T', ' '))} UTC</span></p>
{clips_2424.section(base, cfg)}
{_centre(cfg)}
<h1 style='margin-top:40px'>Agent du Mac</h1>
<h2>En cours (téléchargements, montages)</h2>{tab(en_cours)}
<h2>En attente</h2>{tab(attente)}
<h2>Erreurs</h2>{tab(erreurs)}
<h2>Fichiers récupérés et tâches faites</h2>{tab(faites)}
<h2>Historique</h2><table>{journal}</table>
<p style='color:#888;font-size:12px'>L'agent du Mac ne publie rien lui-même : il montre l'état et transmet tes ordres.</p>
</body></html>"""


def _centre(cfg: dict) -> str:
    try:
        return centre.sections(centre.donnees(Path(cfg["depot_donnees"]).expanduser()))
    except Exception as ex:  # noqa: BLE001 — la page de l'agent reste visible même si une donnée est illisible
        return f"<p class=erreur>Centre de contrôle indisponible : {html.escape(type(ex).__name__)}</p>"


def serveur(base: Base, cfg: dict) -> ThreadingHTTPServer:
    class Gestion(BaseHTTPRequestHandler):
        def log_message(self, *a):  # pas de journal HTTP
            pass

        def _envoyer(self, code: int, corps: str, type_: str = "text/html; charset=utf-8"):
            b = corps.encode()
            self.send_response(code)
            self.send_header("Content-Type", type_)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path.startswith("/projection/"):
                return clips_2424.servir(self, base, cfg)
            if self.path == "/api/etat":
                self._envoyer(200, json.dumps({"pause": base.en_pause, "compte": base.compte(),
                                               "mode": cfg.get("mode")}), "application/json")
            elif self.path == "/api/centre":
                d = centre.donnees(Path(cfg["depot_donnees"]).expanduser())
                self._envoyer(200, json.dumps(d, ensure_ascii=False, default=list), "application/json")
            elif self.path in ("/", "/index.html"):
                self._envoyer(200, page(base, cfg))
            else:
                self._envoyer(404, "introuvable", "text/plain")

        def do_POST(self):
            # protection simple : seules les requêtes venant de la page locale elle-même sont acceptées
            origine = self.headers.get("Origin") or self.headers.get("Referer") or ""
            if origine and not origine.startswith((f"http://127.0.0.1:{self.server.server_port}",
                                                   f"http://localhost:{self.server.server_port}")):
                return self._envoyer(403, "refusé", "text/plain")
            if self.path == "/pause":
                base.ecrire_etat("pause", "1"); base.noter("pause demandée depuis l'interface")  # noqa: E702
            elif self.path == "/reprise":
                base.ecrire_etat("pause", "0"); base.noter("reprise demandée depuis l'interface")  # noqa: E702
            elif self.path == "/synchroniser":
                base.ecrire_etat("synchro_demandee", "1")
            elif self.path == "/commande":
                n = min(int(self.headers.get("Content-Length") or 0), 4000)
                f = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode("utf-8", "replace")).items()}
                try:
                    cmd = centre.ajouter_commande(Path(cfg["depot_donnees"]).expanduser(), f.get("action", ""),
                                                  f.get("cible", ""), f.get("raison", ""))
                except ValueError:
                    return self._envoyer(400, "ordre inconnu", "text/plain")
                base.noter(f"ordre : {cmd['action']} {cmd['cible']}".strip())
                base.ecrire_etat("synchro_demandee", "1")     # envoyé à GitHub tout de suite
            elif self.path.startswith("/relancer/") and self.path.split("/")[-1].isdigit():
                base.relancer(int(self.path.split("/")[-1])); base.noter(f"tâche #{self.path.split('/')[-1]} relancée")  # noqa: E702
            else:
                return self._envoyer(404, "introuvable", "text/plain")
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

    return ThreadingHTTPServer(("127.0.0.1", cfg.get("port_interface", 8766)), Gestion)
