"""Exploration PROGRESSIVE d'une bibliothèque de clips (02/01) — COUPÉE par défaut.

Le connecteur existant (outils/2424/bibliotheque/connecteur.js + musique/bibliotheque.py) prend les premières
vidéos « sans sous-titres » d'un onglet, dans l'ordre, et ne retient que les noms déjà téléchargés. Ce module ajoute
la DÉCISION qui manque, sans rien télécharger lui-même, sans réseau et sans écrire de fichier :
  - parcours diversifié et étalé : peu de vidéos par passage, un délai entre deux passages, tous les onglets à tour
    de rôle, des vidéos prises à des endroits différents de chaque onglet (pas les N premières) ;
  - plafond d'octets par campagne (jamais de téléchargement massif, jamais « tout télécharger ») ;
  - mémoire de chaque vidéo : vue → analysee → telechargee → utilisee, ou ecartee AVEC son motif ; rien n'est
    jamais redemandé ni oublié ;
  - aperçus et métadonnées d'abord (image d'aperçu, légende, nom, onglet) : une vidéo n'est proposée au
    téléchargement qu'après l'analyse de son aperçu ;
  - versions d'une même vidéo regroupées (avec / sans sous-titres, doublons de nom ou d'aperçu) et contrôle par
    empreinte visuelle que « avec » et « sans » montrent les mêmes images (hors bandes de texte) ;
  - version choisie selon l'usage : montage personnalisé → « sans » ; publication directe (stratégie
    « bibliotheque_native ») → « avec » seulement si le brief l'autorise explicitement ; référence de paroles →
    « avec » pour tous les comptes (lecture seule, jamais publiée par ce chemin).
Compatible avec musique/bibliotheque_native.py (branche « comptes ») : mêmes noms de stratégie, même clé de vidéo
(`onglet/nom` en minuscules), et `inventaire_natif()` rend les champs que `bibliotheque_native.decider` lit.

Réglage `exploration_bibliotheque` de config/reglages.json ; absent, mal formé ou `actif` autre que true = coupé :
le module répond alors « rien à faire » et le comportement d'aujourd'hui est inchangé.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta

MONTAGE, NATIVE = "montage_personnalise", "bibliotheque_native"      # mêmes valeurs que musique/fiches_comptes
USAGES = ("montage", "publication_directe", "reference_paroles")
ETATS = ("vue", "analysee", "telechargee", "utilisee")               # progression ; « ecartee » est à part
DEFAUT = {
    "actif": False,
    "analyses_par_passage": 8,          # aperçus regardés au plus par campagne et par passage
    "telechargements_par_passage": 2,   # vidéos téléchargées au plus par campagne et par passage
    "heures_entre_passages": 12,        # étalement dans le temps
    "octets_max_par_campagne": 400_000_000,
    "octets_estimes_par_video": 45_000_000,   # taille supposée tant qu'elle n'est pas connue
}


def reglage(cfg: dict | None) -> dict:
    r = (cfg or {}).get("exploration_bibliotheque")
    r = r if isinstance(r, dict) else {}
    out = {**DEFAUT, **{k: v for k, v in r.items() if k in DEFAUT}}
    out["actif"] = r.get("actif") is True
    for k, v in DEFAUT.items():
        if k != "actif" and (not isinstance(out[k], (int, float)) or isinstance(out[k], bool) or out[k] < 1):
            out[k] = v
    return out


# ---------------------------------------------------------------- versions et doublons
def cle_video(onglet: str, nom: str) -> str:
    """Même clé que bibliotheque_native.cle_video quand le contenu n'est pas encore connu."""
    return f"{onglet or ''}/{nom or ''}".lower()


