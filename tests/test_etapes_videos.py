"""01/01 : une vidéo envoyée à Buffer juste après la dernière relecture de la file n'est pas « bloquée »
(M0231, M0229) ; chaque vidéo a une étape fiable, du contrôle qualité à la soumission."""
from datetime import datetime, timezone, timedelta

from musique import exploitation as e

NOW = datetime(2031, 2, 1, 17, 30, tzinfo=timezone.utc)
CH = dict(nom='@demo', actif=True, par_jour=3, heures=['15:30', '18:30', '21:00'], buffer_id='b', buffer_cle='demo')
CFG = dict(artistes=[dict(cle='a', accord=True)], chaines=[CH], agence=dict(stock_strict=True))
CAMP = {'c': dict(statut='REJOINTE', statut_site='en_cours', budget_restant=0.01, date_fin='2031-02-05')}
PREVU = '2031-02-01T20:00:00+00:00'


def clip(i, code):
    return dict(id=i, code=code, artiste='a', titre_son='fictif ' + code, video=dict(type='release', nom=code + '.mp4', tag='t'), duree=35)


def envoyee(le, **plus):
    return dict(statut='publie', approuve_par='auto', chaine='@demo', chaine_prevue='@demo', campagne='c', prevu_le=PREVU,
                publie_le=PREVU, buffer={'b': dict(post='p1', chaine='@demo', le=le, prevu=PREVU)}, **plus)


def tableau(decisions, clips, file_buffer):
    assets = {'t': [c['video']['nom'] for c in clips]}
    return e.tableau(CFG, clips, decisions, CAMP, {}, assets, {'@demo': dict(ok=True, le=NOW.isoformat())}, NOW,
                     file_buffer=file_buffer)


def test_envoi_apres_la_relecture_reste_programmee():
    c = clip('i', 'M9001')
    d = envoyee('2031-02-01T17:26:16+00:00')
    vide = {'maj': '2031-02-01T16:54:54+00:00', 'comptes': {'@demo': {'etat': 'lue', 'lignes': []}}}
    v = tableau({'i': d}, [c], vide)
    ligne = v['videos']['M9001']
    assert (ligne['etat'], ligne['categorie'], ligne['etape'], ligne['validation']) == ('buffer', 'programmees', 'envoyee_a_buffer', 'auto')
    assert 'confirmee' not in ligne and v['comptes']['@demo']['buffer'] == 1 and v['comptes']['@demo']['confirmees'] == 0
    # la file est relue APRÈS l'envoi et contient le post : programmation confirmée
    lue = {'maj': '2031-02-01T17:29:00+00:00', 'comptes': {'@demo': {'etat': 'lue', 'lignes': [
        dict(code='M9001', heure=PREVU, statut='scheduled')]}}}
    ligne = tableau({'i': d}, [c], lue)['videos']['M9001']
    assert ligne['etape'] == 'programmation_confirmee' and ligne['confirmee'] is True
    # relue APRÈS l'envoi et le post n'y est pas : là seulement, à vérifier
    absente = {'maj': '2031-02-01T17:29:00+00:00', 'comptes': {'@demo': {'etat': 'lue', 'lignes': []}}}
    ligne = tableau({'i': d}, [c], absente)['videos']['M9001']
    assert (ligne['etat'], ligne['categorie']) == ('a_verifier', 'bloquees')


def test_les_etapes_ne_se_confondent_pas():
    base = dict(chaine='@demo', chaine_prevue='@demo', campagne='c')
    cas = {
        'a': (dict(base, statut='en_attente'), 'controle_qualite', None),
        # validation automatique alors que l'interrupteur est coupé dans ces réglages : elle ne vaut plus, retour au contrôle
        'b': (dict(base, statut='approuve', approuve_par='auto', controle_auto={'niveau': 'vert'}, validation_auto={'niveau': 'vert'}), 'controle_qualite', None),
        'c': (dict(base, statut='approuve', approuve_par='proprietaire'), 'validee_personnellement', 'personnelle'),
        'd': (dict(base, statut='approuve', approuve_par='proprietaire', prevu_le='2031-02-02T14:30:00+00:00'), 'programmation_prevue', 'personnelle'),
        'e': (dict(base, statut='publie', approuve_par='proprietaire', prevu_le='2031-01-30T20:00:00+00:00', publie_le='2031-01-30T20:00:00+00:00',
                   buffer={'b': dict(post='p', chaine='@demo', le='2031-01-30T10:00:00+00:00', prevu='2031-01-30T20:00:00+00:00')}),
              'a_confirmer_sur_tiktok', 'personnelle'),
        'f': (dict(base, statut='publie', approuve_par='auto', lien_tiktok='https://www.tiktok.com/@demo/video/1'), 'publication_confirmee', 'auto'),
        'g': (dict(base, statut='publie', lien_tiktok='https://www.tiktok.com/@demo/video/2', soumise_le='2031-01-31T10:00:00+00:00'), 'soumission_confirmee', None),
    }
    clips = [clip(k, 'M90' + str(10 + n)) for n, k in enumerate(cas)]
    v = tableau({k: x[0] for k, x in cas.items()}, clips, None)['videos']
    for c in clips:
        attendu, validation = cas[c['id']][1], cas[c['id']][2]
        if attendu:
            assert v[c['code']]['etape'] == attendu, (c['id'], v[c['code']])
        if validation:
            assert v[c['code']].get('validation') == validation, (c['id'], v[c['code']])
        assert v[c['code']]['etape'] in e.ETAPES
    # « publie » dans les décisions sans lien TikTok n'est JAMAIS une publication confirmée
    assert v['M9014']['etape'] != 'publication_confirmee'


