"""Visuels AUTORISÉS pour les modes `son` et `lifestyle` (droits d'auteur) :

- `banque`       : les banques (Releases `banque-…`, voir banque.py) : générale (tous les artistes),
                   `banque-<cle>` (anciennes vidéos de l'artiste), `banque-reacts` (reacts sur CET artiste) ;
- `clip_artiste` : le clip officiel du MÊME artiste que le son (fichier dans `entrees`, son nom
                   doit commencer par la clé de l'artiste, ex. `ninho_jefe_clip.mp4`) ;
- `pexels`       : vidéos libres de droits Pexels (API gratuite, secret PEXELS_API_KEY).
Jamais d'images du clip d'un autre artiste, jamais d'autre musique (le son des plans est coupé).
"""
from __future__ import annotations

import os
import random
from pathlib import Path

import requests

from . import banque as bq
from .commun import TRAVAIL, ecrire, lire
from .qualite import QUALITE_DEFAUT, palier

PEXELS = "https://api.pexels.com/videos/search"
MOTS_PEXELS = ["city night", "luxury car", "street", "neon lights", "highway night", "skyline", "rain city",
               "money", "sports car", "urban"]


class VisuelsRefuses(RuntimeError):
    pass


# Paroles → ambiances (demande du 07/12 : « mettre des vidéos qui vont avec les paroles et le contexte »).
# Un mot des paroles chanté pendant un plan donne un bonus aux vidéos dont le nom contient un de ces tags.
# Réglage `themes_paroles` (config) pour en ajouter : {"mot1|mot2": ["tag1", "tag2"]}.
THEMES = {
    "kiff|kiffe|kiffer|kiffes|kiffeuse|plaisir|vacances|detente|chill|tranquille|douceur|bien": [
        "hotel", "chambre", "piscine", "yacht", "yaucht", "villa", "couple", "riviera"],
    "argent|billet|billets|oseille|biff|euros|thune|liasse|riche|money|cash|sous": [
        "argent", "montre", "villa", "jetprive", "jet"],
    "voiture|gamos|bolide|rouler|roule|caisse|vitesse|moteur|volant|bmw|mercedes|ferrari|porsche": [
        "voiture", "ferrari", "rs3", "puissante", "course"],
    "mer|plage|bateau|yacht|soleil|ocean|vague|vagues|ile|bronzer": [
        "yacht", "yaucht", "jetski", "paysage", "piscine", "riviera", "mere"],
    "manger|resto|restaurant|diner|caviar|champagne|table|bouteille|verre": [
        "restaurant", "restuurant", "luxieux", "caviar", "illimune"],
    "luxe|marque|gucci|prada|vuitton|dior|montre|rolex|bijoux|diamant|diamants|chaine": [
        "montre", "argent", "villa", "yacht", "yaucht", "luxe", "luxieux"],
    "avion|jet|voyage|voyager|monde|pays|partir|loin|ciel": [
        "jet", "jetprive", "helicoptere", "suisse", "montagne"],
    "nuit|soiree|lumiere|lumieres|ville": ["restaurant", "illimune", "voiture", "noir"],
    "femme|meuf|cherie|bebe|baby|elle|amour|gow|go": ["couple", "femme", "piscine", "yacht"],
}


