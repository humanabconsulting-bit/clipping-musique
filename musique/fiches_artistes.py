"""FICHES ARTISTES (chantier 3.2) : une fiche par artiste, la même architecture pour les anciens et les nouveaux.

La fiche est une VUE calculée à partir de ce qui existe déjà (réglages, campagnes, vidéos, décisions, registre des
ressources, banques, catalogue, morceaux, paroles vérifiées, ouvertures validées, performances, revenus lus sur le site) :
rien n'est recopié, aucune vidéo ni aucune décision n'est modifiée, aucune image n'est analysée.

Seul ce qui n'existe nulle part ailleurs est gardé, dans un petit fichier PRIVÉ et durable (dépôt de données) :
data/artistes.json
  {"version": 1, "prochain": 4,
   "artistes": {<clé>: {"id": "A0001", "nom", "alias": [...], "integre_le", "integre_source", "statut": "provisoire" |
                        "actif", "origine", "active_le", "active_par", "photo", "profil": {...}}},
   "featurings": {<campagne>: {"principal": <clé>, "invites": [noms], "titre", "signature"}},
   "questions": {<id>: {"type": "principal" | "identite", "texte", "candidats": [{"choix", "libelle"}], "campagnes",
                        "posee_le", "reponse", "repondu_le"}}}
Règles :
  - l'identifiant « A0001 » est donné une fois et jamais réutilisé ; une fiche n'est jamais supprimée ;
  - une fiche « provisoire » naît dès qu'une campagne montre un artiste inconnu ; elle devient « active » quand la
    participation est confirmée (campagne rejointe) et ne redevient jamais provisoire ;
  - l'ACCORD de l'artiste n'est pas décidé ici : c'est toujours la règle des réglages (`accords_artistes.tous`) ;
  - un featuring est rattaché à l'artiste PRINCIPAL ; l'invité est gardé dans les métadonnées, sans bibliothèque à lui ;
  - dans le doute (deux écritures proches, « A & B » sans artiste connu), rien n'est créé ni fusionné : UNE question est
    gardée pour le propriétaire, et sa réponse est mémorisée.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from . import commun
from .commun import simplifier

FICHIER_NOM = "artistes.json"
VERSION = 1
JOINTES = ("REJOINTE", "CONTENUS_DISPONIBLES", "MONTAGE_EN_COURS", "EN_ATTENTE_VALIDATION", "APPROUVEE", "PROGRAMMEE",
           "PUBLIEE", "SOUMISE", "SUIVIE")
FINIES = ("TERMINEE",)
OUBLIEES = ("TERMINEE", "IGNOREE")
NIVEAUX = ("urgent", "a_faire", "suggestion")
ARTICLES = {"la", "le", "les", "l", "the", "el"}
CHIFFRES = str.maketrans("01345789l", "oieastbgi")        # « 1 » et « l » se lisent « i », « 0 » « o »…
PROFIL = ("genre_musical", "univers_artistique", "ambiances_visuelles", "types_de_plans", "couleurs_dominantes",
          "thematiques_recurrentes", "univers_lifestyle_compatibles", "ressources_preferees", "ouvertures_validees",
          "formats_de_montage_utilises", "performances_historiques", "revenus_generes")

_PAR = re.compile(r"[(\[]\s*(?:feat\.?|ft\.?|featuring|avec)\s+([^)\]]*)[)\]]", re.I)
_FEAT = re.compile(r"\s+(?:feat\.?|ft\.?|featuring|avec)\s+", re.I)
_CO = re.compile(r"\s+(?:x|et|and|vs\.?)\s+|\s*[&,]\s*", re.I)


# ------------------------------------------------------------------------------------------ 1. lecture du titre
def _propre(nom: str) -> str:
    return re.sub(r"\s+", " ", str(nom or "")).strip(" -–·")


def analyser(c: dict) -> dict:
    """Artiste principal et invités d'après la campagne : « A - TITRE », « A feat. B », « A ft B », « A x B », « A & B »,
    « TITRE (feat. B) ». Ne décide rien : `cosignataires` non vide = « A & B / A x B », à résoudre avec `resoudre`."""
    titre = str((c or {}).get("titre") or "")
    gauche, _, droite = titre.partition(" - ") if " - " in titre else (titre, "", "")
    texte = str((c or {}).get("artiste_ou_streamer") or gauche)
    entre = [n for bloc in _PAR.findall(titre) for n in _CO.split(bloc)]
    texte, droite = _PAR.sub(" ", texte), _PAR.sub(" ", droite)
    tete, *suite = _FEAT.split(texte, maxsplit=1)
    invites = [n for bloc in suite for part in _FEAT.split(bloc) for n in _CO.split(part)] + entre
    co = [_propre(n) for n in _CO.split(tete) if simplifier(n)]
    vus, propres = set(), []
    for n in (_propre(i) for i in invites):
        if simplifier(n) and simplifier(n) not in vus and simplifier(n) not in {simplifier(x) for x in co}:
            vus.add(simplifier(n))
            propres.append(n)
    return {"texte": _propre(tete), "principal": co[0] if co else "", "cosignataires": co[1:], "invites": propres,
            "titre": _propre(droite), "signature": "".join(simplifier(n) for n in co)}


# ------------------------------------------------------------------------------------------ 2. recherche d'une fiche
def _mots(nom) -> list[str]:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(nom or "").casefold())
    return [m for m in re.split(r"[^a-z0-9]+", "".join(ch for ch in t if not unicodedata.combining(ch))) if m]


def _sans_article(nom) -> str:
    m = _mots(nom)
    return "".join(x for x in m if x not in ARTICLES) or "".join(m)


def _ecart(a: str, b: str) -> int:
    """Distance d'édition (insertion, suppression, remplacement), arrêtée dès qu'elle dépasse 1."""
    if abs(len(a) - len(b)) > 1:
        return 2
    prec = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cour = [i]
        for j, y in enumerate(b, 1):
            cour.append(min(prec[j] + 1, cour[j - 1] + 1, prec[j - 1] + (x != y)))
        prec = cour
    return prec[-1]


def proche(a, b) -> str:
    """Raison pour laquelle deux écritures DIFFÉRENTES peuvent désigner le même artiste ("" = rien de commun).
    Ce n'est jamais une preuve : une écriture proche donne une question, pas une fusion."""
    x, y = simplifier(a), simplifier(b)
    if not x or not y or x == y:
        return ""
    if _sans_article(a) == _sans_article(b):
        return "article en plus ou en moins"
    if x.translate(CHIFFRES) == y.translate(CHIFFRES):
        return "chiffres et lettres proches"
    if re.sub(r"(.)\1+", r"\1", x) == re.sub(r"(.)\1+", r"\1", y):
        return "lettre doublée"
    if min(len(x), len(y)) >= 5 and _ecart(x, y) <= 1:
        return "une lettre d'écart"
    ma, mb = [m for m in _mots(a) if m not in ARTICLES], [m for m in _mots(b) if m not in ARTICLES]
    court, long_ = sorted((ma, mb), key=len)
    if court and len(court) < len(long_) and any(long_[i:i + len(court)] == court for i in range(len(long_) - len(court) + 1)):
        return "nom contenu dans l'autre"
    return ""


