"""Paroles mot par mot pour les sous-titres karaoké.

Trois sources, de la plus fiable à la moins fiable :
1. un fichier de paroles fourni (.lrc avec horaires par ligne, ou .txt) → ALIGNÉ sur l'audio :
   on reconnaît les mots avec Whisper puis on cale le texte fourni dessus (alignement de séquences,
   gratuit, sans modèle en plus) ; les mots non reconnus sont placés entre leurs voisins ;
2. Whisper (faster-whisper, modèle `medium` par défaut pour la musique) sur la VOIX SEULE
   si Demucs est activé (réglage `separer_voix`, plus lent) ;
3. Whisper directement sur le morceau.
Les rappeurs mélangent français, anglais et darija : langue détectée automatiquement.
"""
from __future__ import annotations

import difflib
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

from . import montage


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"[^\w]", "", t)


# ---------------------------------------------------------------- séparation de la voix (option)
def separer_voix(audio: Path, dossier: Path) -> Path | None:
    """Voix seule avec Demucs (htdemucs, processeur). Retourne None si Demucs n'est pas installé."""
    try:
        import demucs  # noqa: F401
    except ImportError:
        return None
    dossier.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([sys.executable, "-m", "demucs", "--two-stems", "vocals", "-n", "htdemucs", "-d", "cpu",
                        "-o", str(dossier), str(audio)], capture_output=True, text=True)
    if r.returncode != 0:
        return None
    trouves = list(dossier.rglob("vocals.wav"))
    return trouves[0] if trouves else None


# ---------------------------------------------------------------- fichiers de paroles
def lire_paroles(chemin: Path) -> list[dict]:
    """Lignes {debut (s ou None), texte}. Accepte .lrc ([mm:ss.xx] texte) et .txt (une ligne par vers)."""
    lignes = []
    for brut in chemin.read_text(encoding="utf-8", errors="ignore").splitlines():
        brut = brut.strip()
        if not brut or re.match(r"^\[(ar|ti|al|by|offset|length|re|ve):", brut, re.I):
            continue
        temps = re.findall(r"\[(\d+):(\d+(?:[.,]\d+)?)\]", brut)
        texte = re.sub(r"\[[^\]]*\]", "", brut)
        texte = re.sub(r"\([^)]*\)", " ", texte)  # back-up / ad-libs entre parenthèses : pas affichés
        texte = re.sub(r"\s+", " ", texte).strip()
        if not texte:
            continue
        if temps:
            for mm, ss in temps:
                lignes.append({"debut": int(mm) * 60 + float(ss.replace(",", ".")), "texte": texte})
        else:
            lignes.append({"debut": None, "texte": texte})
    lignes.sort(key=lambda x: (x["debut"] is None, x["debut"] or 0))
    return lignes


