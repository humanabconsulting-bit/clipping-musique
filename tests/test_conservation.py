"""31/12 — conservation des masters : aucune vidéo finale n'est effacée ni écrasée automatiquement.

L'ancienne règle « supprimer 72 h après publication » a effacé 27 masters. Si l'un de ces tests échoue,
elle est en train de revenir : ne pas adapter le test sans l'accord écrit du propriétaire.
"""
import re
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from musique import banque, deposer, publier, run
from tests.test_production31 import config

RACINE = Path(__file__).resolve().parent.parent
# Seuls endroits où une suppression GitHub existe encore, tous lancés à la main et jamais sur des vidéos finales.
AUTORISES = {"musique/banque.py": 1, ".github/workflows/installation.yml": 1}
EFFACE = re.compile(r"delete-asset|release[\"',\s]+delete|releases/assets[^\n]*DELETE|DELETE[^\n]*releases/", re.I)


def fichiers():
    for motif in ("musique/**/*.py", "outils/**/*.py", "outils/**/*.js", "agent/**/*.py", ".github/**/*.yml"):
        for f in RACINE.glob(motif):
            if "node_modules" not in f.parts and "tests" not in f.parts:
                yield f.relative_to(RACINE).as_posix(), f.read_text(encoding="utf-8", errors="replace")


class Conservation(unittest.TestCase):
    def nettoyer(self, reglage, decision, statut="sent"):
        c = dict(id="i", code="M1", video=dict(type="release", tag="clips-2026-12", nom="M1.mp4"))
        d = dict(dict(statut="publie", publie_le="2026-01-01T00:00:00Z",
                      buffer={"b": dict(post="p", prevu="2026-01-01T00:00:00+00:00")}), **decision)
        cfg = config()
        cfg.update(reglage)
        with patch.object(publier.subprocess, "run") as r, \
                patch.object(publier.buffer, "organisations", return_value=[dict(id="o")]), \
                patch.object(publier.buffer, "posts", return_value=[dict(id="p", status=statut)]), \
                patch.object(publier.cloud, "supprimer", return_value=True) as tampon, \
                patch.object(publier, "lire", return_value={}), patch("builtins.print"):
            r.return_value.returncode = 0
            publier.nettoyer(cfg, [c], {"i": d}, datetime(2026, 12, 31, tzinfo=timezone.utc))
        return c, [" ".join(map(str, a.args[0])) for a in r.call_args_list], tampon

    def test_publiee_depuis_longtemps_reste_en_ligne(self):
        for reglage in ({}, dict(supprimer_apres_heures=72), dict(supprimer_apres_heures=0)):
            for decision in ({}, dict(lien_tiktok="https://www.tiktok.com/@x/video/1")):
                c, commandes, _ = self.nettoyer(reglage, decision)
                self.assertEqual(c["video"], dict(type="release", tag="clips-2026-12", nom="M1.mp4"))
                self.assertFalse([x for x in commandes if "delete" in x])

    def test_copie_temporaire_buffer_toujours_retiree(self):
        c, _, tampon = self.nettoyer({}, dict(cloud_id="M1", cloud_le="2026-01-01T00:00:00+00:00"))
        self.assertTrue(tampon.called)                       # le fonctionnement de Buffer n'a pas changé
        self.assertEqual(c["video"]["type"], "release")

    def test_aucun_autre_effacement_dans_le_code(self):
        trouves = {n: len(EFFACE.findall(t)) for n, t in fichiers() if EFFACE.search(t)}
        self.assertEqual(trouves, AUTORISES)

    def test_ancien_reglage_plus_lu(self):
        for n, t in fichiers():
            self.assertNotRegex(t, r"""(get\(|\[)\s*["']supprimer_apres_heures""", n)
            self.assertNotRegex(t, r"""["']type["']\s*[:=\]]+\s*["']supprime["']\s*[,}]""", n)

    def test_nettoyage_des_banques_refuse_les_videos_finales(self):
        with patch.object(banque.subprocess, "run") as r:
            for tag in ("clips-2026-12", "sons", "recuperees", ""):
                with self.assertRaises(SystemExit):
                    banque.nettoyer(tag, 720)
            r.assert_not_called()

    def test_un_master_n_est_jamais_ecrase(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "m1_x.mp4"
            f.write_bytes(b"x")
            with patch.object(deposer, "release_existe", return_value=True), patch("builtins.print"), \
                    patch.object(deposer.subprocess, "run") as r:
                r.return_value.returncode = 0
                deposer.deposer([f], "clips-2026-12", "")
                self.assertNotIn("--clobber", r.call_args.args[0])
                deposer.deposer([f], "entrees", "")
                self.assertIn("--clobber", r.call_args.args[0])
        etat = dict(prets=[dict(chemin="/x/M1.mp4", fichier="M1.mp4")])
        with patch.object(run, "charger_etat", return_value=etat), patch.object(run, "sauver_etat"), \
                patch.object(run, "Journal", return_value=lambda *a: None), patch.object(run, "sur_github", return_value=True), \
                patch.object(run.subprocess, "run") as r:
            r.return_value.returncode = 0
            run.etape_envoi()
        envois = [a.args[0] for a in r.call_args_list if "upload" in a.args[0]]
        self.assertEqual(len(envois), 1)
        self.assertNotIn("--clobber", envois[0])


if __name__ == "__main__":
    unittest.main()