def index(reg: dict | None, artistes=None) -> dict:
    """{clé: {"nom", "noms": écritures simplifiées (clé, nom, alias)}} : fiches du fichier privé + artistes des réglages."""
    out: dict = {}
    lot = artistes.values() if isinstance(artistes, dict) else (artistes or [])
    for a in lot:
        if isinstance(a, dict) and a.get("cle"):
            e = out.setdefault(a["cle"], {"nom": a.get("nom") or a["cle"], "noms": set()})
            e["noms"] |= {simplifier(a["cle"]), simplifier(a.get("nom")), *(simplifier(z) for z in a.get("alias") or [])}
    for cle, f in ((reg or {}).get("artistes") or {}).items():
        e = out.setdefault(cle, {"nom": f.get("nom") or cle, "noms": set()})
        e["noms"] |= {simplifier(cle), simplifier(f.get("nom")), *(simplifier(z) for z in f.get("alias") or [])}
    for e in out.values():
        e["noms"].discard("")
    return out


def chercher(nom, idx: dict, reg: dict | None = None) -> dict:
    """{"statut": "trouve" | "inconnu" | "ambigu", "cle", "par", "candidats": [{"cle", "nom", "raison"}]}.
    « trouve » : même écriture aux accents, tirets, espaces et majuscules près, ou alias déjà connu.
    « ambigu » : écriture seulement PROCHE d'une fiche (article, chiffre pour lettre, une lettre d'écart, nom contenu) ou
    deux fiches pour la même écriture : ni fusion ni nouvelle fiche, le propriétaire tranche une fois."""
    s = simplifier(nom)
    if not s:
        return {"statut": "inconnu", "cle": "", "par": "", "candidats": []}
    exacts = sorted(k for k, e in idx.items() if s in e["noms"])
    if len(exacts) == 1:
        return {"statut": "trouve", "cle": exacts[0], "par": "cle" if s == simplifier(exacts[0]) else "nom ou alias", "candidats": []}
    if exacts:
        return {"statut": "ambigu", "cle": "", "par": "doublon", "candidats": [{"cle": k, "nom": idx[k]["nom"], "raison": "même écriture sur deux fiches"} for k in exacts]}
    q = ((reg or {}).get("questions") or {}).get("identite:" + s) or {}
    rep = str(q.get("reponse") or "")
    if rep.startswith("cle:") and rep[4:] in idx:
        return {"statut": "trouve", "cle": rep[4:], "par": "décision du propriétaire", "candidats": []}
    if rep.startswith("nouveau:"):
        return {"statut": "inconnu", "cle": "", "par": "décision du propriétaire", "candidats": []}
    proches = []
    for k, e in sorted(idx.items()):
        raison = next((r for n in (k, e["nom"]) if (r := proche(nom, n))), "")
        if raison:
            proches.append({"cle": k, "nom": e["nom"], "raison": raison})
    if proches:
        return {"statut": "ambigu", "cle": "", "par": "proche", "candidats": proches}
    return {"statut": "inconnu", "cle": "", "par": "", "candidats": []}


def resoudre(c: dict, idx: dict, reg: dict | None = None) -> dict:
    """Artiste principal d'une campagne : {"statut": "trouve" | "inconnu" | "ambigu", "cle", "nom", "invites", "titre",
    "signature", "question": None | {"id", "type", "texte", "candidats"}}. Une décision mémorisée passe avant tout."""
    a = analyser(c)
    out = {"statut": "inconnu", "cle": "", "nom": a["principal"], "invites": list(a["invites"]), "titre": a["titre"],
           "signature": a["signature"], "question": None}
    if not a["principal"]:
        return out
    nom, autres = a["principal"], list(a["cosignataires"])
    if autres:
        entier = chercher(a["texte"], idx, reg)
        rep = str((((reg or {}).get("questions") or {}).get("principal:" + a["signature"]) or {}).get("reponse") or "")
        if entier["statut"] == "trouve" and entier["par"] != "décision du propriétaire":
            nom, autres = a["texte"], []                       # « A & B » est une fiche connue (un duo, un alias)
        elif rep:
            nom = rep.split(":", 1)[1]
            if rep.startswith("cle:"):
                nom = idx.get(nom, {}).get("nom") or nom
            tous = [a["principal"], *a["cosignataires"]]
            autres = [] if simplifier(nom) == simplifier(a["texte"]) else [n for n in tous if not _meme(n, nom, rep, idx)]
        elif chercher(nom, idx, reg)["statut"] != "trouve":
            noms = [a["principal"], *a["cosignataires"]]
            cand = [{"choix": "nouveau:" + n, "libelle": f"{n} (les autres sont ses invités)"} for n in noms]
            for i, n in enumerate(noms):
                r = chercher(n, idx, reg)
                if r["statut"] == "trouve":
                    cand[i] = {"choix": "cle:" + r["cle"], "libelle": f"{idx[r['cle']]['nom']} (fiche existante)"}
            cand.append({"choix": "nouveau:" + a["texte"], "libelle": f"{a['texte']} (un seul artiste ou groupe)"})
            out.update(statut="ambigu", question={"id": "principal:" + a["signature"], "type": "principal", "candidats": cand,
                                                  "texte": f"Qui est l'artiste principal de « {a['texte']} » ?"})
            return out
    r = chercher(nom, idx, reg)
    out["nom"] = nom
    out["invites"] = [*autres, *[i for i in a["invites"] if simplifier(i) not in {simplifier(x) for x in autres}]]
    if r["statut"] == "trouve":
        out.update(statut="trouve", cle=r["cle"], nom=idx[r["cle"]]["nom"], ecriture=nom)
    elif r["statut"] == "ambigu":
        cand = [{"choix": "cle:" + x["cle"], "libelle": f"{x['nom']} (fiche existante, {x['raison']})"} for x in r["candidats"]]
        cand.append({"choix": "nouveau:" + nom, "libelle": f"{nom} (un autre artiste, nouvelle fiche)"})
        out.update(statut="ambigu", question={"id": "identite:" + simplifier(nom), "type": "identite", "candidats": cand,
                                              "texte": f"« {nom} » est-il un artiste déjà connu ?"})
    return out


def _meme(n: str, nom: str, rep: str, idx: dict) -> bool:
    if simplifier(n) == simplifier(nom):
        return True
    return rep.startswith("cle:") and simplifier(n) in (idx.get(rep[4:]) or {}).get("noms", ())


# ------------------------------------------------------------------------------------------ 3. fichier privé, cycle de vie
def fichier() -> Path:
    return commun.DATA / FICHIER_NOM


def vide() -> dict:
    return {"version": VERSION, "prochain": 1, "artistes": {}, "featurings": {}, "questions": {}}


def lire_registre(chemin=None) -> dict:
    """Fichier absent ou abîmé = registre vide (la vue reste calculable, sans identifiant ni alias)."""
    x = commun.lire(chemin or fichier(), None)
    if not isinstance(x, dict) or not isinstance(x.get("artistes"), dict):
        return vide()
    for k, v in vide().items():
        x.setdefault(k, v)
    return x