def aligner(lignes: list[dict], reconnus: list[dict], duree: float, decalage: float = 0.0) -> list[dict]:
    """Cale les mots des paroles fournies sur les mots reconnus par Whisper.

    lignes   : paroles fournies (horaires .lrc relatifs au MORCEAU entier)
    reconnus : mots Whisper horodatés (relatifs au PASSAGE)
    decalage : début du passage dans le morceau (pour ramener les horaires .lrc au passage)
    """
    fournis = []
    for k, li in enumerate(lignes):
        fin_ligne = lignes[k + 1]["debut"] if k + 1 < len(lignes) and lignes[k + 1]["debut"] is not None else None
        for j, m in enumerate(li["texte"].split()):
            fournis.append({"mot": m, "phrase": j == 0, "ligne_debut": li["debut"], "ligne_fin": fin_ligne,
                            "rang": j, "nb": len(li["texte"].split())})
    # .lrc : on ne garde que les lignes du passage (avec 2 s de marge)
    if any(f["ligne_debut"] is not None for f in fournis):
        fournis = [f for f in fournis if f["ligne_debut"] is None
                   or (decalage - 2 <= f["ligne_debut"] <= decalage + duree + 2)]
    a = [_norm(f["mot"]) for f in fournis]
    b = [_norm(w["mot"]) for w in reconnus]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for bloc in sm.get_matching_blocks():
        for k in range(bloc.size):
            f, w = fournis[bloc.a + k], reconnus[bloc.b + k]
            f["debut"], f["fin"], f["entendu"] = w["debut"], w["fin"], True
    # 1) mots non reconnus ENTRE deux mots reconnus : répartis entre leurs voisins
    connus = [i for i, f in enumerate(fournis) if "debut" in f]
    for i, f in enumerate(fournis):
        if "debut" in f:
            continue
        avant = max([k for k in connus if k < i], default=None)
        apres = min([k for k in connus if k > i], default=None)
        if avant is None or apres is None:
            continue  # avant le premier / après le dernier mot reconnu : hors du passage
        t0, t1 = fournis[avant]["fin"], fournis[apres]["debut"]
        pas = max(t1 - t0, 0.05) / (apres - avant)
        f["debut"] = t0 + (i - avant - 0.5) * pas
        f["fin"] = f["debut"] + pas * 0.9
    # 2) les autres : horaire de leur ligne .lrc si on le connaît
    for f in fournis:
        if "debut" not in f and f["ligne_debut"] is not None:
            fin_l = (f["ligne_fin"] if f["ligne_fin"] is not None else f["ligne_debut"] + 3.0)
            pas = (fin_l - f["ligne_debut"]) / max(f["nb"], 1)
            f["debut"] = f["ligne_debut"] - decalage + f["rang"] * pas
            f["fin"] = f["debut"] + pas * 0.9
    if not any("debut" in f for f in fournis):
        return []
    sortie = [{"debut": round(f["debut"], 2), "fin": round(f["fin"], 2), "mot": f["mot"], "phrase": f["phrase"],
               "entendu": bool(f.get("entendu"))}
              for f in fournis if "debut" in f and -0.2 <= f["debut"] < duree - 0.2]
    sortie.sort(key=lambda x: x["debut"])
    return sortie


# ---------------------------------------------------------------- paroles trouvées sur internet (gratuit)
def chercher_en_ligne(artiste: str, titre: str, dossier: Path, log=print) -> Path | None:
    """Son déjà sorti : cherche les paroles sur LRCLIB (base libre et gratuite, souvent avec les horaires
    ligne par ligne), puis lyrics.ovh. Retourne un fichier .lrc / .txt, ou None."""
    import requests
    if not (artiste and titre):
        return None
    dossier.mkdir(parents=True, exist_ok=True)
    try:
        r = requests.get("https://lrclib.net/api/search", params={"artist_name": artiste, "track_name": titre},
                         headers={"User-Agent": "clipping-musique (logiciel libre)"}, timeout=20)
        res = r.json() if r.ok else []
        res = sorted(res, key=lambda x: (not x.get("syncedLyrics"), not x.get("plainLyrics")))
        if res and (res[0].get("syncedLyrics") or res[0].get("plainLyrics")):
            synchro = bool(res[0].get("syncedLyrics"))
            f = dossier / ("paroles_lrclib" + (".lrc" if synchro else ".txt"))
            f.write_text(res[0].get("syncedLyrics") or res[0]["plainLyrics"], encoding="utf-8")
            log(f"   paroles trouvées sur LRCLIB ({'avec horaires' if synchro else 'texte seul'}) : "
                f"« {res[0].get('trackName')} » — {res[0].get('artistName')}")
            return f
    except Exception as e:
        log(f"   LRCLIB indisponible ({e})", "alerte")
    try:
        r = requests.get(f"https://api.lyrics.ovh/v1/{artiste}/{titre}", timeout=20)
        if r.ok and r.json().get("lyrics"):
            f = dossier / "paroles_lyricsovh.txt"
            f.write_text(r.json()["lyrics"], encoding="utf-8")
            log("   paroles trouvées sur lyrics.ovh (texte seul)")
            return f
    except Exception:
        pass
    log("   paroles introuvables en ligne (son pas encore sorti ?) : reconnaissance automatique")
    return None


