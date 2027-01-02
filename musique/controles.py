"""Contrôles avant stockage et avant publication.

Au montage  : pas de son → rejet ; vidéo trop courte → rejet ; nudité certaine → bloquée, doute → à vérifier.
À la publication : l'artiste DOIT avoir `accord: true` dans config/reglages.json, sinon publication refusée.
"""
from __future__ import annotations

from pathlib import Path

from . import montage


def son_et_duree(video: Path, duree_min: float) -> list[str]:
    """Liste des problèmes bloquants (vide = OK)."""
    pb = []
    info = montage.infos_video(video)
    if not info["son"]:
        pb.append("pas de piste son")
    else:
        vol = montage.volume_max(video)
        silence = montage.plus_long_silence(video)
        if vol < -35 or silence >= 8:
            pb.append(f"pas de son ({silence:.0f} s sans son, volume max {vol:.0f} dB)")
    if info["duree"] < duree_min - 0.5:
        pb.append(f"trop courte ({info['duree']:.1f} s < {duree_min:.0f} s)")
    if (info["largeur"], info["hauteur"]) != (montage.LARGEUR, montage.HAUTEUR):
        pb.append(f"mauvais format {info['largeur']}×{info['hauteur']}")
    return pb


def nudite(video: Path, log=print) -> dict:
    try:
        from . import nudite as nd
        r = nd.analyser(video)
        if r["nudite"]:
            log(f"   ⚠ nudité certaine ({r['images']} image(s)) → jamais publiée", "alerte")
        elif r["doute"]:
            log(f"   ? nudité possible ({r['images']} image(s)) → à vérifier à l'œil avant publication", "alerte")
        return {"nudite": r["nudite"], "nudite_doute": r["doute"], "nudite_images": r["images"],
                "nudite_secondes": r["secondes"]}
    except Exception as e:
        log(f"   vérification nudité impossible ({e}) → à vérifier à l'œil", "alerte")
        return {"nudite": False, "nudite_doute": True, "nudite_images": 0, "nudite_secondes": []}


def typo(compte: str, decision: dict, fichier=None) -> str:
    """Diagnostic typographique d'une vidéo à partir de la preuve de rendu attachée
    (`decision['preuve_typo']`) et du master. Réutilise musique.controle_typo. Lecture seule."""
    from . import controle_typo
    return controle_typo.diagnostic(compte, decision.get("preuve_typo"), fichier)


# Diagnostics qui empêchent clairement de publier (mauvais compte ou rendu non conforme).
_TYPO_BLOQUANTS = {"A_REFAIRE", "COMPTE_A_VERIFIER"}


def compte_du_style(c: dict, cfg: dict | None = None) -> str:
    """Compte auquel appartient l'écriture de la vidéo ("" si aucune identité n'est notée : anciennes vidéos).
    L'appartenance vient des réglages (`identites`), plus d'une liste écrite ici."""
    from .comptes_regles import styles_des_comptes
    return "" if c.get("essai") else styles_des_comptes(cfg).get(c.get("identite") or "", "")


