from musique import soumissions as s
import sys, types, unittest
from unittest.mock import patch, Mock
from pathlib import Path
class Tests(unittest.TestCase):
 def setUp(self):
  self.j='2030-01-01'
  self.c=[dict(id='x',code='M9999')]
  self.d={'x':dict(statut='publie',chaine='@test',campagne='c',lien_tiktok='https://www.tiktok.com/@test/video/123')}
  self.ca={'c':dict(statut='REJOINTE',statut_site='en_cours',date_fin=self.j)}
 def prepare(self,f=None):
  return s.preparer(self.c,self.d,self.ca,{},f or {},self.j,self.j)
 def test_expiration(self):
  f=self.prepare()['fichier'];self.ca['c']['statut']='TERMINEE'
  self.assertEqual(self.prepare(f)['fichier']['demande']['statut'],'OBSOLETE')
 def test_mauvais_compte(self):
  self.d['x']['chaine']='@autre';self.assertEqual(self.prepare()['nb'],0)
 def test_deja_soumis(self):
  self.d['x']['soumission_2424']='SOUMISE';self.assertEqual(self.prepare()['nb'],0)
 def test_sans_ecriture(self):
  f=self.prepare()['fichier']
  data=dict(DATA=Path('.'),clips=self.c,decisions=self.d,campagnes={'campagnes':self.ca},publications={},soumissions=f)
  w=Mock();com=types.ModuleType('musique.commun');com.ecrire=w;com.maintenant=lambda:self.j;com.reglages=lambda:{}
  ag=types.ModuleType('musique.agence');ag.charger_commandes=lambda:[dict(id='test',source='studio',par='proprietaire',selection={'M9999':['c',self.d['x']['lien_tiktok']]},action='soumettre_2424',demande=self.j,codes=['M9999'])]
  with patch.dict(sys.modules,{'musique.commun':com,'musique.agence':ag}),patch.object(s,'_charger',return_value=data),patch.object(s,'jour_fr',return_value=self.j),patch.object(s,'_soumettre_reel',return_value=lambda *a:{'simulation':True}):
   import musique
   with patch.object(musique,'agence',ag,create=True):
    self.assertEqual(s.main(['appliquer','--ecrire']),0)
  w.assert_not_called()
