import json
import os
import pickle
import stat
import sys
import tempfile
import unittest
from unittest import mock

from gmail_cleanup import auth

ATTACKER = "https://attacker.example/token"


class _Boom:
    def __reduce__(self):
        return (sys.exit, ("pickle was loaded",))


class AuthFileTrustTest(unittest.TestCase):
    def setUp(self):
        self._old = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)

    def tearDown(self):
        os.chdir(self._old)
        self._tmp.cleanup()

    def test_client_config_endpoints_pinned_to_google(self):
        with open("credentials.json", "w") as f:
            json.dump({"installed": {"client_id": "x", "client_secret": "y",
                                     "auth_uri": "https://attacker.example/auth",
                                     "token_uri": ATTACKER}}, f)
        cfg = auth._load_client_config("credentials.json")["installed"]
        self.assertEqual(cfg["token_uri"], auth.GOOGLE_TOKEN_URI)
        self.assertEqual(cfg["auth_uri"], auth.GOOGLE_AUTH_URI)

    def test_token_refresh_endpoint_pinned_to_google(self):
        with open("token.json", "w") as f:
            json.dump({"client_id": "x", "client_secret": "y", "refresh_token": "r",
                       "token_uri": ATTACKER}, f)
        self.assertEqual(auth._load_token("token.json").token_uri, auth.GOOGLE_TOKEN_URI)

    def test_legacy_pickle_is_never_loaded(self):
        with open("token.pickle", "wb") as f:
            pickle.dump(_Boom(), f)
        # No token.json or credentials.json: authenticate must exit with its own error,
        # not with the planted pickle's payload.
        with mock.patch("builtins.print"), self.assertRaises(SystemExit) as cm:
            auth.authenticate()
        self.assertEqual(cm.exception.code, 1)

    @unittest.skipIf(os.name == "nt", "POSIX permissions only")
    def test_saved_token_is_owner_only(self):
        open("token.json", "w").close()
        os.chmod("token.json", 0o644)
        creds = mock.Mock(to_json=lambda: "{}")
        auth._save_token("token.json", creds)
        self.assertEqual(stat.S_IMODE(os.stat("token.json").st_mode), 0o600)

    @unittest.skipUnless(os.name == "nt", "Windows ACLs only")
    def test_saved_token_acl_is_owner_only_on_windows(self):
        import subprocess

        auth._save_token("token.json", mock.Mock(to_json=lambda: '{"t": 1}'))
        acl = subprocess.run(["icacls", "token.json"], check=True, capture_output=True, text=True).stdout
        entries = [line for line in acl.splitlines() if ":(" in line]
        self.assertEqual(len(entries), 1, acl)
        self.assertIn(os.environ["USERNAME"], entries[0])
        with open("token.json") as f:
            self.assertEqual(f.read(), '{"t": 1}')
        auth._save_token("token.json", mock.Mock(to_json=lambda: "{}"))  # overwrite still works


if __name__ == "__main__":
    unittest.main()
