"""Fiches artistes (chantier 3.2) : identification du principal et des invités, recherche sans doublon, cycle de vie
provisoire → actif, vue calculée, ressources manquantes, passage en featuring, priorité neutre d'un nouvel artiste.
Données fictives : « Art », « Autre », « Invité ». Aucun réseau, aucune vidéo."""
import copy
import json
from datetime import datetime, timezone

import pytest

from musique import agence, chef, commun
from musique import fiches_artistes as fa

T0, T1 = "2027-01-01T10:00:00+00:00", "2027-01-02T10:00:00+00:00"
ARTISTES = [{"cle": "art", "nom": "Art", "accord": True}, {"cle": "autre", "nom": "Autre Nom", "accord": True}]


def camp(titre, statut="DECOUVERTE", **k):
    return {"titre": titre, "artiste_ou_streamer": titre.split(" - ")[0], "statut": statut, **k}


def idx(artistes=None, reg=None):
    return fa.index(reg or fa.vide(), ARTISTES if artistes is None else artistes)


# ------------------------------------------------------------------------------------------ lecture du titre
@pytest.mark.parametrize("titre, principal, invites, morceau", [
    ("ART - TITRE", "ART", [], "TITRE"),
    ("ART FEAT INVITÉ - TITRE", "ART", ["INVITÉ"], "TITRE"),
    ("Art feat. Invité - Titre", "Art", ["Invité"], "Titre"),
    ("ART FT INVITÉ - TITRE", "ART", ["INVITÉ"], "TITRE"),
    ("Art ft. Invité & Second - Titre", "Art", ["Invité", "Second"], "Titre"),
    ("ART - TITRE (feat. Invité)", "ART", ["Invité"], "TITRE"),
    ("ART - TITRE (FT INVITÉ, SECOND)", "ART", ["INVITÉ", "SECOND"], "TITRE"),
    ("ART", "ART", [], ""),
])
def test_principal_et_invites_lus_dans_le_titre(titre, principal, invites, morceau):
    a = fa.analyser(camp(titre))
    assert (a["principal"], a["invites"], a["titre"], a["cosignataires"]) == (principal, invites, morceau, [])


@pytest.mark.parametrize("titre", ["ART X AUTRE - TITRE", "ART & AUTRE - TITRE", "Art et Autre - Titre", "ART, AUTRE - TITRE"])
def test_cosignature_reperee_sans_rien_decider(titre):
    a = fa.analyser(camp(titre))
    assert a["principal"].casefold() == "art" and [c.casefold() for c in a["cosignataires"]] == ["autre"]
    assert a["invites"] == [] and a["signature"] == "artautre"


def test_un_invite_n_est_jamais_repete_et_le_principal_n_est_pas_son_invite():
    a = fa.analyser({"titre": "ART FT INVITÉ - TITRE (feat. Invite)", "artiste_ou_streamer": "ART FT INVITÉ"})
    assert a["invites"] == ["INVITÉ"]


# ------------------------------------------------------------------------------------------ recherche d'une fiche
@pytest.mark.parametrize("ecrit", ["ART", "art", "Ârt", "A-r-t", "a r t", "AUTRE NOM", "Autre-Nom", "autrenom", "AUTRE"])
def test_meme_artiste_aux_accents_tirets_espaces_et_majuscules_pres(ecrit):
    r = fa.chercher(ecrit, idx())
    assert r["statut"] == "trouve" and r["cle"] in ("art", "autre")


def test_alias_connu_retrouve_la_fiche():
    reg = fa.vide()
    reg["artistes"]["art"] = {"id": "A0001", "nom": "Art", "alias": ["L'Artiste"]}
    assert fa.chercher("lartiste", idx(reg=reg), reg)["cle"] == "art"


@pytest.mark.parametrize("connu, ecrit, raison", [
    ("La Maison", "Maison", "article en plus ou en moins"),
    ("Maison", "Ma1son", "chiffres et lettres proches"),
    ("Maison", "Maisonn", "lettre doublée"),
    ("Maison", "Maizon", "une lettre d'écart"),
    ("Maison Bleue", "Maison", "nom contenu dans l'autre"),
])
def test_ecriture_seulement_proche_jamais_fusionnee(connu, ecrit, raison):
    r = fa.chercher(ecrit, idx([{"cle": commun.simplifier(connu), "nom": connu}]))
    assert r["statut"] == "ambigu" and r["cle"] == ""
    assert [(c["cle"], c["raison"]) for c in r["candidats"]] == [(commun.simplifier(connu), raison)]


@pytest.mark.parametrize("ecrit", ["Invité", "Arto Bleu", "Ar", "Nomade", "Tra"])
def test_deux_artistes_differents_restent_differents(ecrit):
    assert fa.chercher(ecrit, idx())["statut"] == "inconnu"


def test_noms_courts_une_lettre_d_ecart_ne_suffit_pas():
    assert fa.proche("Nova", "Noma") == "" and fa.proche("Novak", "Nomak") == "une lettre d'écart"


