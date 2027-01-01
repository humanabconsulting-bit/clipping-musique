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