def _nouvel_id(reg: dict) -> str:
    pris = [int(m.group(1)) for f in reg["artistes"].values() if (m := re.fullmatch(r"A(\d+)", str(f.get("id") or "")))]
    n = max([int(reg.get("prochain") or 1), *(p + 1 for p in pris)])
    reg["prochain"] = n + 1
    return f"A{n:04d}"


def _liste(artistes) -> list[dict]:
    lot = artistes.values() if isinstance(artistes, dict) else (artistes or [])
    return [a for a in lot if isinstance(a, dict) and a.get("cle")]


def _rejointe(c: dict) -> bool:
    """Participation CONFIRMÉE : la campagne est (ou a été) rejointe. Une offre, même autorisée, ne suffit pas."""
    if (c or {}).get("statut") in JOINTES:
        return True
    return any(isinstance(h, dict) and h.get("vers") in JOINTES for h in (c or {}).get("historique") or [])


def _alias(f: dict, ecriture: str) -> bool:
    """Ajoute une écriture rencontrée (« NOM X », « Nom-X ») si elle diffère de celles déjà connues."""
    e = _propre(ecriture)
    if not e or e.casefold() in {str(z).casefold() for z in (f.get("nom"), *(f.get("alias") or []))}:
        return False
    f.setdefault("alias", []).append(e)
    return True


def mettre_a_jour(reg: dict, artistes, campagnes: dict, maintenant: str, traces: dict | None = None) -> list[str]:
    """Met le registre à jour, sans rien d'autre (idempotent : un second appel ne change rien). Retourne les changements.
    `traces` : {clé: (date, origine)} première trace connue de l'artiste (voir `premieres_traces`), pour les anciens."""
    for k, v in vide().items():
        reg.setdefault(k, v)
    faits: list[str] = []
    for a in _liste(artistes):                              # même architecture pour les artistes déjà enregistrés
        if a["cle"] in reg["artistes"]:
            continue
        date, origine = (traces or {}).get(a["cle"]) or (maintenant, "création de la fiche")
        reg["artistes"][a["cle"]] = {"id": _nouvel_id(reg), "nom": a.get("nom") or a["cle"], "alias": [], "integre_le": date,
                                     "integre_source": origine, "origine": "agence" if a.get("ajoute_par") == "agence" else "reglages",
                                     "statut": "provisoire" if a.get("ajoute_par") == "agence" else "actif"}
        faits.append(f"fiche {reg['artistes'][a['cle']]['id']} créée (artiste déjà enregistré)")
    for cid, c in (campagnes or {}).items():
        if not isinstance(c, dict):
            continue
        idx = index(reg, artistes)
        r = resoudre(c, idx, reg)
        if r["statut"] == "ambigu":
            if c.get("statut") in OUBLIEES:
                continue                                   # campagne finie : aucune question pour le passé
            q = reg["questions"].setdefault(r["question"]["id"], {**{k: r["question"][k] for k in ("type", "texte", "candidats")},
                                                                  "campagnes": [], "posee_le": maintenant, "reponse": None, "repondu_le": None})
            if cid not in q["campagnes"]:
                q["campagnes"].append(cid)
                faits.append(f"question {r['question']['id'].split(':')[0]} gardée pour le propriétaire")
            continue
        if r["statut"] == "inconnu":
            if not r["nom"] or c.get("statut") in OUBLIEES:
                continue
            cle = simplifier(r["nom"])
            reg["artistes"][cle] = {"id": _nouvel_id(reg), "nom": r["nom"].title() if r["nom"].isupper() else r["nom"], "alias": [],
                                    "integre_le": maintenant, "integre_source": "campagne", "origine": f"campagne:{cid}",
                                    "statut": "provisoire"}
            _alias(reg["artistes"][cle], r["nom"])
            faits.append(f"fiche provisoire {reg['artistes'][cle]['id']} créée")
        else:
            cle = r["cle"]
            if cle not in reg["artistes"]:
                continue
            if _alias(reg["artistes"][cle], r.get("ecriture") or ""):
                faits.append(f"alias ajouté à {reg['artistes'][cle]['id']}")
        f = reg["artistes"][cle]
        meta = {"principal": cle, "invites": r["invites"], "titre": r["titre"], "signature": r["signature"]}
        if reg["featurings"].get(cid) != meta:
            reg["featurings"][cid] = meta
            if r["invites"]:
                faits.append(f"featuring noté pour {f['id']}")
        if f.get("statut") != "actif" and _rejointe(c):
            f.update(statut="actif", active_le=maintenant, active_par=cid)
            faits.append(f"fiche {f['id']} activée (participation confirmée)")
    return faits


def repondre(reg: dict, question: str, choix: str, maintenant: str) -> bool:
    """Réponse du propriétaire (Studio) à une question : mémorisée pour toujours, jamais reposée.
    `choix` : « cle:<clé existante> » ou « nouveau:<nom> ». Une écriture reconnue devient un alias de la fiche."""
    q = (reg.get("questions") or {}).get(question)
    if not q or not re.fullmatch(r"(cle|nouveau):.+", str(choix or "")):
        return False
    if choix.startswith("cle:") and choix[4:] not in reg.get("artistes", {}):
        return False
    q.update(reponse=choix, repondu_le=maintenant)
    if q.get("type") == "identite" and choix.startswith("cle:"):
        ecrit = next((c["choix"][8:] for c in q.get("candidats") or [] if str(c.get("choix")).startswith("nouveau:")), "")
        _alias(reg["artistes"][choix[4:]], ecrit)
    return True


def ouvertes(reg: dict) -> list[dict]:
    return [{"id": k, **{c: q.get(c) for c in ("type", "texte", "candidats", "campagnes", "posee_le")}}
            for k, q in sorted((reg.get("questions") or {}).items()) if not q.get("reponse")]


def pour_agence(artistes: dict, reg: dict | None = None) -> dict:
    """Pour le passage de l'agence (lecture seule) : les artistes des réglages AVEC leurs alias connus (copies : les
    réglages ne sont pas touchés). Fichier absent = mêmes artistes, rien ne change."""
    reg = lire_registre() if reg is None else reg
    out = {}
    for cle, a in (artistes or {}).items():
        alias = ((reg.get("artistes") or {}).get(cle) or {}).get("alias") or []
        out[cle] = {**a, "alias": [*(a.get("alias") or []), *alias]} if alias and isinstance(a, dict) else a
    return out


def creation_permise(c: dict, artistes: dict, reg: dict | None = None) -> bool:
    """`artiste_auto` peut-il ajouter seul l'artiste de cette campagne ? Non quand il existe peut-être déjà sous une
    autre écriture ou que l'artiste principal n'est pas clair : la question est posée une fois, pas de doublon."""
    reg = lire_registre() if reg is None else reg
    return resoudre(c, index(reg, artistes), reg)["statut"] == "inconnu"