def test_deux_fiches_pour_la_meme_ecriture_signalees():
    r = fa.chercher("Art", idx([{"cle": "art", "nom": "Art"}, {"cle": "art2", "nom": "ART"}]))
    assert r["statut"] == "ambigu" and r["par"] == "doublon" and len(r["candidats"]) == 2


# ------------------------------------------------------------------------------------------ artiste principal
def test_featuring_rattache_au_principal_connu():
    r = fa.resoudre(camp("ART FEAT INVITÉ - TITRE"), idx())
    assert (r["statut"], r["cle"], r["invites"], r["question"]) == ("trouve", "art", ["INVITÉ"], None)


def test_cosignature_premier_connu_les_autres_sont_ses_invites():
    r = fa.resoudre(camp("ART & INVITÉ - TITRE"), idx())
    assert (r["statut"], r["cle"], r["invites"]) == ("trouve", "art", ["INVITÉ"])


def test_cosignature_sans_premier_connu_question_unique_avec_candidats():
    r = fa.resoudre(camp("INVITÉ X ART - TITRE"), idx())
    assert r["statut"] == "ambigu" and r["question"]["id"] == "principal:inviteart"
    assert [c["choix"] for c in r["question"]["candidats"]] == ["nouveau:INVITÉ", "cle:art", "nouveau:INVITÉ X ART"]


def test_duo_connu_comme_une_seule_fiche():
    duo = [{"cle": "duo", "nom": "Art & Invité"}]
    r = fa.resoudre(camp("ART & INVITÉ - TITRE"), idx(duo))
    assert (r["statut"], r["cle"], r["invites"]) == ("trouve", "duo", [])


def test_nom_inconnu_mais_proche_question_identite():
    r = fa.resoudre(camp("AUTRE NOME - TITRE"), idx())
    assert r["statut"] == "ambigu" and r["question"]["type"] == "identite"
    assert [c["choix"] for c in r["question"]["candidats"]] == ["cle:autre", "nouveau:AUTRE NOME"]


# ------------------------------------------------------------------------------------------ cycle de vie
def test_architecture_appliquee_aux_artistes_deja_enregistres():
    reg = fa.vide()
    faits = fa.mettre_a_jour(reg, ARTISTES + [{"cle": "neuf", "nom": "Neuf", "ajoute_par": "agence"}], {}, T0,
                             {"art": ("2026-11-24T10:00:00+00:00", "première vidéo fabriquée")})
    assert [f["id"] for f in reg["artistes"].values()] == ["A0001", "A0002", "A0003"] and len(faits) == 3
    assert reg["artistes"]["art"]["integre_le"].startswith("2026-11-24") and reg["artistes"]["autre"]["integre_le"] == T0
    assert reg["artistes"]["art"]["statut"] == "actif"           # enregistré par le propriétaire avant ce chantier
    assert reg["artistes"]["neuf"]["statut"] == "provisoire"      # ajouté seul par l'agence, campagne jamais rejointe


def test_artiste_inconnu_fiche_provisoire_puis_active_apres_participation():
    reg, camps = fa.vide(), {"c1": camp("NOUVEAU FT INVITÉ - TITRE")}
    fa.mettre_a_jour(reg, ARTISTES, camps, T0)
    f = reg["artistes"]["nouveau"]
    assert (f["id"], f["nom"], f["statut"], f["origine"]) == ("A0003", "Nouveau", "provisoire", "campagne:c1")
    assert "invite" not in reg["artistes"]                       # jamais de fiche ni de bibliothèque pour l'invité
    assert reg["featurings"]["c1"] == {"principal": "nouveau", "invites": ["INVITÉ"], "titre": "TITRE", "signature": "nouveau"}
    camps["c1"]["statut"] = "EN_ATTENTE_PARTICIPATION"
    fa.mettre_a_jour(reg, ARTISTES, camps, T1)
    assert f["statut"] == "provisoire"                           # une demande n'est pas une participation confirmée
    camps["c1"]["statut"] = "REJOINTE"
    faits = fa.mettre_a_jour(reg, ARTISTES, camps, T1)
    assert (f["statut"], f["active_le"], f["active_par"]) == ("actif", T1, "c1") and len(faits) == 1
    camps["c1"]["statut"] = "TERMINEE"
    assert fa.mettre_a_jour(reg, ARTISTES, camps, T1) == [] and f["statut"] == "actif"     # ne redevient jamais provisoire


def test_mise_a_jour_idempotente():
    reg, camps = fa.vide(), {"c1": camp("NOUVEAU - TITRE", "REJOINTE"), "c2": camp("A-R-T FT INVITÉ - TITRE"), "c3": camp("X & Y - T")}
    fa.mettre_a_jour(reg, ARTISTES, camps, T0)
    avant = copy.deepcopy(reg)
    assert fa.mettre_a_jour(reg, ARTISTES, camps, T1) == [] and reg == avant


