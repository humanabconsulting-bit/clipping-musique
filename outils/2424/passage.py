"""Passage planifié 2424media en UNE commande (28/12) : la session Claude lance ce script et recopie son résultat.
Mêmes étapes, mêmes verrous et mêmes scripts qu'avant ; un seul essai par étape. Attendre un workflow ne coûte plus rien.

  python3 outils/2424/passage.py --donnees ../clipping-musique-donnees

Dernières lignes : le message final, puis « NOTIFIER oui » (nouveauté ou NOUVEAU blocage) ou « NOTIFIER non ».
Un blocage déjà annoncé n'est plus jamais répété : il est mémorisé dans data/journal_2424.json (« blocage_signale »),
réessayé en silence, et clos (« blocage_resolu ») quand l'étape réussit de nouveau.
Ne soumet aucun lien, n'approuve aucune vidéo, n'écrit que sur la branche claude/* de la session.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

CODE = Path(__file__).resolve().parents[2]
DEPOT = "humanabconsulting-bit/clipping-musique"


def nettoyer(t: str) -> str:
    return re.sub(r"https?://\S+", "<lien>", str(t or ""))[:200]


# ------------------------------------------------------------------------------------------ fonctions pures
def a_lire(campagnes: dict, avant: set) -> list[str]:
    """Nouvelles campagnes d'abord, puis briefs incomplets ; 6 au plus."""
    nouv = [i for i in campagnes if i not in avant]
    reste = [i for i, c in campagnes.items() if i in avant and c.get("statut") not in ("TERMINEE", "IGNOREE")
             and c.get("brief_complet") is not True]
    return (nouv + reste)[:6]


def deja_signales(entrees: list) -> dict:
    """Blocages annoncés et pas encore résolus : {clé: code}."""
    out = {}
    for e in entrees:
        d = e.get("details") or {}
        if e.get("evenement") == "blocage_signale":
            out[d.get("cle")] = d.get("code")
        elif e.get("evenement") == "blocage_resolu":
            out.pop(d.get("cle"), None)
    return out


def trier_blocages(connus: dict, vus: dict, verifiees: set) -> tuple[dict, list]:
    """(à annoncer, résolus). `verifiees` : étapes qui ont vraiment abouti pendant ce passage."""
    nouveaux = {k: v for k, v in vus.items() if connus.get(k) != v}
    return nouveaux, [k for k in connus if k in verifiees and k not in vus]


def ligne_campagne(c: dict) -> str:
    r = c.get("remuneration") or {}
    prix = f"{r['montant']:g} € / vidéo" if r.get("type") == "video" and r.get("montant") is not None else \
        f"{r['montant']:g} € / 1000 vues" if r.get("montant") is not None else "rémunération non lue"
    plats = [p.lower() for p in c.get("plateformes") or []]
    comp = "à vérifier" if not plats or c.get("brief_complet") is not True else "compatible" if "tiktok" in plats else "pas compatible"
    brief = " ".join((c.get("brief") or "brief non lu").split())[:140]
    return f"{c.get('titre')} — {prix}, {c.get('budget_restant')} € restants, fin {c.get('date_fin')} ; {brief} ; {comp}"


def lire_publication(log: str) -> dict:
    m = re.search(r"Planning : (\d+)", log)
    s = re.search(r"Suivi a_soumettre : ([M\d, ]+)", log)
    p = re.search(r"Suivi publiees : ([M\d, ]+)", log)
    return {"planifiees": int(m.group(1)) if m else 0, "programmees": re.findall(r"✔ (M\d+) programmée", log),
            "liens": p.group(1).strip() if p else "", "a_soumettre": s.group(1).strip() if s else ""}