def publiable(c: dict, fiche: dict, decision: dict, typo_diag: str | None = None) -> list[str]:
    """Raisons qui empêchent la publication (vide = publiable).
    `typo_diag` : diagnostic typographique précalculé (voir typo()) ; il n'est pris en compte
    que lorsque l'appelant l'a activé (réglage `controle_typo.bloquant`), pour ne pas bloquer
    tout le stock tant que les preuves de rendu ne sont pas produites."""
    pb = []
    if fiche.get("accord") is not True:
        pb.append(f"pas d'accord de l'artiste {fiche.get('nom', '?')} (accord ≠ true dans les réglages)")
    if c.get("essai"):
        pb.append("vidéo d'essai (identité visuelle) : jamais publiée")
    if c.get("nudite"):
        pb.append("nudité certaine")
    if c.get("nudite_doute") and not decision.get("nudite_ok"):
        pb.append("nudité possible, pas encore vérifiée")
    if (c.get("silence_max") or 0) >= 8:
        pb.append("passage muet")
    if c.get("visuels_autorises") is False:
        pb.append("visuels non autorisés")
    # 31/12 : une vidéo montée pour un compte (style, écriture) ne part jamais sur l'autre.
    nom = lambda x: str(x or "").lower().lstrip("@")  # noqa: E731
    cible, prevu = nom(c.get("compte_cible")), nom(decision.get("chaine") or decision.get("chaine_prevue"))
    if cible and prevu and cible != prevu:
        pb.append(f"compte à confirmer : montée pour @{cible}, prévue sur @{prevu}")
    # 31/12 : sans compte noté, l'écriture dit pour quel compte la vidéo a été faite (rose = Bon4, orange = Bon1).
    style = compte_du_style(c)
    from .comptes_regles import comptes_a_ecriture
    if style and prevu in comptes_a_ecriture() and prevu != style:
        pb.append(f"écriture du compte @{style}, prévue sur @{prevu}")
    # 31/12 (chantier 4) : ouverture incertaine → il faut l'accord du propriétaire, jamais une validation automatique.
    if (c.get("ouverture") or {}).get("a_verifier") and not decision.get("ouverture_ok") and (
            decision.get("statut") != "approuve" or decision.get("approuve_par") in ("exception", "auto")):
        pb.append("ouverture à vérifier : " + (c["ouverture"].get("motif") or "artiste non confirmé"))
    # 31/12 : paroles incertaines → jamais publiées sans la case « paroles relues » cochée par le propriétaire.
    # 01/01 : ou jugées assez fiables par la validation automatique (niveau orange), tant qu'elle est allumée.
    if c.get("paroles_a_verifier") and not decision.get("paroles_ok") and not (
            decision.get("paroles_ok_auto") and decision.get("approuve_par") == "auto"):
        pb.append("paroles incertaines : à relire avant publication")
    # 31/12 (V4, réglage agence.controle_paroles_v4, éteint par défaut) : texte gravé ≠ paroles corrigées depuis.
    elif c.get("controle_paroles_v4") and not decision.get("paroles_ok"):
        from .paroles_verifiees import motif
        raison = motif(c)
        if raison:
            pb.append(raison)
    if typo_diag in _TYPO_BLOQUANTS:
        pb.append(f"typographie non conforme ({typo_diag})")
    return pb


# ------------------------------------------------------------------ contrôle qualité AVANT la salle (25/12)
def avant_salle(c: dict, cfg: dict | None = None) -> dict:
    """Une vidéo n'entre dans la salle que si TOUT est bon : durée 30–45 s (sauf vidéo déjà montée), format
    1080×1920, 1re image et ensemble différents des vidéos du même son, extraits présents quand le mode en
    prévoit, aucune nudité, contraintes du brief respectées. Sinon elle est ÉCARTÉE (jamais montrée, jamais
    programmée) et le chef d'agence en relance une autre."""
    cfg = cfg or {}
    q = cfg.get("controle_salle") or {}
    dmin, dmax = q.get("duree_min", 30), q.get("duree_max", 45)
    motifs = []
    d = float(c.get("duree") or 0)
    if not c.get("duree_libre") and not (dmin - 1 <= d <= dmax + 1):
        motifs.append(f"durée {d:.0f} s hors {dmin}–{dmax} s")
    if c.get("format") and c["format"] != "1080x1920":
        motifs.append(f"format {c['format']} (1080x1920 exigé)")
    if c.get("meme_debut"):
        motifs.append(f"1re image presque identique à {c['meme_debut']}")
    if c.get("quasi_doublon"):
        motifs.append(f"trop proche de {c['quasi_doublon']} ({int((c.get('ressemblance') or 0) * 100)} %)")
    plans = c.get("plans") or []
    if c.get("mode") == "base" and plans and not any(p.get("origine") != "base" for p in plans) \
            and q.get("extraits_obligatoires_base", True):
        motifs.append("aucun extrait ajouté (vidéo de base seule)")
    if c.get("nudite"):
        motifs.append("nudité certaine")
    motifs += (c.get("controle_export") or {}).get("motifs") or []      # 31/12 : mesuré dans le fichier exporté
    if (c.get("controle_paroles") or {}).get("etat") == "defectueux":
        motifs.append("paroles défectueuses")
    try:   # 28/12 : cohérence des univers (une seule série, pas de football + lifestyle…), 2e contrôle
        from . import univers
        motifs += univers.controle(c)
    except Exception:  # noqa: BLE001
        pass
    try:   # 28/12 (audit Gims) : jamais un artiste étranger au morceau
        from . import artistes_sources
        motifs += artistes_sources.controle(c)
    except Exception:  # noqa: BLE001 — données absentes (tests) : pas de blocage
        pass
    if c.get("interprete"):      # 02/01 : noté par le montage seulement si le réglage `images_interprete` est ouvert
        from . import interprete
        motifs += interprete.controle(c)
    for interdit in c.get("contraintes_brief") or []:
        if interdit == "texte" and c.get("texte") not in ("aucun", None):
            motifs.append("le brief interdit le texte sur la vidéo")
    return {"ok": not motifs, "motifs": motifs}