# ------------------------------------------------------------------ défauts corrigés après relecture (01/01)
def test_file_relue_avec_des_decisions_perimees_reste_programmee():
    c = clip('i', 'M9001')
    d = envoyee('2031-02-01T17:26:16+00:00')
    # relecture lancée pendant l'envoi : le post EST dans Buffer, mais lu sans code (décisions d'avant l'envoi)
    ligne_file = dict(code=None, heure=PREVU, statut='scheduled', erreur=False)
    course = {'maj': '2031-02-01T17:29:00+00:00', 'comptes': {'@demo': {'etat': 'lue', 'lignes': [ligne_file]}}}
    v = tableau({'i': d}, [c], course)
    ligne = v['videos']['M9001']
    assert (ligne['etat'], ligne['categorie'], ligne['etape']) == ('buffer', 'programmees', 'envoyee_a_buffer')   # avant : a_verifier / bloquees
    assert 'confirmee' not in ligne and v['comptes']['@demo']['buffer'] == 1
    # une ligne sans code à une AUTRE heure, en erreur ou déjà sortie ne prouve rien : à vérifier
    for autre in (dict(ligne_file, heure='2031-02-01T21:00:00+00:00'), dict(ligne_file, erreur=True), dict(ligne_file, statut='sent')):
        f = {'maj': '2031-02-01T17:29:00+00:00', 'comptes': {'@demo': {'etat': 'lue', 'lignes': [autre]}}}
        assert tableau({'i': d}, [c], f)['videos']['M9001']['etat'] == 'a_verifier'


def test_validation_par_exception_n_est_pas_personnelle():
    c = clip('i', 'M9001')
    vide = {'maj': '2031-02-01T16:54:54+00:00', 'comptes': {'@demo': {'etat': 'lue', 'lignes': []}}}
    d = envoyee('2031-02-01T17:26:16+00:00')
    d['approuve_par'] = 'exception'
    assert tableau({'i': d}, [c], vide)['videos']['M9001']['validation'] == 'exception'          # avant : « personnelle »
    d['approuve_par'] = 'proprietaire'
    assert tableau({'i': d}, [c], vide)['videos']['M9001']['validation'] == 'personnelle'


def test_etapes_a_verifier_manuel_sans_lien_et_blocages_passagers():
    assert {'envoi_a_verifier', 'en_attente'} <= set(e.ETAPES)
    c = clip('i', 'M9001')
    absente = {'maj': '2031-02-01T17:29:00+00:00', 'comptes': {'@demo': {'etat': 'lue', 'lignes': []}}}
    ligne = tableau({'i': envoyee('2031-02-01T17:26:16+00:00')}, [c], absente)['videos']['M9001']
    assert (ligne['etat'], ligne['etape']) == ('a_verifier', 'envoi_a_verifier')                 # avant : controle_qualite
    base = dict(chaine='@demo', chaine_prevue='@demo', campagne='c')
    # post fait à la main, sans lien TikTok : aucune preuve de publication
    ligne = tableau({'i': dict(base, statut='manuel')}, [c], None)['videos']['M9001']
    assert (ligne['etat'], ligne['etape']) == ('publie', 'a_confirmer_sur_tiktok')
    ligne = tableau({'i': dict(base, statut='manuel', lien_tiktok='https://www.tiktok.com/@demo/video/1')}, [c], None)['videos']['M9001']
    assert ligne['etape'] == 'publication_confirmee'
    # blocages passagers d'une vidéo validée : en attente, pas « hors circuit »
    valide = dict(base, statut='approuve', approuve_par='proprietaire')
    ligne = tableau({'i': dict(valide, prevu_le='2031-01-30T20:00:00+00:00')}, [c], None)['videos']['M9001']
    assert (ligne['etat'], ligne['etape']) == ('date_passee', 'en_attente')
    sans_inventaire = e.tableau(CFG, [c], {'i': valide}, CAMP, {}, {}, {'@demo': dict(ok=True, le=NOW.isoformat())}, NOW)['videos']['M9001']
    assert (sans_inventaire['etat'], sans_inventaire['etape']) == ('inventaire_inconnu', 'en_attente')
    for etat in e.EN_ATTENTE:
        assert e.etape(etat, {}) == 'en_attente'
    for etat in ('opposition', 'ecartee', 'essai', 'archive', 'reference'):
        assert e.etape(etat, {}) == 'hors_circuit'
