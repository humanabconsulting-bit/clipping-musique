"""Aucun double envoi à Buffer (chantier 3 ; renforcé le 31/12 après l'audit de Codex).

1. L'opération est RÉSERVÉE hors du passage (branche `releves`, intentions.json) AVANT l'appel : la réservation est
   atomique, donc de deux passages simultanés un seul peut créer le post, même si les deux ont lu une file vide.
2. L'opération = une vidéo sur un compte, quel que soit le créneau : changer l'heure ne permet pas un 2e envoi.
3. Réponse perdue → « Publication à vérifier ». Ne pas voir le post ne prouve RIEN, quel que soit le délai : aucun
   nouvel essai automatique. Seules preuves d'absence : un refus explicite de Buffer, une annulation faite par nous,
   ou la réponse du propriétaire dans Studio (et la file est relue quand même juste avant).
4. Un post n'est reconnu que par son compte, son heure et son média ; sans média lisible, par une légende qu'aucune
   autre de nos vidéos n'utilise. Un post déjà rattaché à une autre vidéo n'est jamais repris.
"""
from __future__ import annotations

from datetime import datetime, timedelta

ESSAIS_MAX = 2                      # seulement après un refus explicite
MARGE = timedelta(minutes=2)
MORTS = {"error", "failed", "draft"}
LIBRES = ("annulee", "refusee")     # états où l'absence du post est certaine


class AVerifier(RuntimeError):
    """Résultat inconnu : ne rien renvoyer, prévenir (« Publication à vérifier »)."""


class Attendre(RuntimeError):
    """Pas maintenant : le passage suivant revérifie."""


class Refus(RuntimeError):
    """Buffer a répondu NON : aucun post créé, c'est certain."""


