import unittest, types, sys, importlib.util
from unittest.mock import patch
from pathlib import Path
stub=types.ModuleType('musique.commun')
stub.DATA=Path('.')
stub.lire=stub.ecrire=None
spec=importlib.util.spec_from_file_location('musique.pv_test',Path(__file__).resolve().parents[1]/'musique/paroles_verifiees.py')
pv=importlib.util.module_from_spec(spec)
with patch.dict(sys.modules,{'musique.commun':stub}):
    spec.loader.exec_module(pv)
class TestPassage(unittest.TestCase):
    def setUp(self):
        self.b={'k':{'zones_valides':[[10,14]],'mots':[dict(t=11,f=12,mot='gamma',statut='valide')]}}
        self.m=[dict(debut=i,fin=i+.5,mot='auto') for i in [0,2,4,5]]
    def test_partiel(self):
        r=pv.appliquer_zones('k',9,15,self.m,self.b)
        self.assertEqual([(i['debut'],i['mot']) for i in r],[(0,'auto'),(2,'gamma'),(5,'auto')])
    def test_autre_source(self):
        self.assertEqual(pv.appliquer_zones('live',9,15,self.m,self.b),self.m)
    def test_relecture(self):
        self.assertEqual(pv.mots_valides('k',10,14,self.b)[0]['mot'],'gamma')
    def test_sans_ecrasement(self):
        pv.enregistrer_auto('k',9,self.m,'auto',self.b)
        self.assertEqual(pv.mots_valides('k',10,14,self.b)[0]['mot'],'gamma')
