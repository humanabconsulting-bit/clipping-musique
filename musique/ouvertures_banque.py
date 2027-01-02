"""BANQUE D'OUVERTURES PAR ARTISTE (01/01/2027) : les passages de ses vidéos sources qui peuvent ouvrir une vidéo, avec ce
qu'on en SAIT. Structure de données et fonctions seulement (pas d'interface : Studio lira ce fichier).

Fichier privé et durable : data/ouvertures_banque.json (dépôt de données, jamais le dépôt public).
  {"version": 1, "artistes": {<clé>: {
      "sources":  {<fichier>: {"empreinte": {...}, "analyse": {"version", "le", "candidats"}}},
      "passages": [{"id", "source", "empreinte", "debut", "fin", "apercu",
                    "qualite":   {"nettete", "taille", "lumiere", "gros_plan", "de_face", "seul", "note"},
                    "vertical":  {"centre", "visage_conserve", "perdu_au_centre"},
                    "ecritures": {"presentes", "retirables"},
                    "detection": {"verdict", "motifs", "couvert"},
                    "identite":  "probable" | "confirme" | "refuse",
                    "decisions": [{"choix", "le", "par", "motif"}],        # validations et refus PERSONNELS, jamais effacés
                    "utilisations": [{"compte", "le", "code"}]}]}}}

Règles :
  - une détection de visage n'est jamais une identité : tout candidat trouvé par le programme est « probable », y compris
    pour un artiste cagoulé, masqué, à lunettes ou à capuche ; seul un choix du PROPRIÉTAIRE donne « confirme » ou « refuse » ;
  - une confirmation vaut pour CE passage de CE fichier : ni pour les autres passages, ni pour les autres personnes du clip ;
  - elle survit aux synchronisations et aux nouvelles analyses tant que l'empreinte du fichier est inchangée ; si le fichier
    change, la décision est gardée dans l'historique mais le passage redevient « probable » (`a_reconfirmer`) ;
  - la fusion n'écrase JAMAIS une décision du propriétaire, ni les utilisations ; rien n'est retiré du fichier ;
  - analyse incrémentale : une source dont l'empreinte et la version d'analyse n'ont pas changé n'est pas réanalysée ;
  - la banque ne dispense pas des règles de répétition (1re image différente, même scène) : `ouverture.choisir` les applique.

Usage :
  python -m musique.ouvertures_banque candidats <video> --artiste <clé> [--sortie DOSSIER] [--analyse a.json]
        [--ecritures e.json] [--max 12] [--enregistrer]        # candidats.json + planche.jpg (+ aperçus) ; rien d'autre d'écrit
  python -m musique.ouvertures_banque decider <lot.json> --artiste <clé>      # lot de confirmations / refus du propriétaire
"""
from __future__ import annotations

import argparse
import hashlib
import json
import unicodedata
from pathlib import Path

from .commun import DATA, ecrire, lire

FICHIER = DATA / "ouvertures_banque.json"
VERSION = 1
NIVEAUX = ("confirme", "probable", "refuse")
PROPRIETAIRE = "proprietaire"
MEME_PASSAGE = 0.3         # s : deux débuts plus proches désignent le même passage
MEME_SCENE = (2.0, 5.0)    # s avant / après : même scène = même image (comme ouvertures_validees.MEME_IMAGE)
DUREE = 1.2                # s : durée d'ouverture regardée (le visage doit tenir dès la 1re image)
MARGE = 2.0                # s : autour d'un passage décidé, c'est encore le même plan (comme ouvertures_validees.MARGE)


def version_analyse() -> str:
    """Change quand une règle de mesure change : relance l'analyse des sources."""
    from . import ouverture, visage_verifie
    return f"{ouverture.VERSION}.{visage_verifie.VERSION}.{VERSION}"


def vide() -> dict:
    return {"version": VERSION, "artistes": {}}


