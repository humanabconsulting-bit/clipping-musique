import unittest,tempfile,hashlib
from pathlib import Path
from musique.controle_typo import diagnostic
from musique.soumissions import eligibles
class Tests(unittest.TestCase):
 def setUp(self):
  t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
  self.f=Path(t.name)/'fictif'
  self.f.write_bytes(b'fictif')
  self.p=dict(sha256=hashlib.sha256(b'fictif').hexdigest(),reference='A6',largeur=1080,hauteur=1920,x=540,facteur=2,bord=1.6,couleur='#FF4D00',halos=2,animation=[107,100,80],largeur_texte=750,test_reference=True,rendu_verifie=True)
  self.l='https://tiktok.com/@demo/video/111'
  self.d=dict(chaine='@demo',campagne='abc',statut='publie',lien_tiktok=self.l)
 def qa(self,**kw):return diagnostic('clipsgamebybon1',dict(self.p,**kw),self.f)
 def candidats(self,pub=None,etat='en_cours',**kw):
  return eligibles([{'code':'M9000','id':'a'}],{'a':dict(self.d,**kw)},{'abc':dict(statut='REJOINTE',statut_site=etat,date_fin='2099-01-02')},{'publications':pub or {}},'2099-01-01')
 def test_a6(self):self.assertEqual(self.qa(),'CONTROLES_OK')
 def test_rose(self):
  p=dict(self.p,reference='M0176',largeur_texte=654,police='Monsieur La Doulaise',couleur='#FFB6D5',halo='#DA76A2',mots=1)
  self.assertEqual(diagnostic('@clipgamebybon4',p,self.f),'CONTROLES_OK')
 def test_autre_compte(self):self.assertEqual(diagnostic('autre',self.p,self.f),'COMPTE_A_VERIFIER')
 def test_ancienne(self):self.assertEqual(self.qa(reference='A5'),'A_REFAIRE')
 def test_sans_preuve(self):self.assertEqual(self.qa(rendu_verifie=False),'A_VERIFIER')
 def test_centre(self):self.assertEqual(self.qa(x=485),'A_REFAIRE')
 def test_largeur(self):self.assertEqual(self.qa(largeur_texte=821),'A_REFAIRE')
 def test_facteur(self):self.assertEqual(self.qa(facteur=1),'A_REFAIRE')
 def test_master(self):self.f.write_bytes(b'change');self.assertEqual(self.qa(),'MASTER_A_VERIFIER')
 def test_eligible(self):self.assertEqual(len(self.candidats()),1)
 def test_www(self):self.assertFalse(self.candidats({self.l.replace('://','://www.')+'/?test=1':{}}))
 def test_soumise(self):self.assertFalse(self.candidats(soumission_2424='SOUMISE'))
 def test_autre_compte_tiktok(self):self.assertFalse(self.candidats(chaine='@fictif'))
 def test_domaine(self):self.assertFalse(self.candidats(lien_tiktok='https://tiktok.com.invalid/@demo/video/111'))
 def test_suspendue(self):self.assertFalse(self.candidats(etat='suspendue'))
 def test_non_publiee(self):self.assertFalse(self.candidats(statut='approuve'))
 def test_opposition(self):self.assertFalse(self.candidats(opposition=True))
