"""Moteur de récupération : connecteurs indépendants, ordre, versions suspectes (sans réseau, noms fictifs)."""
import unittest
from pathlib import Path

from musique import recuperation as r

INFO = {"lisible": True, "duree": 180.0, "taille": 10, "largeur": 1920, "hauteur": 1080, "son": True}


def sonde(_f):
    return dict(INFO)


def test_type_lien_et_politique():
    assert r.type_lien("https://we.tl/t-abc") == "wetransfer"
    assert r.type_lien("https://www.tiktok.com/@x/video/1") == "tiktok"
    assert r.type_lien("https://open.spotify.com/track/1") == "spotify"
    assert r.type_lien("https://exemple.org/son.mp3") == "direct"
    assert r.POLITIQUE["tiktok"] == "identifier" and r.POLITIQUE["youtube"] == "identifier"
    assert r.POLITIQUE["drive"] == "recuperer"


def test_correspondance_noms():
    assert r.correspond("ArtisteA - Colombe feat. ArtisteB Clip Officiel", "ArtisteA ft ArtisteB", "COLOMBE") == 100
    assert r.correspond("EmissionSoleil ArtisteA partie 2", "ArtisteA", "EMISSION SOLEIL") > 0   # mots collés
    assert r.correspond("ArtisteA - Etoile", "ArtisteA", "COLOMBE") == 0
    assert r.alertes_version("Colombe (Sped Up)", "Colombe") == ["accélérée"]
    assert r.alertes_version("Colombe Remix", "Colombe Remix") == []          # demandé dans le titre


def test_banques_ignore_les_montages():
    assets = {"clips-2026-12": ["m0001_artistea_colombe.mp4"], "sons": ["artistea_colombe.m4a"],
              "banque-artistea": ["artistea_colombe-clip.mp4", "artistea_etoile.mp4"]}
    res = r.depuis_banques(assets, "artistea", "ArtisteA", "Colombe")
    assert [x["nom"] for x in res] == ["artistea_colombe.m4a", "artistea_colombe-clip.mp4"]


def test_mac_dedoublonne_et_ecarte_les_remix(tmp_path: Path):
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "ArtisteA - Colombe Clip Officiel.mp4").write_bytes(b"x" * 10)
    (tmp_path / "a" / "ArtisteA - Colombe (Remix).mp3").write_bytes(b"y")
    (tmp_path / "a" / ".cache").mkdir()
    (tmp_path / "a" / ".cache" / "ArtisteA - Colombe.mp4").write_bytes(b"z")
    res = r.depuis_mac([tmp_path / "a", tmp_path / "b"], "artistea", "ArtisteA", "Colombe", sonde)
    assert len(res) == 2 and res[0]["alertes"] == [] and res[1]["alertes"] == ["remix"]


def test_une_methode_en_panne_n_arrete_pas_les_autres(tmp_path: Path):
    (tmp_path / "ArtisteA - Colombe.mp4").write_bytes(b"x")

    def panne(*_a):
        raise RuntimeError("503")
    res = r.rechercher("ArtisteA", "Colombe", "artistea", dossiers=[tmp_path], chercher_public=panne,
                       ident=panne, sonde=sonde)
    assert res["statut"] == "TROUVE" and res["source"]["methode"] == "local"
    assert {j["methode"]: j["ok"] for j in res["journal"]}["public"] is False


def test_banque_passe_avant_le_mac_et_blocage(tmp_path: Path):
    (tmp_path / "ArtisteA - Colombe.mp4").write_bytes(b"x")
    res = r.rechercher("ArtisteA", "Colombe", "artistea", assets={"sons": ["artistea_colombe.m4a"]},
                       dossiers=[tmp_path], ident=lambda a, t: {}, sonde=sonde)
    assert res["source"]["methode"] == "banque"
    vide = r.rechercher("ArtisteA", "Minuit", "artistea", liens=["https://www.tiktok.com/@x/video/1"],
                        ident=lambda a, t: {}, sonde=sonde)
    assert vide["statut"] == "BLOQUE" and "Minuit" in vide["blocage"]
    assert any(j["methode"] == "tiktok" for j in vide["journal"])


def test_extrait_jamais_complet():
    assert r.extrait({"duree": 45}, None)
    assert r.extrait({"duree": 150}, 200)
    assert not r.extrait({"duree": 198}, 200)


class Deezer(unittest.TestCase):
    """Identité par l'API publique de Deezer (faux serveur) + pistes autorisées quand rien n'est trouvé."""

    def test_identite_et_solutions(self):
        from musique import recuperation as r

        class Rep:
            def __init__(self, d): self.d, self.status_code = d, 200
            def json(self): return self.d

        class Http:
            def get(self, url, params=None, timeout=None):
                if "search" in url:
                    return Rep({"data": [{"id": 7, "title": "Colombe", "artist": {"name": "ArtisteA"}},
                                         {"id": 8, "title": "Colombe (Remix)", "artist": {"name": "Autre"}}]})
                return Rep({"duration": 166, "isrc": "FRXX00000001", "release_date": "2026-12-17", "link": "x",
                            "contributors": [{"name": "ArtisteA"}, {"name": "InviteB"}]})
        i = r.identite_deezer("ArtisteA ft InviteB", "Colombe", Http())
        self.assertTrue(i["sorti"])
        self.assertEqual((i["duree_s"], i["isrc"], i["invites"]), (166.0, "FRXX00000001", ["InviteB"]))
        sol = r.solutions(i, campagne_rejointe=False)
        self.assertIn("rejoindre la campagne", sol[0])
        self.assertTrue(any("PAYANT" in x for x in sol))
        self.assertFalse(any("ssstik" in x.lower() or "loader" in x.lower() for x in sol))


