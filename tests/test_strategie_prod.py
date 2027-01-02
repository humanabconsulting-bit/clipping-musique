"""Décisions du 02/01/2027 : passage réutilisable, 80 % d'images différentes, 3 + 1, compositions, priorités, déplacements."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from musique import registre, strategie_prod as s, univers

NOW = datetime(2027, 1, 2, 12, tzinfo=timezone.utc)


@contextmanager
def regle(**k):
    avant = dict(s._cache)
    try:
        m = s.CONFIG.stat().st_mtime_ns
    except OSError:
        m = None
    s._cache.update(m=m, cfg=cfg(**k))
    try:
        yield
    finally:
        s._cache.clear()
        s._cache.update(avant)


def cfg(**k):
    return {"agence": {"strategie": {"actif": True, **k}}}


def video(code, compte, plans, debut=10, fin=42, image="0" * 16, mode_prevu="2027-01-02T17:30:00+00:00"):
    c = {"id": code, "code": code, "artiste": "x", "titre_son": "t", "source": "t.mp3", "compte_cible": compte, "debut": debut, "fin": fin,
         "plans": [{"nom": n, "debut_source": a, "duree": 2, "origine": "generale"} for n, a in plans], "empreinte": {"debut": image}}
    return registre.fiche(c, {"prevu_le": mode_prevu, "chaine": compte})


DIX = [(f"f{i}.mp4", 0) for i in range(10)]


def test_coupe_par_defaut_anciennes_regles():
    a, b = video("M1", "@a", DIX), video("M2", "@b", [(f"g{i}.mp4", 0) for i in range(10)], image="f" * 16)
    with regle(actif=False):
        assert any(x["type"] == "musique" for x in registre.collisions(a, b))


def test_meme_passage_images_neuves_autorise():
    a, b = video("M1", "@a", DIX), video("M2", "@b", [(f"g{i}.mp4", 0) for i in range(10)], image="f" * 16)
    with regle():
        assert registre.collisions(a, b) == []
        assert registre.du_jour(a, "2027-01-02", {"M2": b}) == []


def test_deux_plans_sur_dix_passent_trois_non():
    a = video("M1", "@a", DIX)
    deux = video("M2", "@b", [(f"g{i}.mp4", 0) for i in range(8)] + DIX[1:3], image="f" * 16)
    trois = video("M3", "@b", [(f"g{i}.mp4", 0) for i in range(7)] + DIX[1:4], image="f" * 16)
    with regle():
        assert registre.collisions(a, deux) == []
        assert registre.collisions(a, trois)[0]["type"] == "images"


def test_meme_fichier_renomme_reste_un_doublon():
    """Le contenu compte, pas le nom : même empreinte de fichier = même source."""
    emp = {"copie.mp4": "abc", "f.mp4": "abc"}
    assert registre.source("copie.mp4", emp) == registre.source("f.mp4", emp)


def test_premiere_image_identique_refusee():
    a, b = video("M1", "@a", DIX), video("M2", "@b", [(f"g{i}.mp4", 0) for i in range(10)])
    with regle():
        assert {x["type"] for x in registre.collisions(a, b)} == {"premiere_image"}


def test_meme_compte_meme_passage_vingt_pour_cent():
    a = video("M1", "@a", DIX)
    b = video("M2", "@a", [(f"g{i}.mp4", 0) for i in range(7)] + DIX[1:4], image="f" * 16)
    with regle():
        assert registre.du_jour(a, "2027-01-02", {"M2": b})
    with regle(actif=False):
        assert registre.du_jour(a, "2027-01-02", {"M2": b}) == []


def test_cycle_trois_plus_un():
    lot = [{"debut": 40.0, "fin": 72.0, "score": 1.0}, {"debut": 80.0, "fin": 112.0, "score": .8}, {"debut": 0.0, "fin": 32.0, "score": .6}]

    def choisir(n, pris):
        return [dict(p) for p in lot if not any(min(p["fin"], f) > max(p["debut"], d) for d, f in pris)][:n]
    with regle():
        faits = []
        debuts = []
        for _ in range(8):
            p = s.choisir_cycle(choisir, 1, faits)[0]
            debuts.append(p["debut"])
            faits.append((p["debut"], p["fin"]))
        assert debuts == [40, 40, 40, 80, 40, 40, 40, 0]      # le 2e alternatif est un NOUVEAU passage
        assert [p["debut"] for p in s.choisir_cycle(choisir, 4, [])] == [40, 40, 40, 80]


def test_compositions_tournent_et_serie_reutilisable():
    artiste = [{"nom": f"banque-x/a{i}.mp4", "origine": "artiste", "duree": 9} for i in range(8)]
    plans = artiste + [{"nom": "vie.mp4", "origine": "generale", "duree": 9}, {"nom": "snowfall-1.mp4", "origine": "generale", "duree": 9}]
    vus, clips = [], []
    with regle():
        for i in range(6):
            v = univers.choisir_variante(plans, "x", "T", "arme balle sang", clips, duree=30)
            vus.append(v["variante"])
            clips.append({"code": f"M{i}", "artiste": "x", "titre_son": "T", "composition": v, "plans": [{"nom": "snowfall-1.mp4"}] if v["serie"] else []})
        assert vus[:4] == ["B", "E", "A", "D"]
        assert vus[4:] == ["B", "E"]                           # une composition peut revenir
        assert univers.choisir_variante(plans, "x", "T", "je t'aime", clips, duree=30)["serie"] is None      # paroles hors univers


def camp(budget, age, fin="2027-02-01"):
    return {"budget_restant": budget, "budget_total": 1000, "decouverte_le": (NOW - timedelta(days=age)).isoformat(), "date_fin": fin}


def test_niveaux_commerciaux():
    with regle():
        assert s.niveau("n", camp(300, 1), NOW)[0] == 1
        assert s.niveau("b", camp(900, 20), NOW)[0] == 2
        assert s.niveau("v", camp(300, 20), NOW)[0] == 3
        assert s.niveau("v", camp(300, 20), NOW, cfg(campagnes_prioritaires=["v"]))[0] == 0
        assert s.nouvelle({}, NOW) == 0                         # date inconnue : jamais supposée nouvelle


def lignes():
    return [{"compte": "@a", "quand": NOW + timedelta(hours=h), "code": c, "campagne": "v", "etat": "buffer"} for h, c in ((20, "V1"), (23, "V2"), (26, "V3"))]


def proposer(c, camps, cand, l=None, compatible=lambda *a: True):
    libres = lambda compte, q, pris: NOW + timedelta(hours=60 + 3 * len(pris))  # noqa: E731
    return s.deplacements(c, l or lignes(), cand, camps, NOW, compatible, libres)


def test_deplacements_deux_sur_trois_au_plus():
    camps = {"v": camp(300, 20), "n": camp(900, 0)}
    cand = [{"code": f"N{i}", "compte": "@a", "campagne": "n", "quand": None} for i in range(3)]
    d = proposer(cfg(par_compte_et_jour=2, deplacements_par_passage=9), camps, cand, [dict(x, quand=datetime(2027, 1, 3, h, tzinfo=timezone.utc)) for x, h in zip(lignes(), (14, 17, 20))])
    assert [(x["nouvelle"], x["ancienne"]) for x in d] == [("N0", "V1"), ("N1", "V2")]
    assert d[0]["nouvel_horaire"] != d[1]["nouvel_horaire"]


def test_deplacement_refuse_si_risque():
    cand = [{"code": "N", "compte": "@a", "campagne": "n", "quand": None}]
    camps = {"v": camp(300, 20), "n": camp(900, 0)}
    assert proposer(cfg(), {**camps, "v": camp(300, 20, "2027-01-03")}, cand) == []                      # campagne finie avant le report
    assert proposer(cfg(), camps, cand, [dict(x, deplacee=2) for x in lignes()]) == []                   # déjà repoussée deux fois
    assert proposer(cfg(creneaux_verrouilles=["@a|2027-01-03"]), camps, cand) == []
    assert proposer(cfg(), camps, cand, compatible=lambda *a: False) == []
    assert proposer(cfg(), {**camps, "n": camp(900, 30)}, cand) == []                                    # campagne ancienne : elle ne déplace rien
    assert proposer(cfg(), camps, [dict(cand[0], quand=NOW + timedelta(hours=5))]) == []                 # déjà mieux placée


def test_base_remplace_les_plans_en_trop():
    """02/01 : vidéo écartée pour 21 % de plans communs (4 sur 19) alors que 20 % sont permis → les plans en trop sont remplacés."""
    from musique import run
    segs = [(i * 2, i * 2 + 2, 1) for i in range(20)]
    c = {"code": "M9", "artiste": "x", "titre_son": "T", "debut": 100.0}
    autre = {"code": "M1", "artiste": "x", "titre_son": "T", "plans": [{"nom": "clip.mp4", "debut_source": 110 + 2 * i, "duree": 2, "origine": "base"} for i in range(10)]}
    with regle():
        neufs = run._surplus_base(c, segs, [autre], "clip.mp4", {}, set())
        communs = set(range(5, 15))
        assert neufs <= communs and len(communs - neufs) == 3             # 15 % : sous les 20 %, avec un plan de marge
        assert run._surplus_base(c, segs, [dict(autre, ecartee=True)], "clip.mp4", {}, set()) == set()
        assert run._surplus_base(c, segs, [autre], "clip.mp4", {}, communs) == set()


def test_base_extraits_lifestyle_jamais_repris_du_meme_passage():
    # M0302 / M0295 : les images de remplacement venaient des mêmes moments → 50 % en commun, vidéo écartée
    from musique import registre, run
    c = {"id": "n", "code": "N", "artiste": "a", "titre_son": "T", "debut": 15.3, "fin": 46.7}
    vue = lambda code, nom, debut: {"code": code, "artiste": "a", "titre_son": "T", "debut": debut, "fin": debut + 30,  # noqa: E731
                                    "plans": [{"nom": nom, "depart": 7.0, "duree": 1.9, "origine": "generale", "debut_source": 7.0}]}
    plans = [{"nom": n, "debut": 0, "duree": 9.5, "origine": "generale"} for n in ("x.mp4", "y.mp4")]
    evites = run._extraits_deja_montres(c, plans, [vue("P", "x.mp4", 14.0), vue("Q", "y.mp4", 100.0), dict(vue("R", "y.mp4", 14.0), ecartee=True)], {})
    assert set(evites[0]) == {"x.mp4", "y.mp4"} and set(evites[1]) == {"x.mp4"} and evites[2] == {}      # le même passage est gardé le plus longtemps
    segs = [(0.0, 1.9, 0.5), (1.9, 3.8, 0.5), (3.8, 5.7, 0.5)]
    choix = run._choisir_libres(plans, segs, c, [], {}, {}, {}, [], {}, lambda *a: None, evites=evites)
    for x in choix:
        assert x["nom"] != "x.mp4" or registre.commun(x["depart"], x["depart"] + 1.9, 7.0, 8.9) <= registre.MARGE_IMAGE


def test_clip_officiel_sert_de_base_sans_banque_d_images():
    from musique import chef
    m = {"type": "clip_officiel", "campagnes": ["n"], "statut": "QUALITE_VERIFIEE", "qualite": {"ok": True, "audio": True, "video": True},
         "autorisation": "fourni", "duree": 200, "artiste": "l-x", "titre": "Été", "emplacements": ["release:entrees/l-x_ete.mp4"]}
    camps = {"n": {**camp(900, 0), "titre": "L X - ÉTÉ", "statut": "REJOINTE", "statut_site": "en_cours", "derniere_verification": NOW.isoformat()}}
    c = {"agence": {"strategie": {"actif": True}}}
    ev = {"n": {"decision": "PRODUIRE", "artiste": "lx"}}
    appel = lambda media, cc=c: chef.pistes(camps, ev, [], {}, {}, {"medias": {"a": media}}, cc, NOW)  # noqa: E731
    lot, refus = appel(m)
    assert lot[0]["mode"] == "base" and lot[0]["source"] == "l-x_ete.mp4" and not refus
    for faux in (dict(m, statut="A_VERIFIER"), dict(m, autorisation="inconnue"), dict(m, campagnes=["autre"]), dict(m, duree=29), dict(m, titre="Autre"),
                 dict(m, qualite={"ok": True, "video": True}), dict(m, emplacements=[])):
        assert appel(faux) == ([], {"n": "aucune image de l'artiste"})
    assert appel(m, {})[0] == []                                   # stratégie coupée : ancienne règle
