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

from . import calage, montage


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
    return lignes_de(chemin.read_text(encoding="utf-8", errors="ignore"))


def lignes_de(contenu: str) -> list[dict]:
    """Même lecture depuis un texte ; accepte aussi les sous-titres .srt / .vtt (00:01:02,500 --> …)."""
    if re.search(r"\d+:\d\d(?::\d\d)?[.,]\d+\s*-->", contenu):
        lignes, debut = [], None
        for brut in contenu.splitlines():
            m = re.match(r"\s*(?:(\d+):)?(\d+):(\d+)[.,](\d+)\s*-->", brut)
            if m:
                debut = int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3]) + float("0." + m[4])
            elif debut is not None and brut.strip() and not brut.strip().isdigit():
                lignes.append({"debut": debut, "texte": re.sub(r"<[^>]+>", "", brut).strip()})
        return [x for x in lignes if x["texte"]]
    lignes = []
    for brut in contenu.splitlines():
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
def chercher_en_ligne(artiste: str, titre: str, dossier: Path, log=print, duree: float | None = None) -> Path | None:
    """Son déjà sorti : LRCLIB puis lyrics.ovh (voir recherche_paroles). Bon titre, bon artiste et bonne version exigés."""
    from . import recherche_paroles
    r = recherche_paroles.en_ligne(artiste, titre, duree, log=log)
    if not r:
        return None
    dossier.mkdir(parents=True, exist_ok=True)
    f = dossier / {("lrclib", True): "paroles_lrclib.lrc", ("lrclib", False): "paroles_lrclib.txt"}.get(
        (r["source"], r["synchronise"]), "paroles_lyricsovh.txt")
    f.write_text(r["texte"], encoding="utf-8")
    return f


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


class ParolesDefectueuses(RuntimeError):
    """Aucun calage fiable sur ce passage : à essayer ailleurs dans le morceau, jamais à monter tel quel."""

    def __init__(self, controle: dict):
        self.controle = controle
        graves = [x["detail"] for x in controle.get("anomalies", []) if x["gravite"] == "grave"]
        super().__init__("paroles mal calées (" + " ; ".join(graves or ["contrôle impossible"]) + ")")


def _caler_et_controler(lignes: list[dict], entendus: list[dict], duree: float, debut: float, voix: list | None,
                        log=print, vise: float | None = None, mesure=None) -> tuple[list[dict], dict]:
    """Calage puis contrôle ; un calage défectueux est refait autrement (texte seul) avant d'être refusé.
    `vise` (contrôle avant montage) : part des mots entendus au bon moment exigée par la validation. Un calage correct mais
    SOUS ce seuil est lui aussi refait autrement (recalage automatique), et le meilleur des deux est gardé. `mesure(mots)`
    donne cette part sur ce qui sera réellement AFFICHÉ (`accord_prevu`). Sans `vise` : comportement d'avant, inchangé."""
    entendus = calage.recoller(entendus, {calage.norm(m) for x in lignes for m in x["texte"].split()})
    essais = [lignes]
    if any(x["debut"] is not None for x in lignes):
        essais.append([dict(x, debut=None) for x in lignes])      # horaires d'une autre version : texte seul
    meilleur = None
    for k, lot in enumerate(essais):
        mots, info = calage.caler(lot, entendus, duree, debut, voix)
        mots = calage.completer(mots, entendus)
        ctl = calage.controler(mots, duree, entendus, voix)
        info = dict(info, controle=ctl, recale=bool(k))
        if vise is not None:
            info["accord_prevu"] = round(mesure(mots), 2) if mesure else round(info["accord"], 2)
        rang = ({"ok": 2, "avertissement": 1}.get(ctl["etat"], 0), info["accord"] if vise is None else info["accord_prevu"])
        if meilleur is None or rang > meilleur[0]:
            meilleur = (rang, mots, info)
        if ctl["etat"] != "defectueux" and info["accord"] >= calage.ACCORD_MIN and (vise is None or info["accord_prevu"] >= vise):
            break
        log(f"   calage {info['methode']} : {ctl['etat']}, {int(info.get('accord_prevu', info['accord']) * 100)} % au bon moment"
            + (" → nouvel essai sans horaires" if k + 1 < len(essais) else ""), "alerte")
    return meilleur[1], meilleur[2]


