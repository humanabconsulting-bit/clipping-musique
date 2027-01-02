"""Ce que le moteur sait des comptes vient des RÉGLAGES, plus d'aucune liste écrite dans le code (02/01).

  comptes_musique(cfg)      comptes TikTok configurés (`chaines`) : seuls leurs liens entrent dans les soumissions
  styles_des_comptes(cfg)   {écriture: compte} d'après `identites` (profil du compte + ses anciens profils notés)
  identite(cfg, compte)     fiche d'identité du compte ({} si absente)
  reference_typo(cfg, c)    référence typographique du compte d'après son écriture (None = compte à vérifier)
Un compte inconnu des réglages n'appartient à aucune liste : rien n'est soumis, contrôlé conforme ni monté pour lui.
Sans `cfg`, ce sont les réglages courants (dépôt de données, sinon le modèle d'exemple) qui sont lus.
"""
from __future__ import annotations

ROSE, ORANGES, BLEU = "calligraphie_rose", ("neon_rouge", "orange_kinetic"), "neon_bleu"
# Référence typographique d'une ÉCRITURE (propriété du style, pas d'un compte). Le bleu : sa teinte.
REFERENCE_DU_PROFIL = {ROSE: "M0176", "neon_rouge": "A6", "orange_kinetic": "A6"}
_CACHE: dict = {}


def simple(nom) -> str:
    return str(nom or "").strip().lower().lstrip("@")


def courant(cfg: dict | None = None) -> dict:
    """Réglages donnés, sinon ceux du dépôt de données (relus seulement quand le fichier change)."""
    if cfg is not None:
        return cfg
    from . import commun
    chemin = commun.CONFIG if commun.CONFIG.exists() else commun.CONFIG_EXEMPLE
    try:
        cle = (str(chemin), chemin.stat().st_mtime_ns, chemin.stat().st_size)
    except OSError:
        return {}
    if _CACHE.get("cle") != cle:
        _CACHE.update(cle=cle, cfg=commun.reglages())
    return _CACHE["cfg"]


def comptes_musique(cfg: dict | None = None) -> tuple[str, ...]:
    """Noms (« @compte », minuscules) des comptes TikTok des réglages, actifs ou non : un compte suspendu garde ses liens."""
    return tuple(str(ch["nom"]).lower() for ch in courant(cfg).get("chaines") or []
                 if isinstance(ch, dict) and str(ch.get("nom") or "").startswith("@") and ch.get("service", "tiktok") == "tiktok")


def identite(cfg: dict | None, compte) -> dict:
    n = simple(compte)
    for nom, fiche in (courant(cfg).get("identites") or {}).items():
        if n and simple(nom) == n and isinstance(fiche, dict):
            return fiche
    return {}


def _profils(fiche: dict) -> list[str]:
    """Écriture actuelle du compte, puis ses anciennes écritures notées dans sa fiche (anciennes vidéos)."""
    return [p for p in [fiche.get("profil")] + [v.get("profil") for v in fiche.values() if isinstance(v, dict)] if p]


def styles_des_comptes(cfg: dict | None = None) -> dict[str, str]:
    """{écriture: compte}. Une écriture portée par deux comptes n'en désigne aucun (rien n'est deviné)."""
    vus: dict[str, set] = {}
    for nom, fiche in (courant(cfg).get("identites") or {}).items():
        if isinstance(fiche, dict):
            for p in _profils(fiche):
                vus.setdefault(p, set()).add(simple(nom))
    return {p: next(iter(c)) for p, c in vus.items() if len(c) == 1}


def comptes_a_ecriture(cfg: dict | None = None) -> set[str]:
    """Comptes concernés par le garde-fou « écriture d'un compte prévue sur un autre » : ceux qui ont une identité ou une chaîne."""
    c = courant(cfg)
    return {simple(n) for n in (c.get("identites") or {})} | {simple(ch.get("nom")) for ch in c.get("chaines") or [] if isinstance(ch, dict)}


def reference_du_profil(fiche: dict) -> str | None:
    p = fiche.get("profil")
    if p == BLEU:
        from . import bleu_a6
        t = fiche.get("teinte") or bleu_a6.TEINTE_RETENUE
        return t if t == bleu_a6.TEINTE_RETENUE else None      # seule teinte validée par le propriétaire et contrôlée à l'export
    return REFERENCE_DU_PROFIL.get(p)


def reference_typo(cfg: dict | None, compte) -> str | None:
    return reference_du_profil(identite(cfg, compte))


def identite_du_compte(cfg: dict, compte: str, force: str = "") -> dict:
    """Profil graphique : --identite (essai) > profil du compte s'il est ACTIF > style habituel."""
    profils = cfg.get("identites") or {}
    fiche = dict(profils.get(compte) or {})
    # réglages modifiés dans Clipping Studio (data/identites.json) : ils passent devant config/reglages.json
    try:
        from .commun import DATA, lire
        fiche.update((lire(DATA / "identites.json", {}) or {}).get(compte) or {})
    except Exception:  # noqa: BLE001
        pass
    if force:      # un autre profil que celui du compte : ses propres réglages par défaut, pas ceux du compte
        return {**fiche, "profil": force} if fiche.get("profil") == force else {"profil": force}
    if fiche.get("actif") is True and fiche.get("profil"):
        if fiche["profil"] == "neon_bleu":
            from . import bleu_a6
            if (fiche.get("teinte") or bleu_a6.TEINTE_RETENUE) != bleu_a6.TEINTE_RETENUE:      # seule teinte validée et contrôlée
                return {"profil": "", "bloque": f"compte {compte} : teinte bleue non validée dans son identité, montage refusé"}
        return fiche
    if not str(compte or "").strip():
        return {"profil": "calligraphie_rose"}      # aucun compte demandé : style habituel, comme avant
    # 02/01 : un compte sans identité ACTIVE ne monte plus jamais en rose par défaut
    return {"profil": "", "bloque": f"compte {compte} sans identité visuelle active dans les réglages (« identites », "
                                    "actif: true) : montage refusé, aucune écriture par défaut"}