def nom_de_base(nom: str) -> str:
    """Nom sans les marques de copie ni de version : « clip_012 (1).mp4 », « clip_012_sub.mp4 » → « clip_012 »."""
    n = re.sub(r"\.[a-z0-9]{2,4}$", "", (nom or "").lower().strip())
    n = re.sub(r"\s*\(\d+\)$|[ _-]*(copy|copie)$", "", n)
    n = re.sub(r"[ _-]*(sub|subs|subtitled|sous[ _-]?titres?|avec|sans|nosub|clean)$", "", n)
    return n.strip(" _-")


def regrouper(inventaire: list[dict]) -> list[dict]:
    """inventaire : [{onglet, nom, version: avec|sans, apercu_sha256?, octets?, legende?, position?}] →
    un groupe par vidéo : {cle, onglet, nom, versions: {avec: {...}, sans: {...}}, doublons: [clé…], position}.
    Même onglet + même nom de base = la même vidéo en deux versions. Un aperçu identique (au bit près) dans deux
    groupes différents = doublon : le second est rattaché au premier et ne sera jamais téléchargé deux fois."""
    groupes: dict[str, dict] = {}
    for i, v in enumerate(inventaire):
        version = v.get("version") if v.get("version") in ("avec", "sans") else "sans"
        k = cle_video(v.get("onglet"), nom_de_base(v.get("nom")))
        g = groupes.setdefault(k, {"cle": k, "onglet": v.get("onglet") or "", "nom": v.get("nom") or "", "versions": {},
                                   "doublons": [], "position": v.get("position", i)})
        if version in g["versions"]:
            g["doublons"].append(cle_video(v.get("onglet"), v.get("nom")))      # copie « (1) » de la même version
            continue
        g["versions"][version] = {x: v[x] for x in ("nom", "apercu_sha256", "octets", "legende") if v.get(x) is not None}
    out, par_apercu = [], {}
    for g in groupes.values():
        # un doublon se juge sur la version « sans » (image nue) ; à défaut sur « avec »
        ref = (g["versions"].get("sans") or g["versions"].get("avec") or {}).get("apercu_sha256")
        premier = par_apercu.get(ref) if ref else None
        if premier is not None:
            premier["doublons"].append(g["cle"])
            continue
        if ref:
            par_apercu[ref] = g
        out.append(g)
    return out


# ---------------------------------------------------------------- empreinte visuelle
def grille(image, colonnes: int = 9, lignes: int = 16):
    """Image (tableau H×L ou H×L×3) → luminosité moyenne par case, normalisée (robuste à la taille et à la compression)."""
    import numpy as np
    a = np.asarray(image, dtype="float32")
    if a.ndim == 3:
        a = a[..., :3].mean(axis=2)
    h, l = a.shape
    ys, xs = np.linspace(0, h, lignes + 1).astype(int), np.linspace(0, l, colonnes + 1).astype(int)
    return np.array([[a[ys[i]:ys[i + 1], xs[j]:xs[j + 1]].mean() for j in range(colonnes)] for i in range(lignes)])


def comparer_images(avec, sans, seuil: float = 12.0) -> dict:
    """Les deux versions montrent-elles la même image ? Le texte incrusté ne change que quelques bandes : on compare
    case par case et on tolère les lignes de cases occupées par l'écriture.
    → {memes_images, part_identique, lignes_differentes (sur 16, de haut en bas), ecart_median}."""
    import numpy as np
    a, b = grille(avec), grille(sans)
    d = np.abs(a - b)
    pareil = d <= seuil
    lignes_diff = [int(i) for i in range(d.shape[0]) if pareil[i].mean() < 0.6]
    hors_texte = [i for i in range(d.shape[0]) if i not in lignes_diff]
    part = float(pareil.mean())
    memes = len(lignes_diff) <= d.shape[0] // 2 and bool(hors_texte) and float(pareil[hors_texte].mean()) >= 0.9
    return {"memes_images": bool(memes), "part_identique": round(part, 3), "lignes_differentes": lignes_diff,
            "ecart_median": round(float(np.median(d)), 2)}