def taux_accord(alignes: list[dict], reconnus: list[dict]) -> float:
    """Double vérification : part des mots reconnus par Whisper qu'on retrouve dans les paroles calées."""
    if not reconnus:
        return 0.0
    a = [_norm(w["mot"]) for w in alignes]
    b = [_norm(w["mot"]) for w in reconnus]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sum(x.size for x in sm.get_matching_blocks()) / max(len(b), 1)


def corriger(mots: list[dict], corrections: dict) -> list[dict]:
    """Corrections notées une fois pour toutes (réglage `corrections`, général et par artiste), mot ou PHRASE :
    {"quatre pompes": "quatre pots", "en barraque de refrement qu'a la pelle": "on barra trop de refré manque à l'appel"}.
    Une phrase remplacée garde ses horaires : les nouveaux mots se répartissent sur la durée des anciens."""
    if not corrections:
        return mots
    mots = list(mots)
    # comparaison sur le texte « collé » (sans espaces ni ponctuation) : marche même si la reconnaissance a
    # découpé les mots autrement (« qu' à » / « qu'à », « refré ment »…)
    for avant, apres in sorted(corrections.items(), key=lambda kv: -len(kv[0])):
        cle = "".join(_norm(x) for x in avant.split())
        nouveaux = apres.split()
        if not cle or not nouveaux:
            continue
        i = 0
        while i < len(mots):
            texte, j = "", i
            while j < len(mots) and len(texte) < len(cle):
                texte += _norm(mots[j]["mot"])
                j += 1
            if texte == cle and _norm(mots[i]["mot"]):
                t0, t1 = mots[i]["debut"], mots[j - 1]["fin"]
                pas = (t1 - t0) / len(nouveaux)
                remplace = [{"debut": round(t0 + k * pas, 3), "fin": round(t0 + (k + 1) * pas, 3), "mot": m, "proba": 1.0,
                             "corrige": True, "phrase": mots[i].get("phrase", False) if k == 0 else False} for k, m in enumerate(nouveaux)]
                mots[i:j] = remplace
                i += len(remplace)
            else:
                i += 1
    return mots