def lire_banque(chemin=None) -> dict:
    """Fichier absent ou abîmé = banque vide (jamais une erreur)."""
    x = lire(chemin or FICHIER, {})
    if not isinstance(x, dict) or not isinstance(x.get("artistes"), dict):
        return vide()
    x.setdefault("version", VERSION)
    return x


def identifiant(source: str, debut: float) -> str:
    return hashlib.sha1(f"{source}|{round(float(debut), 1):.1f}".encode()).hexdigest()[:10]


def _artiste(banque: dict, cle: str) -> dict:
    a = banque.setdefault("artistes", {}).setdefault(cle, {})
    a.setdefault("sources", {})
    a.setdefault("passages", [])
    return a


def niveau(e: dict) -> str:
    """Niveau d'identité EFFECTIF : « confirme » / « refuse » seulement par une décision du propriétaire encore valable."""
    d = [x for x in e.get("decisions") or [] if x.get("par") == PROPRIETAIRE and x.get("choix") in ("confirme", "refuse")]
    if not d or e.get("a_reconfirmer") or e.get("perime"):
        return "probable"
    return d[-1]["choix"]


def a_analyser(banque: dict, cle: str, source: str, empreinte: dict) -> bool:
    """La source doit-elle être (ré)analysée ? Non si son empreinte et la version d'analyse n'ont pas changé."""
    from .ecritures import meme_fichier
    s = (((banque.get("artistes") or {}).get(cle) or {}).get("sources") or {}).get(source)
    return not (s and meme_fichier(s.get("empreinte"), empreinte) and (s.get("analyse") or {}).get("version") == version_analyse())


# ------------------------------------------------------------------ candidats d'une vidéo
def candidats(video: Path, analyse: dict | None = None, ecritures: dict | None = None, duree: float = DUREE, maximum: int = 12,
              verifier=None, detecteur=None) -> dict:
    """Meilleures ouvertures candidates d'une vidéo, une par scène. {analyse, candidats: [...], rejetes: [...]}.
    `analyse` : résultat gardé d'`ouverture.analyser` (sinon la vidéo est analysée en entier) ; `ecritures` : analyse gardée
    de musique/ecritures.py (sinon « écritures inconnues ») ; `verifier(video, t, attendu, duree)` → verdict de la
    vérification fine (défaut : visage_verifie.verifier). Les candidats REJETÉS sont rendus à part, avec leur motif."""
    from . import cadrage_intelligent, ouverture, visage_verifie
    a = analyse if analyse and analyse.get("vues") else ouverture.analyser(video, detecteur, limite=1e9)
    verifier = verifier or (lambda v, t, attendu, d: visage_verifie.verifier(v, t, attendu, duree=min(d, visage_verifie.DUREE)))
    W, H = a["largeur"], a["hauteur"]
    vues = {x[0]: x for x in a["vues"]}
    gardes, rejetes, scenes = [], [], []
    for f in ouverture.fenetres(a, duree):
        t = f["depart"]
        if any(g - MEME_SCENE[1] < t < g + MEME_SCENE[1] and abs(f["centre"] - c0) < 0.08 and 0.75 <= f["taille"] / max(t0_, 1e-6) <= 1.34
               for g, c0, t0_ in scenes):
            continue                                     # même scène (même moment, même cadrage) : une seule image candidate
        if len(gardes) >= maximum or len(gardes) + len(rejetes) >= 4 * maximum:
            break
        scenes.append((t, f["centre"], f["taille"]))
        vue = vues.get(t) or [t, None, 0, 0.0, 0.0, None]
        try:
            v = verifier(video, t, f["centre"] * W, duree)
        except Exception as e:  # noqa: BLE001 - vérification impossible : jamais « valide »
            v = {"verdict": "incertain", "motifs": [f"vérification fine impossible ({type(e).__name__})"], "couvert": None}
        motifs = list(v.get("motifs") or [])
        if not f["seul"]:
            motifs.append("plusieurs personnes à l'image")
        if not f["de_face"]:
            motifs.append("visage de profil ou tourné")
        elif not f["net"]:
            motifs.append("visage trop petit pour être reconnaissable")
        ecr = {"presentes": None, "retirables": None}
        if ecritures is not None:
            textes = cadrage_intelligent.textes_relatifs(ecritures, t, duree)
            hors = any(float(x) < t + duree and t < float(y) for x, y in ecritures.get("hors_cadre") or [])
            ecr["presentes"] = bool(textes or hors)
            if textes and vue[1]:
                m = {"largeur": W, "hauteur": H, "duree": duree, "temps": [0.0], "visages": [tuple(vue[1])], "coupes": []}
                p = cadrage_intelligent.planifier(m, {**cadrage_intelligent.DEFAUT, "ecritures": True}, textes)["plans"][0]
                ecr["retirables"] = not p["a_ecarter"]
                if p["a_ecarter"]:
                    motifs.append(p["motif"])
        c = {"id": identifiant(Path(video).name, t), "debut": round(t, 2), "fin": round(t + duree, 2),
             "qualite": {"nettete": vue[3], "taille": f["taille"], "lumiere": vue[4], "gros_plan": f["gros_plan"],
                         "de_face": f["de_face"], "seul": f["seul"], "net": bool(f["net"]), "note": f["note"]},
             "vertical": {"centre": f["centre"], "visage_conserve": True,
                          "perdu_au_centre": bool(vue[1]) and ouverture._apres_recadrage(vue[1], W, H, None) is None},
             "ecritures": ecr,
             "detection": {"verdict": v.get("verdict"), "motifs": motifs, "couvert": v.get("couvert"), "mesures": v.get("mesures")},
             "identite": "probable"}
        (rejetes if v.get("verdict") == "rejete" else gardes).append(c)
    return {"analyse": {"version": version_analyse(), "largeur": W, "hauteur": H, "duree": a["duree"], "images": len(a["vues"]),
                        "avec_visage": sum(1 for x in a["vues"] if x[1])},
            "candidats": gardes, "rejetes": rejetes}