def comparer_versions(images_avec: list, images_sans: list) -> dict:
    """Plusieurs images prises aux MÊMES instants dans les deux versions (aperçu seul = une image).
    « identiques » seulement si toutes les paires concordent ; sinon « differentes » ; sans image : « non_verifie »."""
    paires = [comparer_images(a, b) for a, b in zip(images_avec, images_sans)]
    if not paires:
        return {"verdict": "non_verifie", "paires": 0}
    ok = sum(1 for p in paires if p["memes_images"])
    texte = sorted({i for p in paires for i in p["lignes_differentes"]})
    return {"verdict": "identiques" if ok == len(paires) else "differentes", "paires": len(paires), "concordantes": ok,
            "bandes_de_texte": texte, "part_identique_min": min(p["part_identique"] for p in paires)}


# ---------------------------------------------------------------- mémoire
def memoriser(memoire: dict, cid: str, groupes: list[dict], maintenant: str) -> dict:
    """Ajoute à la mémoire les vidéos vues dans l'inventaire (état « vue »). Ne rétrograde et n'efface jamais rien :
    une vidéo absente d'une lecture reste en mémoire (une lecture incomplète n'est pas une disparition)."""
    c = memoire.setdefault("campagnes", {}).setdefault(cid, {"videos": {}, "octets": 0, "passages": 0})
    neuves = 0
    for g in groupes:
        v = c["videos"].get(g["cle"])
        if v is None:
            v = c["videos"][g["cle"]] = {"etat": "vue", "vue_le": maintenant, "onglet": g["onglet"], "nom": g["nom"],
                                         "position": g.get("position", 0), "versions": {}, "doublons": []}
            neuves += 1
        for nom, infos in g["versions"].items():
            v["versions"].setdefault(nom, {}).update(infos)
        v["doublons"] = sorted(set(v["doublons"]) | set(g.get("doublons") or []))
    return {"vues": len(groupes), "nouvelles": neuves, "en_memoire": len(c["videos"])}


def marquer(memoire: dict, cid: str, cle: str, etat: str, maintenant: str, motif: str = "", **infos) -> dict:
    """Fait avancer une vidéo. « ecartee » exige un motif ; une vidéo utilisée ne redevient jamais disponible ;
    un état ne recule pas (analysee après telechargee = ignoré)."""
    v = memoire["campagnes"][cid]["videos"][cle]
    if etat == "ecartee":
        if not motif.strip():
            raise ValueError("une vidéo écartée garde toujours son motif")
        if v["etat"] != "utilisee":
            v.update({"etat": "ecartee", "motif": motif.strip(), "ecartee_le": maintenant})
    elif etat in ETATS:
        if v["etat"] != "ecartee" and ETATS.index(etat) > ETATS.index(v["etat"]):
            v.update({"etat": etat, etat + "_le": maintenant})
    else:
        raise ValueError(f"état inconnu : {etat}")
    for k, x in infos.items():
        if k == "versions":
            for nom, d in x.items():
                v["versions"].setdefault(nom, {}).update(d)
        else:
            v[k] = x
    return v


def octets_pris(memoire: dict, cid: str) -> int:
    c = (memoire.get("campagnes") or {}).get(cid) or {}
    return int(c.get("octets") or 0)


def noter_telechargement(memoire: dict, cid: str, cle: str, version: str, octets: int, maintenant: str, sha256: str = "") -> dict:
    """Après un téléchargement réussi : taille réelle comptée dans le plafond, version notée."""
    c = memoire["campagnes"][cid]
    c["octets"] = int(c.get("octets") or 0) + int(octets)
    return marquer(memoire, cid, cle, "telechargee", maintenant,
                   versions={version: {"octets": int(octets), "telecharge": True, **({"sha256": sha256} if sha256 else {})}})


