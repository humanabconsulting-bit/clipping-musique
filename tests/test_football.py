from musique import football as fb


def _passages(joueur="yamal", n=20, duree=6.0):
    acts = ["regard", "dribble", "acceleration", "frappe", "celebration"]
    return [{"id": f"{i:010x}", "source": f"{joueur}_v.mp4", "joueur": joueur, "debut": i * 10.0,
             "fin": i * 10.0 + duree, "duree": duree, "max": duree, "score": 0.7, "gros_plan": 0.8,
             "empreinte": f"{(i * 0x1234567) & 0xFFFFFFFFFFFFFFFF:016x}", "action": acts[i % 5],
             "actions": {a: (0.6 if a == acts[i % 5] else 0.05) for a in fb.UTILES}} for i in range(n)]


def _beats(duree=44.0, pas=2.1):
    out, t = [], 0.0
    while t < duree - 0.5:
        out.append((round(t, 3), round(min(t + pas, duree), 3), 0.6))
        t += pas
    return out


def _mots(duree=44.0):
    return [{"debut": t, "fin": t + 0.3, "mot": "mot", "phrase": (k % 6 == 0)}
            for k, t in enumerate(x * 0.5 for x in range(int(duree * 2) - 1))]


def test_reconnaitre_surnoms_et_fautes():
    assert fb.reconnaitre("Lamine Jamal") == "yamal"
    assert fb.reconnaitre("CR7") == "ronaldo"
    assert fb.reconnaitre("dembouz") == "dembele"
    assert fb.reconnaitre("Benzma") == "benzema"
    assert fb.reconnaitre("Zidane") is None


def test_joueurs_cites_dans_les_paroles():
    assert fb.joueurs_cites("j'dribble comme Neymar, j'fais le Siuu") [0] == "neymar"


def test_segments_2_a_10_s_et_ouverture_artiste():
    segs = fb.segments(_beats(), _mots(), 44.0, premier=(2.4, 3.6))
    assert abs(segs[-1][1] - 44.0) < 1e-6 and segs[0][0] == 0
    assert 2.4 <= segs[0][1] - segs[0][0] <= 3.6
    assert all(fb.PLAN_MIN - 0.01 <= b - a <= fb.PLAN_MAX + 0.01 for a, b, _ in segs[1:])
    moy = sum(b - a for a, b, _ in segs) / len(segs)
    assert 3.0 <= moy <= 5.5


def test_a1_un_seul_joueur_et_artiste_synchro():
    segs = fb.segments(_beats(), _mots(), 44.0, premier=(2.4, 3.6))
    clip = {"nom": "timar_video.mp4", "chemin": "/x/timar_video.mp4", "decalage": 5.0}
    ch = fb.composer("A1", segs, _passages(), 26.3, "g", clip)
    assert ch[0]["origine"] == "artiste" and abs(ch[0]["depart"] - 31.3) < 1e-6
    assert all(x["origine"] == "football" for x in ch[1:])
    assert {x["joueur"] for x in ch[1:]} == {"yamal"}
    assert len({x["passage"] for x in ch[1:]}) == len(ch) - 1      # jamais deux fois le même passage
    assert fb.verifier(ch, "A1") == []


def test_a2_alternance_et_b_sans_artiste():
    segs = fb.segments(_beats(), _mots(), 44.0)
    clip = {"nom": "c.mp4", "chemin": "/x/c.mp4", "decalage": 0.0}
    a2 = fb.composer("A2", segs, _passages(), 0.0, "g", clip)
    assert [x["origine"] for x in a2[:4]] == ["artiste", "football", "artiste", "football"]
    b = fb.composer("B", segs, _passages(), 0.0, "g")
    assert all(x["origine"] == "football" for x in b) and fb.verifier(b, "B") == []


def test_b_ouverture_differente_des_anciennes():
    segs = fb.segments(_beats(), _mots(), 44.0)
    p = _passages()
    premiere = fb.composer("B", segs, p, 0.0, "g")[0]["plan"]["empreinte"]
    autre = fb.composer("B", segs, p, 0.0, "g", ouvertures_interdites=[premiere])[0]["plan"]["empreinte"]
    assert autre != premiere


def test_matiere_insuffisante_jamais_un_autre_joueur():
    segs = fb.segments(_beats(), _mots(), 44.0)
    try:
        fb.composer("B", segs, _passages(n=3), 0.0, "g")
        assert False
    except fb.MatiereInsuffisante:
        pass
    idx = {"passages": _passages("yamal", 3) + _passages("benzema", 20)}
    try:
        fb.choisir_joueur(idx, impose="Lamine Yamal", besoin=44)
        assert False
    except fb.MatiereInsuffisante:
        pass
    assert fb.choisir_joueur(idx, besoin=44) == "benzema"


def test_verifier_refuse_deux_joueurs_et_lifestyle():
    ch = [{"origine": "football", "joueur": "yamal", "duree": 4}, {"origine": "football", "joueur": "messi", "duree": 4},
          {"origine": "banque", "duree": 4}]
    pb = fb.verifier(ch, "B")
    assert any("footballeurs" in x for x in pb) and any("hors football" in x for x in pb)