def synchroniser(cfg: dict | None = None, campagnes: dict | None = None, maintenant: str | None = None) -> list[str]:
    """Passage de l'agence : lit, met à jour, n'écrit que s'il y a un changement. Seul data/artistes.json est écrit."""
    cfg = commun.reglages() if cfg is None else cfg
    if campagnes is None:
        campagnes = (commun.lire(commun.DATA / "campagnes.json", {}) or {}).get("campagnes") or {}
    reg = lire_registre()
    avant = json.dumps(reg, sort_keys=True, ensure_ascii=False)
    faits = mettre_a_jour(reg, cfg.get("artistes"), campagnes, maintenant or commun.maintenant(), premieres_traces(contexte(cfg, reg)))
    if json.dumps(reg, sort_keys=True, ensure_ascii=False) != avant:
        commun.ecrire(fichier(), reg)
    return faits


# ------------------------------------------------------------------------------------------ 4. données existantes
def contexte(cfg: dict | None = None, reg: dict | None = None, donnees: Path | None = None) -> dict:
    """Tout ce que la vue lit, chargé une fois. Aucune écriture, aucun accès réseau."""
    d = Path(donnees) if donnees else commun.DATA
    lire = commun.lire
    cfg = commun.reglages() if cfg is None else cfg
    agence = lire(d / "agence.json", {}) or {}
    return {"cfg": cfg, "reg": lire_registre(d / FICHIER_NOM) if reg is None else reg, "donnees": d,
            "campagnes": (lire(d / "campagnes.json", {}) or {}).get("campagnes") or {},
            "clips": lire(d / "clips.json", []) or [], "decisions": lire(d / "decisions.json", {}) or {},
            "medias": (lire(d / "medias.json", {}) or {}).get("medias") or {}, "banque": lire(d / "banque.json", {}) or {},
            "choix": lire(d / "bibliotheque.json", {}) or {}, "morceaux": (lire(d / "morceaux.json", {}) or {}).get("morceaux") or {},
            "paroles": lire(d / "paroles_verifiees.json", {}) or {}, "ouvertures": lire(d / "ouvertures_validees.json", {}) or {},
            "analyses": lire(d / "ouvertures_analyse.json", {}) or {}, "annotations": lire(d / "sources_artistes.json", {}) or {},
            "performances": lire(d / "performances.json", {}) or {}, "revenus": lire(d / "revenus_2424.json", {}) or {},
            "tracklists": agence.get("tracklists") or {}, "studio": lire(d / "artistes_studio.json", []) or [], "catalogues": {}}


def _cle(nom, x: dict) -> str:
    return commun.cle_artiste(nom, x["cfg"])


def _catalogue(cle: str, x: dict) -> dict:
    if cle not in x["catalogues"]:
        x["catalogues"][cle] = commun.lire(x["donnees"] / "catalogue" / f"{cle}.json", {}) or {}
    return x["catalogues"][cle]


def _idx(x: dict) -> dict:
    if "idx" not in x:
        x["idx"] = index(x["reg"], x["cfg"].get("artistes"))
    return x["idx"]


def _resolutions(x: dict) -> dict:
    """{campagne: résolution} (calculée une fois) : qui est le principal, qui sont les invités."""
    if "resolutions" not in x:
        x["resolutions"] = {cid: resoudre(c, _idx(x), x["reg"]) for cid, c in x["campagnes"].items() if isinstance(c, dict)}
    return x["resolutions"]


def premieres_traces(x: dict) -> dict:
    """{clé: (date, origine)} : la plus ancienne trace datée de chaque artiste dans les données existantes."""
    vues: dict = {}

    def note(cle, date, origine):
        date = str(date or "")
        if cle and re.match(r"\d{4}-\d\d-\d\d", date) and (cle not in vues or date[:19] < vues[cle][0][:19]):
            vues[cle] = (date, origine)

    for cid, r in _resolutions(x).items():
        note(r["cle"], x["campagnes"][cid].get("decouverte_le"), "première campagne vue")
    for c in x["clips"]:
        note(_cle(c.get("artiste"), x), c.get("traite_le"), "première vidéo fabriquée")
    for m in x["medias"].values():
        if isinstance(m, dict):
            note(_cle(m.get("artiste"), x), m.get("importe_le"), "première ressource importée")
    for a in x.get("studio") or []:
        if isinstance(a, dict):
            note(_cle(a.get("cle") or a.get("nom"), x), a.get("cree_le"), "dossier créé dans Studio")
    for tag, lot in x["banque"].items():
        if tag.startswith("banque-") and isinstance(lot, dict):
            for f in lot.values():
                if isinstance(f, dict) and (f.get("artiste") or tag != "banque-generale"):
                    note(_cle(f.get("artiste") or tag.split("-", 1)[1], x), f.get("ajoute_le"), "première vidéo en banque")
    return vues


def _etat_video(c: dict, x: dict) -> str:
    from . import agence
    return agence.etat_clip(c, x["decisions"])


def videos(cle: str, x: dict) -> dict:
    """Vidéos de l'artiste d'après clips.json + decisions.json (rien n'est modifié). Les essais ne comptent pas."""
    par: dict[str, list] = {}
    for c in x["clips"]:
        if c.get("code") and c.get("id") and _cle(c.get("artiste"), x) == cle:
            par.setdefault(_etat_video(c, x), []).append(c["code"])
    produites = sorted(k for e, v in par.items() if e != "essai" for k in v)
    return {"produites": produites, "publiees": sorted(par.get("publiee", [])), "en_vie": sorted(par.get("prete", []) + par.get("programmee", [])),
            "par_etat": {e: len(v) for e, v in sorted(par.items())}}


def campagnes_de(cle: str, x: dict) -> dict:
    out = {"actives": [], "terminees": [], "autres": [], "en_invite": [], "a_confirmer": []}
    for cid, r in _resolutions(x).items():
        c = x["campagnes"][cid]
        ligne = {"id": cid, "titre": c.get("titre"), "statut": c.get("statut"), "date_fin": c.get("date_fin"),
                 "budget_restant": c.get("budget_restant"), "invites": r["invites"], "morceau": r["titre"]}
        if r["statut"] == "ambigu":                       # écriture seulement proche : montrée, jamais rattachée d'office
            if "cle:" + cle in {k["choix"] for k in r["question"]["candidats"]}:
                out["a_confirmer"].append(ligne)
        elif r["cle"] == cle:
            out["terminees" if c.get("statut") in FINIES else "actives" if c.get("statut") in JOINTES else "autres"].append(ligne)
        elif any(chercher(i, _idx(x), x["reg"]).get("cle") == cle for i in r["invites"]):
            out["en_invite"].append(ligne)
    return out


def _titre_cle(titre, cle: str) -> str:
    from . import albums
    return albums.cle_titre(str(titre or ""), cle)


