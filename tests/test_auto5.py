import unittest
from musique import soumissions as s
class Auto(unittest.TestCase):
    def setUp(self):
        self.now='2027-01-02T18:00:00Z'
        self.mode=dict(auto=True,par='proprietaire',source='studio',revision='R',le='2027-01-02T12:00:00Z')
        self.d=dict(clips=[dict(code='M1',id='1')],decisions={'1':dict(chaine='@clipgamebybon4',publie_le='2027-01-02T14:00:00Z',lien_verifie_le=self.now,soumission_2424='A_SOUMETTRE')},reglages={'chaines':[{'nom':'@clipgamebybon4'}]})
        self.items=[dict(code='M1',campagne='A',lien='https://www.tiktok.com/@clipgamebybon4/video/1234567890123456789')]
    def choix(self,cmd=None):
        return s.candidats_auto(self.d,self.items,cmd or [],self.mode,self.now)
    def test_on(self):
        self.assertEqual(self.choix(),{'M1':'R'})
        for action in s.ACTIONS_STUDIO[1:]:
            self.assertFalse(self.choix([dict(action=action,codes=['M1'])]))
            self.assertFalse(self.choix([dict(action=action)]))          # commande incomplète : dans le doute, bloquée
    def test_off(self):
        self.mode['auto']=False
        self.assertFalse(self.choix())
    def test_ancien(self):
        self.mode['le']=self.now                   # activé après la publication : rattrapage (chantier 2)
        self.assertEqual(self.choix(),{'M1':'R'})
        self.mode['le']='2027-01-03T18:00:00Z'     # réglage daté du futur : refusé
        self.assertFalse(self.choix())
    def test_verif(self):
        self.d['decisions']['1'].pop('lien_verifie_le')
        self.assertFalse(self.choix())
    def test_recu(self):
        for result in [dict(ok=True),dict(incertain=True),dict(simulation=True)]:
            f={'demande':s.construire_demande(self.items,self.now[:10],self.now)}
            r=s.appliquer(f,[],{'A':dict(statut='REJOINTE',date_fin='2027-01-04')},self.now[:10],self.now,lambda c,l,v: result,{'M1'},self.choix())
            self.assertEqual(r['soumissions'][0]['ok'],bool(result.get('ok')))
            self.assertNotIn('autorisation_soumission',r['campagnes']['A'])
            self.assertEqual(r['soumissions'][0]['mode'],'auto')