def test_declenchement_et_quota():
    assert fb.declenchement(brief="Montage football demandé")["raison"] == "brief"
    assert fb.declenchement(paroles="comme Mbappé j'accélère")["joueur"] == "mbappe"
    assert fb.declenchement(ambiance="drill", part_ce_mois=0.05)["football"] is True
    assert fb.declenchement(ambiance="drill", part_ce_mois=0.2)["football"] is False
    assert fb.declenchement(ambiance="love")["football"] is False


def test_part_football():
    clips = [{"compte_cible": "@a", "cree_le": "2026-12-01", "format_montage": "football_B"},
             {"compte_cible": "@a", "cree_le": "2026-12-02"}, {"compte_cible": "@a", "cree_le": "2026-12-03"},
             {"compte_cible": "@a", "cree_le": "2026-12-04", "format_montage": "football_A1", "football_impose": True}]
    assert fb.part_football(clips, "@a", "2026-12") == 0.25


def test_plan_trop_long_coupe_et_fin_utile():
    from musique import football as f
    passages = [{"id": f"{i:02x}aa", "source": "yamal_x.mp4", "joueur": "yamal", "debut": i * 5.0, "fin": i * 5.0 + 4,
                 "duree": 4.0, "max": 4.0, "actions": {"celebration": 0.9}, "score": 0.5} for i in range(12)]
    segs = [(0.0, 4.0, 0.5), (4.0, 13.0, 0.5)]
    ch = f.composer("B", segs, passages, 0.0, "g")
    assert len(ch) == 3 and all(x["duree"] <= 4.6 for x in ch)
    a2 = f.composer("A2", segs, passages, 0.0, "g", clip={"nom": "c.mp4", "chemin": "c.mp4"})
    assert [x["origine"] for x in a2] == ["artiste", "football", "football"]
    idx = {"videos": {"yamal_x.mp4": {"fin_utile": 30}}, "passages": passages}
    assert max(p["fin"] for p in f.passages_du_joueur(idx, "yamal")) <= 30


def _scenes(longueurs, verdure=0.3):
    t, out = 0.0, []
    for L in longueurs:
        out.append({"a": t, "b": t + L, "nettete": 120, "verdure": verdure, "luminosite": 0.5, "mouvement": 0.6})
        t += L
    return out


def test_sequences_actions_completes():
    from musique import football as f
    seq = f.sequences(_scenes([1.2, 1.5, 0.3, 2.0, 4.0, 9.0]), "yamal_x.mp4", "yamal")
    assert seq and all(2.5 <= p["duree"] <= 8.0 for p in seq)
    bornes = {0.0, 1.2, 2.7, 3.0, 5.0, 9.0, 18.0}
    assert all(round(p["debut"], 2) in {round(x, 2) for x in bornes} and round(p["fin"], 2) in {round(x, 2) for x in bornes}
               for p in seq)                          # commence et finit TOUJOURS sur une coupe de la compilation
    assert not any(p["debut"] == 2.7 for p in seq)    # jamais sur un plan-flash
    large = f.sequences(_scenes([3.0, 3.0], verdure=0.9), "yamal_x.mp4", "yamal")
    assert all(p.get("ecarte") for p in large)


def test_composer_actions_coupe_avant_la_fin_de_l_action():
    from musique import football as f
    seq = [p for p in f.sequences(_scenes([3.1, 4.3, 2.9, 5.2, 3.7, 4.4, 3.3, 6.1, 2.8, 4.9, 3.6, 5.5] * 2),
                                  "yamal_x.mp4", "yamal")]
    for i, p in enumerate(seq):
        p["actions"] = {"dribble": 0.5, "celebration": 0.3 if i % 3 else 0.8}
    temps = [round(0.5 * i, 2) for i in range(1, 91)]
    choix, segs = f.composer_actions("B", temps, 45.0, seq, 10.0, "g")
    assert abs(segs[-1][1] - 45.0) < 1e-6 and segs[0][0] == 0
    for (a, b, _), x in zip(segs, choix):
        p = next(q for q in seq if q["id"] == x["passage"])
        assert x["depart"] == 0.0 and b - a <= p["duree"] + 0.05     # jamais au-delà de la fin de l'action
        assert b in temps or b == 45.0                                # coupe sur un temps de la musique
    a1, segs1 = f.composer_actions("A1", temps, 45.0, seq, 10.0, "g", clip={"nom": "c.mp4", "chemin": "c.mp4"})
    assert a1[0]["origine"] == "artiste" and 2.4 <= segs1[0][1] <= 3.6


def test_plans_larges_ecartes_sauf_buts():
    from musique import football as fb
    idx = {"videos": {"v.mp4": {}}, "passages": [
        {"id": "a", "joueur": "yamal", "source": "v.mp4", "debut": 0, "fin": 4, "action": "dribble", "taille_joueur": 0.05},
        {"id": "b", "joueur": "yamal", "source": "v.mp4", "debut": 4, "fin": 8, "action": "dribble", "taille_joueur": 0.4},
        {"id": "c", "joueur": "yamal", "source": "v.mp4", "debut": 8, "fin": 12, "action": "but", "taille_joueur": 0.06},
        {"id": "d", "joueur": "yamal", "source": "v.mp4", "debut": 12, "fin": 16, "action": "dribble"}]}
    assert [p["id"] for p in fb.passages_du_joueur(idx, "yamal")] == ["b", "c", "d"]