def paroles(cle: str, x: dict) -> list[dict]:
    """Paroles gardées par morceau (bibliothèque vérifiée + textes du registre des morceaux)."""
    out: dict = {}
    for k, e in x["paroles"].items():
        a, _, reste = str(k).partition("|")
        if _cle(a, x) != cle or not isinstance(e, dict):
            continue
        mots = e.get("mots") or []
        corr = sum(1 for m in mots if isinstance(m, dict) and m.get("statut") not in (None, "auto"))
        o = out.setdefault(_titre_cle(reste.split("|")[0].replace("-", " "), cle), {"mots": 0, "mots_valides": 0, "zones_valides": 0, "versions": 0, "textes": []})
        o["mots"] += len(mots)
        o["mots_valides"] += corr
        o["zones_valides"] += len(e.get("zones_valides") or [])
        o["versions"] += 1
    for k, f in x["morceaux"].items():
        if isinstance(f, dict) and _cle(f.get("artiste"), x) == cle and f.get("textes"):
            t = f["textes"]
            out.setdefault(_titre_cle(f.get("titre"), cle), {"mots": 0, "mots_valides": 0, "zones_valides": 0, "versions": 0, "textes": []})["textes"] = \
                sorted(t) if isinstance(t, dict) else [str(z.get("source") or "") for z in t if isinstance(z, dict)]
    return [{"morceau": k, **v, "etat": "corrigees" if v["zones_valides"] or v["mots_valides"] else "automatiques" if v["mots"] else "texte seul"}
            for k, v in sorted(out.items())]


def morceaux(cle: str, x: dict) -> list[dict]:
    """Morceaux connus de l'artiste, avec le featuring gardé dans les métadonnées (`principal`, `invites`)."""
    out: dict = {}

    def m(titre, affiche=None):
        k = _titre_cle(titre, cle)
        return out.setdefault(k, {"morceau": k, "titre": affiche or str(titre), "principal": cle, "invites": [], "sons": [],
                                  "campagnes": [], "videos": 0}) if k else None

    def invite(o, noms):
        for n in noms or []:
            if simplifier(n) and simplifier(n) not in {simplifier(z) for z in o["invites"]}:
                o["invites"].append(str(n))

    for f in x["morceaux"].values():
        if isinstance(f, dict) and _cle(f.get("artiste"), x) == cle and (o := m(f.get("titre"))):
            invite(o, f.get("invites"))
            o["sons"] += [v for v in (f.get("versions") or {}) if v not in o["sons"]]
    for s in _catalogue(cle, x).get("sons") or []:
        if o := m(s.get("titre"), s.get("titre")):
            if s.get("nom") not in o["sons"]:
                o["sons"].append(s.get("nom"))
    for cid, r in _resolutions(x).items():
        if r["cle"] != cle:
            continue
        for t in (x["tracklists"].get(cid) or {}).get("titres") or ([r["titre"]] if r["titre"] else []):
            if o := m(t, t):
                o["campagnes"].append(cid)
                if t == r["titre"]:
                    invite(o, r["invites"])
    for c in x["clips"]:
        if c.get("code") and _cle(c.get("artiste"), x) == cle and not (c.get("essai") or c.get("demo")) and (o := m(c.get("titre_son"))):
            o["videos"] += 1
            invite(o, analyser({"titre": "x - " + str(c.get("titre_son") or "")})["invites"])
    return sorted(out.values(), key=lambda o: o["morceau"])


def ressources(cle: str, x: dict) -> dict:
    """Ressources de l'artiste, classées comme la bibliothèque (musique/bibliotheque.py) : registre + banque de l'artiste."""
    from . import bibliotheque_ressources as bibliotheque
    out = {"permanentes": [], "ephemeres": [], "a_classer": []}
    connus = set()
    for mid, f in sorted(x["medias"].items()):
        if not isinstance(f, dict):
            continue
        a_lui = _cle(f.get("artiste"), x) == cle or cle in (((x["choix"].get("permanents") or {}).get(mid) or {}).get("artistes") or [])
        connus |= {bibliotheque._fichier(e) for e in f.get("emplacements") or []}
        if a_lui:
            sorte = bibliotheque.classe(f, x["choix"])[0]
            out[{"permanente": "permanentes", "ephemere": "ephemeres"}.get(sorte, "a_classer")].append(
                {"id": mid, "nom": f.get("nom_fichier"), "type": f.get("type"), "genre": f.get("genre"), "campagnes": f.get("campagnes") or []})
    tag = f"banque-{cle}"
    for nom, f in sorted((x["banque"].get(tag) or {}).items()):        # banque de l'artiste hors registre : permanente
        if (tag, nom) not in connus:
            out["permanentes"].append({"id": f"{tag}/{nom}", "nom": nom, "type": (f or {}).get("type") or "artiste", "genre": "video", "campagnes": []})
    q = (x["choix"].get("quotas") or {}).get(cle)
    out["objectif"] = [q, q] if type(q) is int else list(q) if isinstance(q, list) and len(q) == 2 else list(bibliotheque.QUOTA)
    return out


def passages_exploitables(cle: str, x: dict) -> dict:
    """Plans déjà repérés comme exploitables dans le catalogue de l'artiste (aucune nouvelle analyse)."""
    plans = [p for p in _catalogue(cle, x).get("plans") or [] if isinstance(p, dict)]
    par = Counter(p.get("video") for p in plans)
    return {"nombre": len(plans), "secondes": round(sum(float(p.get("fin") or 0) - float(p.get("debut") or 0) for p in plans), 1),
            "par_video": dict(sorted(par.items(), key=lambda kv: str(kv[0])))}


def ouvertures(cle: str, x: dict) -> dict:
    """Passages d'ouverture validés par le propriétaire (bibliothèque existante) + ouvertures propres encore inédites."""
    from . import artistes_sources as src
    from . import ouvertures_validees as ov
    biblio = x["ouvertures"] if isinstance(x["ouvertures"].get("artistes"), dict) else ov.vide()
    oui, non = ov.confirmes(biblio, cle), ov._passages(biblio, cle, "exclu")
    restantes = None
    if any(ov.de_l_artiste(n, cle) for n in x["analyses"]):
        try:
            from . import validation
            vmin = validation.reglage(x["cfg"], None, {})["ouverture_visage_min"]
        except Exception:  # noqa: BLE001 — réglage illisible : seuil par défaut du montage
            vmin = None
        mc = src.morceaux_connus(x["clips"], x["campagnes"])
        restantes = ov.propres(cle, x["analyses"], x["clips"], biblio, visage_min=vmin, qmin=int(x["cfg"].get("qualite_min_px") or 0),
                               profil=lambda nom: src.profil_fichier(nom, cle, x["clips"], mc, x["annotations"]))["propres"]
    return {"validees": sum(len(v) for v in oui.values()), "exclues": sum(len(v) for v in non.values()),
            "passages": [{"source": s, "debut": a, "fin": b} for s, v in sorted(oui.items()) for a, b in v], "propres_restantes": restantes}


def performances(cle: str, codes: list[str], x: dict) -> dict | None:
    """Chiffres RÉELS déjà relevés (data/performances.json). None tant qu'aucune vidéo de l'artiste n'est mesurée."""
    vids = {k: v for k, v in (x["performances"].get("videos") or {}).items() if k in set(codes) and isinstance(v, dict)}
    if not vids:
        return None
    vues = [v.get("vues") or 0 for v in vids.values()]
    return {"videos_mesurees": len(vids), "vues": sum(vues), "vues_moyennes": round(sum(vues) / len(vues)),
            "par_morceau": {k.split("/", 1)[1]: v for k, v in (x["performances"].get("par_morceau") or {}).items() if k.startswith(cle + "/")},
            "calcule_le": x["performances"].get("calcule_le")}


