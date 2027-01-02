"""Stratégie hybride d'un compte (02/01) : vidéos natives de la bibliothèque 2424 d'abord, montage personnalisé en secours.

Ne concerne QUE les comptes dont la stratégie principale des réglages est `bibliotheque_native`. Pour tous les autres
comptes ce module ne change rien (il n'est même pas consulté). Il ne fait que décider : aucun accès réseau, aucun envoi.

  - tant que la stratégie native n'est pas OPÉRATIONNELLE pour le compte (interrupteur `comptes.bibliotheque_native.actif`
    coupé, ou connecteur encore incapable de lire la version « avec » sous-titres), le chef ne commande AUCUN montage
    personnalisé pour lui : on n'installe pas le secours à la place de la stratégie principale. Le motif est affiché ;
  - une fois opérationnelle, campagne par campagne (les plus récentes d'abord si le compte le demande) :
      vidéos natives conformes et autorisées            → prises d'abord ;
      bibliothèque absente, vide, durablement inaccessible, rien d'exploitable, publication directe interdite
                                                        → montage personnalisé de secours pour CETTE campagne ;
      publication directe inconnue                      → bloquée, question posée au propriétaire, pas de bascule ;
      bibliothèque passagèrement inaccessible, ou version « avec » pas encore inventoriée → on attend, pas de bascule.
"""
from __future__ import annotations

from datetime import datetime

from . import bibliotheque_native as native
from . import fiches_comptes

MOTIFS = {
    "bibliotheque_native_coupee": "stratégie « bibliothèque native » pas encore ouverte (interrupteur coupé) : aucun montage commandé",
    "connecteur_sans_version_avec": "le connecteur ne lit pas encore la version « avec » sous-titres de la bibliothèque : "
                                    "aucun montage commandé",
}


def comptes_natifs(cfg: dict) -> list[str]:
    return [ch["nom"] for ch in cfg.get("chaines") or []
            if isinstance(ch, dict) and ch.get("nom") and fiches_comptes.strategie(cfg, ch["nom"])[0] == native.NATIVE]


def operationnelle(cfg: dict, compte: str) -> tuple[bool, str]:
    """(oui/non, motif si non). Opérationnelle = interrupteur ouvert ET connecteur capable de fournir la version « avec »."""
    if not native.active(cfg, compte):
        return False, "bibliotheque_native_coupee"
    if not native.CONNECTEUR_AVEC:
        return False, "connecteur_sans_version_avec"
    return True, ""


def secours_sans_natives(cfg: dict, compte: str) -> bool:
    """Réglage du compte `secours_sans_natives` (coupé par défaut) : montages permis tant que les natives ne sont pas lisibles."""
    ch = next((c for c in cfg.get("chaines") or [] if isinstance(c, dict) and c.get("nom") == compte), {})
    return ch.get("secours_sans_natives") is True


def _instant(t):
    try:
        d = datetime.fromisoformat(str(t).replace("Z", "+00:00"))
        return d if d.tzinfo else None
    except ValueError:
        return None


def priorite_nouvelles(cfg: dict, compte: str) -> dict:
    """Réglage du compte `priorite_nouvelles_campagnes` : {"jours": N, "bonus": B}. Absent ou invalide = coupé."""
    ch = next((c for c in cfg.get("chaines") or [] if isinstance(c, dict) and c.get("nom") == compte), {})
    p = ch.get("priorite_nouvelles_campagnes")
    if not isinstance(p, dict):
        return {"jours": 0, "bonus": 0.0}
    ok = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0  # noqa: E731
    return {"jours": p["jours"] if ok(p.get("jours")) else 0, "bonus": float(p["bonus"]) if ok(p.get("bonus")) else 0.0}


def age_jours(campagne: dict, now: datetime) -> float | None:
    """Jours depuis la détection de la campagne (`decouverte_le`). None si la date manque (jamais supposée récente)."""
    t = _instant(campagne.get("decouverte_le"))
    return None if t is None else max(0.0, (now - t).total_seconds() / 86400)


def bonus_nouveaute(cfg: dict, compte: str, campagne: dict, now: datetime) -> float:
    """Multiplicateur de la note d'une campagne pour CE compte : 1 + bonus le jour de la détection, qui redescend
    régulièrement jusqu'à 1 au bout de `jours`. Une campagne ancienne garde sa note entière : elle n'est jamais écartée."""
    p, age = priorite_nouvelles(cfg, compte), age_jours(campagne, now)
    if not p["jours"] or not p["bonus"] or age is None or age >= p["jours"]:
        return 1.0
    return 1.0 + p["bonus"] * (1 - age / p["jours"])