def completer_ecoute(mots: list[dict], mixe: Path, voix: Path, presence: list, duree: float, cfg: dict, langue, consigne: str,
                     log=print, transcrire=None) -> list[dict]:
    """La reconnaissance saute parfois de longs moments chantés (M0216 : rien entre 0 et 30 s). Chaque trou où la voix chante est
    réécouté UNE fois, sur un extrait court, voix seule puis morceau complet. Sans mesure de voix : trous de plus de 8 s."""
    ts = sorted(w["debut"] for w in mots)
    trous, avant = [], 0.0
    for t in [*ts, duree]:
        chante = sum(max(0.0, min(b, t) - max(a, avant)) for a, b in presence) if presence else (t - avant if t - avant > 8 else 0)
        # quelques mots isolés ne prouvent pas une écoute : un trou continue tant que le débit reste sous 1 mot pour 3 s
        if chante >= 4:
            if trous and avant - trous[-1][1] < 3:
                trous[-1][1] = t
            else:
                trous.append([avant, t])
        avant = max(avant, t)
    if not trous:
        return mots
    transcrire = transcrire or montage.transcrire
    modele, faisceau = cfg.get("modele_whisper_paroles", "large-v3-turbo"), int(cfg.get("faisceau_whisper", 5))
    for a, b in trous[:3]:
        a, b, meilleur = max(0.0, a - 0.5), min(duree, b + 0.5), []
        nb = max(1, round((b - a) / 14))          # morceaux courts : la reconnaissance décroche moins
        pas = (b - a) / nb
        for k in range(nb):
            d0, garde = a + k * pas, []
            for son in dict.fromkeys((voix, mixe)):          # chaque morceau garde sa meilleure écoute
                extrait = montage.extraire_audio(son, mixe.with_name(f"ecoute_{Path(son).stem}_{d0:.0f}.wav"), d0, min(pas + 0.4, duree - d0))
                ecoute, _ = transcrire(extrait, modele, langue, consigne, faisceau)
                trouves = [dict(w, debut=w["debut"] + d0, fin=w["fin"] + d0) for w in ecoute if w["debut"] < pas]
                if len(trouves) > len(garde):
                    garde = trouves
                if len(garde) >= 1.5 * pas and garde[0]["debut"] - d0 < 4:
                    break
            meilleur += garde
        anciens = [w for w in mots if a <= w["debut"] < b]
        if len(meilleur) > len(anciens):
            mots = sorted([w for w in mots if not a <= w["debut"] < b] + meilleur, key=lambda w: w["debut"])
            log(f"   passage mal entendu réécouté ({a:.0f}–{b:.0f} s) : {len(anciens)} → {len(meilleur)} mots")
    return mots