# ---------------------------------------------------------------- choix de la version
def version_pour(usage: str, publication_directe: str = "inconnue") -> dict:
    """Quelle version prendre. `publication_directe` : « autorisee » / « interdite » / « inconnue »
    (bibliotheque_native.publication_directe). Inconnue n'est jamais supposée autorisée."""
    if usage == "reference_paroles":
        return {"version": "avec", "publiable": False, "motif": "référence de paroles non officielle, jamais publiée par ce chemin"}
    if usage == "publication_directe":
        if publication_directe == "autorisee":
            return {"version": "avec", "publiable": True, "motif": "brief : publication directe autorisée"}
        return {"version": "sans", "publiable": False, "repli": "montage",
                "motif": "publication directe " + ("interdite" if publication_directe == "interdite" else "non confirmée") + " par le brief"}
    return {"version": "sans", "publiable": False, "motif": "montage personnalisé : version sans texte"}


def usage_du_compte(strategie_principale: str) -> str:
    """Stratégie de la fiche du compte → usage : « bibliotheque_native » publie la version d'origine, sinon montage."""
    return "publication_directe" if strategie_principale == NATIVE else "montage"


# ---------------------------------------------------------------- parcours
def _rang(cle: str, passage: int) -> str:
    return hashlib.sha256(f"{passage}:{cle}".encode()).hexdigest()