class Tracklist(unittest.TestCase):
    """Tracklist officielle par sigle (« LDDB ») et titre du brief résolu par les invités (faux serveur Deezer)."""

    class Rep:
        def __init__(self, d): self.d, self.status_code = d, 200
        def json(self): return self.d

    def http(self):
        Rep = self.Rep

        class Http:
            def get(self, url, params=None, timeout=None):
                if url.endswith("/search/album"):
                    return Rep({"data": [
                        {"id": 1, "title": "Les Nuits Du Bord", "artist": {"name": "Artiste A"}, "nb_tracks": 12},
                        {"id": 2, "title": "Les Nuits Du Bord (Réédition)", "artist": {"name": "Artiste A"}, "nb_tracks": 20},
                        {"id": 3, "title": "Autre", "artist": {"name": "Quelquun"}, "nb_tracks": 9}]})
                if "/album/2/tracks" in url:
                    return Rep({"data": [{"title": "Colombe"}, {"title": "Minuit"}]})
                if url.endswith("/search"):
                    return Rep({"data": [{"id": 5, "title": "ETOILE (feat. Invite-B)", "artist": {"name": "Artiste A"}},
                                         {"id": 6, "title": "LUNE", "artist": {"name": "Artiste A"}}]})
                if url.endswith("/track/5"):
                    return Rep({"contributors": [{"name": "Artiste A"}, {"name": "Invite-B"}]})
                if url.endswith("/track/6"):
                    return Rep({"contributors": [{"name": "Artiste A"}, {"name": "Invite C"}]})
                raise AssertionError(url)
        return Http()

    def test_sigle_et_reedition(self):
        self.assertEqual(r.tracklist_deezer("ARTISTEA", "LNDB RÉÉDITION", self.http()), ["Colombe", "Minuit"])

    def test_titre_du_brief_par_les_invites(self):
        self.assertEqual(r.resoudre_titre("ArtisteA", "ArtisteA Invite B", self.http()), "ETOILE (feat. Invite-B)")
        self.assertEqual(r.resoudre_titre("ArtisteA", "ArtisteA Invite C", self.http()), "LUNE", "invité dans les crédits")
        self.assertIsNone(r.resoudre_titre("ArtisteA", "ArtisteA Personne", self.http()))


def test_mac_par_tags_et_isrc(tmp_path: Path):
    """Nom de fichier quelconque : trouvé par ses tags, ou par l'ISRC ; un ISRC différent écarte le fichier."""
    (tmp_path / "piste01.m4a").write_bytes(b"x")
    (tmp_path / "ArtisteA - Colombe.mp3").write_bytes(b"y")
    tags = {"piste01.m4a": {"titre": "Colombe (feat. InviteB)", "artiste": "ArtisteA", "isrc": "FRZZZ2600001"},
            "ArtisteA - Colombe.mp3": {"titre": "Colombe", "artiste": "ArtisteA", "isrc": "FRZZZ2600099"}}
    lire = lambda f: tags[f.name]  # noqa: E731
    res = r.depuis_mac([tmp_path], "artistea", "ArtisteA", "Colombe", sonde, lire_tags=lire)
    assert {x["chemin"].split("/")[-1]: x["preuve"] for x in res} == {"piste01.m4a": "tags", "ArtisteA - Colombe.mp3": "nom"}
    res = r.depuis_mac([tmp_path], "artistea", "ArtisteA", "Colombe", sonde, isrc="FR-ZZZ-26-00001", lire_tags=lire)
    assert [(x["chemin"].split("/")[-1], x["preuve"], x["score"] >= 100) for x in res] == [("piste01.m4a", "ISRC", True)]


def test_wetransfer_adresse_de_marque_et_adresse_dans_la_page():
    from musique import deposer
    assert deposer.wetransfer_ids("https://wetransfer.com/downloads/abc123/def456") == ("wetransfer.com", ["abc123", "def456"])
    assert deposer.wetransfer_ids("https://marque.wetransfer.com/downloads/abc123/dest9/def456?t_exp=1") == ("marque.wetransfer.com", ["abc123", "dest9", "def456"])
    assert deposer.wetransfer_ids("https://we.tl/t-xyz", 'x "https:\\/\\/marque.wetransfer.com\\/downloads\\/abc123\\/def456" y') == ("marque.wetransfer.com", ["abc123", "def456"])
    assert deposer.wetransfer_ids("https://we.tl/t-xyz", "rien") is None
    assert deposer.wetransfer_ids("https://exemple.com/downloads/a/b") is None


def test_wetransfer_hote_de_marque_puis_hote_principal(monkeypatch, tmp_path):
    from musique import deposer
    appels = []

    class Rep:
        def __init__(self, url="", code=200, j=None, texte=""):
            self.url, self.status_code, self._j, self.text, self.history, self.ok = url, code, j, texte, [1], code < 400
        def json(self):
            return self._j or {}

    class S:
        headers = {}
        def get(self, url, **k):
            return Rep("https://marque.wetransfer.com/downloads/abc123/def456")
        def post(self, url, **k):
            appels.append(url.split("/")[2])
            return Rep(code=403) if "marque" in url else Rep(j={"direct_link": "https://d/f"})
    monkeypatch.setattr(deposer.requests, "Session", S)
    monkeypatch.setattr(deposer, "_telecharger", lambda lien, d, s: tmp_path / "ok.zip")
    assert deposer.wetransfer("https://we.tl/t-x", tmp_path).name == "ok.zip"
    assert appels == ["marque.wetransfer.com", "wetransfer.com"]