def test_identifiant_jamais_reutilise():
    reg = fa.vide()
    fa.mettre_a_jour(reg, ARTISTES, {}, T0)
    del reg["artistes"]["autre"]                                 # même si une fiche disparaissait à la main
    fa.mettre_a_jour(reg, ARTISTES, {"c": camp("TROIS - T")}, T1)
    assert sorted(f["id"] for f in reg["artistes"].values()) == ["A0001", "A0003", "A0004"]
    reg["prochain"] = 1                                          # compteur abîmé : on repart au-dessus du plus grand
    fa.mettre_a_jour(reg, ARTISTES, {"c": camp("TROIS - T"), "d": camp("QUATRE - T")}, T1)
    assert reg["artistes"]["quatre"]["id"] == "A0005"


def test_variante_d_ecriture_devient_un_alias_pas_une_seconde_fiche():
    reg = fa.vide()
    fa.mettre_a_jour(reg, ARTISTES, {"c": camp("AUTRE-NOM - TITRE"), "d": camp("Autre nom - T2")}, T0)
    assert list(reg["artistes"]) == ["art", "autre"] and reg["artistes"]["autre"]["alias"] == ["AUTRE-NOM"]


def test_doute_une_seule_question_aucune_fiche_et_reponse_memorisee():
    reg, camps = fa.vide(), {"c": camp("AUTRE NOME - TITRE"), "d": camp("AUTRE NOME - SUITE")}
    fa.mettre_a_jour(reg, ARTISTES, camps, T0)
    fa.mettre_a_jour(reg, ARTISTES, camps, T1)
    assert list(reg["artistes"]) == ["art", "autre"] and list(reg["questions"]) == ["identite:autrenome"]
    q = reg["questions"]["identite:autrenome"]
    assert q["campagnes"] == ["c", "d"] and q["posee_le"] == T0 and len(fa.ouvertes(reg)) == 1
    assert not fa.repondre(reg, "identite:autrenome", "cle:inconnue", T1) and not fa.repondre(reg, "absente", "cle:autre", T1)
    assert fa.repondre(reg, "identite:autrenome", "cle:autre", T1)
    assert reg["artistes"]["autre"]["alias"] == ["AUTRE NOME"] and fa.ouvertes(reg) == []
    fa.mettre_a_jour(reg, ARTISTES, camps, T1)
    assert list(reg["artistes"]) == ["art", "autre"] and reg["featurings"]["c"]["principal"] == "autre"
    assert list(reg["questions"]) == ["identite:autrenome"]       # jamais reposée


def test_reponse_autre_artiste_cree_la_fiche_sans_reposer_la_question():
    reg, camps = fa.vide(), {"c": camp("AUTRE NOME - TITRE")}
    fa.mettre_a_jour(reg, ARTISTES, camps, T0)
    assert fa.repondre(reg, "identite:autrenome", "nouveau:AUTRE NOME", T1)
    fa.mettre_a_jour(reg, ARTISTES, camps, T1)
    assert reg["artistes"]["autrenome"]["statut"] == "provisoire" and len(reg["questions"]) == 1


def test_principal_tranche_par_le_proprietaire_puis_memorise():
    reg, camps = fa.vide(), {"c": camp("PREMIER X SECOND - TITRE")}
    fa.mettre_a_jour(reg, ARTISTES, camps, T0)
    assert "premier" not in reg["artistes"] and fa.ouvertes(reg)[0]["type"] == "principal"
    assert fa.repondre(reg, "principal:premiersecond", "nouveau:SECOND", T1)
    fa.mettre_a_jour(reg, ARTISTES, camps, T1)
    assert reg["featurings"]["c"] == {"principal": "second", "invites": ["PREMIER"], "titre": "TITRE", "signature": "premiersecond"}
    assert "premier" not in reg["artistes"] and reg["artistes"]["second"]["statut"] == "provisoire"


def test_principal_tranche_un_seul_groupe():
    reg, camps = fa.vide(), {"c": camp("PREMIER & SECOND - TITRE")}
    fa.mettre_a_jour(reg, ARTISTES, camps, T0)
    fa.repondre(reg, "principal:premiersecond", "nouveau:PREMIER & SECOND", T1)
    fa.mettre_a_jour(reg, ARTISTES, camps, T1)
    assert reg["featurings"]["c"]["principal"] == "premiersecond" and reg["featurings"]["c"]["invites"] == []


def test_campagne_finie_aucune_fiche_ni_question_pour_le_passe():
    reg = fa.vide()
    fa.mettre_a_jour(reg, ARTISTES, {"c": camp("ANCIEN - T", "TERMINEE"), "d": camp("X & Y - T", "IGNOREE")}, T0)
    assert list(reg["artistes"]) == ["art", "autre"] and reg["questions"] == {}