def revenus(cle: str, codes: list[str], x: dict) -> dict | None:
    """Revenus RÉELS seulement : montants lus sur le site par campagne (centimes) et estimation déjà calculée par vidéo.
    None quand aucune donnée n'existe (jamais de chiffre inventé)."""
    camps = x["revenus"].get("campagnes") or {}
    lus = [camps[cid] for cid, r in _resolutions(x).items() if r["cle"] == cle and isinstance(camps.get(cid), dict)]
    constates = {k: sum(int(c.get(k) or 0) for c in lus) for k in ("total", "en_attente", "a_venir", "recu")} if lus else None
    est = [v["revenu_estime"] for k, v in (x["performances"].get("videos") or {}).items()
           if k in set(codes) and isinstance(v, dict) and isinstance(v.get("revenu_estime"), (int, float))]
    if constates is None and not est:
        return None
    return {"constates_centimes": constates, "campagnes_lues": len(lus), "estimes_euros": round(sum(est), 2) if est else None}


def photo(cle: str, f: dict, ouv: dict) -> dict | None:
    """Miniature disponible : celle notée dans la fiche, sinon un passage d'ouverture validé (image confirmée par le
    propriétaire). Rien n'est extrait ici : c'est une adresse (fichier + instant)."""
    if f.get("photo"):
        return f["photo"] if isinstance(f["photo"], dict) else {"fichier": f["photo"], "origine": "fiche"}
    p = (ouv.get("passages") or [None])[0]
    return {"fichier": p["source"], "instant": p["debut"], "origine": "ouverture validée"} if p else None


def profil(cle: str, f: dict, x: dict, ouv: dict, perf, rev) -> dict:
    """Profil artistique (structure du futur chantier 7) : tous les champs existent, remplis seulement par ce qui est
    déjà connu (valeurs notées dans la fiche, index de la banque, catalogue, vidéos faites). None = pas encore renseigné."""
    p: dict = {k: None for k in PROFIL}
    siens = [c for c in x["clips"] if c.get("code") and _cle(c.get("artiste"), x) == cle and not (c.get("essai") or c.get("demo"))]
    formats = Counter(" / ".join(str(z) for z in (c.get("mode"), c.get("style_paroles"), c.get("format_montage")) if z) for c in siens)
    if formats:
        p["formats_de_montage_utilises"] = dict(formats.most_common())
    plans = [pl for pl in _catalogue(cle, x).get("plans") or [] if isinstance(pl, dict)]
    if plans:
        p["ambiances_visuelles"] = dict(Counter(pl.get("ambiance") for pl in plans if pl.get("ambiance")).most_common(5)) or None
        p["types_de_plans"] = dict(Counter(pl.get("cadrage") for pl in plans if pl.get("cadrage")).most_common(5)) or None
    poids: Counter = Counter()
    for v in (x["banque"].get(f"banque-{cle}") or {}).values():
        for coul in (v or {}).get("couleurs") or []:
            if isinstance(coul, dict) and coul.get("hex"):
                poids[coul["hex"]] += float(coul.get("part") or 0) * float(v.get("duree") or 1)
    if poids:
        p["couleurs_dominantes"] = [h for h, _ in poids.most_common(5)]
    usages = Counter(str(pl.get("nom")).split("#")[0] for c in siens for pl in c.get("plans") or []
                     if isinstance(pl, dict) and pl.get("origine") == "artiste" and pl.get("nom"))
    if usages:
        p["ressources_preferees"] = [n for n, _ in usages.most_common(5)]
    if ouv.get("passages"):
        p["ouvertures_validees"] = ouv["passages"]
    p["performances_historiques"], p["revenus_generes"] = perf, rev
    for k, v in (f.get("profil") or {}).items():            # ce que le propriétaire a noté passe avant le calcul
        if k in p and v not in (None, "", [], {}):
            p[k] = v
    return p


# ------------------------------------------------------------------------------------------ 5. ressources manquantes
def _sons_connus(cle: str, x: dict) -> list[str]:
    noms = [s.get("nom") for s in _catalogue(cle, x).get("sons") or [] if s.get("nom")]
    for f in x["medias"].values():
        if isinstance(f, dict) and _cle(f.get("artiste"), x) == cle:
            noms += [e.split("/", 1)[1] for e in f.get("emplacements") or [] if str(e).startswith("release:sons/")]
    return sorted(set(noms))


def _a_un_son(cle: str, titre: str, cid: str, x: dict, sons: list[str], seul: bool = True) -> bool:
    """`seul` : la campagne n'a qu'un morceau, son master fourni est donc le sien même sans titre noté."""
    from . import albums
    k = _titre_cle(titre, cle)
    if any(isinstance(f, dict) and _cle(f.get("artiste"), x) == cle and _titre_cle(f.get("titre"), cle) == k and f.get("versions")
           for f in x["morceaux"].values()):
        return True
    if albums.son_du_morceau(sons, cle, titre):
        return True
    return any(isinstance(f, dict) and cid in (f.get("campagnes") or []) and f.get("type") in ("master_audio", "audio")
               and _cle(f.get("artiste"), x) == cle and f.get("emplacements") and (seul or _titre_cle(f.get("titre"), cle) == k)
               for f in x["medias"].values())


def _images(cle: str, x: dict) -> int:
    n = len(x["banque"].get(f"banque-{cle}") or {})
    return n + sum(1 for f in x["medias"].values() if isinstance(f, dict) and _cle(f.get("artiste"), x) == cle and f.get("genre") == "video"
                   and f.get("emplacements") and not any(str(e).startswith(f"release:banque-{cle}/") for e in f["emplacements"]))