def paroles_passage(audio_passage: Path, dossier: Path, cfg: dict, fichier_paroles: Path | None,
                    debut_dans_morceau: float, langue: str | None = None, log=print,
                    fiche: dict | None = None, titre: str = "", rapide: bool = False,
                    rapport: dict | None = None, lignes_connues: list[tuple] | None = None, duree_morceau: float | None = None,
                    accord_vise: float | None = None) -> tuple[list[dict], str, str]:
    """Mots horodatés (relatifs au passage), langue, source utilisée.

    Ordre : 1) paroles fournies ; 2) paroles trouvées en ligne (son déjà sorti) ; 3) reconnaissance automatique
    améliorée (voix séparée, modèle plus précis, consigne avec le nom de l'artiste et son vocabulaire).
    Les paroles 1) et 2) sont VÉRIFIÉES contre ce qui est entendu (double vérification) avant d'être utilisées.
    31/12 (chantier 4) : calage et contrôle par `calage.py`. `lignes_connues` = [(origine, lignes)] de la bibliothèque du
    morceau, essayées l'une après l'autre avant Internet. `rapport` reçoit la méthode, le contrôle et les mots entendus.
    Lève ParolesDefectueuses si aucun calage ne tient : le montage coûteux n'est pas lancé.
    01/01 (contrôle avant montage) : `accord_vise` = seuil de synchronisation de la validation. Chaque source est alors
    recalée autrement si elle reste sous ce seuil, et la source SUIVANTE est essayée avant de se contenter d'un calage
    insuffisant. Un texte donné par le propriétaire (`fichier_paroles`) n'est jamais remplacé par une source moins sûre.
    Le seuil n'est jamais abaissé : sous le seuil partout, la meilleure source est rendue et le contrôle avant montage décide.
    """
    fiche = fiche or {}
    rapport = rapport if rapport is not None else {}
    duree = montage.duree_video(audio_passage)
    source_audio = audio_passage
    origine = "whisper"
    if rapide and not lignes_connues and cfg.get("separer_voix", True) and not (fichier_paroles and fichier_paroles.exists()):
        # mode rapide (07/12) : paroles trouvées en ligne → on se cale sur le morceau complet, sans séparer
        # la voix (≈ 3 min de gagnées) ; si ça ne colle pas assez, on refait la méthode complète.
        f = chercher_en_ligne(fiche.get("nom", ""), titre, dossier, log, duree_morceau) if cfg.get("paroles_en_ligne", True) else None
        if f:
            vocab = " ".join(cfg.get("vocabulaire", []) + fiche.get("vocabulaire", []))
            consigne = f"{fiche.get('nom', '')}. Rap français. {vocab}".strip()
            mots, langue_det = montage.transcrire(audio_passage, cfg.get("modele_whisper_paroles", "large-v3-turbo"),
                                                  langue or fiche.get("langue") or cfg.get("langue"), consigne,
                                                  int(cfg.get("faisceau_whisper", 5)))
            corrections = {**cfg.get("corrections", {}), **fiche.get("corrections", {})}
            mesure = (lambda m: calage.accord(affiches(filtrer_confiance(corriger(m, corrections), "paroles_en_ligne_rapide", cfg,
                                                                         lambda *_: None)), mots)) if accord_vise is not None else None
            alignes, info = _caler_et_controler(lire_paroles(f), mots, duree, debut_dans_morceau, None, log, accord_vise, mesure)
            accord = info["accord"]
            if alignes and accord >= calage.ACCORD_MIN and info["controle"]["etat"] != "defectueux" \
                    and (accord_vise is None or info["accord_prevu"] >= accord_vise):
                log(f"   mode rapide (sans séparer la voix) : {int(accord * 100)} % des mots entendus au bon moment")
                rapport.update(info, entendus=mots, source=_provenance(f))
                return filtrer_confiance(corriger(alignes, corrections), "paroles_en_ligne_rapide", cfg, log), \
                    langue_det, "paroles_en_ligne_rapide"
            log(f"   mode rapide : seulement {int(accord * 100)} % → méthode complète (voix séparée)", "alerte")
    presence: list = []
    if cfg.get("separer_voix", True):
        voix = separer_voix(audio_passage, dossier / "demucs")
        if voix:
            source_audio, origine = voix, "whisper+voix_separee"
            presence = calage.presence_voix(voix)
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
    mots = completer_ecoute(mots, audio_passage, source_audio, presence, duree, cfg, langue or fiche.get("langue") or cfg.get("langue"),
                            consigne, log)
    rapport["entendus"], rapport["voix"] = mots, presence

    def sources():
        """Une source après l'autre ; Internet seulement si rien de ce que nous avons déjà ne tient sur ce passage."""
        if fichier_paroles and fichier_paroles.exists():
            yield "fichier_paroles", fichier_paroles
        yield from lignes_connues or []
        if cfg.get("paroles_en_ligne", True) and not (fichier_paroles and fichier_paroles.exists()):
            f = chercher_en_ligne(fiche.get("nom", ""), titre, dossier, log, duree_morceau)
            if f:
                yield "paroles_en_ligne", f
    vues, reserve = [], None

    def retenir(alignes, info, f, lignes, nom_source):
        log(f"   paroles calées ({info['methode']}) : {int(info['accord'] * 100)} % des mots entendus affichés au bon moment")
        rapport.update(info, source=_provenance(f), lignes=lignes)
        return filtrer_confiance(corriger(alignes, corrections), nom_source, cfg, log), langue_det, nom_source

    for nom_source, f in sources():
        lignes = lire_paroles(f) if isinstance(f, Path) else f
        if lignes in vues:                                       # même texte déjà refusé : inutile de recommencer
            continue
        vues.append(lignes)
        # ce qui sera AFFICHÉ avec cette source (corrections du propriétaire, mots douteux cachés), comparé à l'écoute
        mesure = (lambda m, n=nom_source: calage.accord(affiches(filtrer_confiance(corriger(m, corrections), n, cfg, lambda *_: None)), mots)) \
            if accord_vise is not None else None
        alignes, info = _caler_et_controler(lignes, mots, duree, debut_dans_morceau, presence, log, accord_vise, mesure)
        accord = info["accord"]
        if alignes and accord >= calage.ACCORD_MIN and info["controle"]["etat"] != "defectueux":
            if accord_vise is not None and info["accord_prevu"] < accord_vise and nom_source != "fichier_paroles":
                if reserve is None or info["accord_prevu"] > reserve[1]["accord_prevu"]:
                    reserve = (alignes, info, f, lignes, nom_source)
                log(f"   paroles {nom_source} : {int(info['accord_prevu'] * 100)} % au bon moment après recalage, "
                    f"{int(accord_vise * 100)} % exigés → source suivante", "alerte")
                continue
            return retenir(alignes, info, f, lignes, nom_source)
        log(f"   paroles {nom_source} écartées pour ce passage ({int(accord * 100)} % au bon moment) : "
            + (" ; ".join(x["detail"] for x in info["controle"]["anomalies"]) or "texte différent"), "alerte")
    if reserve:                       # aucune source n'atteint le seuil : la meilleure est rendue, le seuil reste exigé ensuite
        return retenir(*reserve)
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
    ctl = calage.controler(affiches(mots), duree, rapport["entendus"], presence)
    rapport.update(methode="reconnaissance", ecart=None, recale=False, controle=ctl, source="whisper",
                   accord=round(calage.accord(affiches(mots), rapport["entendus"]), 3))
    if ctl["etat"] == "defectueux":
        raise ParolesDefectueuses(ctl)
    return mots, langue_det, origine


