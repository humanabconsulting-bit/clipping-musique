"""Centre de contrôle (23/12) : vue d'ensemble lue dans les données (dépôt privé synchronisé sur le Mac) et ordres
du propriétaire (pauses, refus, approbation, annulation) écrits dans data/commandes.json, envoyé à GitHub à la
synchro suivante (la publication dans le cloud les applique : musique/agence.py → publier.py).

Rien ici ne publie, ne participe ni ne soumet : la page montre, et enregistre des ordres."""
from __future__ import annotations

import html
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
ACTIONS = {"pause", "reprise", "pause_campagne", "reprise_campagne", "pause_compte", "reprise_compte",
           "refuser", "approuver", "annuler_publication"}


def lire(dossier: Path, nom: str, defaut):
    try:
        return json.loads((dossier / "data" / nom).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaut


def reglages(dossier: Path) -> dict:
    try:
        return json.loads((dossier / "config" / "reglages.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def ajouter_commande(dossier: Path, action: str, cible: str = "", raison: str = "") -> dict:
    """Enregistre un ordre (jamais exécuté ici). Cible limitée à un code / identifiant / nom de compte."""
    if action not in ACTIONS:
        raise ValueError("action inconnue")
    cible = "".join(ch for ch in cible.strip()[:80] if ch.isalnum() or ch in "@_-.")
    f = dossier / "data" / "commandes.json"
    doc = lire(dossier, "commandes.json", {"version": 1, "commandes": []})
    cmd = {"id": uuid.uuid4().hex[:12], "action": action, "cible": cible, "raison": raison.strip()[:300],
           "le": datetime.now(timezone.utc).isoformat(timespec="seconds"), "par": "proprietaire (centre de contrôle)"}
    doc.setdefault("commandes", []).append(cmd)
    doc["commandes"] = doc["commandes"][-1000:]
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return cmd


def pauses(commandes: list) -> dict:
    g, camp, comptes = False, set(), set()
    for c in commandes:
        a, cible = c.get("action"), c.get("cible", "")
        if a == "pause":
            g = True
        elif a == "reprise":
            g = False
        elif a in ("pause_campagne", "reprise_campagne"):
            (camp.add if a.startswith("pause") else camp.discard)(cible)
        elif a in ("pause_compte", "reprise_compte"):
            (comptes.add if a.startswith("pause") else comptes.discard)(cible)
    return {"generale": g, "campagnes": camp, "comptes": comptes}


def _heure(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).astimezone(PARIS).strftime("%d/%m %H:%M")
    except (TypeError, ValueError):
        return "—"


def etat_video(d: dict, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    if d.get("statut") == "rejete":
        return "refusée"
    if d.get("echec_publication"):
        return "échec de publication"
    if d.get("lien_tiktok"):
        return "publiée"
    if d.get("statut") == "publie" or d.get("buffer"):
        try:
            passe = datetime.fromisoformat(d.get("publie_le") or d.get("prevu_le") or "") < now
        except ValueError:
            passe = False
        return "publiée (lien pas encore vérifié)" if passe else "programmée"
    if d.get("prevu_le"):
        return "planifiée"
    if d.get("statut") == "approuve":
        return "approuvée"
    if d.get("notifie_le"):
        return "en délai d'opposition"
    return "à valider"


def evaluer_tout(cfg: dict, camps: dict, now: datetime) -> dict:
    """Décisions calculées sur place (lecture seule) tant que le chef d'agence n'a pas encore écrit les siennes."""
    try:
        from musique import agence as ag
        arts = {a["cle"]: a for a in cfg.get("artistes", [])}
        crit = ag.regl(cfg)["criteres"]
        return {cid: ag.evaluer(c, crit, arts, now) for cid, c in camps.items()}
    except Exception:  # noqa: BLE001 — la page reste lisible sans le code de l'agence
        return {}


def lier(c: dict, clips: list, videos: list) -> list:
    """Vidéos d'une campagne retrouvées par l'artiste et le titre (anciennes vidéos sans champ campagne)."""
    try:
        from musique import agence as ag
        arts = {x.get("artiste") for x in clips}
        cle = next((a for a in arts if a and ag.norm(a) in ag.norm(c.get("titre", "")).replace(" ", "")
                    or a and ag.norm(a) in ag.norm(c.get("titre", ""))), None)
        codes = {x["code"] for x in ag.clips_campagne(clips, cle, ag.titre_morceau(c))} if cle else set()
        return [v for v in videos if v["code"] in codes]
    except Exception:  # noqa: BLE001
        return []


def donnees(dossier: Path, maintenant: datetime | None = None) -> dict:
    """Tout ce que montre la page, calculé une fois (testable sans serveur)."""
    now = maintenant or datetime.now(timezone.utc)
    cfg = reglages(dossier)
    camps = (lire(dossier, "campagnes.json", {}) or {}).get("campagnes", {})
    clips = lire(dossier, "clips.json", [])
    dec = lire(dossier, "decisions.json", {})
    agence = lire(dossier, "agence.json", {})
    stats = lire(dossier, "stats_2424.json", {})
    acq = (lire(dossier, "acquisitions.json", {}) or {}).get("liens", {})
    cmds = (lire(dossier, "commandes.json", {}) or {}).get("commandes", [])
    p = pauses(cmds)
    ag = cfg.get("agence") or {}
    p["generale"] = p["generale"] or ag.get("pause") is True
    evals = agence.get("evaluations") or evaluer_tout(cfg, camps, now)
    jour = now.astimezone(PARIS).date()
    videos = []
    for c in clips[-120:]:
        d = dec.get(c.get("id"), {})
        videos.append({"code": c.get("code"), "artiste": c.get("artiste_nom") or c.get("artiste"),
                       "titre": c.get("titre_son", ""), "duree": c.get("duree", 0), "etat": etat_video(d, now),
                       "compte": d.get("chaine") or d.get("chaine_prevue") or "—", "prevu": d.get("prevu_le"),
                       "campagne": d.get("campagne", ""), "lien": d.get("lien_tiktok", ""),
                       "bloque": d.get("bloque") or [], "raison": d.get("raison_texte", "")})
    vues = sum((s or {}).get("vues", 0) for s in (stats.get("publications") or {}).values()) if isinstance(stats, dict) else 0
    gains = sum((s or {}).get("gains", 0) for s in (stats.get("publications") or {}).values()) if isinstance(stats, dict) else 0
    du_jour = [v for v in videos if v["prevu"] and datetime.fromisoformat(v["prevu"]).astimezone(PARIS).date() == jour]
    a_venir = [v for v in videos if v["prevu"] and datetime.fromisoformat(v["prevu"]) > now and v["etat"] != "refusée"]
    campagnes = []
    for cid, c in camps.items():
        ev = evals.get(cid, {})
        liees = [v for v in videos if v["campagne"] == cid] or lier(c, clips, videos)
        rem = c.get("remuneration") or {}
        campagnes.append({
            "id": cid, "titre": c.get("titre", cid), "statut": c.get("statut", ""), "decision": ev.get("decision", "—"),
            "motifs": ev.get("motifs", []), "contraintes": ev.get("contraintes", []), "brief": c.get("brief") or "",
            "remuneration": (f"{rem.get('montant')} € / {rem.get('pour_vues')} vues" if rem.get("montant") is not None else "—"),
            "budget_restant": c.get("budget_restant"), "date_fin": c.get("date_fin") or "—",
            "ressources": len(c.get("ressources") or []), "montages": len(liees),
            "publiees": sum(v["etat"].startswith("publiée") for v in liees), "en_pause": cid in p["campagnes"],
            "bibliotheque_proposee": c.get("bibliotheque_proposee") is True,
            "bloque": ev.get("bloque", ""),
            "revenus": sum((s or {}).get("gains", 0) for k, s in ((stats.get("publications") or {}).items()
                                                                   if isinstance(stats, dict) else [])
                           if (s or {}).get("campagne") == cid)})
    ordre = {"PRODUIRE": 0, "PARTICIPER": 1, "A_EXAMINER": 2, "—": 3, "IGNORER": 4, "ARRETER": 5}
    campagnes.sort(key=lambda x: (ordre.get(x["decision"], 3), x["titre"]))
    nouvelles = [c for c in campagnes if c["statut"] in ("DECOUVERTE", "ANALYSEE", "ELIGIBLE")
                 and c["decision"] in ("PARTICIPER", "A_EXAMINER", "—")]
    comptes = []
    for ch in cfg.get("chaines", []):
        prev = [v for v in a_venir if v["compte"] == ch.get("nom")]
        comptes.append({"nom": ch.get("nom"), "actif": ch.get("actif") is True, "par_jour": ch.get("par_jour"),
                        "heures": ch.get("heures", []), "a_venir": prev, "en_pause": ch.get("nom") in p["comptes"],
                        "aujourd_hui": sum(v["compte"] == ch.get("nom") for v in du_jour)})
    erreurs = [{"quoi": f"ressource #{v.get('ressource')}", "campagne": camps.get(v.get("campagne"), {}).get("titre", ""),
                "statut": v.get("statut"), "le": v.get("dernier")} for v in acq.values()
               if v.get("statut") not in ("QUALITE_VERIFIEE", "DEJA_LA", "PRET_POUR_MONTAGE", "ANALYSE_TERMINEE")]
    return {"maj": now.isoformat(timespec="seconds"), "pauses": p, "campagnes": campagnes, "nouvelles": nouvelles,
            "videos": videos, "du_jour": du_jour, "a_venir": a_venir, "comptes": comptes, "vues": vues, "gains": gains,
            "erreurs_ressources": erreurs, "en_cours_montage": agence.get("en_cours", {}),
            "journal_agence": (agence.get("journal") or [])[-15:], "commandes": cmds[-20:],
            "interrupteurs": {"publication_auto": cfg.get("publication_auto") is True,
                              "auto_approuver": cfg.get("auto_approuver") is True,
                              "agence_active": ag.get("actif") is True,
                              "participation_auto": ag.get("participation_auto") is True,
                              "production_auto": ag.get("production_auto") is True,
                              "validation_par_exception": (ag.get("validation_par_exception") or {}).get("actif") is True,
                              "2424_reel": (cfg.get("auto_2424") or {}).get("dry_run") is False}}


# ------------------------------------------------------------------------------------------ rendu HTML
e = html.escape


def _bouton(action: str, cible: str, texte: str, raison: bool = False) -> str:
    champ = "<input name=raison placeholder='raison' size=14>" if raison else ""
    return (f"<form method=post action='/commande' style='display:inline'><input type=hidden name=action value='{e(action)}'>"
            f"<input type=hidden name=cible value='{e(cible)}'>{champ}<button>{e(texte)}</button></form>")


def sections(d: dict) -> str:
    p = d["pauses"]
    oui = lambda b: "✅ oui" if b else "⛔ non"  # noqa: E731
    i = d["interrupteurs"]
    vg = (f"<p class=compte><span>Campagnes en production : <b>{sum(c['decision'] == 'PRODUIRE' for c in d['campagnes'])}</b></span>"
          f"<span>Nouvelles offres : <b>{len(d['nouvelles'])}</b></span><span>Vidéos du jour : <b>{len(d['du_jour'])}</b></span>"
          f"<span>Prévues : <b>{len(d['a_venir'])}</b></span>"
          f"<span>Publiées : <b>{sum(v['etat'].startswith('publiée') for v in d['videos'])}</b></span>"
          f"<span>Échecs : <b>{sum(v['etat'] == 'échec de publication' for v in d['videos'])}</b></span>"
          f"<span>Vues : <b>{d['vues']:,}</b></span><span>Gains : <b>{d['gains']:.2f} €</b></span>"
          f"<span>Erreurs : <b>{len(d['erreurs_ressources'])}</b></span></p>"
          f"<p>{_bouton('reprise' if p['generale'] else 'pause', '', '▶ Reprendre tout' if p['generale'] else '⏸ PAUSE GÉNÉRALE')} "
          f"{'<b class=erreur>PAUSE GÉNÉRALE ACTIVE</b>' if p['generale'] else ''}</p>"
          f"<p style='font-size:12px'>Publication auto : {oui(i['publication_auto'])} · Chef d'agence : {oui(i['agence_active'])}"
          f" · Participation auto : {oui(i['participation_auto'])} · Montages auto : {oui(i['production_auto'])}"
          f" · Validation par exception : {oui(i['validation_par_exception'])} · 2424 en réel : {oui(i['2424_reel'])}</p>")
    lignes = []
    for c in d["campagnes"]:
        bout = _bouton("reprise_campagne" if c["en_pause"] else "pause_campagne", c["id"], "▶" if c["en_pause"] else "⏸")
        invitation = ""
        if c.get("bibliotheque_proposee") and c["id"].isascii() and c["id"].isalnum():
            invitation = (f'<br><a href="https://2424media.com/clipper/campaigns/{c["id"]}" '
                          'target="_blank" rel="noreferrer">Bibliothèque proposée · ouvrir la campagne</a>'
                          f'<br><small>Dossier local · bibliotheque-2424/{c["id"]}</small>')
        lignes.append(f"<tr><td><b>{e(c['titre'])}</b>{invitation}<br><small>{e(c['brief'][:140])}</small></td><td>{e(c['statut'])}"
                      f"<br><b>{e(c['decision'])}</b>{' ⏸' if c['en_pause'] else ''}</td><td>{e(c['remuneration'])}</td>"
                      f"<td>{e(str(c['budget_restant']))} €</td><td>{e(str(c['date_fin'])[:10])}</td><td>{c['ressources']}</td>"
                      f"<td>{c['montages']} / {c['publiees']}</td><td>{c['revenus']:.2f} €</td>"
                      f"<td><small>{e('; '.join(c['motifs'] + c['contraintes'] + ([c['bloque']] if c['bloque'] else [])))}</small></td>"
                      f"<td>{bout}</td></tr>")
    camp = ("<table><tr><th>Campagne / brief</th><th>Statut / décision</th><th>Rémunération</th><th>Budget restant</th>"
            "<th>Fin</th><th>Ressources</th><th>Montages / publiées</th><th>Revenus</th><th>Motifs</th><th></th></tr>"
            + "".join(lignes) + "</table>")
    salle = []
    for v in reversed(d["videos"][-40:]):
        actions = ""
        if v["etat"] in ("à valider", "en délai d'opposition", "approuvée", "planifiée"):
            actions = _bouton("refuser", v["code"], "Refuser", raison=True)
            if v["etat"] in ("à valider", "en délai d'opposition"):
                actions += _bouton("approuver", v["code"], "Approuver")
        if v["etat"] == "programmée":
            actions = _bouton("annuler_publication", v["code"], "Annuler la publication", raison=True)
        lien = f"<a href='{e(v['lien'])}' target=_blank>TikTok</a>" if v["lien"].startswith("https://") else ""
        avert = f"<br><small class=erreur>⚠ {e('; '.join(map(str, v['bloque'])))}</small>" if v["bloque"] else ""
        salle.append(f"<tr><td><b>{e(v['code'] or '')}</b></td><td>{e(str(v['artiste']))} « {e(v['titre'])} »</td>"
                     f"<td>{v['duree']:.0f} s</td><td>{e(v['compte'])}</td><td>{_heure(v['prevu'])}</td>"
                     f"<td>{e(v['etat'])}{avert}</td><td>{lien}</td><td>{actions}</td></tr>")
    salle_html = ("<p><small>Aperçus : salle de projection (Artifact). Ici : statut et ordres.</small></p><table><tr><th>Code</th>"
                  "<th>Son</th><th>Durée</th><th>Compte</th><th>Horaire (Paris)</th><th>Statut</th><th>Lien</th><th></th></tr>"
                  + "".join(salle) + "</table>")
    plan = []
    for ch in d["comptes"]:
        b = _bouton("reprise_compte" if ch["en_pause"] else "pause_compte", ch["nom"], "▶ Reprendre" if ch["en_pause"] else "⏸ Pause")
        prev = ", ".join(f"{_heure(v['prevu'])} {e(v['code'] or '')} ({e(str(v['artiste']))})" for v in ch["a_venir"][:12]) or "—"
        plan.append(f"<tr><td><b>{e(ch['nom'] or '')}</b> {'actif' if ch['actif'] else 'inactif'}{' ⏸' if ch['en_pause'] else ''}</td>"
                    f"<td>{ch['aujourd_hui']} / {e(str(ch['par_jour']))}</td><td>{e(', '.join(map(str, ch['heures'])))}</td>"
                    f"<td>{prev}</td><td>{b}</td></tr>")
    plan_html = ("<table><tr><th>Compte</th><th>Aujourd'hui</th><th>Créneaux</th><th>À venir</th><th></th></tr>"
                 + "".join(plan) + "</table>")
    prod = "".join(f"<tr><td>{e(k)}</td><td>{e(str(v.get('nb')))} variante(s)</td><td>{_heure(v.get('lance_le'))}</td></tr>"
                   for k, v in d["en_cours_montage"].items())
    err = "".join(f"<tr><td>{e(x['quoi'])}</td><td>{e(x['campagne'])}</td><td class=erreur>{e(str(x['statut']))}</td>"
                  f"<td>{_heure(x['le'])}</td></tr>" for x in d["erreurs_ressources"][:30])
    cmds = "".join(f"<tr><td>{_heure(c.get('le'))}</td><td>{e(c.get('action', ''))}</td><td>{e(c.get('cible', ''))}</td>"
                   f"<td>{e(c.get('raison', ''))}</td></tr>" for c in reversed(d["commandes"]))
    return (f"<h2>Vue générale</h2>{vg}<h2>Campagnes</h2>{camp}<h2>Salle de projection</h2>{salle_html}"
            f"<h2>Planning multi-comptes</h2>{plan_html}"
            f"<h2>Montages lancés (cloud)</h2><table>{prod or '<tr><td>—</td></tr>'}</table>"
            f"<h2>Ressources en échec (reprise automatique)</h2><table>{err or '<tr><td>—</td></tr>'}</table>"
            f"<h2>Ordres donnés</h2><p><small>Envoyés à GitHub à la prochaine synchro, appliqués au prochain passage "
            f"de la publication (au plus tard dans l'heure).</small></p><table>{cmds or '<tr><td>—</td></tr>'}</table>")