# ------------------------------------------------------------------------------------------ agence (règle d'accord inchangée)
def test_agence_retrouve_l_artiste_sous_une_autre_ecriture_ou_un_alias():
    arts = {"autre": {"cle": "autre", "nom": "Autre-Nom", "accord": True, "alias": ["Le Surnom"]}}
    for titre in ("AUTRE NOM - T", "Autre Nom feat. Invité - T", "LE SURNOM - T", "AUTRENOM FT INVITÉ - T"):
        assert agence.trouver_artiste(camp(titre), arts) is arts["autre"], titre
    assert agence.trouver_artiste(camp("INVITÉ - T"), arts) is None


def test_alias_des_fiches_donnes_a_l_agence_sans_toucher_aux_reglages():
    reg = fa.vide()
    reg["artistes"]["art"] = {"id": "A0001", "nom": "Art", "alias": ["Surnom"]}
    arts = {a["cle"]: a for a in copy.deepcopy(ARTISTES)}
    vus = fa.pour_agence(arts, reg)
    assert vus["art"]["alias"] == ["Surnom"] and "alias" not in arts["art"] and vus["autre"] is arts["autre"]
    assert agence.trouver_artiste(camp("SURNOM - T"), vus)["cle"] == "art"


def test_accord_toujours_decide_par_les_reglages():
    c = camp("Nouveau feat. Invité - TITRE")
    assert agence.artiste_auto(c, {}) is None and agence.artiste_auto(c, {"tous": False}) is None
    a = agence.artiste_auto(c, {"tous": True})
    assert (a["cle"], a["nom"], a["accord"]) == ("nouveau", "Nouveau", True)


def passage_agence(camps, monkeypatch, reg=None):
    monkeypatch.setattr(fa, "lire_registre", lambda chemin=None: reg or fa.vide())
    cfg = {"artistes": copy.deepcopy(ARTISTES), "accords_artistes": {"tous": True}, "agence": {}}
    res = agence.cycle(cfg, camps, [], {}, {}, [], datetime(2027, 1, 1, tzinfo=timezone.utc), ecrire=False)
    return [a["cle"] for a in res["artistes_ajoutes"]]


def test_agence_ajoute_seule_un_artiste_vraiment_inconnu(monkeypatch):
    assert passage_agence({"c": camp("NOUVEAU FT INVITÉ - TITRE")}, monkeypatch) == ["nouveau"]


def test_agence_n_ajoute_pas_un_doublon_probable_ni_un_principal_pas_clair(monkeypatch):
    camps = {"c": camp("AUTRE NOME - TITRE"), "d": camp("PREMIER X SECOND - TITRE"), "e": camp("AUTRE-NOM - TITRE")}
    assert passage_agence(camps, monkeypatch) == []


def test_agence_alias_memorise_pas_de_nouvel_artiste(monkeypatch):
    reg = fa.vide()
    reg["artistes"]["autre"] = {"id": "A0002", "nom": "Autre Nom", "alias": ["AUTRE NOME"]}
    assert passage_agence({"c": camp("AUTRE NOME - TITRE")}, monkeypatch, reg) == []


# ------------------------------------------------------------------------------------------ vue calculée
def donnees(tmp_path, **plus):
    d = tmp_path / "data"
    base = {
        "campagnes": {"campagnes": {
            "c1": camp("ART FT INVITÉ - TITRE UN", "REJOINTE", date_fin="2027-02-01", budget_restant=500),
            "c2": camp("ART - ANCIEN", "TERMINEE"), "c3": camp("AUTRE NOM - SEUL", "REJOINTE"),
            "c4": camp("AUTRE NOM FT ART - DUO", "DECOUVERTE")}},
        "clips": [
            {"id": "M0001", "code": "M0001", "artiste": "art", "titre_son": "TITRE UN", "mode": "son", "style_paroles": "neon", "fichier": "a.mp4",
             "video": {"type": "release"}, "paroles_a_verifier": True, "plans": [{"nom": "art_clip.mp4", "origine": "artiste"}]},
            {"id": "M0002", "code": "M0002", "artiste": "art", "titre_son": "TITRE UN", "mode": "son", "style_paroles": "neon", "fichier": "b.mp4",
             "video": {"type": "release"}, "paroles_a_verifier": True},
            {"id": "M0003", "code": "M0003", "artiste": "Art", "titre_son": "ANCIEN", "mode": "base", "fichier": "c.mp4", "video": {"type": "release"}},
            {"id": "M0004", "code": "M0004", "artiste": "art", "titre_son": "TITRE UN", "mode": "son", "fichier": "d.mp4", "video": {"type": "release"}},
            {"id": "M0005", "code": "M0005", "artiste": "art", "titre_son": "TITRE UN", "essai": True}],
        "decisions": {"M0003": {"statut": "publie"}, "M0004": {"statut": "rejete"}},
        "medias": {"medias": {
            "MD1": {"id": "MD1", "artiste": "art", "type": "clip_officiel", "genre": "video", "campagnes": ["c1"], "emplacements": ["release:banque-art/art_clip.mp4"]},
            "MD2": {"id": "MD2", "artiste": "Art", "type": "master_audio", "genre": "audio", "titre": "TITRE UN", "campagnes": ["c1"], "emplacements": ["release:sons/art_titre-un.mp3"]},
            "MD3": {"id": "MD3", "artiste": "art", "type": "lifestyle", "genre": "video", "campagnes": [], "emplacements": ["release:banque-art/art_perm.mp4"]}}},
        "banque": {"banque-art": {"art_clip.mp4": {"duree": 20, "couleurs": [{"hex": "#111111", "part": 0.8}]}, "art_perm.mp4": {"duree": 10},
                                  "art_seul.mp4": {"duree": 5, "couleurs": [{"hex": "#eeeeee", "part": 1.0}]}}},
        "morceaux": {"morceaux": {"art|titre-un": {"artiste": "art", "titre": "TITRE UN", "invites": ["Invité"], "versions": {"art_titre-un.mp3": {}}}}},
        "paroles_verifiees": {"art|titre-un|art_titre-un.mp3": {"mots": [{"t": 1, "mot": "a", "statut": "valide"}, {"t": 2, "mot": "b", "statut": "auto"}],
                                                               "zones_valides": [[0, 5]]}},
    }
    base.update(plus)
    for nom, contenu in base.items():
        commun.ecrire(d / f"{nom}.json", contenu)
    cfg = {"artistes": copy.deepcopy(ARTISTES)}
    reg = fa.vide()
    camps = base["campagnes"]["campagnes"]
    fa.mettre_a_jour(reg, cfg["artistes"], camps, T0)
    return fa.contexte(cfg, reg, d)


