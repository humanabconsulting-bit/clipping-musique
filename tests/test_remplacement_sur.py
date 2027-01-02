"""Remplacement dans Buffer (02/01) : chaque issue est relue, écrite, et signalée ; jamais deux posts ni un créneau perdu en silence.
La vraie boucle d'envoi (publier.programmer, envois.envoyer) tourne sur un faux Buffer. Noms et codes inventés."""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

from musique import agence, chef, envois, preuves, publier, releves, remplacements

P = publier


class FauxBuffer:
    """Garde les posts. `refuse` : codes refusés net ; `perd` : réponse perdue (créé ou non) ; `illisible` : file en panne."""
    def __init__(self, quand):
        self.file = {"p": {"status": "scheduled", "dueAt": quand, "media": "M0002", "channelId": "c", "text": "a"}}
        self.refuse, self.perd, self.crees, self.supprimes, self.illisible, self.apres, self.n = set(), {}, [], [], False, None, 0

    def organisation_de(self, *_):
        return "o"

    def posts(self, *_):
        if self.illisible:
            raise requests.ConnectionError("réseau")
        return [{"id": k, **v} for k, v in self.file.items()]

    def post(self, k):
        if self.illisible:
            raise requests.ConnectionError("réseau")
        if k not in self.file:
            raise RuntimeError("introuvable")
        return {"id": k, **self.file[k]}

    def supprimer(self, k):
        self.supprimes.append(k)
        self.file.pop(k, None)
        if self.apres:
            self.apres()

    def programmer(self, canal, service, texte, url, quand, **_):
        code = re.search(r"M\d+", url)[0]
        self.crees.append(code)
        if code in self.refuse:
            raise envois.Refus("limite")
        if code in self.perd:
            if self.perd[code]:
                self.file["cache"] = {"status": "scheduled", "dueAt": quand, "channelId": canal, "text": "autre texte"}
            raise TimeoutError("réponse perdue")
        self.n += 1
        self.file[f"n{self.n}"] = {"status": "scheduled", "dueAt": quand, "media": code, "channelId": canal, "text": texte}
        return f"n{self.n}"


@pytest.fixture
def monde(monkeypatch, tmp_path):
    quand = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=3)
    b = FauxBuffer(quand.isoformat())
    data = tmp_path / "data"
    data.mkdir()
    clips = [{"code": c, "id": i, "artiste": "x", "titre_son": "t", "legende": i, "video": {"type": "release", "tag": "t", "nom": c + ".mp4"}}
             for c, i in (("M0001", "n"), ("M0002", "a"))]
    dec = {"n": {"statut": "approuve", "approuve_par": "proprietaire"},
           "a": {"statut": "publie", "chaine": "@a", "prevu_le": quand.isoformat(), "publie_le": quand.isoformat(), "cloud_url": "https://x/M0002",
                 "buffer": {"c": {"post": "p", "chaine": "@a", "prevu": quand.isoformat()}}}}
    (data / "clips.json").write_text(json.dumps(clips))
    (data / "decisions.json").write_text(json.dumps(dec))
    cfg = {"chaines": [{"nom": "@a", "buffer_id": "c", "actif": True}]}
    memoire = releves.Intentions(durable=False)
    memoire.noter("M0002|@a", etat="confirmee", post="p", quand=quand.isoformat())
    for nom, v in (("DATA", data), ("CLIPS", data / "clips.json"), ("DECISIONS", data / "decisions.json"), ("reglages", lambda: cfg)):
        monkeypatch.setattr(P, nom, v)
    monkeypatch.setattr(P.validation, "appliquer_reserve", lambda c: c)
    monkeypatch.setattr(P.agence, "comptes_utilisables", lambda c: c)
    monkeypatch.setattr(P.agence, "charger_commandes", lambda: [])
    monkeypatch.setattr(P.exploitation, "vue", lambda *a: {"camps": {}, "tableau": {}})
    monkeypatch.setattr(P.validation, "passer", lambda *a, **k: {})
    monkeypatch.setattr(P.validation, "refus_envoi", lambda *a, **k: [])
    monkeypatch.setattr(P.controles, "publiable", lambda *a, **k: [])
    monkeypatch.setattr(P, "artiste", lambda *a: {"nom": "x"})
    monkeypatch.setattr(P.registre, "construire", lambda *a, **k: {"M0001": {}, "M0002": {}})
    monkeypatch.setattr(P.registre, "du_jour", lambda *a, **k: [])
    monkeypatch.setattr(P, "planifier", lambda *a: 0)
    monkeypatch.setattr(P.releves, "Intentions", lambda: memoire)
    monkeypatch.setattr(P.time, "sleep", lambda s: None)
    monkeypatch.setattr(P, "heberger", lambda c, d: d.update(cloud_url=f"https://x/{c['code']}", cloud_id=c["code"], cloud_le=P.maintenant()))
    monkeypatch.setattr(P.cloud, "joignable", lambda u: True)
    for f in ("organisation_de", "posts", "post", "supprimer", "programmer"):
        monkeypatch.setattr(P.buffer, f, getattr(b, f))
    monkeypatch.setenv("GITHUB_RUN_ID", "77")

    class M:
        buffer, mem, mp, creneau, dossier = b, memoire, monkeypatch, quand.isoformat(), data

        def go(self):
            return P.remplacer_code("M0001", "M0002")

        def dec(self):
            return json.loads((data / "decisions.json").read_text())

        def res(self):
            return json.loads((data / "remplacements.json").read_text())["historique"][-1]
    return M()