def _d(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else None
    except ValueError:
        return None


def cle(code: str, chaine: str) -> str:
    return f"{code}|{chaine}"


def _texte(t) -> str:
    return " ".join(str(t or "").split())


def chercher(posts: list[dict], *, code: str, canal: str, texte: str, quand: datetime, legende_unique: bool = False,
             connus: dict | None = None, apres: timedelta = MARGE, ancien_ok: bool = False) -> tuple[dict | None, list[dict], bool]:
    """(post certain, posts possibles à cette heure, heure prise par une autre vidéo)."""
    possibles, autre = [], False
    for p in posts:
        if p.get("channelId") not in (None, canal) or p.get("status") in MORTS:
            continue
        t = _d(p.get("dueAt") or p.get("sentAt"))
        a_l_heure = t is not None and quand - MARGE <= t <= quand + apres
        if p.get("status") == "sent" and t and t < quand - timedelta(hours=24) and ancien_ok:
            continue                            # republication demandée à la main d'une vidéo sortie avant
        proprietaire, media = (connus or {}).get(p.get("id")), str(p.get("media") or "")
        if proprietaire and proprietaire != code:
            autre = autre or a_l_heure
        elif code in (proprietaire, media):
            if a_l_heure:
                return p, [p], False
            possibles.append(p)                 # la même vidéo, à une autre heure : jamais un 2e envoi en silence
        elif media:
            autre = autre or a_l_heure
        elif a_l_heure:
            if _texte(p.get("text")) == _texte(texte):
                possibles.append(p)
            else:
                autre = True
    sur = possibles[0] if len(possibles) == 1 and legende_unique and not possibles[0].get("media") and not autre else None
    return sur, possibles, autre


def envoyer(*, code: str, chaine: str, canal: str, texte: str, quand: datetime, maintenant: datetime, lire_posts, creer,
            memoire, legende_unique: bool = False, connus: dict | None = None, immediat: bool = False) -> tuple[str, bool]:
    """→ (identifiant du post, déjà présent ?). `memoire` : releves.Intentions (lire, reserver, noter)."""
    k = cle(code, chaine)
    try:
        i = memoire.lire(k)
    except Exception as e:  # noqa: BLE001
        raise Attendre(f"mémoire des envois illisible ({type(e).__name__}) : rien envoyé") from e
    try:
        posts = lire_posts()
    except Exception as e:  # noqa: BLE001
        raise Attendre(f"file Buffer illisible ({type(e).__name__}) : rien envoyé") from e
    trouve = lambda l: chercher(l, code=code, canal=canal, texte=texte, quand=quand, legende_unique=legende_unique,  # noqa: E731
                                connus=connus, apres=timedelta(minutes=30) if immediat else MARGE, ancien_ok=immediat)
    ancienne = immediat and i and i.get("etat") == "confirmee" and (_d(i.get("le")) or maintenant) < maintenant - timedelta(hours=24)
    p, possibles, autre = trouve(posts)
    if p and not immediat:
        memoire.noter(k, etat="confirmee", post=p["id"], quand=quand.isoformat(), confirmee_le=maintenant.isoformat())
        return p["id"], True
    if i and i.get("etat") not in LIBRES and not ancienne:
        raise AVerifier("envoi confirmé auparavant mais absent de Buffer" if i.get("etat") == "confirmee"
                        else "un premier envoi est resté sans réponse")
    if possibles or autre and not immediat:
        raise AVerifier("un post semblable existe déjà dans Buffer" if possibles else "heure déjà prise dans Buffer par un autre post")
    if i and i.get("etat") == "refusee" and i.get("essais", 1) >= ESSAIS_MAX:
        raise AVerifier(f"{ESSAIS_MAX} refus de Buffer")
    try:
        prise = memoire.reserver(k, i, {"etat": "en_cours", "le": maintenant.isoformat(), "quand": quand.isoformat(),
                                       "essais": (i.get("essais", 0) if i and i.get("etat") == "refusee" else 0) + 1})
    except Exception as e:  # noqa: BLE001
        raise Attendre(f"réservation non enregistrée ({type(e).__name__}) : rien envoyé") from e
    if not prise:
        raise Attendre("un autre passage s'occupe déjà de cette vidéo")
    try:
        pid = creer()
    except Refus as e:
        _noter(memoire, k, etat="refusee", motif=str(e)[:160])
        raise
    except Exception as e:
        # Réponse perdue ? On relit une fois. Rien vu ≠ rien créé : l'opération reste réservée.
        try:
            p = trouve(lire_posts())[0]
        except Exception:  # noqa: BLE001
            p = None
        if not p:
            _noter(memoire, k, etat="incertaine", motif=type(e).__name__)
            raise AVerifier(f"Buffer n'a pas répondu ({type(e).__name__})") from e
        pid = p["id"]
    _noter(memoire, k, etat="confirmee", post=pid, confirmee_le=maintenant.isoformat())
    return pid, False


def _noter(memoire, k, **maj) -> None:
    try:
        memoire.noter(k, **maj)
    except Exception:  # noqa: BLE001 — la réservation « en cours » suffit à interdire un 2e envoi
        pass


def ordre(commandes: list[dict], code: str, depuis: str) -> str:
    """Dernière réponse du propriétaire dans Studio, postérieure au doute : « presente », « absente » ou « »."""
    return reponse(commandes, code, depuis)[0]


def reponse(commandes: list[dict], code: str, depuis: str) -> tuple[str, str | None]:
    """(réponse du propriétaire, son heure)."""
    r = [x for x in commandes if x.get("action") in ("buffer_presente", "buffer_absente") and x.get("cible") == code
         and x.get("source") == "studio" and _d(x.get("le")) and _d(depuis) and _d(x["le"]) > _d(depuis)]
    x = max(r, key=lambda x: _d(x["le"])) if r else None
    return (x["action"][7:], x["le"]) if x else ("", None)


def resoudre(*, code: str, chaine: str, canal: str, texte: str, lire_posts, memoire, reponse: str, maintenant: datetime,
             legende_unique: bool = False, connus: dict | None = None) -> tuple[str, str | None]:
    """Relit un envoi « à vérifier », SANS jamais rien créer → ("confirmee", post) | ("libre", None) | ("a_verifier", None)."""
    k = cle(code, chaine)
    i = memoire.lire(k) or {}
    quand = _d(i.get("quand"))
    if not quand:
        if reponse == "absente":                  # doute né d'un post voisin, sans envoi de notre part
            return "libre", None
        return "a_verifier", None
    p, possibles, _ = chercher(lire_posts(), code=code, canal=canal, texte=texte, quand=quand, legende_unique=legende_unique,
                               connus=connus, apres=timedelta(minutes=30))
    if not p and reponse == "presente" and len(possibles) == 1:
        p = possibles[0]
    if p:
        memoire.noter(k, etat="confirmee", post=p["id"], confirmee_le=maintenant.isoformat())
        return "confirmee", p["id"]
    if reponse == "absente" and not possibles:
        memoire.noter(k, etat="annulee", motif="absente de Buffer, dit par le propriétaire")
        return "libre", None
    return "a_verifier", None