def test_fiche_complete_assemblee_depuis_les_donnees_existantes(tmp_path):
    f = fa.fiche("art", donnees(tmp_path))
    assert (f["id"], f["nom"], f["statut"], f["accord"], f["integre_le"]) == ("A0001", "Art", "actif", True, T0)
    assert [c["id"] for c in f["campagnes"]["actives"]] == ["c1"] and [c["id"] for c in f["campagnes"]["terminees"]] == ["c2"]
    assert [c["id"] for c in f["campagnes"]["en_invite"]] == ["c4"] and f["campagnes"]["actives"][0]["invites"] == ["INVITÉ"]
    un = next(m for m in f["morceaux"] if m["morceau"] == "titre un")
    assert (un["principal"], un["invites"], un["sons"], un["campagnes"], un["videos"]) == ("art", ["Invité"], ["art_titre-un.mp3"], ["c1"], 3)
    assert [r["id"] for r in f["ressources"]["permanentes"]] == ["MD3", "banque-art/art_seul.mp4"]
    assert [r["id"] for r in f["ressources"]["ephemeres"]] == ["MD1", "MD2"] and f["ressources"]["objectif"] == [3, 5]
    assert f["paroles"] == [{"morceau": "titre un", "mots": 2, "mots_valides": 1, "zones_valides": 1, "versions": 1, "textes": [], "etat": "corrigees"}]
    assert f["videos"]["produites"] == ["M0001", "M0002", "M0003", "M0004"] and f["videos"]["publiees"] == ["M0003"]
    assert f["videos"]["en_vie"] == ["M0001", "M0002"] and f["videos"]["par_etat"]["essai"] == 1
    assert f["ouvertures"] == {"validees": 0, "exclues": 0, "passages": [], "propres_restantes": None} and f["photo"] is None


def test_absence_de_chiffres_reste_none_jamais_zero_invente(tmp_path):
    f = fa.fiche("art", donnees(tmp_path))
    assert f["performances"] is None and f["revenus"] is None
    assert f["profil"]["performances_historiques"] is None and f["profil"]["revenus_generes"] is None


def test_performances_et_revenus_reels_quand_ils_existent(tmp_path):
    x = donnees(tmp_path, performances={"calcule_le": T0, "videos": {"M0003": {"vues": 200, "revenu_estime": 0.12}, "M0999": {"vues": 9}},
                                        "par_morceau": {"art/ancien": {"videos": 1, "vues_moyennes": 200}, "autre/seul": {"videos": 3}}},
                revenus_2424={"campagnes": {"c1": {"total": 40, "en_attente": 40, "a_venir": 0, "recu": 0}, "c3": {"total": 900}}})
    f = fa.fiche("art", x)
    assert f["performances"] == {"videos_mesurees": 1, "vues": 200, "vues_moyennes": 200, "par_morceau": {"ancien": {"videos": 1, "vues_moyennes": 200}}, "calcule_le": T0}
    assert f["revenus"] == {"constates_centimes": {"total": 40, "en_attente": 40, "a_venir": 0, "recu": 0}, "campagnes_lues": 1, "estimes_euros": 0.12}