def manques(cle: str, x: dict, fiche_: dict | None = None) -> list[dict]:
    """Ce qui manque à l'artiste et à chacune de ses campagnes ACTIVES, une entrée par cause, avec les vidéos concernées.
    Niveaux (grille du propriétaire) : aucune image exploitable pour une campagne active = urgent ; son indispensable
    manquant = urgent ; paroles à corriger = à faire ; moins de 3 ressources permanentes = à faire ; 3 à 5 = suggestion."""
    camp = (fiche_ or {}).get("campagnes") or campagnes_de(cle, x)
    res = (fiche_ or {}).get("ressources") or ressources(cle, x)
    ouv = (fiche_ or {}).get("ouvertures") or ouvertures(cle, x)
    vivantes = [c for c in x["clips"] if c.get("code") and c.get("id") and _cle(c.get("artiste"), x) == cle
                and _etat_video(c, x) in ("prete", "programmee")]
    out: list[dict] = []

    def codes(titres=None, test=None):
        k = None if titres is None else {_titre_cle(t, cle) for t in titres}
        return sorted(c["code"] for c in vivantes if (k is None or _titre_cle(c.get("titre_son"), cle) in k) and (test is None or test(c)))

    sons = _sons_connus(cle, x)
    for a in camp["actives"]:
        titres = (x["tracklists"].get(a["id"]) or {}).get("titres") or ([a["morceau"]] if a["morceau"] else [])
        if not _images(cle, x):
            out.append({"cause": "images", "niveau": "urgent", "campagne": a["id"], "videos": codes(titres),
                        "detail": "aucune image exploitable de l'artiste pour une campagne active"})
        sans = [t for t in titres if not _a_un_son(cle, t, a["id"], x, sons, len(titres) == 1)]
        if sans:
            tout = len(sans) == len(titres)
            out.append({"cause": "son", "niveau": "urgent" if tout else "suggestion", "campagne": a["id"], "videos": codes(sans), "titres": sans,
                        "detail": "son indispensable manquant" if tout else f"{len(sans)} son(s) de l'album manquant(s) sur {len(titres)} (les autres permettent de produire)"})
        connues = {p["morceau"] for p in paroles(cle, x)}
        muets = [t for t in titres if t not in sans and _titre_cle(t, cle) not in connues]
        if muets:
            out.append({"cause": "paroles_absentes", "niveau": "a_faire", "campagne": a["id"], "videos": codes(muets), "titres": muets,
                        "detail": "aucune parole gardée pour ce(s) morceau(x)"})
    relire = [c for c in vivantes if c.get("paroles_a_verifier") or c.get("revision_paroles_requise")]
    if relire:
        out.append({"cause": "paroles_a_corriger", "niveau": "a_faire", "campagne": None, "videos": sorted(c["code"] for c in relire),
                    "titres": sorted({_titre_cle(c.get("titre_son"), cle) for c in relire}), "detail": "paroles à corriger"})
    if camp["actives"] and ouv["propres_restantes"] == 0:
        out.append({"cause": "ouvertures", "niveau": "a_faire", "campagne": None,
                    "videos": codes(test=lambda c: (c.get("ouverture") or {}).get("a_verifier")),
                    "detail": "plus aucune ouverture propre et inédite dans les images analysées"})
    n, (bas, haut) = len(res["permanentes"]), res["objectif"]
    if camp["actives"] and n < haut:
        out.append({"cause": "ressources_permanentes", "niveau": "a_faire" if n < bas else "suggestion", "campagne": None, "videos": [],
                    "detail": f"{n} ressource(s) permanente(s), objectif {bas} à {haut}"})
    return out


# ------------------------------------------------------------------------------------------ 6. la fiche
def fiche(cle: str, x: dict | None = None) -> dict:
    """La fiche complète d'un artiste (vue calculée, lecture seule)."""
    x = contexte() if x is None else x
    cle = _cle(cle, x) if cle not in (x["reg"].get("artistes") or {}) else cle
    f = (x["reg"].get("artistes") or {}).get(cle) or {}
    regl = next((a for a in _liste(x["cfg"].get("artistes")) if a["cle"] == cle), {})
    vid = videos(cle, x)
    ouv = ouvertures(cle, x)
    perf, rev = performances(cle, vid["produites"], x), revenus(cle, vid["produites"], x)
    out = {"id": f.get("id"), "cle": cle, "nom": f.get("nom") or regl.get("nom") or cle, "alias": list(f.get("alias") or []),
           "photo": photo(cle, f, ouv), "integre_le": f.get("integre_le"), "integre_source": f.get("integre_source"),
           "statut": f.get("statut"), "accord": regl.get("accord"), "campagnes": campagnes_de(cle, x), "morceaux": morceaux(cle, x),
           "ressources": ressources(cle, x), "passages_exploitables": passages_exploitables(cle, x), "ouvertures": ouv,
           "paroles": paroles(cle, x), "videos": vid, "performances": perf, "revenus": rev}
    out["manques"] = manques(cle, x, out)
    out["profil"] = profil(cle, f, x, ouv, perf, rev)
    return out


def cles(x: dict) -> list[str]:
    """Toutes les fiches : celles du fichier privé, puis les artistes des réglages pas encore numérotés."""
    vus = list((x["reg"].get("artistes") or {}))
    return vus + [a["cle"] for a in _liste(x["cfg"].get("artistes")) if a["cle"] not in vus]


def toutes(x: dict | None = None) -> list[dict]:
    x = contexte() if x is None else x
    return [fiche(k, x) for k in cles(x)]


def incoherences(x: dict | None = None) -> list[dict]:
    """Doublons et données orphelines, signalés sans rien corriger : deux fiches pour une même écriture, deux fiches
    d'écriture proche, vidéos / ressources / banques rangées sous un nom qui n'a pas de fiche."""
    x = contexte() if x is None else x
    idx = _idx(x)
    out = []
    ks = sorted(idx)
    for i, a in enumerate(ks):
        for b in ks[i + 1:]:
            if idx[a]["noms"] & idx[b]["noms"]:
                out.append({"type": "doublon", "fiches": [a, b], "raison": "même écriture"})
            elif r := next((p for m in (a, idx[a]["nom"]) for n in (b, idx[b]["nom"]) if (p := proche(m, n))), ""):
                out.append({"type": "fiches_proches", "fiches": [a, b], "raison": r})
    orphelins: dict = {}
    for c in x["clips"]:
        if _cle(c.get("artiste"), x) not in idx:
            orphelins.setdefault(("videos", str(c.get("artiste"))), []).append(c.get("code") or c.get("id"))
    for mid, m in x["medias"].items():
        if isinstance(m, dict) and _cle(m.get("artiste"), x) not in idx:
            orphelins.setdefault(("ressources", str(m.get("artiste"))), []).append(mid)
    for tag, lot in x["banque"].items():
        if tag.startswith("banque-") and tag != "banque-generale" and _cle(tag.split("-", 1)[1], x) not in idx:
            orphelins.setdefault(("banque", tag.split("-", 1)[1]), []).extend(sorted(lot or {}))
    for k in x["paroles"]:
        if _cle(str(k).split("|")[0], x) not in idx:
            orphelins.setdefault(("paroles", str(k).split("|")[0]), []).append(k)
    out += [{"type": "sans_fiche", "donnees": t, "nom": n, "nombre": len(v)} for (t, n), v in sorted(orphelins.items())]
    for cid, r in _resolutions(x).items():
        if r["statut"] == "ambigu":
            out.append({"type": "campagne_ambigue", "campagne": cid, "question": r["question"]["id"]})
        elif r["statut"] == "inconnu" and r["nom"]:
            out.append({"type": "campagne_sans_fiche", "campagne": cid, "nom": r["nom"]})
    return out


