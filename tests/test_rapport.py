"""Rapport Telegram : contenu sur 24 h, rien envoyé sans jeton, aucun détail d'erreur (noms fictifs)."""
import os
import unittest
from datetime import datetime, timezone
from unittest import mock

from musique import rapport as r

MAINTENANT = datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)


class Contenu(unittest.TestCase):
    def test_sections(self):
        t = r.construire(
            {"c1": {"id": "c1", "titre": "ArtisteA - Colombe", "decouverte_le": "2026-12-24T10:00:00+00:00", "statut": "REJOINTE"},
             "c2": {"id": "c2", "titre": "Vieille", "decouverte_le": "2026-12-01T10:00:00+00:00"}},
            [{"id": "x", "code": "M0001", "artiste": "artistea", "titre_son": "Colombe", "traite_le": "2026-12-24T12:00:00+00:00"},
             {"id": "y", "code": "M0002", "traite_le": "2026-12-20T12:00:00+00:00"}],
            {"x": {"prevu_le": "2026-12-25T14:30:00+00:00"}, "y": {"doublon": "même lien que M0003"}},
            {"evaluations": {"c1": {"decision": "PRODUIRE", "bloque": "son manquant"}}},
            {"publications": {}}, {"releves": [{"le": "2026-12-24T09:00:00+00:00", "vues": 1200, "gains": 0.6}]},
            MAINTENANT)
        self.assertIn("Nouvelles campagnes : 1", t)
        self.assertIn("Vidéos produites : 1", t)
        self.assertIn("M0001 le 25/12 15 h 30", t)          # heure de France
        self.assertIn("1200 vues", t)
        self.assertIn("son manquant", t)
        self.assertIn("M0002 : doublon", t)

    def test_sans_jeton_rien_envoye(self):
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": ""}):
            self.assertIn("absent", r.envoyer("x", http=None))

    def test_erreur_sans_detail(self):
        class Http:
            def get(self, url, **k):
                raise ConnectionError(url)          # l'adresse contient le jeton : jamais affichée
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "faux:jeton"}), \
                mock.patch.object(r, "DONNEES", r.Path("/nexistepas")):
            s = r.envoyer("x", http=Http())
        self.assertEqual(s, "non envoyé : ConnectionError")
        self.assertNotIn("jeton", s)