def _provenance(f) -> str:
    return {"paroles_lrclib": "lrclib", "paroles_lyricsovh": "lyrics.ovh"}.get(getattr(f, "stem", ""), "fichier") \
        if isinstance(f, Path) else "bibliotheque"


# ---------------------------------------------------------------- confiance des paroles (étape 4, 23/12)
NIVEAUX = ("elevee", "moyenne", "faible", "incomprehensible")
SOURCES_SURES = ("fichier_paroles", "fichier_mot_a_mot", "demo")   # texte donné ou validé par le propriétaire


def niveau(w: dict, origine: str, cfg: dict) -> str:
    """Confiance d'un mot : « elevee », « moyenne », « faible » ou « incomprehensible ».
    - texte fourni / mot corrigé par le propriétaire → élevée ;
    - paroles trouvées en ligne : mot ENTENDU (retrouvé dans l'audio) → élevée ; mot placé entre ses voisins
      (texte réel, mais pas entendu clairement) → moyenne ;
    - reconnaissance automatique : selon la probabilité donnée par Whisper (seuils réglables)."""
    if w.get("corrige") or (origine in SOURCES_SURES and not w.get("reconnu")):
        return "elevee"
    if origine.startswith(("paroles_en_ligne", "bibliotheque", "paroles_2424")) and not w.get("reconnu"):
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