def test_ouvertures_validees_et_miniature(tmp_path):
    x = donnees(tmp_path, ouvertures_validees={"version": 1, "artistes": {"art": {"passages": [
        {"source": "art_clip.mp4", "debut": 3.0, "fin": 4.0, "etat": "valide"}, {"source": "art_clip.mp4", "debut": 30.0, "fin": 31.0, "etat": "exclu"}]}}})
    f = fa.fiche("art", x)
    assert (f["ouvertures"]["validees"], f["ouvertures"]["exclues"]) == (1, 1)
    assert f["photo"] == {"fichier": "art_clip.mp4", "instant": 3.0, "origine": "ouverture validée"}
    assert f["profil"]["ouvertures_validees"] == [{"source": "art_clip.mp4", "debut": 3.0, "fin": 4.0}]


def test_profil_artistique_tous_les_champs_remplis_seulement_par_l_existant(tmp_path):
    x = donnees(tmp_path)
    p = fa.fiche("art", x)["profil"]
    assert set(p) == set(fa.PROFIL) and len(fa.PROFIL) == 12
    assert p["formats_de_montage_utilises"] == {"son / neon": 2, "base": 1, "son": 1}
    assert p["couleurs_dominantes"] == ["#111111", "#eeeeee"] and p["ressources_preferees"] == ["art_clip.mp4"]
    assert [k for k, v in p.items() if v is None] == ["genre_musical", "univers_artistique", "ambiances_visuelles", "types_de_plans",
                                                    "thematiques_recurrentes", "univers_lifestyle_compatibles", "ouvertures_validees",
                                                    "performances_historiques", "revenus_generes"]
    x["reg"]["artistes"]["art"]["profil"] = {"genre_musical": "rap", "couleurs_dominantes": ["#000000"], "inconnu": 1}
    p = fa.fiche("art", x)["profil"]
    assert p["genre_musical"] == "rap" and p["couleurs_dominantes"] == ["#000000"] and "inconnu" not in p


# ------------------------------------------------------------------------------------------ ressources manquantes
def niveaux(f):
    return {(m["cause"], m["niveau"]) for m in f["manques"]}


def test_manques_une_entree_par_cause_avec_les_videos_concernees(tmp_path):
    f = fa.fiche("art", donnees(tmp_path))
    assert niveaux(f) == {("paroles_a_corriger", "a_faire"), ("ressources_permanentes", "a_faire")}
    (p,) = [m for m in f["manques"] if m["cause"] == "paroles_a_corriger"]
    assert p["videos"] == ["M0001", "M0002"] and p["titres"] == ["titre un"]          # la vidéo refusée et l'essai ne comptent pas
    (r,) = [m for m in f["manques"] if m["cause"] == "ressources_permanentes"]
    assert r["detail"] == "2 ressource(s) permanente(s), objectif 3 à 5"


def test_campagne_active_sans_image_ni_son_urgent(tmp_path):
    f = fa.fiche("autre", donnees(tmp_path))
    assert niveaux(f) == {("images", "urgent"), ("son", "urgent"), ("ressources_permanentes", "a_faire")}
    assert {m["campagne"] for m in f["manques"] if m["niveau"] == "urgent"} == {"c3"}
    assert next(m for m in f["manques"] if m["cause"] == "son")["titres"] == ["SEUL"]


def test_ressources_permanentes_trois_a_cinq_suggestion_puis_plus_rien(tmp_path):
    def avec(n, choix=None):
        banque = {"banque-art": {f"art_{i}.mp4": {"duree": 5} for i in range(n)}}
        f = fa.fiche("art", donnees(tmp_path, banque=banque, medias={"medias": {}}, bibliotheque=choix or {}))
        return [(m["niveau"], m["detail"]) for m in f["manques"] if m["cause"] == "ressources_permanentes"]
    assert avec(2) == [("a_faire", "2 ressource(s) permanente(s), objectif 3 à 5")]
    assert avec(3) == [("suggestion", "3 ressource(s) permanente(s), objectif 3 à 5")]
    assert avec(4)[0][0] == "suggestion" and avec(5) == []
    assert avec(5, {"quotas": {"art": [6, 8]}}) == [("a_faire", "5 ressource(s) permanente(s), objectif 6 à 8")]    # modifiable par artiste


def test_album_sons_manquants_urgent_seulement_si_rien_n_est_montable(tmp_path):
    x = donnees(tmp_path, agence={"tracklists": {"c1": {"titres": ["TITRE UN", "TITRE DEUX"]}}})
    son = next(m for m in fa.fiche("art", x)["manques"] if m["cause"] == "son")
    assert (son["niveau"], son["titres"]) == ("suggestion", ["TITRE DEUX"])
    x = donnees(tmp_path, agence={"tracklists": {"c1": {"titres": ["TITRE DEUX", "TITRE TROIS"]}}})
    assert next(m for m in fa.fiche("art", x)["manques"] if m["cause"] == "son")["niveau"] == "urgent"