def _sans_accents(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def tags_des_paroles(paroles: list[dict], a: float, b: float, themes: dict | None = None) -> set[str]:
    """Tags d'ambiance suggérés par les mots chantés entre a et b (secondes, relatif au passage, ±0,8 s)."""
    import re
    table = dict(THEMES)
    table.update(themes or {})
    mots = set()
    for w in paroles or []:
        t = float(w.get("debut", 0))
        if a - 0.8 <= t <= b + 0.8:
            mots |= set(re.findall(r"[a-z0-9]+", _sans_accents(w.get("mot", ""))))
    tags = set()
    for cles, ts in table.items():
        if mots & set(cles.split("|")):
            tags |= {x.lower() for x in ts}
    return tags


def verifier_clip_artiste(nom_fichier: str, cle_artiste: str) -> None:
    """Le clip doit être celui du même artiste : son nom de fichier commence par la clé de l'artiste."""
    base = Path(nom_fichier).name.lower()
    cle = (cle_artiste or "").lower()
    if not cle or not (base.startswith(cle + "_") or base.startswith(cle + "-") or base.startswith(cle + ".")):
        raise VisuelsRefuses(
            f"« {nom_fichier} » : pour utiliser un clip comme visuel, son nom doit commencer par la clé de "
            f"l'artiste du son (« {cle}_… »). Les images du clip d'un autre artiste sont interdites.")


def slug(nom: str) -> str:
    import unicodedata
    n = unicodedata.normalize("NFKD", (nom or "").lower())
    return "".join(ch for ch in n if ch.isalnum())


def noms_invites(texte: str) -> list[str]:
    """« LECRIME FT NIAKS - DAY-DATE » → ["niaks"] : artistes cités après ft / feat / featuring / avec / x / &."""
    import re
    t = (texte or "").split(" - ")[0]
    m = re.split(r"(?i)\b(?:ft|feat|featuring|avec)\b\.?|\s[x&]\s", t)
    out = []
    for part in m[1:]:
        for nom in re.split(r"(?i)\s*(?:,|&|\bx\b|\bet\b|\bft\b|\bfeat\b)\s*", part):
            if slug(nom):
                out.append(slug(nom))
    return out


def invites_du_son(cle_artiste: str, titre: str, campagnes: dict | None = None) -> list[str]:
    """Artistes invités (featuring) d'un son, d'après son titre et le titre de sa campagne. Leurs vidéos
    (banque-<invité> : vidéos TikTok / Instagram déposées par le propriétaire) peuvent être collées avec celles
    de l'artiste principal (demande du 27/12). Seulement des banques qui existent."""
    if campagnes is None:
        from .commun import DATA, lire
        campagnes = (lire(DATA / "campagnes.json", {}) or {}).get("campagnes") or {}
    t, cle = slug(titre), slug(cle_artiste)
    textes = [titre or ""]
    for c in campagnes.values():
        ti = str(c.get("titre") or "")
        if t and t in slug(ti) and cle and cle in slug(ti):
            textes.append(ti)
    banques = set(bq.lire_index())
    return sorted({n for x in textes for n in noms_invites(x)
                   if n != cle and bq.banque_artiste(n) in banques})


def plans_banque(cle_artiste: str, sources: list[str], tags: list[str] | None = None,
                 invites: list[str] | None = None, titre: str = "") -> list[dict]:
    """Plans autorisés pour CET artiste.

    sources : parmi "artiste" (banque-<cle>), "generale" (banque-generale), "reacts" (banque-reacts,
    uniquement les reacts sur le son de cet artiste).
    """
    index = bq.lire_index()
    cle = (cle_artiste or "").lower()
    plans = []
    # 28/12 (audit Gims) : un fichier qui montre un artiste étranger AU MORCEAU est exclu (clip d'un autre feat…)
    from . import artistes_sources as asrc
    permis, morceaux, clips, ann = asrc.contexte(cle, titre, invites) if titre else (set(), {}, [], {})
    for banque, fichiers in index.items():
        t = bq.type_banque(banque)
        autorisees = {bq.banque_artiste(cle)} | {bq.banque_artiste(x) for x in (invites or [])}
        if t == "artiste" and ("artiste" not in sources or banque not in autorisees):
            continue
        if t == "generale" and "generale" not in sources:
            continue
        if t == "reacts" and "reacts" not in sources:
            continue
        for nom, f in fichiers.items():
            parent = f.get("source") or nom
            if titre and t == "artiste" and (ann.get(parent) or {}).get("passages"):
                # 28/12 : fichier annoté passage par passage dans Clipping Studio → ses SEULS passages permis
                if nom != parent:
                    continue
                prof = asrc.profil_fichier(nom, cle, clips, morceaux, ann)
                for a, b in asrc.passages_permis(prof, permis):
                    if b - a >= 1.5:
                        plans.append(dict(f, nom=f"{nom}#{a:.2f}-{b:.2f}", source=nom, debut=round(a, 2),
                                          fin=round(b, 2), duree=round(b - a, 2), decoupee=False, banque=banque,
                                          origine=t, annote=True))
                continue
            if f.get("duree", 0) < 1.5 or f.get("decoupee"):  # vidéo longue : on prend ses plans, pas le tout
                continue
            if f.get("doublon_de"):
                continue
            orig = str(f.get("reference") or "").removeprefix("release:").split("/")[0]
            if orig and orig != banque and orig in index and (
                    ("artiste" in sources and orig in autorisees) or ("generale" in sources and bq.type_banque(orig) == "generale")):
                continue        # entrée rattachée à un fichier d'une banque DÉJÀ lue pour ce montage : pas deux fois le même
            if f.get("a_valider_droits") and not f.get("droits_valides"):
                continue        # 28/12 : extrait de série (Snowfall, MobLand…) jamais choisi seul avant validation
            if t == "reacts" and f.get("artiste") != cle:  # jamais le react d'un autre artiste
                continue
            if tags and not set(x.lower() for x in tags) & set(f.get("tags", []) + f.get("tags_auto", [])):
                continue
            if titre and t == "artiste" and asrc.exclu(asrc.profil_fichier(f.get("source") or nom, cle, clips,
                                                                             morceaux, ann), permis):
                continue
            p = dict(f, nom=nom, banque=banque, origine=t)
            if t == "reacts" and f.get("streamer"):
                p["credit"] = f"react @{f['streamer']}"
            plans.append(p)
    return _sans_ecritures(plans, index)


def _sans_ecritures(plans: list[dict], index: dict) -> list[dict]:
    """01/01 : passages portant déjà du texte (titre, sous-titres, paroles incrustées…) retirés des plans, d'après l'analyse
    gardée dans la fiche de chaque ressource. Réglage `ecritures.actif` coupé (défaut) ou ressource sans analyse : inchangé."""
    from . import ecritures
    from .commun import DATA, reglages
    regl = ecritures.reglage(reglages())
    if not regl["actif"]:
        return plans
    return ecritures.appliquer(plans, index, lire(DATA / "medias.json", {}), regl)


def plans_pexels(mots: list[str] | None, combien: int = 12, log=print) -> list[dict]:
    """Télécharge des vidéos verticales libres de droits depuis Pexels (gratuit, clé requise)."""
    cle = os.environ.get("PEXELS_API_KEY", "").strip()
    if not cle:
        raise VisuelsRefuses("clé Pexels absente : ajoute le secret GitHub PEXELS_API_KEY (gratuit sur pexels.com/api)")
    dossier = TRAVAIL / "pexels"
    dossier.mkdir(parents=True, exist_ok=True)
    cache = lire(dossier / "index.json", {})
    rng = random.Random(" ".join(mots or []))
    requetes = list(mots or MOTS_PEXELS)
    rng.shuffle(requetes)
    plans: list[dict] = []
    for q in requetes:
        if len(plans) >= combien:
            break
        r = requests.get(PEXELS, params={"query": q, "orientation": "portrait", "size": "medium", "per_page": 6},
                         headers={"Authorization": cle}, timeout=30)
        if r.status_code != 200:
            log(f"   Pexels « {q} » : erreur {r.status_code}", "alerte")
            continue
        for v in r.json().get("videos", []):
            if len(plans) >= combien:
                break
            fichiers = sorted([f for f in v.get("video_files", []) if f.get("height") and f.get("file_type") == "video/mp4"],
                              key=lambda f: abs(f["height"] - 1920))
            if not fichiers:
                continue
            nom = f"pexels_{v['id']}.mp4"
            chemin = dossier / nom
            if not chemin.exists():
                with requests.get(fichiers[0]["link"], stream=True, timeout=120) as dl:
                    dl.raise_for_status()
                    with open(chemin, "wb") as out:
                        for bloc in dl.iter_content(1 << 20):
                            out.write(bloc)
            fiche = cache.get(nom) or bq.analyser(chemin)
            fiche.update(tags=q.split(), credit=f"Pexels — {v.get('user', {}).get('name', '')}", url=v.get("url"))
            cache[nom] = fiche
            plans.append(dict(fiche, nom=nom, chemin=str(chemin), origine="pexels"))
    ecrire(dossier / "index.json", cache)
    if not plans:
        raise VisuelsRefuses("aucune vidéo Pexels trouvée")
    return plans


def plans_clip(chemin: Path) -> list[dict]:
    fiche = bq.analyser(chemin)
    return [dict(fiche, nom=chemin.name, chemin=str(chemin), origine="clip_artiste")]


def filtrer_qualite(plans: list[dict], minimum: int, log=print, regles: dict | None = None) -> list[dict]:
    """Qualité des extraits. Avec `regles` (réglage `qualite_lifestyle`, 25/12) : on ne rejette plus une vidéo pour
    sa seule résolution — 4K/1080p en priorité, 720p normal, 480–719p si l'image est nette (variance du laplacien),
    sous 480p seulement après validation manuelle. Sans `regles` : ancien seuil strict (`minimum` px)."""
    if regles is not None:
        for p in plans:
            p["palier"] = palier(p, regles)
        bons = [p for p in plans if p["palier"] != "refuse"]
        reduits = sum(1 for p in bons if p["palier"] in ("reduit", "manuel"))
        if reduits:
            log(f"   {reduits} vidéo(s) en définition réduite acceptée(s) (images nettes) : extraits courts, "
                "débruitage et netteté appliqués", "info")
    elif not minimum:
        return plans
    else:
        bons = [p for p in plans if min(p.get("largeur", 0), p.get("hauteur", 0)) >= minimum or p.get("origine") == "demo"]
    ecartes = [p["nom"] for p in plans if p not in bons]
    if ecartes:
        log(f"   {len(ecartes)} vidéo(s) écartée(s) car en trop basse qualité : "
            + ", ".join(ecartes[:6]) + ("…" if len(ecartes) > 6 else ""), "alerte")
    if not bons:
        raise VisuelsRefuses("aucune vidéo en qualité suffisante : envoie des vidéos en HD "
                             "(fichiers d'origine par WeTransfer, pas par WhatsApp)")
    return bons


def suffisants(plans: list[dict], duree: float) -> bool:
    """Assez de matière pour une vidéo de `duree` s, coupes strictes comprises (31/12, Red Flag : 1 seul plan « pluie »)."""
    return len({p["nom"] for p in plans}) >= max(6, duree / 4) and sum(p.get("duree", 0) for p in plans) >= 2 * duree


def chemin_plan(p: dict) -> Path:
    if p.get("chemin"):
        return Path(p["chemin"])
    return bq.chemin_local(p["banque"], p.get("source") or p["nom"])  # plan découpé : fichier d'origine


FAVORIS: list = []  # mis à jour par run.py depuis `lifestyle_favoris`


def moment_voulu(p: dict, voulus: set, d: float, pris: list) -> float | None:
    """Départ (s) pour que le plan de durée d soit centré sur un instant qui montre une ambiance voulue
    (index `moments` d'OpenCLIP), sans reprendre un moment déjà utilisé ; None s'il n'y en a pas."""
    from . import variantes
    for t, tags in p.get("moments") or []:
        if not voulus & set(tags):
            continue
        dep = min(max(t - d / 2, 0.0), max(p["duree"] - d, 0.0))
        if not variantes.chevauche(pris, dep, d):
            return round(dep, 2)
    return None


def choisir_plans(plans: list[dict], coupes: list[tuple[float, float, float]], graine: str,
                  paroles: list[dict] | None = None, themes: dict | None = None,
                  recents: dict | None = None, ouvertures_interdites: dict | None = None,
                  intro_artiste: bool = False, reservees: dict | None = None) -> list[dict]:
    """Associe un plan à chaque segment (debut, fin, energie du segment).
    - ouvertures_interdites (23/12, règle 10) : vidéos sources déjà utilisées en OUVERTURE pour ce son → jamais
      au 1er segment (la 1re image sert de miniature) ;
    - jamais deux fois le même moment d'une même vidéo source dans une vidéo (fenêtres qui ne se chevauchent pas) ;

    - énergie forte → plans qui bougent ; énergie faible → plans calmes ;
    - couleurs : on garde l'ambiance du premier plan choisi (couleur dominante / luminosité proches) ;
    - jamais deux fois de suite le même plan ; dans un même plan long, on prend des moments différents ;
    - paroles : les vidéos qui collent aux mots chantés pendant le plan passent devant (THEMES) ;
    - recents : vidéos déjà utilisées dans les dernières vidéos (nom → nb) → reculent, pour varier à chaque fois.
    """
    if not plans:
        raise VisuelsRefuses("aucun plan disponible")
    if intro_artiste:      # composition E (31/12) : l'artiste ouvre la vidéo (~4 s), puis lifestyle seulement
        n = next((k for k, x in enumerate(coupes) if x[0] >= 4), len(coupes))
        try:
            debut = _placer([p for p in plans if p.get("origine") == "artiste"], coupes[:n], graine, paroles, themes,
                            recents, ouvertures_interdites, False, reservees)
            return debut + (choisir_plans([p for p in plans if p.get("origine") != "artiste"], coupes[n:], graine,
                                          paroles, themes, recents, reservees=reservees) if coupes[n:] else [])
        except VisuelsRefuses:
            pass           # pas assez de matière pour cette composition : alternance habituelle
    try:
        return _placer(plans, coupes, graine, paroles, themes, recents, ouvertures_interdites, False, reservees)
    except VisuelsRefuses:
        # Deuxième essai borné : remplir depuis le début et réserver les sources longues.
        return _placer(plans, coupes, graine, paroles, themes, recents, ouvertures_interdites, True, reservees)


def _placer(plans, coupes, graine, paroles, themes, recents, ouvertures_interdites, compact, reservees=None):
    rng = random.Random(graine)
    sources = {p.get("origine") for p in plans}
    from . import variantes
    # `reservees` (31/12) : moments déjà pris par l'AUTRE compte pour ce morceau, interdits ici
    choix, utilises, ref, fenetres = [], {}, None, {k: list(v) for k, v in (reservees or {}).items()}
    for p in plans:                 # 01/01 : passages où la source porte déjà du texte (musique/ecritures.py), jamais choisis
        if p.get("ecritures_exclues"):
            fenetres.setdefault(p["nom"], []).extend(p["ecritures_exclues"])
    interdites = ouvertures_interdites or {}
    for (a, b, energie) in coupes:
        d = b - a
        voulus = tags_des_paroles(paroles, a, b, themes) if paroles else set()
        d = round(d, 3)
        possibles = [p for p in plans if (choix or p["nom"] not in interdites)
                     and variantes.depart_libre(p["duree"], d, fenetres.get(p["nom"], []), 0) is not None]
        if not possibles:
            motif = "ouverture inédite indisponible" if not choix else "aucun extrait libre assez long"
            raise VisuelsRefuses(f"{motif} au segment {len(choix) + 1} ({d:.3f} s)")

        def note(p):
            s = 1 - abs(p.get("mouvement", 0.5) - energie)
            # 4K / 1080p d'abord ; une vidéo en définition réduite sert de préférence aux extraits COURTS
            s += {"hd": 0.6, "normal": 0.3}.get(p.get("palier"), 0.0)
            if p.get("palier") in ("reduit", "manuel") and d > 2.0:
                s -= 0.5
            if ref is not None:
                s += 0.6 * bq.proximite_couleurs(ref, p)
            # DIVERSITÉ (demande du 09/12) : une vidéo différente à chaque extrait tant qu'il en reste,
            # et celles des dernières vidéos passent derrière toutes les autres
            if p.get("regulier"):
                # 31/12 : l'artiste a souvent UN long clip, donc un seul nom : on compte ses passages de 8 s, pas le
                # fichier, et il revient au moins un plan sur trois (toutes les compositions contiennent l'artiste)
                s -= 4.0 * (utilises.get(p["nom"], 0) // max(1, int(p["duree"] / 8)))
                if choix and choix[-1]["plan"].get("regulier"):
                    s -= 100.0        # jamais deux plans de l'artiste de suite tant qu'il reste d'autres images
                if len(choix) >= 2 and not any(x["origine"] == p["origine"] for x in choix[-2:]):
                    s += 6.0
            else:
                s -= 4.0 * utilises.get(p["nom"], 0)
                s -= 3.0 * (recents or {}).get(p["nom"], 0)
            if p.get("vedette"):
                s += 2.5  # série réservée à cette vidéo : ses extraits sont réellement mis en avant
            if p.get("ambiance_voulue"):
                s += 1.2  # ambiance demandée, quand la banque a été élargie faute de plans
            if any(f in p["nom"].lower() for f in FAVORIS):
                s += 1.0  # ambiances préférées du propriétaire (réglage `lifestyle_favoris`)
            if choix and choix[-1]["nom"] == p["nom"] and len(plans) > 1:
                s -= 5
            if p.get("orientation") == "vertical":
                s += 0.2  # pas de perte en recadrant
            if voulus and voulus & set(p.get("tags", [])):
                s += 2.0  # colle aux paroles : passe devant les critères de mouvement / couleur
            elif voulus and voulus & set(p.get("tags_auto", [])):
                s += 1.8  # ÉTAPE 5 : la vidéo MONTRE ce que disent les paroles (vu par OpenCLIP), même sans le nom
            # mélange : on alterne les sources (ex. lifestyle ↔ clip de l'artiste) quand il y en a plusieurs
            if choix and len(sources) > 1:
                s += 0.8 if p.get("origine") != choix[-1]["origine"] else 0.0
            return s + rng.random() * 0.3
        if compact:
            p = min(possibles, key=lambda x: (x["duree"], -note(x)))
        else:
            p = max(possibles, key=note)
        ref = ref or p
        n = utilises.get(p["nom"], 0)
        marge = max(p["duree"] - d, 0)
        # moments différents du même plan : on avance dans la vidéo à chaque réutilisation
        depart = (marge * ((n * 0.37 + rng.random() * (1.0 if p.get("regulier") else 0.2)) % 1.0)) if marge > 0 else 0.0
        # ÉTAPE 5 : on se place sur le MOMENT de la vidéo qui montre ce que disent les paroles (s'il est libre)
        cible = moment_voulu(p, voulus, d, fenetres.get(p["nom"], [])) if voulus else None
        depart = cible if cible is not None else depart
        libre = variantes.depart_libre(p["duree"], d, fenetres.get(p["nom"], []), depart)
        if compact:
            libre = variantes.depart_libre(p["duree"], d, fenetres.get(p["nom"], []), 0)
        if libre is None:
            raise VisuelsRefuses("aucun départ libre")
        depart = libre
        fenetres.setdefault(p["nom"], []).append((depart, depart + d))
        utilises[p["nom"]] = n + 1
        choix.append({"nom": p["nom"], "plan": p, "depart": round(depart, 2), "duree": round(d, 3),
                      "origine": p["origine"]})
        if p.get("ecritures_cadres"):      # texte au bord de l'image : cadrage un peu resserré, validé à l'analyse
            from . import ecritures
            cadre = ecritures.cadre_du_moment(p, depart, d)
            if cadre:
                choix[-1]["cadre"] = cadre
    return choix
