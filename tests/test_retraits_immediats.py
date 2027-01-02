"""Retrait immédiat : « confirme » seulement si Buffer, relu, ne contient plus le post. Un doute n'est jamais un succès."""
from datetime import datetime, timedelta, timezone

import pytest

from musique import publier, retraits


class Buffer:
    def __init__(self, posts, refuse=False, illisible=False, fantome=False):
        self.file, self.refuse, self.illisible, self.fantome, self.supprimes = dict(posts), refuse, illisible, fantome, []

    def organisation_de(self, _):
        return "o"

    def posts(self, _o, _c):
        if self.illisible:
            raise OSError("réseau")
        return [{"id": k, **v} for k, v in self.file.items()]

    def post(self, k):
        if k not in self.file:
            raise RuntimeError("introuvable")
        return {"id": k, **self.file[k]}

    def supprimer(self, k):
        self.supprimes.append(k)
        if self.refuse:
            raise RuntimeError("Buffer : refus")
        if not self.fantome:
            self.file.pop(k, None)


def _r(b):
    return retraits.retirer("p", "c", b, pause=lambda s: None)


def test_retrait_confirme_apres_relecture():
    b = Buffer({"p": {"status": "scheduled"}, "q": {"status": "scheduled"}})
    assert _r(b)["etat"] == "confirme" and b.supprimes == ["p"] and "q" in b.file


@pytest.mark.parametrize("b", [Buffer({"p": {"status": "scheduled"}}, refuse=True), Buffer({"p": {"status": "scheduled"}}, fantome=True),
                               Buffer({"p": {"status": "scheduled"}}, illisible=True)])
def test_refus_suppression_sans_effet_ou_file_illisible_jamais_confirmes(b):
    r = _r(b)
    assert r["etat"] == "echec" and r["motif"] and len(b.supprimes) == 3


def test_deja_sortie_jamais_supprimee():
    b = Buffer({"p": {"status": "sent"}})
    assert _r(b)["etat"] == "deja_sortie" and not b.supprimes


def test_sortie_ancienne_absente_de_la_liste():
    b = Buffer({"p": {"status": "sent"}})
    b.posts = lambda o, c: []
    assert _r(b)["etat"] == "deja_sortie"


def test_post_trouve_dans_buffer_meme_sans_trace_locale(monkeypatch):
    b = Buffer({"p": {"status": "scheduled", "media": "M0001"}, "q": {"status": "scheduled", "media": "M0002"}})
    cfg = {"chaines": [{"nom": "@a", "buffer_id": "c", "actif": True}]}
    assert [x["post"] for x in retraits.cibles("M0001", cfg, [{"code": "M0001", "id": "i"}], {}, b)] == ["p"]


def test_decision_suit_seulement_un_retrait_prouve():
    clips = [{"code": "M0001", "id": "i"}]
    d = {"i": {"statut": "publie", "prevu_le": "x", "publie_le": "x", "chaine": "@a", "buffer": {"c": {"post": "p"}}}}
    assert retraits.appliquer(clips, d, {"M0001": {"etat": "echec", "retires": []}}) == [] and d["i"]["buffer"]
    assert retraits.appliquer(clips, d, {"M0001": {"etat": "confirme", "retires": ["p"], "raison": "suspendue"}}) == ["M0001"]
    assert d["i"]["statut"] == "rejete" and "buffer" not in d["i"] and "prevu_le" not in d["i"]
    assert retraits.appliquer(clips, d, {"M0001": {"etat": "confirme", "retires": ["p"]}}) == []      # une seule fois


def test_ancien_retrait_ne_touche_pas_un_nouveau_post():
    d = {"i": {"statut": "publie", "buffer": {"c": {"post": "p2"}}}}
    assert retraits.appliquer([{"code": "M0001", "id": "i"}], d, {"M0001": {"retires": ["p"]}}) == [] and d["i"]["statut"] == "publie"