def test_paroles_absentes_a_faire_et_artiste_sans_campagne_active_sans_manque(tmp_path):
    x = donnees(tmp_path, paroles_verifiees={})
    m = next(m for m in fa.fiche("art", x)["manques"] if m["cause"] == "paroles_absentes")
    assert (m["niveau"], m["campagne"], m["titres"], m["videos"]) == ("a_faire", "c1", ["TITRE UN"], ["M0001", "M0002"])
    x["campagnes"]["c1"]["statut"] = "TERMINEE"
    x.pop("resolutions", None)
    assert {m["cause"] for m in fa.fiche("art", x)["manques"]} == {"paroles_a_corriger"}


# ------------------------------------------------------------------------------------------ Studio, incohérences, écriture
def test_vue_compacte_pour_studio(tmp_path):
    x = donnees(tmp_path)
    x["reg"]["questions"]["identite:x"] = {"type": "identite", "texte": "?", "candidats": [], "campagnes": ["c9"], "posee_le": T0, "reponse": None}
    s = fa.pour_studio(x)
    a = s["artistes"][0]
    assert (a["id"], a["statut"], a["morceaux"], a["featurings"]) == ("A0001", "actif", 2, 1)
    assert a["campagnes"] == {"actives": 1, "terminees": 1, "autres": 0, "en_invite": 1, "a_confirmer": 0}
    assert a["ressources"] == {"permanentes": 2, "ephemeres": 2, "a_classer": 0, "objectif": [3, 5]}
    assert a["videos"] == {"produites": 4, "publiees": 1, "en_vie": 2} and a["vues"] is None and a["revenus_centimes"] is None
    assert a["manques"] == {"urgent": 0, "a_faire": 2, "suggestion": 0} and a["a_traiter"][0]["nombre_videos"] in (0, 2)
    assert s["manques"] == {"urgent": 2, "a_faire": 3, "suggestion": 0} and [q["id"] for q in s["questions"]] == ["identite:x"]
    json.dumps(s)


def test_incoherences_signalees_sans_rien_corriger(tmp_path):
    x = donnees(tmp_path, banque={"banque-art": {}, "banque-invite": {"invite_a.mp4": {}}, "banque-generale": {"x.mp4": {}}})
    x["clips"].append({"id": "M0009", "code": "M0009", "artiste": "fantome"})
    x["campagnes"]["c5"] = camp("COUPLET ART (ZONE) - T", "TERMINEE")
    x.pop("resolutions", None)
    vus = fa.incoherences(x)
    assert {"type": "sans_fiche", "donnees": "banque", "nom": "invite", "nombre": 1} in vus
    assert {"type": "sans_fiche", "donnees": "videos", "nom": "fantome", "nombre": 1} in vus
    assert {"type": "campagne_ambigue", "campagne": "c5", "question": "identite:coupletartzone"} in vus
    assert [c["id"] for c in fa.fiche("art", x)["campagnes"]["a_confirmer"]] == ["c5"]       # montrée, jamais rattachée d'office


def test_synchroniser_n_ecrit_que_le_fichier_des_fiches(tmp_path, monkeypatch):
    donnees(tmp_path)
    monkeypatch.setattr(commun, "DATA", tmp_path / "data")
    avant = {p.name: p.read_bytes() for p in (tmp_path / "data").iterdir()}
    cfg = {"artistes": copy.deepcopy(ARTISTES)}
    assert len(fa.synchroniser(cfg, maintenant=T0)) >= 2
    apres = {p.name: p.read_bytes() for p in (tmp_path / "data").iterdir()}
    assert set(apres) - set(avant) == {"artistes.json"} and all(apres[k] == v for k, v in avant.items())
    assert fa.synchroniser(cfg, maintenant=T1) == [] and (tmp_path / "data" / "artistes.json").read_bytes() == apres["artistes.json"]
    assert cfg == {"artistes": ARTISTES}                          # réglages (et accords) jamais touchés


def test_fichier_absent_ou_abime_registre_vide(tmp_path, monkeypatch):
    monkeypatch.setattr(commun, "DATA", tmp_path)
    assert fa.lire_registre() == fa.vide()
    (tmp_path / "artistes.json").write_text("{pas du json")
    assert fa.lire_registre() == fa.vide()


# ------------------------------------------------------------------------------------------ passage et featuring
VOIX = [{"debut": 0, "fin": 20, "artistes": ["Art"]}, {"debut": 20, "fin": 40, "artistes": ["Invité"]},
        {"debut": 40, "fin": 60, "artistes": ["Art", "Invité"]}]
OK = {"Invité": {"disponibles": 3, "autorisees": True, "compatibles": True}}


def test_sans_annotation_de_chant_inconnu_sans_deviner():
    r = fa.images_a_privilegier("Art", ["Invité"], 20, 40)
    assert (r["chante"], r["images"], r["changer_passage"]) == ("inconnu", "Art", False)
    assert fa.images_a_privilegier("Art", ["Invité"], 70, 90, VOIX)["chante"] == "inconnu"      # passage non annoté