def _ascii(t) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", str(t)) if ord(ch) < 128)


def _minutage(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


def apercu(video: Path, c: dict, largeur: int = 270) -> "object | None":
    """Image 9:16 du candidat telle qu'elle ouvrirait la vidéo (fenêtre placée sur le visage)."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * float(c["debut"]))
    ok, img = cap.read()
    cap.release()
    if not ok:
        return None
    H, W = img.shape[:2]
    if W / H > 9 / 16:
        l = int(H * 9 / 16)
        g = int(min(max(W * float(c["vertical"]["centre"]) - l / 2, 0), W - l))
        img = img[:, g:g + l]
    return cv2.resize(img, (largeur, int(largeur * 16 / 9)), interpolation=cv2.INTER_AREA)


def planche(video: Path, resultat: dict, sortie: Path, colonnes: int = 6, dossier_apercus: Path | None = None) -> Path | None:
    """Planche JPEG : aperçu 9:16 de chaque candidat (gardés puis rejetés), minutage, note, taille du visage, verdict et motif.
    Les aperçus seuls sont aussi écrits dans `dossier_apercus` (<id>.jpg) et leur chemin noté dans chaque candidat."""
    import cv2
    import numpy as np
    cases = []
    couleurs = {"valide": (90, 200, 90), "incertain": (40, 170, 240), "rejete": (70, 70, 230)}
    for n, c in enumerate(resultat["candidats"] + resultat["rejetes"], 1):
        img = apercu(video, c)
        if img is None:
            continue
        if dossier_apercus is not None:
            dossier_apercus.mkdir(parents=True, exist_ok=True)
            f = dossier_apercus / f"{c['id']}.jpg"
            cv2.imwrite(str(f), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
            c["apercu"] = f"{dossier_apercus.name}/{f.name}"
        h, w = img.shape[:2]
        case = np.full((h + 96, w, 3), 24, np.uint8)
        case[:h] = img
        v = c["detection"]["verdict"] or "incertain"
        cv2.rectangle(case, (0, 0), (w - 1, h - 1), couleurs.get(v, (200, 200, 200)), 3)
        q = c["qualite"]
        lignes = [f"#{n}  {_minutage(c['debut'])}  note {q['note']:.1f}", f"visage {q['taille']:.2f}  centre {c['vertical']['centre']:.2f}",
                  _ascii(v).upper() + ("  (perdu au centre)" if c["vertical"]["perdu_au_centre"] else "")]
        motif = _ascii(" ; ".join(c["detection"]["motifs"]))
        lignes += [motif[i:i + 40] for i in range(0, min(len(motif), 120), 40)]
        for k, ligne in enumerate(lignes[:6]):
            cv2.putText(case, ligne, (5, h + 14 + 15 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.36,
                        couleurs.get(v, (255, 255, 255)) if k == 2 else (235, 235, 235), 1, cv2.LINE_AA)
        cases.append(case)
    if not cases:
        return None
    vide_ = np.full_like(cases[0], 24)
    rangs = [np.hstack((cases[i:i + colonnes] + [vide_] * colonnes)[:colonnes]) for i in range(0, len(cases), colonnes)]
    sortie.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(sortie), np.vstack(rangs), [cv2.IMWRITE_JPEG_QUALITY, 88])
    return sortie


# ------------------------------------------------------------------ fusion (jamais une décision écrasée)
MACHINE = ("fin", "apercu", "qualite", "vertical", "ecritures", "detection")


def fusionner(banque: dict, cle: str, source: str, empreinte: dict, trouves: list[dict], maintenant: str) -> list[str]:
    """Reporte dans `banque` les candidats d'une source qui vient d'être analysée. Modifie `banque`, rend le journal.
    Seules les MESURES sont mises à jour ; `identite`, `decisions` et `utilisations` ne sont jamais touchées. Fichier
    changé (empreinte différente) : les passages décidés redeviennent « probable » (`a_reconfirmer`), leur historique reste."""
    from .ecritures import meme_fichier
    a = _artiste(banque, cle)
    journal = []
    ancienne = a["sources"].get(source)
    if ancienne and ancienne.get("empreinte") and not meme_fichier(ancienne.get("empreinte"), empreinte):
        for e in a["passages"]:
            if e.get("source") == source and not e.get("perime"):
                e.setdefault("historique", []).append({"evenement": "source_changee", "le": maintenant})
                if e.get("decisions"):                  # décision gardée, mais elle portait sur l'ancien fichier
                    e["a_reconfirmer"] = True
                    e["identite"] = "probable"
                    journal.append(f"{e['id']} : fichier changé, décision à reconfirmer")
                else:                                   # simple candidat de l'ancien fichier : plus proposé
                    e["perime"] = True
    for c in trouves:
        if (c.get("detection") or {}).get("verdict") == "rejete":
            continue
        e = next((e for e in a["passages"] if e.get("source") == source and not e.get("perime")
                  and abs(float(e.get("debut") or 0) - float(c["debut"])) <= MEME_PASSAGE), None)
        if e is None:
            e = {"id": identifiant(source, c["debut"]), "source": source, "empreinte": dict(empreinte), "debut": c["debut"],
                 "identite": "probable", "decisions": [], "utilisations": [], "cree_le": maintenant}
            a["passages"].append(e)
            journal.append(f"{e['id']} : nouveau passage probable")
        e.update({k: c[k] for k in MACHINE if k in c})
        e["vu_le"] = maintenant
        e["identite"] = niveau(e)                       # recalculé depuis les décisions : jamais « confirme » par une mesure
    a["sources"][source] = {"empreinte": dict(empreinte), "analyse": {"version": version_analyse(), "le": maintenant,
                                                                     "candidats": sum(1 for c in trouves if (c.get("detection") or {}).get("verdict") != "rejete")}}
    return journal


def _trouver(a: dict, x: dict) -> dict | None:
    if x.get("id"):
        return next((e for e in a["passages"] if e.get("id") == x["id"] and not e.get("perime")), None)
    return next((e for e in a["passages"] if e.get("source") == x.get("source") and not e.get("perime")
                 and abs(float(e.get("debut") or 0) - float(x.get("debut") or -9)) <= MEME_PASSAGE), None)


def appliquer_decisions(banque: dict, cle: str, lot: list[dict], maintenant: str, par: str = PROPRIETAIRE) -> list[str]:
    """Applique un LOT de confirmations / refus : [{id | (source, debut), choix: "confirme" | "refuse", motif?}].
    Seul le propriétaire décide : tout autre auteur (`par`) est refusé en bloc. Chaque décision s'ajoute à l'historique du
    passage (la dernière compte) ; elle ne vaut que pour ce passage de ce fichier. Modifie `banque`, rend le journal."""
    if par != PROPRIETAIRE:
        return [f"refusé : seule une décision du propriétaire confirme ou refuse une ouverture (auteur « {par} »)"]
    a = _artiste(banque, cle)
    journal = []
    for x in lot or []:
        choix = x.get("choix")
        e = _trouver(a, x)
        if choix not in ("confirme", "refuse"):
            journal.append(f"{x.get('id') or x.get('debut')} : choix inconnu, ignoré")
            continue
        if e is None:
            journal.append(f"{x.get('id') or x.get('debut')} : passage introuvable, ignoré")
            continue
        e.setdefault("decisions", []).append({"choix": choix, "le": maintenant, "par": PROPRIETAIRE, "motif": str(x.get("motif") or "")[:160]})
        e.pop("a_reconfirmer", None)
        actuelle = (a["sources"].get(e.get("source")) or {}).get("empreinte")
        if actuelle:
            e["empreinte"] = dict(actuelle)             # la décision porte sur le fichier ACTUEL
        e["identite"] = niveau(e)
        journal.append(f"{e['id']} : {choix}")
    return journal


def noter_utilisation(banque: dict, cle: str, ident: str, compte: str, le: str, code: str = "") -> bool:
    """Note qu'un compte a ouvert une vidéo sur ce passage (une fois par code). False : passage inconnu."""
    e = _trouver(_artiste(banque, cle), {"id": ident})
    if e is None:
        return False
    u = e.setdefault("utilisations", [])
    if not any(x.get("code") == code and x.get("compte") == compte for x in u if code):
        u.append({"compte": compte, "le": le, "code": code})
    return True


def passages(banque: dict, cle: str, niveau_voulu: str | None = None) -> list[dict]:
    lot = [e for e in (((banque or {}).get("artistes") or {}).get(cle) or {}).get("passages") or [] if not e.get("perime")]
    return [e for e in lot if niveau_voulu is None or niveau(e) == niveau_voulu]


def reutilisables(banque: dict, cle: str, compte: str | None = None) -> list[dict]:
    """Passages CONFIRMÉS, réutilisables sans redemander : les moins utilisés (par ce compte, puis en tout) d'abord. Les
    règles de répétition (première image différente, même scène) restent appliquées au montage."""
    return sorted(passages(banque, cle, "confirme"),
                  key=lambda e: (sum(1 for u in e.get("utilisations") or [] if compte and u.get("compte") == compte),
                                 len(e.get("utilisations") or []), -float((e.get("qualite") or {}).get("note") or 0)))


def a_valider(banque: dict, cle: str) -> list[dict]:
    """Passages « probable » à proposer au propriétaire, les mieux notés d'abord (ceux à reconfirmer en premier)."""
    lot = passages(banque, cle, "probable")
    return sorted(lot, key=lambda e: (not e.get("a_reconfirmer"), -float((e.get("qualite") or {}).get("note") or 0)))


def _fenetres(banque: dict, cle: str, niveau_voulu: str) -> dict[str, list[tuple[float, float]]]:
    out: dict[str, list] = {}
    for e in passages(banque, cle, niveau_voulu):
        out.setdefault(e["source"], []).append((float(e["debut"]), float(e.get("fin") or e["debut"])))
    return out


def confirmes(banque: dict, cle: str) -> dict[str, list[tuple[float, float]]]:
    """{fichier: [(début, fin)]} confirmés par le propriétaire (même forme qu'ouvertures_validees.confirmes)."""
    return _fenetres(banque, cle, "confirme")


def refuses(banque: dict, cle: str) -> dict[str, list[tuple[float, float]]]:
    """{fichier: [(début, fin)]} refusés par le propriétaire, élargis à la scène : jamais repris en ouverture."""
    return {s: [(a - MARGE, b + MARGE) for a, b in v] for s, v in _fenetres(banque, cle, "refuse").items()}


def decompte(banque: dict, cle: str) -> dict:
    lot = passages(banque, cle)
    return {n: sum(1 for e in lot if niveau(e) == n) for n in NIVEAUX}


# ------------------------------------------------------------------ commande
def main(argv: list[str] | None = None) -> int:
    from datetime import datetime, timezone
    ap = argparse.ArgumentParser(prog="python -m musique.ouvertures_banque")
    sp = ap.add_subparsers(dest="commande", required=True)
    c = sp.add_parser("candidats", help="candidats d'une vidéo : candidats.json + planche.jpg")
    c.add_argument("video")
    c.add_argument("--artiste", required=True)
    c.add_argument("--sortie", default="")
    c.add_argument("--analyse", default="", help="analyse gardée d'ouverture.analyser (JSON)")
    c.add_argument("--ecritures", default="", help="analyse gardée de musique.ecritures (JSON)")
    c.add_argument("--max", type=int, default=12)
    c.add_argument("--enregistrer", action="store_true", help="fusionner les candidats dans data/ouvertures_banque.json")
    c.add_argument("--forcer", action="store_true", help="réanalyser même si la source n'a pas changé")
    d = sp.add_parser("decider", help="appliquer un lot de confirmations / refus du propriétaire")
    d.add_argument("lot")
    d.add_argument("--artiste", required=True)
    args = ap.parse_args(argv)
    maintenant = datetime.now(timezone.utc).isoformat(timespec="seconds")
    banque = lire_banque()
    if args.commande == "decider":
        journal = appliquer_decisions(banque, args.artiste, json.loads(Path(args.lot).read_text(encoding="utf-8")), maintenant)
        ecrire(FICHIER, banque)
        print(f"Banque d'ouvertures : {len(journal)} ligne(s) traitée(s)")       # aucun nom affiché : journaux publics
        return 0
    from . import montage
    from .ecritures import empreinte_fichier
    video = Path(args.video)
    sortie = Path(args.sortie) if args.sortie else video.parent / f"{video.stem}_ouvertures"
    empreinte = empreinte_fichier(video, montage.infos_video(video))
    if args.enregistrer and not args.forcer and not a_analyser(banque, args.artiste, video.name, empreinte):
        print("Source inchangée, déjà analysée avec cette version : rien à refaire (--forcer pour relancer)")
        return 0
    charge = lambda f: json.loads(Path(f).read_text(encoding="utf-8")) if f else None  # noqa: E731
    r = candidats(video, charge(args.analyse), charge(args.ecritures), maximum=args.max)
    planche(video, r, sortie / "planche.jpg", dossier_apercus=sortie / "apercus")
    r.update(artiste=args.artiste, source=video.name, empreinte=empreinte, le=maintenant)
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "candidats.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.enregistrer:
        fusionner(banque, args.artiste, video.name, empreinte, r["candidats"], maintenant)
        ecrire(FICHIER, banque)
    n = {v: sum(1 for x in r["candidats"] if x["detection"]["verdict"] == v) for v in ("valide", "incertain")}
    print(f"Ouvertures candidates : {len(r['candidats'])} probable(s) ({n['valide']} visage(s) net(s), {n['incertain']} incertain(s)), "
          f"{len(r['rejetes'])} rejetée(s) — planche.jpg et candidats.json écrits")      # ni nom ni chemin : journaux publics
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
