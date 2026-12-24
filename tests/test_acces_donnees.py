import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from outils import acces_donnees as a


class AccesDonnees(unittest.TestCase):
    def test_git_deja_connecte(self):
        run = Mock(return_value=True)
        self.assertEqual(a.diagnostic(run), ("GIT_OK", a.GIT))
        self.assertEqual(run.call_count, 1)

    def test_gh_sans_helper(self):
        run = Mock(side_effect=[False, True, True])
        self.assertEqual(a.diagnostic(run), ("GH_HELPER_OK", a.GIT_GH))
        self.assertIn("credential.https://github.com.helper=!gh auth git-credential",
                      run.call_args.args[0])
        self.assertIn(a.URL, run.call_args.args[0])

    def test_pas_acces(self):
        run = Mock(side_effect=[False, False])
        self.assertEqual(a.diagnostic(run), ("ACCES_NON_VERIFIE", None))
        self.assertEqual(run.call_count, 2)

    def test_api_mais_git_bloque(self):
        self.assertEqual(a.diagnostic(Mock(side_effect=[False, True, False])),
                         ("API_OK_GIT_ECHEC", None))

    def test_clone_nouveau_dossier(self):
        with tempfile.TemporaryDirectory() as d:
            run = Mock(return_value=True)
            self.assertTrue(a.cloner(Path(d)/"nouveau", a.GIT_GH, run))
            cmd = run.call_args.args[0]
            self.assertIn("clone", cmd)
            self.assertIn(a.URL, cmd)
            self.assertNotIn("push", cmd)

    def test_clone_protege_existant_et_lien(self):
        with tempfile.TemporaryDirectory() as d:
            run = Mock()
            self.assertFalse(a.cloner(d, a.GIT, run))
            lien = Path(d)/"lien"
            lien.symlink_to(Path(d)/"absent")
            self.assertFalse(a.cloner(lien, a.GIT, run))
            run.assert_not_called()

    def test_helper_git_reel_avec_jeton_fictif(self):
        # Exécute le vrai protocole credential de Git, sans requête réseau.
        with tempfile.TemporaryDirectory() as d:
            gh = Path(d)/"gh"
            gh.write_text("#!/bin/sh\ncat >/dev/null\nprintf 'username=x-access-token\\npassword=fixture-seulement\\n'\n")
            gh.chmod(0o700)
            env = dict(os.environ, PATH=d+os.pathsep+os.environ["PATH"],
                       GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                       GIT_TERMINAL_PROMPT="0")
            for k in list(env):
                if k.startswith(("GIT_TRACE", "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")):
                    env.pop(k)
            result = subprocess.run(a.GIT_GH+["credential", "fill"],
                                    input="protocol=https\nhost=github.com\n\n",
                                    text=True, capture_output=True, env=env, cwd=d, check=True)
            self.assertIn("password=fixture-seulement", result.stdout)

    def test_timeout_non_bloquant(self):
        with patch.object(a.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 1)):
            self.assertFalse(a.appel(["git"]))

    def test_aucun_log_secret(self):
        with patch.dict(os.environ, {"GIT_TRACE_CURL":"1", "GH_DEBUG":"api"}):
            with patch.object(a.subprocess, "run", return_value=Mock(returncode=0)) as run:
                self.assertTrue(a.appel(["git"]))
                kw = run.call_args.kwargs
                self.assertEqual(kw["stdout"], subprocess.DEVNULL)
                self.assertEqual(kw["stderr"], subprocess.DEVNULL)
                self.assertNotIn("GIT_TRACE_CURL", kw["env"])
                self.assertNotIn("GH_DEBUG", kw["env"])
                self.assertEqual(kw["env"]["GIT_TERMINAL_PROMPT"],"0")


if __name__ == "__main__":
    unittest.main()