def test_le_principal_chante_ses_images():
    assert fa.images_a_privilegier("Art", ["Invité"], 5, 15, VOIX)["chante"] == "principal"
    r = fa.images_a_privilegier("Art", ["Invité"], 45, 55, VOIX, impose=True, images_invites=OK)
    assert (r["chante"], r["images"]) == ("principal_et_invite", "Art")


def test_passage_impose_chante_par_l_invite_seul_ses_images_si_permises():
    r = fa.images_a_privilegier("Art", ["Invité"], 22, 38, VOIX, impose=True, images_invites=OK)
    assert (r["chante"], r["images"], r["changer_passage"]) == ("invite", "Invité", False)
    for etat, motif in (({}, "pas d'image"), ({"disponibles": 2, "autorisees": None, "compatibles": True}, "droits"),
                        ({"disponibles": 2, "autorisees": True, "compatibles": None}, "brief")):
        r = fa.images_a_privilegier("Art", ["Invité"], 22, 38, VOIX, impose=True, images_invites={"Invité": etat})
        assert r["images"] == "Art" and motif in r["raison"]


def test_passage_libre_chante_par_l_invite_seul_preferer_un_passage_du_principal():
    r = fa.images_a_privilegier("Art", ["Invité"], 22, 38, VOIX, impose=False, images_invites=OK)
    assert (r["images"], r["changer_passage"]) == ("Art", True)
    assert fa.images_a_privilegier("Art", [], 22, 38, VOIX)["chante"] == "autre"


def test_ordre_des_passages_impose_d_abord_puis_principal():
    ps = [{"id": "invite", "debut": 22, "fin": 38}, {"id": "mixte", "debut": 45, "fin": 55}, {"id": "principal", "debut": 2, "fin": 18},
          {"id": "impose", "debut": 25, "fin": 35, "impose": True}]
    assert [p["id"] for p in fa.classer_passages(ps, "Art", VOIX)] == ["impose", "principal", "mixte", "invite"]
    assert [p["id"] for p in fa.classer_passages(ps, "Art")] == ["impose", "invite", "mixte", "principal"]      # rien de connu : ordre gardé


def test_images_de_l_invite_droits_hors_brief_a_verifier_separement(tmp_path):
    x = donnees(tmp_path, sources_artistes={"art_clip.mp4": {"artistes": ["art", "invité"]}})
    r = fa.images_invite("Invité", "c1", x)
    assert (r["disponibles"], r["annotes"], r["autorisees"], r["compatibles"]) == (1, ["art_clip.mp4"], None, None)
    x["medias"]["MD9"] = {"artiste": "invite", "genre": "video", "campagnes": ["c1"]}
    assert fa.images_invite("Invité", "c1", x)["autorisees"] is True


# ------------------------------------------------------------------------------------------ priorité d'un nouvel artiste
CAMPAGNE = {"remuneration": {"type": "vues", "montant": 1, "pour_vues": 1000}, "budget_restant": 500, "date_fin": "2027-01-20"}
POIDS = chef.DEFAUT["poids"]


def note(historique, ressources=1.0):
    return chef.noter("c", CAMPAGNE, {}, datetime(2027, 1, 1, tzinfo=timezone.utc), POIDS, ressources, historique, 200000)


def test_nouvel_artiste_sans_historique_aucun_malus():
    perf = {"videos": {"M1": {"vues": 100}, "M2": {"vues": 100}}, "par_morceau": {"connu/titre": {"videos": 2, "vues_moyennes": 100}}}
    assert chef.historique_artiste(perf, "nouveau") is None and chef.historique_artiste({}, "nouveau") is None
    assert chef.historique_artiste(perf, "connu") == chef.NEUTRE                 # artiste connu dans la moyenne = 0,5
    neuf, connu = note(chef.historique_artiste(perf, "nouveau")), note(chef.historique_artiste(perf, "connu"))
    assert neuf["note"] == connu["note"] and neuf["detail"]["historique"] == connu["detail"]["historique"]
    assert "historique" in neuf["inconnus"] and "historique" not in connu["inconnus"]
    assert neuf["note"] > note(0.0)["note"] and neuf["note"] < note(1.0)["note"]  # neutre : ni malus ni bonus


def test_une_seule_video_mesuree_reste_neutre():
    perf = {"videos": {"M1": {"vues": 5}, "M2": {"vues": 1000}}, "par_morceau": {"neuf/titre": {"videos": 1, "vues_moyennes": 5}}}
    assert chef.historique_artiste(perf, "neuf") is None


def test_priorite_de_l_agence_independante_de_l_historique():
    c = {**CAMPAGNE, "titre": "NOUVEAU - T"}
    assert agence.priorite(c, 10) == agence.priorite({**c, "titre": "ART - T"}, 10)