def vue_native(biblio: dict | None) -> dict | None:
    """Ce que la décision native doit voir d'une bibliothèque : l'inventaire vidéo par vidéo de la version « avec »
    (`inventaire_avec`). L'inventaire par onglet d'aujourd'hui ne décrit aucune vidéo : il ne prouve rien d'exploitable."""
    b = biblio or {}
    if not b or b.get("absente_le") or b.get("etat") in ("absente", "inaccessible") or b.get("erreur") or b.get("bibliotheque") is False:
        return biblio
    return {**b, "inventaire": b.get("inventaire_avec") or []}


def plan_compte(cfg: dict, compte: str, besoin: int, camps: dict, ouvertes: list[str], bibliotheques: dict,
                registre_natif: dict, now: datetime, jour: str | None = None) -> dict:
    """Plan du compte pour ce passage. `ouvertes` : campagnes actives permises à ce compte.
    Retour : {operationnelle, motif, natives, montages (secours permis), campagnes_secours, questions, attentes, detail}."""
    ok, motif = operationnelle(cfg, compte)
    out = {"operationnelle": ok, "motif": MOTIFS.get(motif, ""), "natives": 0, "montages": 0, "campagnes_secours": [],
           "questions": [], "attentes": [], "detail": {}}
    if not ok and secours_sans_natives(cfg, compte):
        # 02/01 : le compte est en service ; les natives déposées restent prioritaires au planning, le montage remplit le reste
        out.update(motif="vidéos natives pas encore lues automatiquement : montage personnalisé en secours",
                   campagnes_secours=list(ouvertes), montages=max(0, int(besoin)))
        return out
    if not ok:
        return out
    reste = max(0, int(besoin))
    ordre = sorted(ouvertes, key=lambda cid: (-bonus_nouveaute(cfg, compte, camps[cid], now), ouvertes.index(cid)))
    for cid in ordre:
        b = (bibliotheques or {}).get(cid)
        if b and not b.get("absente_le") and "inventaire_avec" not in b and b.get("etat") not in ("absente", "inaccessible") \
                and not b.get("erreur") and b.get("bibliotheque") is not False:
            out["attentes"].append(cid)
            out["detail"][cid] = {"mode": native.NATIVE, "motif": "version_avec_non_inventoriee", "natives": 0}
            continue
        d = native.decider(cfg, compte, cid, camps[cid], vue_native(b), registre_natif or {}, reste, now, jour)
        n = len(d["videos"])
        out["detail"][cid] = {"mode": d["mode"], "motif": d["motif"], "natives": n,
                              "couleurs": [v.get("couleur") for v in d["videos"]]}
        out["natives"] += n
        reste -= n
        if d.get("a_confirmer"):
            out["questions"].append(cid)
        elif d.get("attendre"):
            out["attentes"].append(cid)
        elif d.get("bascule") and d["mode"] == native.MONTAGE:
            out["campagnes_secours"].append(cid)
    out["montages"] = max(0, reste) if out["campagnes_secours"] else 0
    return out


def appliquer(cfg: dict, besoins: dict, camps: dict, ouvertes, now: datetime, bibliotheques: dict | None = None,
              registre_natif: dict | None = None) -> dict:
    """Ajuste les besoins de PRODUCTION des comptes à stratégie native (les autres ne sont pas touchés) :
    `a_produire` devient le nombre de montages de secours permis, `besoin_total` garde le besoin d'origine et
    `strategie` le plan. `ouvertes(nom)` → campagnes actives permises au compte. Retour : {compte: campagnes de secours}."""
    secours = {}
    natifs = [n for n in comptes_natifs(cfg) if n in besoins]
    if not natifs:
        return secours
    if bibliotheques is None or registre_natif is None:
        from .commun import DATA, lire
        if bibliotheques is None:
            bibliotheques = (lire(DATA / "bibliotheque_2424.json", {}) or {}).get("campagnes") or {}
        if registre_natif is None:
            registre_natif = lire(DATA / "bibliotheque_native.json", {}) or {}
    for nom in natifs:
        b = besoins[nom]
        plan = plan_compte(cfg, nom, b.get("a_produire", 0), camps, list(ouvertes(nom)), bibliotheques, registre_natif, now)
        b["besoin_total"], b["strategie"] = b.get("a_produire", 0), plan
        b["a_produire"] = min(b.get("a_produire", 0), plan["montages"])
        secours[nom] = set(plan["campagnes_secours"])
    return secours