# ------------------------------------------------------------------------------------------ passage
class Passage:
    def __init__(self, donnees: Path):
        self.d = donnees.resolve()
        self.debut = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "")
        self.env = os.environ | {"SESSION_2424_RESEAU": "1", "DONNEES": str(self.d)}
        self.lignes, self.vus, self.verifiees, self.nouveaute = [], {}, set(), False

    def json(self, f):
        try:
            return json.loads((self.d / "data" / f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def bloque(self, cle: str, code: str):
        self.vus[cle] = nettoyer(code)

    def git(self, *a, ok=True):
        r = subprocess.run(["git", "-C", str(self.d), *a], capture_output=True, text=True, timeout=600)
        if ok and r.returncode != 0:
            raise RuntimeError(f"git {a[0]}")
        return r.stdout.strip()

    def recaler(self):
        """Dernier main (chef d'agence…) fusionné dans la branche de la session."""
        self.git("fetch", "-q", "origin")
        r = subprocess.run(["git", "-C", str(self.d), "merge", "-q", "--no-edit", "origin/main"], capture_output=True, text=True)
        if r.returncode != 0:
            self.git("merge", "--abort", ok=False)
            raise RuntimeError("fusion avec main impossible")

    def pousser(self, message: str, *chemins):
        presents = [c for c in chemins if (self.d / c).exists()]
        self.git("add", "--", *presents)
        if self.git("diff", "--cached", "--name-only"):
            self.git("commit", "-q", "-m", message)
        for i in range(4):
            r = subprocess.run(["git", "-C", str(self.d), "push", "-q", "-u", "origin", "HEAD"], capture_output=True, text=True)
            if r.returncode == 0:
                return
            time.sleep(2 ** (i + 1))
        raise RuntimeError("push refusé")

    FICHIERS = ("data/campagnes.json", "data/journal_2424.json", "data/publications_2424.json", "data/stats_2424.json")

    def node(self, script: str, *args, reel=False) -> list[dict]:
        """Un lancement. Retourne les entrées ajoutées au journal."""
        t = datetime.now(timezone.utc).isoformat()[:23]
        try:
            subprocess.run(["node", str(CODE / "outils/2424" / script), *args], cwd=CODE, capture_output=True, text=True,
                           timeout=600, env=self.env | ({"DRY_RUN": "false"} if reel else {}))
        except subprocess.TimeoutExpired:
            return [{"evenement": "erreur", "details": {"code": "DELAI_DEPASSE"}}]
        return [e for e in self.json("journal_2424.json").get("entrees", []) if e.get("t", "") >= t]

    def workflow(self, nom: str, *champs, minutes=15) -> tuple[bool, str]:
        """Lance UNE fois, attend, retourne (réussi, journal)."""
        cmd = ["gh", "workflow", "run", nom, "-R", DEPOT, "--ref", "main"]
        for c in champs:
            cmd += ["-f", c]
        r = subprocess.run(cmd, capture_output=True, text=True)
        m = re.search(r"/actions/runs/(\d+)", r.stdout + r.stderr)
        if r.returncode != 0 or not m:
            return False, "lancement refusé"
        fin = time.time() + minutes * 60
        while time.time() < fin:
            time.sleep(10)
            q = subprocess.run(["gh", "api", f"repos/{DEPOT}/actions/runs/{m.group(1)}", "-q", '.status+" "+(.conclusion//"")'],
                               capture_output=True, text=True).stdout.split()
            if q and q[0] == "completed":
                log = subprocess.run(["gh", "run", "view", m.group(1), "-R", DEPOT, "--log"], capture_output=True, text=True).stdout
                return q[1:] == ["success"], log
        return False, "toujours en cours"

    def etape_workflow(self, nom, libelle, *champs, minutes=15) -> str:
        ok, log = self.workflow(nom, *champs, minutes=minutes)
        self.verifiees.add(nom) if ok else self.bloque(nom, f"{libelle} : échec du workflow")
        return log if ok else ""

    def lire_campagne(self, cid: str):
        js = self.node("lecture/lire-campagne.js", cid, "--planifie")
        cle, titre = f"brief:{cid}", (self.json("campagnes.json").get("campagnes", {}).get(cid) or {}).get("titre") or cid
        for e in js:
            if e["evenement"] in ("erreur", "lecture_suspendue"):
                self.bloque(cle, f"{titre} : page illisible ({e['details'].get('code')})")
            elif e["evenement"] == "campagne_lue":
                self.verifiees.add(cle)

    def lancer(self):
        self.recaler()
        avant = set(self.json("campagnes.json").get("campagnes", {}))
        # 1. lecture
        err = [e for e in self.node("lecture/lire-campagnes.js", "--planifie") if e["evenement"] == "erreur"]
        lu = not err
        if lu:
            self.verifiees.add("lecture")
            for cid in a_lire(self.json("campagnes.json")["campagnes"], avant):
                self.lire_campagne(cid)
            for cid, c in self.json("campagnes.json")["campagnes"].items():
                if cid not in avant:
                    self.nouveaute = True
                    self.lignes.append("Nouvelle campagne : " + ligne_campagne(c))
        else:
            code = err[-1]["details"].get("code")
            self.bloque("lecture", "ta connexion a expiré. Reconnecte-toi sur 2424media et mets à jour le secret « 2424media.com » "
                        "de l'environnement (voir README). Le prochain passage reprendra tout seul."
                        if code == "SESSION_EXPIREE" else f"lecture arrêtée ({code})")
        self.pousser(f"2424media : passage planifié {self.debut}", *self.FICHIERS)
        # 2. chef d'agence (critères), puis participation
        log = self.etape_workflow("agence.yml", "Chef d'agence")
        montages = [int(x) for x in re.findall(r"'montages': (\d+)", log)]
        self.recaler()
        change = False
        if lu:
            js = self.node("actions/participer-auto.js", reel=True)
            for e in js:
                d = e["details"]
                cid = d.get("campagne") or ""
                if e["evenement"] in ("participation_faite", "participation_echec"):
                    change = True
                    if e["evenement"] == "participation_faite" or d.get("code") == "PAGE_CHANGEE":
                        self.lire_campagne(cid)
                    c = self.json("campagnes.json")["campagnes"].get(cid, {})
                    if e["evenement"] == "participation_faite":
                        self.nouveaute = True
                        self.verifiees.add(f"participation:{cid}")
                        self.lignes.append(f"Rejointe automatiquement : {ligne_campagne(c)} — {len(c.get('ressources') or [])} ressource(s)")
                    else:
                        self.bloque(f"participation:{cid}", f"{c.get('titre')} : participation en échec ({d.get('code')}), état lu : {c.get('statut')}")
                elif e["evenement"] == "participation_ignoree":
                    self.bloque(f"participation:{cid}", f"participation ignorée : {d.get('motif')}")
                elif e["evenement"] == "erreur":
                    self.bloque("participation", f"participation arrêtée ({d.get('code')})")
                elif e["evenement"] == "participations":
                    self.verifiees.add("participation")
            self.pousser(f"2424media : participation automatique {self.debut}", *self.FICHIERS)
        # 3. ressources
        self.recaler()
        r = subprocess.run([sys.executable, "-m", "musique.ressources"], cwd=CODE, env=self.env, capture_output=True, text=True, timeout=120)
        m = re.search(r"A_RECUPERER (\d+)", (r.stdout.splitlines() or [""])[0])
        if m and int(m.group(1)):
            log = self.etape_workflow("ressources.yml", "Ressources", "mode=reel", "max=10", minutes=20)
            change = True
            if log:
                self.nouveaute = True
                self.lignes.append(f"Ressources : {len(re.findall('→ QUALITE_VERIFIEE', log))} récupérée(s) et rangée(s), "
                                   f"{len(re.findall('→ LIEN_EXPIRE', log))} expirée(s), {len(re.findall('→ SOURCE_MANQUANTE', log))} à fournir.")
            self.recaler()
        # 4. bibliothèques : téléchargement ici (accès 2424), rangement et vérification par deposer.yml
        if lu:
            sortie = ""
            try:
                r = subprocess.run([sys.executable, "-m", "musique.bibliotheque", "passage", "--a-deposer"], cwd=CODE, timeout=2400,
                                   env=self.env | {"GH_REPO": DEPOT + "-donnees"}, capture_output=True, text=True)
                sortie = r.stdout
                e = re.search(r"erreur[^\"]*", sortie)
                if r.returncode != 0 or e:
                    self.bloque("bibliotheque", "Bibliothèques 2424 : " + (e.group(0) if e else "erreur"))
                else:
                    self.verifiees.add("bibliotheque")
            except subprocess.TimeoutExpired:
                self.bloque("bibliotheque", "Bibliothèques 2424 : délai dépassé")
            self.pousser(f"Bibliothèque 2424 : passage {self.debut}", "data/medias.json", "data/acquisitions.json",
                         "data/bibliotheque_2424.json", "a-deposer")
            if "A_DEPOSER" in sortie:
                log = self.etape_workflow("deposer.yml", "Rangement des bibliothèques", "dossier=transfert")
                m = re.search(r"RANGES (\d+)", log)
                if m and int(m.group(1)):
                    change = True
                    self.lignes.append(f"Bibliothèques 2424 : {m.group(1)} vidéo(s) récupérée(s), rangée(s) et vérifiée(s)")
        # 5. production (seulement si quelque chose a changé) et publication
        if change:
            montages += [int(x) for x in re.findall(r"'montages': (\d+)", self.etape_workflow("agence.yml", "Chef d'agence"))]
        if sum(montages):
            self.lignes.append(f"Chef d'agence : {sum(montages)} montage(s) lancé(s)")
        log = self.etape_workflow("publier.yml", "Publication")
        p = lire_publication(log)
        if p["planifiees"] or p["programmees"] or p["liens"]:
            self.lignes.append(f"Publication : {p['planifiees']} planifiée(s) ; programmées : {', '.join(p['programmees']) or 'aucune'} ; "
                               f"liens TikTok récupérés : {p['liens'] or 'aucun'}")
        if log and not p["a_soumettre"]:
            self.verifiees.add("soumission")
        self.verifiees.add("passage")
        self.pousser_blocages(p["a_soumettre"])

    def pousser_blocages(self, a_soumettre: str):
        """Mémorise, puis garde seulement ce qui est nouveau."""
        if a_soumettre:
            self.vus["soumission"] = "soumission automatique coupée : des liens TikTok attendent ta décision"
        self.recaler()
        f = self.d / "data/journal_2424.json"
        j = self.json("journal_2424.json")
        nouveaux, resolus = trier_blocages(deja_signales(j.get("entrees", [])), self.vus, self.verifiees)
        t = datetime.now(timezone.utc).isoformat()[:23] + "Z"
        ajout = [{"t": t, "evenement": "blocage_signale", "details": {"cle": k, "code": v}} for k, v in nouveaux.items()]
        ajout += [{"t": t, "evenement": "blocage_resolu", "details": {"cle": k}} for k in resolus]
        for k, v in nouveaux.items():
            self.nouveaute = True
            self.lignes.append("Blocage : " + v + (f" (à soumettre : {a_soumettre})" if k == "soumission" else ""))
        if resolus:
            self.lignes.append(f"Résolu : {', '.join(resolus)}")
        if ajout:
            j.setdefault("entrees", []).extend(ajout)
            f.write_text(json.dumps(j, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            self.pousser(f"2424media : blocages {self.debut}", "data/journal_2424.json")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--donnees", required=True, type=Path)
    x = Passage(p.parse_args().donnees)
    if not x.git("branch", "--show-current").startswith("claude/"):
        print("2424media : la copie des données doit être sur une branche claude/*.\nNOTIFIER non")
        return 2
    try:
        x.lancer()
    except Exception as e:                       # jamais de détail brut (adresse, secret)
        x.bloque("passage", f"passage interrompu ({type(e).__name__} {e if isinstance(e, RuntimeError) else ''})")
        try:
            x.pousser_blocages("")
        except Exception:                        # mémoire impossible à écrire : on prévient quand même
            x.lignes.append("Blocage : " + x.vus["passage"])
            x.nouveaute = True
    print("\n".join(x.lignes) if x.lignes else "2424media : rien de nouveau.")
    print("NOTIFIER", "oui" if x.nouveaute else "non")
    return 0


if __name__ == "__main__":
    sys.exit(main())