def paroles_passage(audio_passage: Path, dossier: Path, cfg: dict, fichier_paroles: Path | None,
                    debut_dans_morceau: float, langue: str | None = None, log=print,
                    fiche: dict | None = None, titre: str = "", rapide: bool = False) -> tuple[list[dict], str, str]:
    """Mots horodatés (relatifs au passage), langue, source utilisée.

    Ordre : 1) paroles fournies ; 2) paroles trouvées en ligne (son déjà sorti) ; 3) reconnaissance automatique
    améliorée (voix séparée, modèle plus précis, consigne avec le nom de l'artiste et son vocabulaire).
    Les paroles 1) et 2) sont VÉRIFIÉES contre ce qui est entendu (double vérification) avant d'être utilisées.
    """
    fiche = fiche or {}
    duree = montage.duree_video(audio_passage)
    source_audio = audio_passage
    origine = "whisper"
    if rapide and cfg.get("separer_voix", True) and not (fichier_paroles and fichier_paroles.exists()):
        # mode rapide (07/12) : paroles trouvées en ligne → on se cale sur le morceau complet, sans séparer
        # la voix (≈ 3 min de gagnées) ; si ça ne colle pas assez, on refait la méthode complète.
        f = chercher_en_ligne(fiche.get("nom", ""), titre, dossier, log) if cfg.get("paroles_en_ligne", True) else None
        if f:
            vocab = " ".join(cfg.get("vocabulaire", []) + fiche.get("vocabulaire", []))
            consigne = f"{fiche.get('nom', '')}. Rap français. {vocab}".strip()
            mots, langue_det = montage.transcrire(audio_passage, cfg.get("modele_whisper_paroles", "large-v3-turbo"),
                                                  langue or fiche.get("langue") or cfg.get("langue"), consigne,
                                                  int(cfg.get("faisceau_whisper", 5)))
            lignes = [{"debut": None, "texte": x["texte"]} for x in lire_paroles(f)]
            alignes = aligner(lignes, mots, duree, debut_dans_morceau)
            accord = taux_accord(alignes, mots) if alignes else 0.0
            if alignes and accord >= 0.35:
                log(f"   mode rapide (sans séparer la voix) : {int(accord * 100)} % des mots entendus correspondent")
                corrections = {**cfg.get("corrections", {}), **fiche.get("corrections", {})}
                return filtrer_confiance(corriger(alignes, corrections), "paroles_en_ligne_rapide", cfg, log), \
                    langue_det, "paroles_en_ligne_rapide"
            log(f"   mode rapide : seulement {int(accord * 100)} % → méthode complète (voix séparée)", "alerte")
    if cfg.get("separer_voix", True):
        voix = separer_voix(audio_passage, dossier / "demucs")
        if voix:
            source_audio, origine = voix, "whisper+voix_separee"
            log("   voix séparée de la musique (Demucs)")
        else:
            log("   séparation de la voix indisponible : reconnaissance sur le morceau complet", "alerte")
    vocab = " ".join(cfg.get("vocabulaire", []) + fiche.get("vocabulaire", []))
    consigne = f"{fiche.get('nom', '')}. Rap français. {vocab}".strip()
    mots, langue_det = montage.transcrire(source_audio, cfg.get("modele_whisper_paroles", "large-v3-turbo"),
                                          langue or fiche.get("langue") or cfg.get("langue"), consigne,
                                          int(cfg.get("faisceau_whisper", 5)))
    corrections = {**cfg.get("corrections", {}), **fiche.get("corrections", {})}
    # 1) fichier fourni, 2) paroles en ligne
    sources = []
    if fichier_paroles and fichier_paroles.exists():
        sources.append(("fichier_paroles", fichier_paroles))
    elif cfg.get("paroles_en_ligne", True):
        f = chercher_en_ligne(fiche.get("nom", ""), titre, dossier, log)
        if f:
            sources.append(("paroles_en_ligne", f))
    for nom_source, f in sources:
        lignes = lire_paroles(f)
        if nom_source == "paroles_en_ligne":
            # les horaires en ligne sont ceux du son ENTIER : la vidéo peut n'en être qu'un extrait (ou un live)
            # → on ignore les horaires et on cherche le passage chanté dans tout le texte
            lignes = [{"debut": None, "texte": x["texte"]} for x in lignes]
        alignes = aligner(lignes, mots, duree, debut_dans_morceau)
        accord = taux_accord(alignes, mots) if alignes else 0.0
        if alignes and (nom_source == "fichier_paroles" or accord >= 0.35):
            log(f"   double vérification : {int(accord * 100)} % des mots entendus correspondent aux paroles")
            return filtrer_confiance(corriger(alignes, corrections), nom_source, cfg, log), langue_det, nom_source
        log(f"   paroles {nom_source} écartées : elles ne correspondent pas à ce qui est chanté "
            f"({int(accord * 100)} % seulement)", "alerte")
    # 3) reconnaissance automatique : on cache les mots trop incertains plutôt que d'afficher une faute
    # les corrections du propriétaire passent AVANT de cacher les mots douteux (sinon une phrase à corriger
    # dont un mot est caché n'est plus reconnue) ; un mot corrigé est sûr
    avant = " ".join(w["mot"] for w in mots)
    mots = corriger(mots, corrections)
    mots = filtrer_confiance(mots, origine, cfg, log)
    # 2e passage : une phrase à corriger peut contenir un mot douteux (maintenant caché) qui la cachait
    mots = corriger([w for w in mots if w.get("affiche", True)], corrections) + \
        [w for w in mots if not w.get("affiche", True)]
    mots = [dict(w, confiance="elevee", affiche=True) if w.get("corrige") else w for w in mots]
    mots.sort(key=lambda w: w["debut"])
    if " ".join(w["mot"] for w in mots) != avant:
        log("   corrections du propriétaire appliquées aux paroles")
    return mots, langue_det, origine


