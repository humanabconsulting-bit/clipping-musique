from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from musique import agence as a, paroles_verifiees as pv, soumissions as s
import json

class Stock(TestCase):
    def setUp(self):
        self.c=dict(id='x',code='M9999',artiste='demo',titre_son='Alpha',fichier='test.mp4',
                    video={'type':'release'},duree=35,paroles_a_verifier=True,debut=4,fin=39,
                    paroles_cle=pv.cle('demo','Alpha','demo.mp3'),paroles_mots=[[1,'alpha']])
        self.d={'x':{'campagne':'C'}}
        self.job=dict(artiste='demo',titre='Alpha',source='demo.mp3',campagne='C')

    def test_inutilisables(self):
        for mod in [dict(nudite=True),dict(essai=True),dict(duree=16),dict(video={}),dict(remplacee_par='M9998')]:
            self.assertNotEqual(a.etat_stock({**self.c,**mod},self.d),'prete')
        for statut in ['remplace','bloque','rejete','publie']:
            self.assertNotEqual(a.etat_stock(self.c,{'x':dict(statut=statut)}),'prete')
        self.assertEqual(a.etat_stock({**self.c,'duree':16,'duree_libre':True},self.d),'prete')

    def test_album(self):
        self.assertFalse(a.stock_campagne([self.c],self.d,'C','demo',['Beta']))
        self.assertFalse(a.stock_campagne([self.c],self.d,'Z','demo',['Alpha']))

    def test_reprise(self):
        ev={'C':{}}
        def cycle(b):
            return a.filtrer_attentes([self.job],ev,[self.c],self.d,b)
        self.assertEqual(cycle({}),[])
        self.assertEqual(ev['C']['statut_production'],'EN_ATTENTE_VALIDATION_PAROLES')
        b={}
        pv.corriger(self.c['paroles_cle'],4,39,[[1,'gamma']],base=b)
        self.assertEqual(cycle(b),[self.job])
        self.assertEqual(self.d,{'x':{'campagne':'C'}})

    def test_stock_prevu(self):
        ev={'C':dict(decision='PRODUIRE',artiste='demo')}
        cfg=a.regl({'agence':{'stock_min':2,'variantes_initiales':2}})
        clips=[self.c,{**self.c,'id':'y'}]
        self.d['y']=dict(statut='remplace')
        jobs=a.besoins(ev,{'C':{'titre':'Demo - Alpha'}},clips,self.d,{},cfg,['demo_alpha.mp3'])
        self.assertEqual([x['nb'] for x in jobs],[1])
        self.assertFalse(a.besoins(ev,{'C':{'titre':'Demo - Alpha'}},clips,self.d,{'C':{}},cfg,['demo_alpha.mp3']))

    def test_lot_quotidien(self):
        self.d['x'].update(statut='publie',chaine='@test',lien_tiktok='https://tiktok.com/@test/video/123')
        ca={'C':dict(statut='REJOINTE',statut_site='en_cours',budget_restant=1,date_fin='2031-01-03')}
        with TemporaryDirectory() as td:
            p=Path(td)/'lot.json'
            def refresh():
                return s.actualiser_file(p,[self.c],self.d,ca,{'publications':{}},datetime(2031,1,1,23,5,tzinfo=timezone.utc))
            self.assertEqual(refresh(),'nouvelle')
            self.assertEqual(json.loads(p.read_text())['demande']['id'],'2031-01-02')
            with patch('musique.commun.ecrire') as w:
                refresh()
                w.assert_not_called()
            ca['C']['budget_restant']=0
            self.assertEqual(refresh(),'obsolete')
            self.assertEqual(json.loads(p.read_text())['demande']['statut'],'OBSOLETE')
