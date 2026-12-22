import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from api_auth import cors_origin, is_authorized, parse_allowed_origins


class AuthTests(unittest.TestCase):
    def test_no_key_configured_is_local_dev_mode(self):
        self.assertTrue(is_authorized({}, ""))

    def test_correct_key_via_header_and_bearer(self):
        self.assertTrue(is_authorized({"X-API-Key": "s3cret"}, "s3cret"))
        self.assertTrue(
            is_authorized({"Authorization": "Bearer s3cret"}, "s3cret"))

    def test_missing_or_wrong_key_rejected(self):
        self.assertFalse(is_authorized({}, "s3cret"))
        self.assertFalse(is_authorized({"X-API-Key": "wrong"}, "s3cret"))
        self.assertFalse(
            is_authorized({"Authorization": "Basic s3cret"}, "s3cret"))


class CorsTests(unittest.TestCase):
    def test_parse_and_match_allowed_origin(self):
        allowed = parse_allowed_origins(
            "http://localhost:5173, http://localhost:8000/")
        self.assertEqual(allowed, ["http://localhost:5173",
                                   "http://localhost:8000"])
        self.assertEqual(cors_origin("http://localhost:5173", allowed),
                         "http://localhost:5173")

    def test_unlisted_origin_gets_no_cors_header(self):
        self.assertIsNone(
            cors_origin("https://evil.example", ["http://localhost:5173"]))
        self.assertIsNone(cors_origin(None, ["*"]))


if __name__ == "__main__":
    unittest.main()