def _diversifier(videos: list[tuple[str, dict]], n: int, passage: int) -> list[tuple[str, dict]]:
    """n vidéos réparties : onglets à tour de rôle (le moins exploré d'abord), et dans chaque onglet des positions
    éloignées les unes des autres (tranches de l'onglet, une vidéo par tranche). Déterministe pour un passage donné."""
    par_onglet: dict[str, list] = {}
    for k, v in videos:
        par_onglet.setdefault(v["onglet"], []).append((k, v))
    files = {}
    for o, lot in par_onglet.items():
        lot.sort(key=lambda kv: kv[1].get("position", 0))
        tranches = max(1, min(n, len(lot)))
        ordre = []
        for t in sorted(range(tranches), key=lambda t: _rang(f"{o}#{t}", passage)):
            morceau = lot[t * len(lot) // tranches:(t + 1) * len(lot) // tranches]
            morceau.sort(key=lambda kv: _rang(kv[0], passage))
            ordre.append(morceau)
        files[o] = [m.pop(0) for tour in range(max(len(m) for m in ordre)) for m in ordre if m]
    out = []
    onglets = sorted(files, key=lambda o: (_rang(o, passage)))
    while len(out) < n and any(files.values()):
        for o in onglets:
            if files[o] and len(out) < n:
                out.append(files[o].pop(0))
    return out


def planifier(cfg: dict | None, memoire: dict, cid: str, maintenant: datetime, usage: str = "montage",
              publication_directe: str = "inconnue", besoin: int | None = None) -> dict:
    """Que faire à CE passage pour cette campagne. Ne modifie rien, ne télécharge rien.
    → {actif, a_analyser: [clé…] (aperçus seulement), a_telecharger: [{cle, version, octets_prevus}], motif,
       prochain_passage, octets_restants}."""
    r = reglage(cfg)
    rien = {"actif": r["actif"], "a_analyser": [], "a_telecharger": [], "octets_restants": None, "prochain_passage": None}
    if not r["actif"]:
        return {**rien, "motif": "exploration coupée (réglage exploration_bibliotheque.actif)"}
    if usage not in USAGES:
        return {**rien, "motif": "usage inconnu"}
    c = (memoire.get("campagnes") or {}).get(cid)
    if not c or not c.get("videos"):
        return {**rien, "motif": "inventaire pas encore lu"}
    dernier = c.get("dernier_passage")
    if dernier:
        try:
            suivant = datetime.fromisoformat(str(dernier).replace("Z", "+00:00")) + timedelta(hours=r["heures_entre_passages"])
        except ValueError:
            return {**rien, "motif": "date du dernier passage illisible : on attend"}
        if maintenant < suivant:
            return {**rien, "motif": "passage trop récent", "prochain_passage": suivant.isoformat(timespec="seconds")}
    choix = version_pour(usage, publication_directe)
    version, passage = choix["version"], int(c.get("passages") or 0)
    restant = int(r["octets_max_par_campagne"]) - octets_pris(memoire, cid)
    videos = list(c["videos"].items())
    # 1. aperçus : les vidéos seulement « vues », réparties
    a_analyser = [k for k, _ in _diversifier([(k, v) for k, v in videos if v["etat"] == "vue"],
                                             int(r["analyses_par_passage"]), passage)]
    # 2. téléchargements : seulement des vidéos DÉJÀ analysées, qui ont la version voulue, jamais deux fois
    prets = [(k, v) for k, v in videos if v["etat"] == "analysee" and version in (v.get("versions") or {})
             and not (v["versions"][version] or {}).get("telecharge")]
    n = int(r["telechargements_par_passage"]) if besoin is None else max(0, min(int(besoin), int(r["telechargements_par_passage"])))
    a_telecharger, motif = [], "exploration en cours"
    for k, v in _diversifier(prets, len(prets), passage):
        if len(a_telecharger) >= n:
            break
        prevu = int((v["versions"][version] or {}).get("octets") or r["octets_estimes_par_video"])
        if prevu > restant:
            motif = "plafond d'octets de la campagne atteint"
            continue
        a_telecharger.append({"cle": k, "version": version, "octets_prevus": prevu})
        restant -= prevu
    if not a_analyser and not prets:
        motif = "bibliothèque entièrement explorée" if all(v["etat"] != "vue" for _, v in videos) else motif
    return {"actif": True, "a_analyser": a_analyser, "a_telecharger": a_telecharger, "motif": motif, "version": version,
            "choix_version": choix, "octets_restants": max(0, restant), "prochain_passage": None}


def cloturer_passage(memoire: dict, cid: str, maintenant: str) -> None:
    """À appeler une fois le passage fait (analyses et téléchargements notés) : c'est ce qui étale les passages."""
    c = memoire["campagnes"][cid]
    c["dernier_passage"] = maintenant
    c["passages"] = int(c.get("passages") or 0) + 1


def bilan(memoire: dict, cid: str) -> dict:
    c = (memoire.get("campagnes") or {}).get(cid) or {}
    etats: dict[str, int] = {}
    motifs: dict[str, int] = {}
    for v in (c.get("videos") or {}).values():
        etats[v["etat"]] = etats.get(v["etat"], 0) + 1
        if v["etat"] == "ecartee":
            motifs[v.get("motif", "")] = motifs.get(v.get("motif", ""), 0) + 1
    return {"videos": sum(etats.values()), "etats": etats, "motifs_d_ecart": motifs, "octets": int(c.get("octets") or 0),
            "passages": int(c.get("passages") or 0)}


# ---------------------------------------------------------------- pont avec la stratégie « bibliothèque native »
def inventaire_natif(memoire: dict, cid: str) -> list[dict]:
    """Inventaire au format lu par bibliotheque_native.decider : une entrée par vidéo ayant une version « avec »,
    non écartée. Les champs inconnus restent absents (jamais devinés)."""
    out = []
    for k, v in ((memoire.get("campagnes") or {}).get(cid) or {}).get("videos", {}).items():
        a = (v.get("versions") or {}).get("avec")
        if a is None or v["etat"] == "ecartee":
            continue
        e = {"onglet": v["onglet"], "nom": a.get("nom") or v["nom"], "version": "avec", "telecharge": bool(a.get("telecharge"))}
        for champ in ("sha256", "largeur", "hauteur", "duree", "audio"):
            if a.get(champ) is not None:
                e[champ] = a[champ]
        for champ in ("texte", "morceau", "passage", "sous_titres"):
            if v.get(champ) is not None:
                e[champ] = v[champ]
        out.append(e)
    return out