@pytest.fixture
def monde(monkeypatch):
    quand = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=3)
    clips = [{"code": "M0001", "id": "n", "artiste": "x"}, {"code": "M0002", "id": "a", "artiste": "x"}]
    dec = {"n": {"statut": "approuve"}, "a": {"statut": "publie", "chaine": "@a", "prevu_le": quand.isoformat(), "publie_le": quand.isoformat(),
                                             "buffer": {"c": {"post": "p"}}}}
    cfg = {"chaines": [{"nom": "@a", "buffer_id": "c", "actif": True}]}
    P = publier
    monkeypatch.setattr(P, "reglages", lambda: cfg)
    monkeypatch.setattr(P.validation, "appliquer_reserve", lambda c: c)
    monkeypatch.setattr(P.agence, "comptes_utilisables", lambda c: c)
    monkeypatch.setattr(P, "lire", lambda f, v=None: clips if f == P.CLIPS else dec if f == P.DECISIONS else v)
    monkeypatch.setattr(P, "ecrire", lambda *a: None)
    monkeypatch.setattr(P.exploitation, "vue", lambda *a: {"camps": {}, "tableau": {}})
    monkeypatch.setattr(P.validation, "passer", lambda *a, **k: {})
    monkeypatch.setattr(P.validation, "refus_envoi", lambda *a, **k: [])
    monkeypatch.setattr(P.controles, "publiable", lambda *a, **k: [])
    monkeypatch.setattr(P, "artiste", lambda *a: {})
    monkeypatch.setattr(P.registre, "construire", lambda *a, **k: {"M0001": {}, "M0002": {}})
    monkeypatch.setattr(P.registre, "du_jour", lambda *a, **k: [])
    memoire = P.releves.Intentions(durable=False)
    monkeypatch.setattr(P.releves, "Intentions", lambda: memoire)
    monkeypatch.setattr(P, "_fichier_pret", lambda c, d: "")      # dépôt du fichier : voir test_remplacement_sur.py
    monkeypatch.setattr(P, "planifier", lambda *a: 0)
    monkeypatch.setattr(P.retraits.time, "sleep", lambda s: None)
    return dec, quand, monkeypatch


def _envoi(accepte, b):
    def programmer(cfg, clips, dec, now, seulement=None):
        for k, d in dec.items():
            if d.get("prevu_le") and not d.get("buffer") and k in accepte and (seulement is None or k in seulement):
                d.update(statut="publie", buffer={"c": {"post": "neuf-" + k}})
                b.file["neuf-" + k] = {"status": "scheduled", "dueAt": d["prevu_le"]}
        return 1
    return programmer


def test_remplacement(monde):
    dec, quand, mp = monde
    b = Buffer({"p": {"status": "scheduled"}})
    mp.setattr(publier, "programmer", _envoi("na", b))
    publier.remplacer_code("M0001", "M0002", b)
    assert dec["n"]["prevu_le"] == quand.isoformat() and dec["n"]["buffer"] and dec["a"]["statut"] == "approuve" and "buffer" not in dec["a"]


def test_nouvelle_refusee_par_buffer_ancienne_remise(monde):
    dec, quand, mp = monde
    b = Buffer({"p": {"status": "scheduled"}})
    mp.setattr(publier, "programmer", _envoi("a", b))
    publier.remplacer_code("M0001", "M0002", b)
    assert dec["a"]["buffer"] and dec["a"]["prevu_le"] == quand.isoformat() and "prevu_le" not in dec["n"]


def test_nouvelle_non_conforme_rien_n_est_touche(monde):
    dec, _, mp = monde
    mp.setattr(publier.validation, "refus_envoi", lambda *a, **k: ["défaut"])
    b = Buffer({"p": {"status": "scheduled"}})
    with pytest.raises(SystemExit):
        publier.remplacer_code("M0001", "M0002", b)
    assert not b.supprimes and dec["a"]["buffer"]


def test_retrait_non_prouve_rien_n_est_remplace(monde):
    dec, _, mp = monde
    with pytest.raises(SystemExit):
        publier.remplacer_code("M0001", "M0002", Buffer({"p": {"status": "scheduled"}}, refuse=True))
    assert dec["a"]["buffer"] and not dec["n"].get("prevu_le")


@pytest.mark.parametrize("regles,campagne,finies,extra", [
    ({"pause": True}, None, set(), {}), ({"suspendus": ["publications"]}, None, set(), {}), ({"suspendus": ["programmation"]}, None, set(), {}),
    ({"comptes_en_pause": ["@a"]}, None, set(), {}), ({"campagnes_en_pause": ["k"]}, "k", set(), {}), ({}, "k", {"k"}, {}),
    ({}, None, set(), {"opposition": True}), ({}, None, set(), {"envoi_a_verifier": {"motif": "x"}})])
def test_envoi_impossible_l_ancienne_reste_dans_buffer(monde, regles, campagne, finies, extra):
    """02/01 : arrêt, pause ou doute → refusé AVANT le retrait, sinon le créneau resterait vide."""
    dec, _, mp = monde
    dec["n"].update(extra, campagne=campagne)
    mp.setattr(publier.agence, "regl", lambda *a: {"pause": False, "suspendus": [], "comptes_en_pause": [], "campagnes_en_pause": [], **regles})
    mp.setattr(publier, "campagnes_finies", lambda: finies)
    b = Buffer({"p": {"status": "scheduled"}})
    with pytest.raises(SystemExit, match="rien n'a été touché"):
        publier.remplacer_code("M0001", "M0002", b)
    assert not b.supprimes and dec["a"]["buffer"]


def test_creneau_hors_fenetre_l_ancienne_reste_dans_buffer(monde):
    dec, quand, mp = monde
    dec["a"]["prevu_le"] = (quand + timedelta(hours=9)).isoformat()
    b = Buffer({"p": {"status": "scheduled"}})
    with pytest.raises(SystemExit, match="trop loin"):
        publier.remplacer_code("M0001", "M0002", b)
    assert not b.supprimes