def test_nouvelle_entree_relue(monde):
    monde.go()
    r, d = monde.res(), monde.dec()
    assert (r["etat"], r["verifie"], r["alerte"]) == ("remplacee", True, False)
    assert d["n"]["buffer"]["c"]["post"] == "n1" and d["a"]["statut"] == "approuve" and "buffer" not in d["a"]
    assert monde.buffer.crees == ["M0001"] and r["creneau"] == monde.creneau and r["compte"] == "@a"


def test_nouvelle_refusee_ancienne_restauree_et_relue(monde):
    """L'historique disait « confirmée » pour l'ancienne : le retrait noté ne doit pas empêcher son retour."""
    monde.buffer.refuse = {"M0001"}
    monde.go()
    r, d = monde.res(), monde.dec()
    assert (r["etat"], r["verifie"], r["alerte"]) == ("restauree", True, False) and "M0001" in r["motif"]
    assert d["a"]["buffer"]["c"]["post"] == "n1" and d["a"]["prevu_le"][:16] == monde.creneau[:16]
    assert monde.buffer.crees == ["M0001", "M0002"] and "prevu_le" not in d["n"] and d["n"]["statut"] == "approuve"
    assert monde.mem.vive["M0002|@a"]["etat"] == "confirmee"


def test_ni_la_nouvelle_ni_l_ancienne(monde):
    monde.buffer.refuse = {"M0001", "M0002"}
    with pytest.raises(remplacements.NonAbouti, match="VIDE") as e:
        monde.go()
    assert e.value.code and monde.res()["etat"] == "creneau_vide" and monde.res()["alerte"] and monde.res()["passage"] == "77"
    d = monde.dec()                                    # le retrait est bien enregistré : rien ne dit encore « programmée »
    assert "buffer" not in d["a"] and "buffer" not in d["n"]


@pytest.mark.parametrize("cree", [True, False])
def test_reponse_perdue_l_ancienne_n_est_jamais_remise(monde, cree):
    monde.buffer.perd = {"M0001": cree}
    with pytest.raises(remplacements.NonAbouti):
        monde.go()
    r, d = monde.res(), monde.dec()
    assert (r["etat"], r["video_incertaine"]) == ("incertaine", "M0001") and monde.buffer.crees == ["M0001"]
    assert d["n"]["envoi_a_verifier"] and "prevu_le" not in d["a"] and "buffer" not in d["a"]


