"""Archivage de la salle de projection (29/12, demandé par le propriétaire) — RÉVERSIBLE.

Une vidéo archivée sort seulement de l'affichage de la salle (fiche retirée à la synchro, plus d'aperçu envoyé) :
rien n'est supprimé (maître, décision, statistiques, lien TikTok, empreintes restent dans le dépôt de données et
dans Clipping Studio). Pour la remettre : l'ajouter à `garder` dans data/archives_salle.json, puis synchroniser.

Règles automatiques :
  publication confirmée (lien TikTok ou fichier retiré du tampon après publication) → archivée
  remplacée / écartée → archivée ; refusée → archivée
  essai (démonstration) de plus de 7 jours → archivée
  références protégées (config/reglages.json → references_protegees) → JAMAIS archivées
Archivage à la main : data/archives_salle.json → {"archiver": {"M0123": "motif"}, "garder": ["M0456"]}.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

PROTEGEES_DEFAUT = ("M0050", "M0137", "M0143", "M0164", "M0166", "M0175", "M0176", "M0177", "M0178", "M0183")
DELAI_ESSAI = timedelta(days=7)


def _date(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def protegees(cfg: dict) -> set[str]:
    return set(cfg.get("references_protegees") or PROTEGEES_DEFAUT)


def motif(c: dict, dec: dict, cfg: dict, manuel: dict, maintenant: datetime | None = None) -> str:
    """Motif d'archivage de la vidéo, ou "" si elle reste dans la salle."""
    code = c.get("code", "")
    if code in protegees(cfg) or code in set(manuel.get("garder") or []):
        return ""
    if code in (manuel.get("archiver") or {}):
        return manuel["archiver"][code] or "archivée à la main"
    statut = dec.get("statut") or c.get("statut")
    if c.get("remplacee_par") or statut == "remplace":
        return "remplacée"
    if c.get("ecartee") or dec.get("ecartee"):
        return "écartée"
    if statut == "rejete":
        return "refusée"
    if statut == "publie" and (dec.get("lien_tiktok") or dec.get("cloud_supprime")):
        return "publication confirmée"
    if c.get("essai") or dec.get("essai"):
        faite = _date(c.get("traite_le"))
        if faite and (maintenant or datetime.now(timezone.utc)) - faite > DELAI_ESSAI:
            return "démonstration terminée"
    return ""
