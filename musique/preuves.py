"""Une vidéo est-elle déjà sortie (ou programmée) ? Croisement des sources AVANT tout nouvel envoi (02/01, demande du
propriétaire). Fonctions pures : aucun appel réseau, aucune écriture.

Sources : file Buffer relue (programmés ET envoyés), liens TikTok récupérés (décision, registre 2424, relevé horaire de
Buffer), historique des envois (intentions, posts notés, retraits prouvés).
- preuve FORTE (Buffer montre le post, un lien TikTok existe sur ce compte) : jamais de renvoi, même si le propriétaire a
  répondu « pas sortie » ;
- trace FAIBLE (notre historique dit « programmée », mais Buffer ne montre plus rien) : une réponse « pas sortie » ne compte
  que si elle a été donnée APRÈS l'affichage de cette contradiction ;
- source illisible : rien ne peut être conclu, rien n'est renvoyé.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import envois, publications

LIBELLES = {"buffer_envoye": "Buffer indique la vidéo comme publiée", "buffer_programme": "un post est encore programmé dans Buffer",
            "buffer_meme_legende": "un post Buffer porte la même légende", "lien_tiktok": "un lien TikTok a été récupéré",
            "sortie_malgre_retrait": "sortie avant d'avoir pu être retirée", "historique_envoi": "un envoi accepté est noté dans l'historique",
            "retrait_non_prouve": "un ancien retrait de Buffer n'est pas prouvé"}


def meme_compte(a, b) -> bool:
    return str(a or "").lower().lstrip("@") == str(b or "").lower().lstrip("@")


def liens(code: str, compte: str, d: dict, registre: dict | None = None, releve: dict | None = None) -> list[str]:
    """Liens TikTok connus de cette vidéo sur ce compte. Un lien dont le compte est illisible compte aussi (prudence)."""
    bruts = [d.get("lien_tiktok"), *[f.get("lien") for f in (d.get("publications") or {}).values() if isinstance(f, dict)]]
    bruts += [p.get("lien") or k for k, p in ((registre or {}).get("publications") or {}).items() if isinstance(p, dict) and p.get("code") == code]
    bruts += [x.get("lien") for x in ((releve or {}).get("liens") or {}).values() if isinstance(x, dict) and x.get("code") == code]
    out = {}
    for lien in bruts:
        if lien:
            vu = publications.lire_lien(lien)
            if not vu or meme_compte(vu[0], compte):
                out.setdefault(vu[1] if vu else str(lien), str(lien))
    return list(out.values())


def date_du_lien(lien: str) -> datetime | None:
    """Heure de mise en ligne contenue dans le numéro d'une vidéo TikTok ; None si elle n'est pas plausible."""
    vu = publications.lire_lien(lien)
    s = int(vu[1]) >> 32 if vu else 0
    return datetime.fromtimestamp(s, timezone.utc) if 1_500_000_000 < s < 4_000_000_000 else None


def lien_de_ce_creneau(trouves: list[str], prevu: str | None) -> str:
    """Le lien mis en ligne à partir de ce créneau (30 min de marge) : il prouve que CET envoi est sorti."""
    q = envois._d(prevu)
    return next((x for x in trouves if q and (t := date_du_lien(x)) and t >= q - timedelta(minutes=30)), "")


def croiser(code: str, compte: str, canal: str, d: dict, *, posts: list[dict] | None, seul: dict | None, intention: dict | None,
            lisible: dict, registre: dict | None, releve: dict | None, retires: list | None, connus: dict | None = None,
            texte: str = "", legende_unique: bool = False) -> dict:
    """{"fortes", "faibles" : [{source, detail}], "illisibles" : [source]}. `posts` None = Buffer illisible ; `seul` = post connu
    relu par son numéro (None = illisible, {} = introuvable) ; `lisible` : {source: booléen} pour les fichiers et l'historique."""
    fortes, faibles = [], []
    ligne = lambda s, detail="": {"source": s, "texte": LIBELLES[s], **({"detail": str(detail)} if detail else {})}  # noqa: E731
    illisibles = [k for k, ok in lisible.items() if not ok]
    if posts is None or seul is None:
        illisibles.insert(0, "buffer")
    vus = {p.get("id"): p for p in posts or []}
    if seul and seul.get("id") not in vus:
        vus[seul.get("id")] = {**seul, "media": seul.get("media") or code}
    for pid, p in vus.items():
        if p.get("channelId") not in (None, canal) or p.get("status") in envois.MORTS:
            continue
        a_nous = (connus or {}).get(pid) or p.get("media")
        if a_nous == code:
            fortes.append(ligne("buffer_envoye" if p.get("status") == "sent" else "buffer_programme", p.get("sentAt") or p.get("dueAt")))
        elif not a_nous and legende_unique and envois._texte(texte) and envois._texte(p.get("text")) == envois._texte(texte):
            fortes.append(ligne("buffer_meme_legende", p.get("sentAt") or p.get("dueAt")))
    fortes += [ligne("lien_tiktok", x) for x in liens(code, compte, d, registre, releve)]
    s = d.get("sortie_malgre_retrait")
    if isinstance(s, dict) and (not s.get("chaine") or meme_compte(s["chaine"], compte)):
        fortes.append(ligne("sortie_malgre_retrait", s.get("le")))
    mort = (seul or {}).get("status") in envois.MORTS
    i = intention or {}
    if i.get("etat") == "confirmee" and i.get("post") not in (retires or []) and not mort:
        faibles.append(ligne("historique_envoi", i.get("quand") or i.get("confirmee_le")))
    if any(x.get("canal") == canal for x in d.get("buffer_a_retirer") or [] if isinstance(x, dict)):
        faibles.append(ligne("retrait_non_prouve"))
    return {"fortes": fortes, "faibles": faibles, "illisibles": illisibles}


def reponse_suffisante(reponse: str, repondue_le: str | None, p: dict, fiche: dict) -> bool:
    """« pas sortie » libère-t-elle la vidéo ? Jamais contre une preuve forte ni avec une source illisible ; contre une trace
    faible, seulement si la réponse est postérieure à son affichage (`contradiction_le`)."""
    if reponse != "absente" or p["fortes"] or p["illisibles"]:
        return False
    vu, dit = envois._d(fiche.get("contradiction_le")), envois._d(repondue_le)
    return not p["faibles"] or bool(vu and dit and dit > vu)


def annoter(fiche: dict, p: dict, reponse: str, instant: str) -> None:
    """Ce que l'application affiche : les traces trouvées, les sources illisibles, et ce qui est demandé au propriétaire."""
    traces = p["fortes"] + p["faibles"]
    neuf = {"traces": traces, "sources_illisibles": p["illisibles"], "reponse_contredite": reponse == "absente" and bool(traces),
            "confirmation": "attendre" if p["illisibles"] else "deja_sortie_probable" if p["fortes"] else
            "confirmer_absence" if p["faibles"] else "repondre"}
    if all(fiche.get(k) == v for k, v in neuf.items()):
        return                                # rien de nouveau : la décision n'est pas réécrite à chaque passage
    fiche.update(neuf, verifie_le=instant)
    if traces:
        fiche.setdefault("contradiction_le", instant)