def test_acceptee_puis_introuvable_a_la_relecture(monde):
    b, vrai = monde.buffer, monde.buffer.programmer

    def fantome(*a, **k):
        pid = vrai(*a, **k)
        b.file.pop(pid)
        return pid
    monde.mp.setattr(P.buffer, "programmer", fantome)
    with pytest.raises(remplacements.NonAbouti):
        monde.go()
    assert monde.res()["etat"] == "incertaine" and monde.res()["verifie"] is False and b.crees == ["M0001"]


def test_ancienne_au_resultat_inconnu(monde):
    monde.buffer.refuse, monde.buffer.perd = {"M0001"}, {"M0002": False}
    with pytest.raises(remplacements.NonAbouti):
        monde.go()
    assert (monde.res()["etat"], monde.res()["video_incertaine"]) == ("incertaine", "M0002") and monde.dec()["a"]["envoi_a_verifier"]


def test_exception_avant_tout_envoi_l_ancienne_revient(monde):
    vrai, n = P.programmer, []

    def programmer(*a, **k):
        n.append(1)
        if len(n) == 1:
            raise KeyError("panne")
        return vrai(*a, **k)
    monde.mp.setattr(P, "programmer", programmer)
    monde.go()
    assert monde.res()["etat"] == "restauree" and "KeyError" in monde.res()["motif"] and monde.buffer.crees == ["M0002"]


def test_exception_inattendue_jamais_silencieuse(monde):
    monde.mp.setattr(P, "_tenter", lambda *a: 1 / 0)
    with pytest.raises(remplacements.NonAbouti):
        monde.go()
    d = monde.dec()
    assert monde.res()["etat"] == "incertaine" and d["n"]["envoi_a_verifier"] and "buffer" not in d["a"]


def test_historique_illisible_apres_le_retrait(monde):
    def coupe():
        monde.mp.setattr(monde.mem, "lire", lambda k: 1 / 0)
        monde.mp.setattr(monde.mem, "noter", lambda k, **m: 1 / 0)
    monde.buffer.apres = coupe
    with pytest.raises(remplacements.NonAbouti):
        monde.go()
    assert monde.res()["etat"] == "incertaine" and monde.buffer.crees == []


def _intacte(monde, motif):
    with pytest.raises(SystemExit, match=motif) as e:
        monde.go()
    assert not isinstance(e.value, remplacements.NonAbouti) and monde.buffer.supprimes == [] and monde.buffer.crees == []
    assert (monde.res()["etat"], monde.res()["alerte"]) == ("refusee", False) and monde.dec()["a"]["buffer"]


def test_hebergement_impossible_rien_n_est_retire(monde):
    monde.mp.setattr(P, "heberger", lambda c, d: 1 / 0)
    _intacte(monde, "fichier non déposé")


def test_fichier_injoignable_rien_n_est_retire(monde):
    monde.mp.setattr(P.cloud, "joignable", lambda u: False)
    _intacte(monde, "injoignable")


def test_file_illisible_rien_n_est_retire(monde):
    monde.buffer.illisible = True
    _intacte(monde, "illisible")


def test_creneau_occupe_par_un_autre_post(monde):
    monde.buffer.file["z"] = {"status": "scheduled", "dueAt": monde.creneau, "channelId": "c", "text": "inconnu"}
    _intacte(monde, "occupe déjà")


@pytest.mark.parametrize("fiche", [{"etat": "incertaine"}, {"etat": "refusee", "essais": 2}, {"etat": "confirmee", "post": "vieux"}])
def test_nouvelle_avec_un_passe_douteux(monde, fiche):
    monde.mem.vive["M0001|@a"] = fiche
    _intacte(monde, "M0001")


