"""Connexion Buffer de chaque compte TikTok (chantier 1A, 31/12) : une clé ACCEPTÉE ne prouve rien, il faut qu'elle
ouvre LE BON compte.

Pour chaque compte actif, avec sa propre clé :
  1. clé acceptée par Buffer ;                     sinon `cle_refusee` (ou `injoignable` : panne, réseau)
  2. la chaîne TikTok attendue (`buffer_id` des réglages) est dans ce compte Buffer ;       sinon `mauvais_compte`
  3. elle porte le nom du compte configuré ;                                                sinon `mauvais_compte`
  4. aucune autre clé n'ouvre la même chaîne attendue par un autre compte ;                 sinon `mauvais_compte`
  5. la chaîne est connectée et non verrouillée (prête à programmer).                       sinon `deconnecte`
Un compte qui échoue à une seule étape a `ok: false` : il sort de la capacité, du planning et des envois jusqu'au
contrôle suivant réussi. Lecture seule. Ni clé ni identifiant dans le résultat ou le journal (le journal est public).
"""
from __future__ import annotations

from datetime import datetime

MESSAGES = {"cle_refusee": "clé Buffer refusée", "injoignable": "Buffer injoignable, connexion non prouvée",
            "mauvais_compte": "la clé ouvre un autre compte", "deconnecte": "TikTok déconnecté dans Buffer",
            "verrouille": "chaîne verrouillée dans Buffer", "non_configure": "chaîne Buffer absente des réglages"}


def nom_simple(n) -> str:
    return str(n or "").strip().lower().lstrip("@")


def lire_canaux(client) -> list[dict]:
    return [c for o in client.organisations() for c in client.canaux(o["id"])]


def controler(ch: dict, client, attendus: dict) -> dict:
    """État d'UN compte. `attendus` : {buffer_id: nom du compte} de tous les comptes configurés."""
    if not ch.get("buffer_id"):
        return {"ok": False, "etat": "non_configure"}
    try:
        canaux = lire_canaux(client)
    except Exception as e:  # noqa: BLE001
        texte = str(e)
        refusee = any(x in texte for x in ("401", "403", "clé Buffer absente"))
        return {"ok": False, "etat": "cle_refusee" if refusee else "injoignable",
                "detail": "401" if "401" in texte else type(e).__name__}
    canal = next((c for c in canaux if c.get("id") == ch["buffer_id"]), None)
    if canal is None:
        autres = sorted({attendus[c["id"]] for c in canaux if c.get("id") in attendus})
        return {"ok": False, "etat": "mauvais_compte", **({"ouvre": autres[0]} if autres else {})}
    if canal.get("service") not in (None, ch.get("service", "tiktok")) or (
            canal.get("name") and nom_simple(canal["name"]) != nom_simple(ch["nom"])):
        return {"ok": False, "etat": "mauvais_compte"}
    try:
        e = client.etat_canal(ch["buffer_id"])
    except Exception as x:  # noqa: BLE001 — sans preuve que la chaîne est connectée, le compte n'est pas utilisable
        return {"ok": False, "etat": "injoignable", "detail": type(x).__name__}
    if e.get("isDisconnected"):
        return {"ok": False, "etat": "deconnecte"}
    if e.get("isLocked"):
        return {"ok": False, "etat": "verrouille"}
    return {"ok": True, "etat": "ok"}


def message(etat: dict) -> str:
    if etat.get("etat") == "mauvais_compte" and etat.get("ouvre"):
        return f"la clé ouvre {etat['ouvre']} à la place"
    m = MESSAGES.get(etat.get("etat"), "connexion Buffer non prouvée")
    return m + (f" ({etat['detail']})" if etat.get("detail") else "")


def cle_partagee(cfg: dict, a: dict, b: dict) -> bool:
    """Un même compte Buffer peut porter plusieurs canaux : deux comptes configurés peuvent alors partager LE MÊME
    secret, à condition d'avoir chacun son canal. Coupé par défaut (`comptes.cle_partagee` absent ou autre que true) :
    une clé commune reste alors une erreur de configuration, comme avant. Le canal de chacun est de toute façon
    recontrôlé (présent dans ce compte Buffer, bon nom, connecté) par `controler`."""
    r = cfg.get("comptes")
    return (isinstance(r, dict) and r.get("cle_partagee") is True
            and bool(a.get("buffer_id")) and bool(b.get("buffer_id")) and a["buffer_id"] != b["buffer_id"])


def verifier(cfg: dict, precedent: dict, maintenant: datetime, client) -> dict:
    """Contrôle tous les comptes actifs. `depuis` = début de l'état actuel (une seule alerte par panne)."""
    le = maintenant.isoformat(timespec="seconds")
    actifs = [c for c in cfg.get("chaines", []) if c.get("actif")]
    attendus = {c["buffer_id"]: c["nom"] for c in cfg.get("chaines", []) if c.get("buffer_id")}
    out = {k: v for k, v in (precedent or {}).items()}
    ancien_cle = client.CLE
    try:
        for ch in actifs:
            client.CLE = ch.get("buffer_cle") or "BUFFER_API_KEY_MUSIQUE"
            memes = [c["nom"] for c in actifs if c is not ch and (
                ((c.get("buffer_cle") or "BUFFER_API_KEY_MUSIQUE") == client.CLE and not cle_partagee(cfg, ch, c))
                or (ch.get("buffer_id") and c.get("buffer_id") == ch["buffer_id"]))]
            e = {"ok": False, "etat": "mauvais_compte", "ouvre": memes[0]} if memes else controler(ch, client, attendus)
            avant = (precedent or {}).get(ch["nom"]) or {}
            meme = avant.get("ok") == e["ok"] and avant.get("etat", e["etat"]) == e["etat"]
            e.update(le=le, depuis=(avant.get("depuis") or avant.get("le") or le) if meme else le)
            if not e["ok"]:
                e["erreur"] = message(e)
            out[ch["nom"]] = e
    finally:
        client.CLE = ancien_cle
    return out
