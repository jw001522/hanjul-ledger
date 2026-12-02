import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from database import LedgerDB
from security import authenticate,auth_version
from manage import ask_password,initialize

class PasswordSetupTests(unittest.TestCase):
    def test_chosen_initial_password_and_existing_password_preserved(self):
        with tempfile.TemporaryDirectory()as directory,patch.dict(os.environ,{'HANJUL_DATA_DIR':directory}):
            with patch('manage.getpass.getpass',side_effect=['chosen-test-password','chosen-test-password']),contextlib.redirect_stdout(io.StringIO()):
                initialize(choose_password=True)
            db=LedgerDB();self.assertTrue(authenticate(db,'chosen-test-password'));self.assertEqual(auth_version(db),1)
            with patch('manage.getpass.getpass')as prompt,contextlib.redirect_stdout(io.StringIO()):
                initialize(choose_password=True)
            prompt.assert_not_called();self.assertEqual(auth_version(db),1)
    def test_short_and_mismatched_inputs_can_be_retried(self):
        entries=['short','short','first-test-password','other-test-password','valid-test-password','valid-test-password']
        with patch('manage.getpass.getpass',side_effect=entries),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ask_password(),'valid-test-password')

if __name__=='__main__':unittest.main()