def test_retrait_demande_puis_file_illisible(monde):
    def panne():
        monde.buffer.illisible = True
    monde.buffer.apres = panne
    with pytest.raises(remplacements.NonAbouti):
        monde.go()
    assert (monde.res()["etat"], monde.res()["video_incertaine"]) == ("incertaine", "M0002") and monde.buffer.crees == []


def test_creneau_douteux_donne_a_personne():
    """Chef d'agence : le créneau d'un envoi au résultat inconnu n'est proposé ni à l'ancienne ni à une autre vidéo."""
    now = datetime(2031, 2, 1, 8, tzinfo=timezone.utc)
    q = datetime(2031, 2, 1, 18, tzinfo=timezone.utc).astimezone(chef.PARIS)
    tab = {"videos": {"M0002": {"etat": "pret", "compte": "@a"}}, "comptes": {"@a": {"ok": True, "pause": False}}}
    reg = {"M0002": {"compte": "@a", "morceau": "t", "extraits": []}}
    clips = [{"code": "M0001", "id": "n"}, {"code": "M0002", "id": "a"}]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(chef.exploitation, "creneaux", lambda *a: [q])
        mp.setattr(chef.registre, "du_jour", lambda *a, **k: [])
        plan = lambda d: [x["code"] for x in chef.planning({}, tab, clips, d, {}, reg, now)["lignes"]]  # noqa: E731
        assert plan({"n": {}, "a": {}}) == ["M0002"]
        assert plan({"n": {"envoi_a_verifier": {"chaine": "@a", "prevu": q.astimezone(timezone.utc).isoformat()}}, "a": {}}) == []


# ------------------------------------------------------------------------------------------ réorganisation et alertes
def _reorganiser(monde, ligne_attendue, compare=True):
    mp, q = monde.mp, datetime.fromisoformat(monde.creneau)
    mp.setattr(P.strategie_prod, "regles", lambda c: {"actif": True, "reorganisation": "auto"})
    mp.setattr(P.chef, "actif", lambda c: True)
    mp.setattr(P.exploitation, "vue", lambda *a: {"camps": {}, "registre": {}, "tableau": {"videos": {}, "comptes": {}}})
    mp.setattr(P.strategie_prod, "deplacements", lambda *a: [{"compte": "@a", "nouvelle": "M0001", "ancienne": "M0002", "quand": q,
                                                             "nouvel_horaire": q + timedelta(days=1), "motif": "m", "etat": "buffer"}])
    decisions = monde.dec()
    faits, _ = P.reorganiser(P.reglages(), P.lire(P.CLIPS, []), decisions, datetime.now(timezone.utc))
    assert {k: faits[0].get(k) for k in ligne_attendue} == ligne_attendue
    assert not compare or decisions == monde.dec()                        # le passage continue avec l'état réellement enregistré
    return decisions


def test_reorganiser_fait(monde):
    d = _reorganiser(monde, {"etat": "fait"}, compare=False)
    assert d["a"]["deplacee"] == 1 and d["n"]["buffer"]


def test_reorganiser_incertain_jamais_dit_fait(monde):
    monde.buffer.perd = {"M0001": True}
    d = _reorganiser(monde, {"etat": "refuse", "remplacement": "incertaine"})
    assert d["n"]["envoi_a_verifier"] and "deplacee" not in d["a"]
    assert len(remplacements.du_passage(json.loads((monde.dossier / "remplacements.json").read_text()), "77")) == 1


def test_reorganiser_ancienne_revenue(monde):
    monde.buffer.refuse = {"M0001"}
    d = _reorganiser(monde, {"etat": "refuse", "remplacement": None})
    assert d["a"]["buffer"] and "deplacee" not in d["a"]


