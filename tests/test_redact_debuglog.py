from __future__ import annotations

import json
import unittest
import zipfile
from datetime import date, timedelta

from web_harness.debuglog import DebugLog
from web_harness.redact import redact, redact_obj

from .helpers import TempHomeTestCase

FAKE_GH = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
FAKE_GOOGLE = "AIza" + "SyA1234567890abcdefghijklmnopqrstuv"


class RedactTests(unittest.TestCase):
    def test_a_count_of_tokens_is_not_a_secret(self) -> None:
        kept = redact_obj({"tokens": 1200, "token": 1200, "session": {"tokens": "abc123xyz"}})
        self.assertEqual(kept["tokens"], 1200)
        self.assertEqual((kept["token"], kept["session"]["tokens"]), ("[REDACTED]",) * 2)

    def test_known_token_shapes(self) -> None:
        text = f"token {FAKE_GH} and key {FAKE_GOOGLE} and AKIAABCDEFGHIJKLMNOP"
        out = redact(text)
        self.assertNotIn(FAKE_GH, out)
        self.assertNotIn(FAKE_GOOGLE, out)
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", out)
        self.assertIn("[REDACTED:github-token]", out)

    def test_assignments_in_config_files(self) -> None:
        text = 'storePassword=hunter22\nkeyPassword "abc"\n"api_key": "xyz123"\nname=app'
        out = redact(text)
        self.assertNotIn("hunter22", out)
        self.assertNotIn("xyz123", out)
        self.assertIn("name=app", out)

    def test_code_is_not_hidden(self) -> None:
        for line in (
            "val password: String",
            "val token = repository.getToken()",
            'storePassword = System.getenv("STORE_PASSWORD")',
            "apiKey = BuildConfig.API_KEY",
        ):
            self.assertEqual(redact(line), line)

    def test_secret_check_for_lines_of_code(self) -> None:
        from web_harness.redact import looks_like_secret

        fake_google = "AIza" + "SyA1234567890abcdefghijklmnopqrstuv"
        for line in (
            "storePassword=hunter22",
            'const val API_KEY = "abc123def456"',
            f'val key = "{fake_google}"',
            'const STRIPE = "sk_live_' + "4eC39HqLyjWDarjtT1zdp7dc" + '";',
            "Authorization: Bearer abc123def456ghi",
            "https://bob:s3cret@example.com/repo.git",
            'ACCESS_TOKEN: "auth.x7Kq29vLmPz4"',
            'demo_password = "Shop-Demo-2026"',
            'password = "password-123"',
            'token: "token-1234567890"',
            "postgresql://postgres:Tr0ub4dor@localhost:5432/postgres",
        ):
            self.assertTrue(looks_like_secret(line), line)
        for line in (
            "val password: String",
            'secrets = ["local.properties", "**/local.properties"]',
            'const val PREF_TOKEN = "auth_token"',
            "// Basic implementation of the screen",
            'url = uri("https://${user}:${token}@maven.example.com")',
            'password = "changeme123"',
            "STRIPE_SECRET_KEY=sk_test_" + "x" * 24,
            'ACCESS_TOKEN: "auth.AccessToken",',
            'REFRESH_TOKEN: "auth.RefreshToken"',
            "Authorization: Bearer eyJ0eXAiOiJKV1Qi...",
            "DATABASE_URL=postgres://user:pass@localhost:5432/mydb",
            "const DIRECT = 'postgresql://postgres:[YOUR-DATABASE-PASSWORD]@localhost:5432/db'",
            "'postgresql://postgres.[TENANT_ID]:[YOUR-DATABASE-PASSWORD]@localhost:6543/db'",
            "token: 'token-123',",
            'api_key = "test-api-key-1"',
            "clone('https://***:***@example.com/repo.git')",
            'resetPrivateKey: "encryptedPrivateKey",',
            '"@medusajs/api-key": "npm:2.25.8"',
            "DATABASE_URL=postgres://postgres:postgres@localhost:5432/mydb",
            '"MONGO_URL": "mongodb://<db_username>:<db_password>@<db_host>/<db_name>"',
            'TOKEN_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"',
            '"setup_token_docs_link": "Kubernetesやその他の環境での確認方法",',
        ):
            self.assertFalse(looks_like_secret(line), line)

    def test_in_code_a_secret_has_quotes(self) -> None:
        from web_harness.redact import looks_like_secret

        self.assertTrue(looks_like_secret('const token = "a8f5f167f44f4964e6c998d"', quoted=True))
        for line in ("let token = loginBody.data!.refresh_token2!;", "token = link?.token ?? id1"):
            self.assertFalse(looks_like_secret(line, quoted=True), line)

    def test_a_real_key_is_not_an_invented_one(self) -> None:
        from web_harness.redact import has_real_token

        self.assertTrue(has_real_token("key = 'ghp_" + "h7Kq2mZx9RtLw4Vb8NcY3sPdJf6GaE1uQoTi'"))
        for line in (
            "key = 'ghp_" + "1234567890abcdefghijklmnopqrstuvwxyz'",
            'password = "Owner-pass-8842!"',
            "AKIA" + "IOSFODNN7EXAMPLE",
        ):
            self.assertFalse(has_real_token(line), line)

    def test_private_keys_and_urls(self) -> None:
        key = "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(redact(key), "[REDACTED:private-key]")
        url = "https://user:s3cret@example.com/repo.git"
        self.assertNotIn("s3cret", redact(url))

    def test_emails_only_when_asked(self) -> None:
        text = "by dev@example.com"
        self.assertIn("dev@example.com", redact(text))
        self.assertNotIn("dev@example.com", redact(text, emails=True))

    def test_redact_obj_hides_sensitive_keys(self) -> None:
        data = {"password": "plain", "nested": [{"note": f"use {FAKE_GH}"}], "count": 3}
        out = redact_obj(data)
        self.assertEqual(out["password"], "[REDACTED]")
        self.assertNotIn(FAKE_GH, json.dumps(out))
        self.assertEqual(out["count"], 3)


class DebugLogTests(TempHomeTestCase):
    def test_event_is_written_without_secrets(self) -> None:
        log = DebugLog(self.tmp / "debug")
        log.event("agent_run", provider="claude", stderr=f"bad token {FAKE_GH}")
        files = log.files()
        self.assertEqual(len(files), 1)
        record = json.loads(files[0].read_text(encoding="utf-8").strip())
        self.assertEqual(record["kind"], "agent_run")
        self.assertNotIn(FAKE_GH, files[0].read_text(encoding="utf-8"))

    def test_disabled_log_writes_nothing(self) -> None:
        log = DebugLog(self.tmp / "debug", enabled=False)
        log.event("note", text="hello")
        self.assertEqual(log.files(), [])

    def test_clean_removes_old_days(self) -> None:
        folder = self.tmp / "debug"
        folder.mkdir()
        old = date.today() - timedelta(days=30)
        (folder / f"{old.isoformat()}.jsonl").write_text("{}\n")
        log = DebugLog(folder, retention_days=14)
        log.event("note", text="today")
        self.assertEqual(log.clean(), 1)
        self.assertEqual(len(log.files()), 1)

    def test_report_masks_emails(self) -> None:
        log = DebugLog(self.tmp / "debug")
        log.event("note", text="from dev@example.com")
        bundle = log.report(self.tmp / "report.zip")
        with zipfile.ZipFile(bundle) as archive:
            names = archive.namelist()
            self.assertIn("summary.json", names)
            content = "".join(archive.read(n).decode() for n in names)
        self.assertNotIn("dev@example.com", content)


if __name__ == "__main__":
    unittest.main()