# ---------------------------------------------------------------- confiance des paroles (étape 4, 23/12)
NIVEAUX = ("elevee", "moyenne", "faible", "incomprehensible")
SOURCES_SURES = ("fichier_paroles", "fichier_mot_a_mot", "demo")   # texte donné ou validé par le propriétaire


def niveau(w: dict, origine: str, cfg: dict) -> str:
    """Confiance d'un mot : « elevee », « moyenne », « faible » ou « incomprehensible ».
    - texte fourni / mot corrigé par le propriétaire → élevée ;
    - paroles trouvées en ligne : mot ENTENDU (retrouvé dans l'audio) → élevée ; mot placé entre ses voisins
      (texte réel, mais pas entendu clairement) → moyenne ;
    - reconnaissance automatique : selon la probabilité donnée par Whisper (seuils réglables)."""
    if w.get("corrige") or origine in SOURCES_SURES:
        return "elevee"
    if origine.startswith("paroles_en_ligne"):
        return "elevee" if w.get("entendu", True) else "moyenne"
    if not any(ch.isalnum() for ch in w.get("mot", "")):
        return "incomprehensible"
    s = cfg.get("seuils_confiance") or {}
    p = float(w.get("proba", 1.0))
    if p >= float(s.get("elevee", 0.70)):
        return "elevee"
    if p >= float(s.get("moyenne", 0.40)):
        return "moyenne"
    if p >= float(s.get("faible", 0.15)):
        return "faible"
    return "incomprehensible"


def filtrer_confiance(mots: list[dict], origine: str, cfg: dict, log=print) -> list[dict]:
    """Note chaque mot (`confiance`) et décide s'il est affiché (`affiche`).
    JAMAIS de mot inventé : un mot faible ou incompréhensible n'est jamais affiché comme une vraie parole ; il reste
    dans la liste seulement comme PROPOSITION à valider (non affichée) dans la salle de projection.
    Mots moyens : affichés si `paroles_afficher_moyennes` (vrai par défaut), sinon cachés aussi."""
    if not cfg.get("masquer_mots_douteux", True):
        return [dict(w, confiance=niveau(w, origine, cfg), affiche=True) for w in mots]
    moyens = bool(cfg.get("paroles_afficher_moyennes", True))
    sortie = []
    for w in mots:
        n = niveau(w, origine, cfg)
        sortie.append(dict(w, confiance=n, affiche=n == "elevee" or (n == "moyenne" and moyens)))
    caches = [w for w in sortie if not w["affiche"]]
    if caches:
        log(f"   {len(caches)} mot(s) incertain(s) caché(s), gardés comme propositions à valider : "
            + ", ".join(w["mot"] for w in caches[:8]))
    return sortie


def affiches(mots: list[dict]) -> list[dict]:
    """Seulement les mots à écrire sur la vidéo."""
    return [w for w in mots if w.get("affiche", True)]


def bilan(mots: list[dict]) -> dict:
    """Résumé pour la salle : nombre de mots par niveau, score (0–100) et mots à vérifier.
    `a_verifier` : vrai si un mot est caché, ou si plus de 15 % des mots affichés sont seulement « moyens »."""
    nb = {n: sum(1 for w in mots if w.get("confiance", "elevee") == n) for n in NIVEAUX}
    total = max(len(mots), 1)
    score = round(100 * (nb["elevee"] + 0.5 * nb["moyenne"]) / total)
    montres = affiches(mots)
    part_moy = sum(1 for w in montres if w.get("confiance") == "moyenne") / max(len(montres), 1)
    douteux = [[round(w["debut"], 2), w["mot"], w.get("confiance", "?"), bool(w.get("affiche", True))]
               for w in mots if w.get("confiance") in ("moyenne", "faible", "incomprehensible")]
    return {"niveaux": nb, "score": score, "mots_douteux": douteux[:60],
            "a_verifier": bool(any(not w.get("affiche", True) for w in mots) or part_moy > 0.15)}