def test_alerte_du_passage_et_notification_une_seule_fois(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_RUN_ID", "9")
    base = {"le": "2031-02-01T10:00:00+00:00", "creneau": "2031-02-01T18:00:00+00:00", "nouvelle": "M0001", "ancienne": "M0002", "motif": "x"}
    doc = remplacements.ajouter({}, dict(base, etat="creneau_vide"))
    doc = remplacements.ajouter(doc, dict(base, etat="restauree", le="2031-02-01T11:00:00+00:00"))
    assert [x["etat"] for x in remplacements.du_passage(doc, "9")] == ["creneau_vide"]
    assert remplacements.du_passage(doc, "8") == remplacements.du_passage(doc, "") == []
    (tmp_path / "remplacements.json").write_text(json.dumps(doc))
    monkeypatch.setattr("musique.commun.DATA", tmp_path)
    clips = [{"id": "i", "code": "M0003"}]
    dec = {"i": {"sortie_a_confirmer": {"le": base["le"], "chaine": "@a"}}}
    etat = {}
    t = agence.alertes(clips, dec, {}, etat, datetime(2031, 2, 1, 12, tzinfo=timezone.utc))
    assert "VIDE" in t and "19h00" in t and "M0003" in t and "pas renvoyée" in t
    assert agence.alertes(clips, dec, {}, etat, datetime(2031, 2, 1, 13, tzinfo=timezone.utc)) == ""


def test_workflow_enregistre_puis_echoue():
    t = (Path(__file__).parents[1] / ".github/workflows/publier.yml").read_text(encoding="utf-8")
    sauver, alerte, relever = (t.index(x) for x in ("📊 Sauvegarde", "musique.publier alerte", "actions/relever"))
    assert t.index("id: publication") < sauver < alerte < relever
    cond = re.search(r'Sauvegarde"\n\s+if: (.+)', t)[1]
    assert "always()" in cond and "env.REMPLACER != ''" in cond and "'failure'" in cond


# ------------------------------------------------------------------------------------------ point 4 : croiser avant de renvoyer
NOW = datetime(2031, 2, 1, 12, tzinfo=timezone.utc)
Q = NOW - timedelta(hours=5)
iso = lambda h=0: (NOW + timedelta(hours=h)).isoformat(timespec="seconds")                     # noqa: E731
numero = lambda t: int(t.timestamp()) << 32                                                    # noqa: E731
LIEN = f"https://www.tiktok.com/@a/video/{numero(Q)}"
VIEUX = f"https://www.tiktok.com/@a/video/{numero(Q - timedelta(days=9))}"
AILLEURS = f"https://www.tiktok.com/@b/video/{numero(Q)}"


@pytest.fixture
def doute(monkeypatch, tmp_path):
    b, mem = FauxBuffer(Q.isoformat()), releves.Intentions(durable=False)
    b.file.clear()
    monkeypatch.setattr(P, "DATA", tmp_path)
    for f in ("organisation_de", "posts", "post"):
        monkeypatch.setattr(P.buffer, f, getattr(b, f))
    monkeypatch.setattr(P.buffer, "programmer", lambda *a, **k: pytest.fail("création interdite"))
    cfg = {"chaines": [{"nom": "@a", "buffer_id": "c", "actif": True}]}
    clips = {"i": {"id": "i", "code": "M0001", "legende": "l"}}

    class D:
        buffer, memoire, dossier = b, mem, tmp_path

        def lever(self, d, *rep, h=0, f="lever_doutes"):
            ordres = [{"action": "buffer_" + r, "cible": "M0001", "source": "studio", "le": iso(t)} for r, t in rep]
            dec = {"i": d}
            getattr(P, f)(cfg, clips, dec, mem, ordres, *P.envois_connus(clips, dec), NOW + timedelta(hours=h))
            return d

        def sortie(self, d, *rep, h=0):
            return self.lever(d, *rep, h=h, f="confirmer_sorties")
    mem.noter("M0001|@a", etat="incertaine", quand=Q.isoformat())
    return D()


def incertaine(**plus):
    return {"statut": "approuve", "chaine": "@a", "prevu_le": Q.isoformat(),
            "envoi_a_verifier": {"motif": "x", "le": iso(-5), "chaine": "@a", "prevu": Q.isoformat()}, **plus}


def test_pas_sortie_et_aucune_trace(doute):
    d = doute.lever(incertaine(), ("absente", -1))
    assert "envoi_a_verifier" not in d and "prevu_le" not in d and d["envois_sans_sortie"][0]["par"] == "proprietaire"
    assert doute.memoire.vive["M0001|@a"]["etat"] == "annulee"


def test_sans_reponse_le_doute_reste(doute):
    d = doute.lever(incertaine())
    assert d["envoi_a_verifier"]["confirmation"] == "repondre" and d["envoi_a_verifier"]["traces"] == []


@pytest.mark.parametrize("trace", ["buffer_sent", "buffer_scheduled", "lien", "fiche", "registre", "releve", "malgre_retrait"])
def test_une_seule_trace_suffit_a_bloquer(doute, trace):
    d, source = incertaine(), "lien_tiktok"
    if trace.startswith("buffer"):
        doute.buffer.file["z"] = {"status": trace[7:], "dueAt": (Q - timedelta(days=2)).isoformat(), "media": "M0001", "channelId": "c"}
        source = "buffer_envoye" if trace == "buffer_sent" else "buffer_programme"
    elif trace == "lien":
        d["lien_tiktok"] = VIEUX
    elif trace == "fiche":
        d["publications"] = {"@a": {"lien": VIEUX}}
    elif trace == "registre":
        (doute.dossier / "publications_2424.json").write_text(json.dumps({"publications": {VIEUX: {"code": "M0001", "lien": VIEUX}}}))
    elif trace == "releve":
        (doute.dossier / "buffer_file.json").write_text(json.dumps({"liens": {"z": {"code": "M0001", "lien": VIEUX}}}))
    else:
        d["sortie_malgre_retrait"], source = {"chaine": "@a", "le": iso(-1)}, "sortie_malgre_retrait"
    for h in (0, 2):                                       # répéter « pas sortie » n'y change rien
        d = doute.lever(d, ("absente", h - 0.5), h=h)
        f = d["envoi_a_verifier"]
        assert f["reponse_contredite"] and f["confirmation"] == "deja_sortie_probable" and source in [x["source"] for x in f["traces"]]
    assert d["statut"] == "approuve" and "buffer" not in d


def test_lien_sur_un_autre_compte_n_est_pas_une_preuve(doute):
    assert "envoi_a_verifier" not in doute.lever(incertaine(lien_tiktok=AILLEURS), ("absente", -1))


@pytest.mark.parametrize("source", ["buffer", "publications_2424.json", "buffer_file.json", "retraits_buffer.json", "historique"])
def test_source_illisible_rien_n_est_libere(doute, source, monkeypatch):
    if source == "buffer":
        doute.buffer.illisible = True
    elif source == "historique":
        monkeypatch.setattr(doute.memoire, "lire", lambda k: 1 / 0)
    else:
        (doute.dossier / source).write_text("{abîmé")
    d = doute.lever(incertaine(), ("absente", -1))
    assert d["envoi_a_verifier"]["confirmation"] == "attendre" and len(d["envoi_a_verifier"]["sources_illisibles"]) == 1


def test_trace_faible_exige_une_seconde_reponse(doute):
    """L'historique dit « acceptée par Buffer », Buffer ne montre plus rien : la réponse doit venir après l'affichage."""
    doute.memoire.noter("M0001|@a", etat="confirmee", post="parti")
    d = doute.lever(incertaine(), ("absente", -1))
    assert d["envoi_a_verifier"]["confirmation"] == "confirmer_absence" and d["envoi_a_verifier"]["reponse_contredite"]
    assert "envoi_a_verifier" in doute.lever(d, ("absente", -1), h=1)
    assert "envoi_a_verifier" not in doute.lever(d, ("absente", -1), ("absente", 1), h=2)


def test_lien_du_creneau_prouve_la_sortie_sans_reponse(doute):
    d = doute.lever(incertaine(lien_tiktok=LIEN))
    assert "envoi_a_verifier" not in d and d["statut"] == "publie" and d["sortie_prouvee"]["par"] == "lien_tiktok"


def test_sortie_dite_par_le_proprietaire(doute):
    d = doute.lever(incertaine(), ("presente", -1))
    assert d["statut"] == "publie" and d["sortie_prouvee"] == {"chaine": "@a", "par": "proprietaire", "le": iso(), "prevu": Q.isoformat()}


def publiee(**plus):
    return {"statut": "publie", "chaine": "@a", "prevu_le": Q.isoformat(), "publie_le": Q.isoformat(),
            "buffer": {"c": {"post": "z", "chaine": "@a", "prevu": Q.isoformat()}}, **plus}


@pytest.mark.parametrize("etat,attendu,renvoi", [("sent", "envoye", False), ("scheduled", "programme", False), ("error", "en_erreur", True),
                                                 (None, "absent", True)])
def test_heure_passee_sans_lien(doute, etat, attendu, renvoi):
    doute.memoire.noter("M0001|@a", etat="confirmee", post="z")
    if etat:
        doute.buffer.file["z"] = {"status": etat, "dueAt": Q.isoformat(), "channelId": "c"}
    d = doute.sortie(publiee())
    assert d["sortie_a_confirmer"]["buffer"] == attendu and d["statut"] == "publie" and d["buffer"]
    d = doute.sortie(d, ("absente", 1), h=2)
    assert (d["statut"] == "approuve") is renvoi and ("buffer" not in d) is renvoi
    assert renvoi or d["sortie_a_confirmer"]["reponse_contredite"]


def test_heure_passee_illisible_puis_lien_trouve(doute):
    doute.buffer.illisible = True
    d = doute.sortie(publiee(), ("absente", -1))
    assert d["sortie_a_confirmer"]["buffer"] == "illisible" and d["sortie_a_confirmer"]["confirmation"] == "attendre"
    d = doute.sortie(d, ("absente", 1), h=2)
    assert d["buffer"] and d["sortie_a_confirmer"]
    d["lien_tiktok"] = LIEN
    assert "sortie_a_confirmer" not in doute.sortie(d, h=3)


def test_heure_passee_confirmee_par_le_proprietaire(doute):
    d = doute.sortie(publiee())
    d = doute.sortie(d, ("presente", 1), h=2)
    assert "sortie_a_confirmer" not in d and d["sortie_prouvee"]["par"] == "proprietaire" and d["buffer"]
    assert "sortie_a_confirmer" not in doute.sortie(d, h=3)


@pytest.mark.parametrize("plus", [{"soumise_le": "x"}, {"opposition": True}])
def test_heure_passee_hors_cas(doute, plus):
    assert "sortie_a_confirmer" not in doute.sortie(publiee(**plus), ("absente", 1), h=2)


def test_fiche_non_reecrite_sans_nouveaute(doute):
    d = doute.sortie(publiee())
    avant = json.dumps(d)
    assert json.dumps(doute.sortie(d, h=4)) == avant


def test_lien_deja_connu_jamais_reprogrammee(monde):
    """Boucle d'envoi ordinaire : une vidéo validée dont un lien existe déjà sur ce compte n'est pas renvoyée."""
    d = monde.dec()
    d["n"].update(chaine="@a", prevu_le=(datetime.fromisoformat(monde.creneau) + timedelta(hours=1)).isoformat(), lien_tiktok=VIEUX)
    clips = {c["id"]: c for c in P.lire(P.CLIPS, [])}
    assert P.programmer(P.reglages(), clips, d, datetime.now(timezone.utc)) == 0
    assert monde.buffer.crees == [] and d["n"]["envoi_a_verifier"]["traces"][0]["source"] == "lien_tiktok"


def test_preuves_date_du_lien():
    assert preuves.date_du_lien(LIEN) == Q and preuves.date_du_lien("https://www.tiktok.com/@a/video/123") is None
