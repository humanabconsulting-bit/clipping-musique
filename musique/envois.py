"""Aucun double envoi à Buffer (chantier 3, étape C ; tests 3 et 4).

Avant : si Buffer acceptait une vidéo mais que sa réponse se perdait, ou si le passage s'arrêtait avant
l'enregistrement final, le passage suivant renvoyait la même vidéo.

1. l'INTENTION est enregistrée hors du passage (branche `releves`, fichier intentions.json) AVANT l'appel ;
2. Buffer est relu juste avant : vidéo déjà là → reprise telle quelle, jamais renvoyée ;
3. résultat incertain → relu avant tout nouvel essai, 2 essais au plus, sinon « à vérifier ».
"""
from __future__ import annotations

from datetime import datetime, timedelta

ESSAIS_MAX = 2
DELAI = timedelta(minutes=10)       # laisse à Buffer le temps de rendre visible un post accepté
MARGE = timedelta(minutes=2)
MORTS = {"error", "failed", "draft"}


class AVerifier(RuntimeError):
    """Résultat inconnu : ne rien renvoyer, prévenir."""


class Attendre(RuntimeError):
    """Pas maintenant : le passage suivant revérifie."""


def _d(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else None
    except ValueError:
        return None


def cle(code: str, chaine: str, quand: datetime) -> str:
    """Identifiant unique de l'opération : même vidéo + même compte + même créneau = même envoi."""
    return f"{code}|{chaine}|{quand.isoformat()}"


def _texte(t) -> str:
    return " ".join(str(t or "").split())


def trouver(posts: list[dict], canal: str, texte: str, quand: datetime) -> tuple[dict | None, bool]:
    """(post de CETTE vidéo, créneau occupé par autre chose). Un compte n'a qu'un post par créneau."""
    occupe = False
    for p in posts:
        t = _d(p.get("dueAt"))
        if p.get("channelId") not in (None, canal) or t is None or abs(t - quand) > MARGE or p.get("status") in MORTS:
            continue
        if _texte(p.get("text")) == _texte(texte):
            return p, False
        occupe = True
    return None, occupe


def envoyer(*, code: str, chaine: str, canal: str, texte: str, quand: datetime, maintenant: datetime,
            lire_posts, creer, intentions: dict, sauver) -> tuple[str, bool]:
    """→ (identifiant du post, déjà présent ?). `lire_posts` et `creer` appellent Buffer ; `sauver` enregistre les
    intentions de façon durable et lève une erreur si c'est impossible (alors rien n'est envoyé)."""
    k = cle(code, chaine, quand)
    i = intentions.get(k)
    try:
        posts = lire_posts()
    except Exception as e:  # noqa: BLE001
        raise Attendre(f"file Buffer illisible ({type(e).__name__}) : rien envoyé") from e
    p, occupe = trouver(posts, canal, texte, quand)
    if p:
        intentions[k] = {**(i or {}), "etat": "confirmee", "post": p["id"], "confirmee_le": maintenant.isoformat()}
        try:
            sauver()
        except Exception:  # noqa: BLE001 — la vidéo est bien chez Buffer : l'enregistrement normal suffit
            pass
        return p["id"], True
    if occupe:
        raise AVerifier("créneau déjà occupé dans Buffer par un autre post")
    if i and i.get("etat") == "confirmee":
        raise AVerifier("envoi confirmé auparavant mais absent de Buffer (annulé à la main ?)")
    if i:
        t = _d(i.get("le"))
        if t and maintenant - t < DELAI:
            raise Attendre("envoi précédent trop récent : revérifié au prochain passage")
        if i.get("essais", 1) >= ESSAIS_MAX:
            raise AVerifier(f"{ESSAIS_MAX} essais sans confirmation de Buffer")
    intentions[k] = {"etat": "en_cours", "le": maintenant.isoformat(), "essais": (i or {}).get("essais", 0) + 1}
    try:
        sauver()                                  # durable AVANT l'appel externe
    except Exception as e:  # noqa: BLE001
        if i is None:
            intentions.pop(k)
        else:
            intentions[k] = i
        raise Attendre(f"intention non enregistrée ({type(e).__name__}) : rien envoyé") from e
    try:
        pid = creer()
    except Exception:
        # Réponse perdue ? On relit tout de suite ; sinon l'intention reste « en cours » pour le prochain passage.
        try:
            p, _ = trouver(lire_posts(), canal, texte, quand)
        except Exception:  # noqa: BLE001
            p = None
        if not p:
            raise
        pid = p["id"]
    intentions[k].update(etat="confirmee", post=pid, confirmee_le=maintenant.isoformat())
    try:
        sauver()
    except Exception:  # noqa: BLE001 — l'intention reste « en cours » : relue dans Buffer au prochain passage
        pass
    return pid, False
