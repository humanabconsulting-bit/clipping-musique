"""Retrait d'une vidéo déjà programmée : un refus de Buffer n'est jamais compté comme un retrait fait."""
from musique import publier

CH = [{"buffer_id": "c1", "buffer_cle": "K1"}]


def _annuler(monkeypatch, erreur):
    def supprimer(post):
        if erreur:
            raise RuntimeError("Buffer : refus")
    monkeypatch.setattr(publier.buffer, "supprimer", supprimer)
    monkeypatch.setattr(publier, "reglages", lambda: {"chaines": CH})
    monkeypatch.setattr(publier.releves, "Intentions", lambda: type("I", (), {"noter": lambda *a, **k: None})())
    d = {"M1": {"statut": "publie", "prevu_le": "x", "buffer": {"c1": {"post": "p1", "chaine": "@a"}}}}
    publier.annuler_codes("M0001", "test", [{"code": "M0001", "id": "M1"}], d)
    return d["M1"]


def test_suppression_reussie_rien_a_reprendre(monkeypatch):
    d = _annuler(monkeypatch, False)
    assert d["statut"] == "rejete" and "buffer_a_retirer" not in d


def test_suppression_refusee_gardee_puis_reprise(monkeypatch):
    d = _annuler(monkeypatch, True)
    assert d["statut"] == "rejete" and d["buffer_a_retirer"][0]["post"] == "p1"
    vus = []
    def panne(p):
        raise OSError("réseau")
    assert publier.reprendre_retraits({"M1": d}, CH, vus.append, panne) == [] and d["buffer_a_retirer"] and not vus
    assert publier.reprendre_retraits({"M1": d}, CH, vus.append, lambda p: {"status": "scheduled"}) == ["M1"]
    assert vus == ["p1"] and "buffer_a_retirer" not in d


def test_deja_sortie_signalee_jamais_dite_retiree(monkeypatch):
    d = _annuler(monkeypatch, True)
    vus = []
    assert publier.reprendre_retraits({"M1": d}, CH, vus.append, lambda p: {"status": "sent"}) == [] and not vus
    assert d["sortie_malgre_retrait"]["post"] == "p1" and "buffer_a_retirer" not in d