def pour_studio(x: dict | None = None) -> dict:
    """Vue compacte pour la future section « Artistes » de l'application : compteurs et listes courtes."""
    x = contexte() if x is None else x
    lignes, total = [], Counter()
    for f in toutes(x):
        niv = Counter(m["niveau"] for m in f["manques"])
        total.update(niv)
        rev = f["revenus"] or {}
        lignes.append({
            "id": f["id"], "cle": f["cle"], "nom": f["nom"], "alias": f["alias"][:5], "statut": f["statut"], "photo": f["photo"],
            "integre_le": f["integre_le"], "campagnes": {k: len(f["campagnes"][k]) for k in ("actives", "terminees", "autres", "en_invite", "a_confirmer")},
            "morceaux": len(f["morceaux"]), "featurings": sum(1 for m in f["morceaux"] if m["invites"]),
            "ressources": {"permanentes": len(f["ressources"]["permanentes"]), "ephemeres": len(f["ressources"]["ephemeres"]),
                           "a_classer": len(f["ressources"]["a_classer"]), "objectif": f["ressources"]["objectif"]},
            "passages_exploitables": f["passages_exploitables"]["nombre"], "ouvertures_validees": f["ouvertures"]["validees"],
            "ouvertures_propres_restantes": f["ouvertures"]["propres_restantes"],
            "paroles": {"morceaux": len(f["paroles"]), "corrigees": sum(1 for p in f["paroles"] if p["etat"] == "corrigees")},
            "videos": {"produites": len(f["videos"]["produites"]), "publiees": len(f["videos"]["publiees"]), "en_vie": len(f["videos"]["en_vie"])},
            "vues": (f["performances"] or {}).get("vues"), "revenus_centimes": (rev.get("constates_centimes") or {}).get("total"),
            "revenus_estimes_euros": rev.get("estimes_euros"),
            "manques": {k: niv.get(k, 0) for k in NIVEAUX},
            "a_traiter": [{k: m[k] for k in ("cause", "niveau", "campagne", "detail")} | {"videos": m["videos"][:8], "nombre_videos": len(m["videos"])}
                          for m in sorted(f["manques"], key=lambda m: NIVEAUX.index(m["niveau"]))[:5]]})
    return {"version": VERSION, "maj": commun.maintenant(), "artistes": lignes, "manques": {k: total.get(k, 0) for k in NIVEAUX},
            "questions": ouvertes(x["reg"]), "incoherences": len(incoherences(x))}


# ------------------------------------------------------------------------------------------ 7. passage et featuring
def qui_chante(voix: list[dict] | None, debut: float, fin: float) -> dict | None:
    """Secondes chantées par artiste dans [début, fin] d'après des annotations {"debut", "fin", "artistes": [...]}.
    None quand aucune annotation ne couvre le passage : on ne devine pas."""
    out: Counter = Counter()
    for v in voix or []:
        try:
            part = min(float(v["fin"]), fin) - max(float(v["debut"]), debut)
        except (KeyError, TypeError, ValueError):
            continue
        if part > 0:
            for a in v.get("artistes") or []:
                out[simplifier(a)] += part
    return dict(out) if out else None


def images_a_privilegier(principal: str, invites: list[str], debut: float, fin: float, voix: list[dict] | None = None,
                         impose: bool = False, images_invites: dict | None = None) -> dict:
    """Quel artiste montrer pendant ce passage (fonction pure, rien n'est branché au montage).
    - qui chante n'est pas connu → {"chante": "inconnu"} : images de l'artiste principal (sa bibliothèque), sans deviner ;
    - le principal chante (seul ou avec l'invité) → ses images ;
    - l'invité chante SEUL : passage imposé par la campagne → ses images si elles sont disponibles, autorisées et
      compatibles avec le brief (`images_invites` : {invité: {"disponibles": n, "autorisees": bool, "compatibles": bool}}),
      sinon celles du principal ; passage libre → mieux vaut un passage chanté par le principal (`changer_passage`)."""
    p = simplifier(principal)
    base = {"images": principal, "chante": "inconnu", "changer_passage": False, "raison": "aucune annotation de chant sur ce passage"}
    parts = qui_chante(voix, debut, fin)
    if parts is None:
        return base
    if parts.get(p):
        seul = len([k for k, v in parts.items() if v > 0]) == 1
        return {**base, "chante": "principal" if seul else "principal_et_invite", "raison": "l'artiste principal chante sur ce passage"}
    chanteur = max(parts, key=parts.get)
    nom = next((i for i in invites or [] if simplifier(i) == chanteur), None)
    if nom is None:
        return {**base, "chante": "autre", "raison": "voix annotée d'un artiste qui n'est ni le principal ni un invité"}
    if not impose:
        return {**base, "chante": "invite", "changer_passage": True, "raison": "passage libre chanté par l'invité seul : préférer un passage du principal"}
    etat = next((v for k, v in (images_invites or {}).items() if simplifier(k) == chanteur), None) or {}
    if etat.get("disponibles") and etat.get("autorisees") is True and etat.get("compatibles") is True:
        return {"images": nom, "chante": "invite", "changer_passage": False, "raison": "passage imposé chanté par l'invité seul : ses images autorisées"}
    motif = "pas d'image de l'invité" if not etat.get("disponibles") else "droits des images de l'invité à vérifier" \
        if etat.get("autorisees") is not True else "images de l'invité non confirmées compatibles avec le brief"
    return {**base, "chante": "invite", "raison": f"passage imposé chanté par l'invité seul, {motif} : images du principal"}


def classer_passages(passages: list[dict], principal: str, voix: list[dict] | None = None) -> list[dict]:
    """Ordre de préférence : passages IMPOSÉS par la campagne d'abord (ordre d'origine gardé), puis les passages où le
    principal chante le plus. Sans annotation de chant, l'ordre d'origine est gardé (rien n'est deviné)."""
    def part(q):
        parts = qui_chante(voix, float(q.get("debut") or 0), float(q.get("fin") or 0))
        if parts is None:
            return 0.5
        return parts.get(simplifier(principal), 0) / (sum(parts.values()) or 1)
    return [q for _, _, q in sorted(((0 if q.get("impose") else 1, -part(q), i), i, q) for i, q in enumerate(passages or []))]


def images_invite(invite: str, campagne: str, x: dict) -> dict:
    """Images d'un invité d'après les données existantes : ressources de la CAMPAGNE (autorisées par le brief) et fichiers
    annotés comme le montrant. Hors brief, les droits restent à vérifier séparément (`autorisees` : None)."""
    s = simplifier(invite)
    du_brief = [mid for mid, f in x["medias"].items() if isinstance(f, dict) and campagne in (f.get("campagnes") or [])
                and f.get("genre") == "video" and s in {simplifier(a) for a in [f.get("artiste"), *(f.get("artistes") or [])]}]
    annotes = sorted(n for n, a in x["annotations"].items() if isinstance(a, dict) and s in (
        {simplifier(z) for z in a.get("artistes") or []} | {simplifier(z) for p in a.get("passages") or [] for z in p.get("artistes") or []}))
    ailleurs = len(x["banque"].get(f"banque-{s}") or {})
    return {"disponibles": len(du_brief) + len(annotes) + ailleurs, "du_brief": du_brief, "annotes": annotes, "hors_brief": ailleurs,
            "autorisees": True if du_brief else None, "compatibles": None}


# ------------------------------------------------------------------------------------------ commande
def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Fiches artistes : compteurs seulement (aucun nom dans les journaux)")
    p.add_argument("--synchroniser", action="store_true", help="met à jour data/artistes.json (rien d'autre n'est écrit)")
    p.add_argument("--studio", action="store_true", help="écrit la vue privée data/artistes_vue.json (lue par Studio)")
    a = p.parse_args(argv)
    faits = synchroniser() if a.synchroniser else []
    x = contexte()
    vue = pour_studio(x)
    if a.studio:
        commun.ecrire(commun.DATA / "artistes_vue.json", vue)
    print("ARTISTES", json.dumps({"fiches": len(vue["artistes"]), "provisoires": sum(1 for f in vue["artistes"] if f["statut"] == "provisoire"),
                                  "changements": len(faits), "questions": len(vue["questions"]), "manques": vue["manques"],
                                  "incoherences": vue["incoherences"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
