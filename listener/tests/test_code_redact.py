import re
import unittest
from itertools import product

from tg_triage.code_redact import (
    DENY_PATTERNS, POLICY_DIGEST, REDACTED, PathMatcher, RedactError,
    contains_secret, is_denied, redact_code, redact_text,
)


# Twelve original controller samples and two split-value cases from round 2.
ROUND2_PROBES = (
    ('const apiKey: string = "hunter2xyz";', "hunter2xyz"),
    ('const jwtSecret = process.env.JWT_SECRET || "nexora-dev-secret";', "nexora-dev-secret"),
    ('var secret = Environment.GetEnvironmentVariable("JWT_SECRET") ?? "dev-secret-123";',
     "dev-secret-123"),
    ('if (password === "admin123") {', "admin123"),
    ('$dbPassword = "P@ssw0rd"', "P@ssw0rd"),
    ('public string ApiKey { get; set; } = "abc123def";', "abc123def"),
    ('<add key="SmtpPassword" value="abcFAKE"/>', "abcFAKE"),
    ('<key>ApiSecret</key><string>abcFAKE</string>', "abcFAKE"),
    ('<string name="app_secret">abcFAKE</string>', "abcFAKE"),
    ('"Secrets": { "Stripe": "sk_test_FAKEFAKE" }', "sk_test_FAKEFAKE"),
    ('DB_PASSWORD=hunter2', "hunter2"),
    ('"ClientSecret": "shortv"', "shortv"),
    ("<key>ApiSecret</key>\r\n<string>fake-plist</string>", "fake-plist"),
    ('env:\n  - name: "DB_PASSWORD"\n    value: fake-yaml', "fake-yaml"),
)
ROUND3_KEEP = (
    'throw new BadRequestException("Invalid or expired token");',
    'await _hub.Clients.Group(g).SendAsync("OrderUpdated", dto, cancellationToken);',
    'const title = t("auth.resetPassword.title");',
    'api.post("/api/v1/authentication/refresh-token", body);',
    'if (token == null) return Unauthorized();',
    'var keyboard = new Keyboard("Enter"); var tokenizer = CreateTokenizer("json");',
)
ROUND3_MASK = (
    ('var secret = configuration["Jwt:Secret"]\n    ?? "dev-only-Xk9pL2";', "dev-only-Xk9pL2"),
    ('const apiKey = isProd\n  ? process.env.API_KEY\n  : "dev-only-Xk9pL2";', "dev-only-Xk9pL2"),
    ('"name": "JwtSecret",\n"value": "Xk9pL2"', "Xk9pL2"),
    ("VALUES (N'SmtpPassword', N'Xk9pL2')", "Xk9pL2"),
)
O9_CONTACT = 'contact = "dev@example.com" phone = "0901234567"'


class PathPolicyTests(unittest.TestCase):
    def test_root_nested_and_case_insensitive_for_every_file_family(self):
        denied = (
            ".env", ".env.local", ".envrc", "test.env", "test.env.local",
            "fake.pem", "fake.key", "fake.p12", "fake.pfx", "fake.jks", "fake.keystore",
            "id_rsa.pub", "id_ed25519.fake", "credentials-sample", "secrets-sample",
            "google-services.json", "GoogleService-Info.plist", "appsettings.Sample.json",
            "sample.mobileprovision", "sample.p8", ".npmrc", ".pypirc", ".netrc",
            "keystore.properties", "gradle.properties", "sample.pubxml.user",
            ".git-credentials", "fake.tfvars", "fake.tfvars.json",
        )
        for name in denied:
            for path in (name, "Src/Deep/" + name.upper()):
                with self.subTest(path=path):
                    self.assertTrue(is_denied(path))
        self.assertIn("**/.env", DENY_PATTERNS)
        self.assertIn("**/.env.*", DENY_PATTERNS)

    def test_deny_directory_prefix_but_not_substrings(self):
        for path in (".git/config", "src/credential/README", "build/Signing/keys.txt",
                     "src/ANDROID/App/SigningConfigs/sample.txt", "ios/signing/sample",
                     "a/SeCrEtS-Dev/notes.txt"):
            self.assertTrue(is_denied(path), path)
        for path in ("src/EnvTest.ts", "appsettings.json", ".github/workflows/main.yml",
                     "src/tools/my-signing-notes.md", "src/item.keyframes.ts"):
            self.assertFalse(is_denied(path), path)

    def test_reject_invalid_paths(self):
        for path in ("", "/src/file", "src//file", "src/../file", "./file", "../file",
                     "src/file/", "C:relative", "C:/absolute", "src\\file", "-option",
                     "src/a\nb", "src/a\0b", "src/a\u202eb"):
            self.assertTrue(is_denied(path), repr(path))

    def test_segment_glob_brace_suffix_and_zero_directories(self):
        matcher = PathMatcher(("**/{pages,hooks}/use*.{ts,tsx}", "src/**/Tên"), ignore_case=False)
        for path in ("hooks/useMain.ts", "web/pages/useThing.tsx", "src/Tên", "src/a/b/Tên/child"):
            self.assertTrue(matcher.matches(path), path)
        for path in ("hooks/sub/useMain.ts", "hooks/useThing.jsx", "HOOKS/useMain.ts", "other/src/Tên"):
            self.assertFalse(matcher.matches(path), path)
        self.assertTrue(PathMatcher(("src/**",)).matches("SRC"))


class RedactionTests(unittest.TestCase):
    def test_short_quoted_json_env_and_connection_string_keys(self):
        examples = (
            ('"ClientSecret": "fake"', "fake"),
            ('"database-password": "x"', '"x"'),
            ('"\\u0043lientSecret": "fake"', '"fake"'),
            ("DB_PASSWORD=abc", "abc"),
            ("DB_PASSWORD=a#b&c", "a#b&c"),
            ("passphrase-value: pretend", "pretend"),
            ("secret_API_KEY = 'a'", "'a'"),
            ("DB_TOKEN_VALUE=test", "=test"),
            ('api_key = "fake"', '"fake"'),
            ("SigningKey = 'a'", "'a'"),
            ("PrivateKey: nope", "nope"),
            ("MY_ACCESS_KEY=z", "=z"),
            ("MY_PRIVATE_KEY_PEM=f", "=f"),
            ("StripeSecretTokenName='f'", "'f'"),
            ("Server=fake.invalid;Password=a b;Pwd=fake;AccountKey=FAKE==;Other=fake.invalid", "a b"),
            ("X-Api-Key: f", ": f"),
            ("Authorization: Basic ZmFrZQ==", "ZmFrZQ=="),
            ('Authorization: Digest username="fake-name", response="fake-auth"', "fake-auth"),
            ("X=Bearer fake-bearer", "fake-bearer"),
            ("https://fake.invalid/read?sp=r&sig=z%2Bz&se=tomorrow", "z%2Bz"),
            ("ssh://fake-user:fake-pass@fake.invalid/code", "fake-pass"),
        )
        for text, raw_value in examples:
            with self.subTest(text=text):
                safe = redact_code(text)
                self.assertNotIn(raw_value, safe)
                self.assertIn(REDACTED, safe)
                self.assertEqual(redact_code(safe), safe)
        self.assertEqual(redact_code('{"ClientSecret":"a","name":"fake-name"}'),
                         '{"ClientSecret":"[ĐÃ CHE]","name":"fake-name"}')

    def test_round2_probes_remain_masked(self):
        for index, (raw, value) in enumerate(ROUND2_PROBES, 1):
            with self.subTest(probe=index):
                safe = redact_code(raw)
                self.assertNotIn(value, safe)
                self.assertIn(REDACTED, safe)
                self.assertEqual(redact_code(safe), safe)

    def test_round3_keep_probe_lines_verbatim(self):
        for index, raw in enumerate(ROUND3_KEEP, 1):
            with self.subTest(probe=index):
                self.assertEqual(redact_code(raw), raw)

    def test_round3_continuation_and_split_pairs_mask_only_the_value(self):
        for index, (raw, value) in enumerate(ROUND3_MASK, 7):
            with self.subTest(probe=index):
                safe = redact_code(raw)
                self.assertEqual(safe, raw.replace(value, REDACTED))
                self.assertEqual(redact_code(safe), safe)

    def test_property_searchable_auth_controller_i18n_and_routes_are_unchanged(self):
        templates_and_terms = (
            (('api.post("{}", body);', 'await axios.post("{}", dto, {{ signal: cancellationToken }});',
              '[HttpPost("{}")]'),
             ("/api/v1/authentication/refresh-token", "/api/v1/merchant/pos/orders",
              "/api/v1/authentication/reset-password")),
            (('const title = t("{}");', 'return t("{}", {{ token }}) + t("auth.tryAgain");'),
             ("auth.resetPassword.title", "auth.invalidToken", "customer.accessKey.help")),
            (('throw new BadRequestException("{}");', 'if (token == null) return BadRequest("{}");'),
             ("Invalid or expired token", "Invalid bearer token", "Password does not match")),
        )
        lines = list(ROUND3_KEEP)
        for formats, terms in templates_and_terms:
            lines.extend(fmt.format(term) for fmt, term in product(formats, terms))
        lines.extend((
            'const primaryKey = "id"; const tokenName = "X-Auth-Token";',
            'const caption = loggedIn ? accessToken : "Sign in";',
            'const normalize = token => "Invalid token";',
            'send(token: "Searchable parameter", title: "Hi");',
            'const token = dto.RefreshToken; if (token == 0) return "Invalid token";',
            'if (token === undefined) return t("auth.missingToken");',
            '/* token = "a config key, not a binding" */ api.post("/api/v1/test");',
            '// apiKey = "not an assignment"',
            'logger.Warn("secret: missing", cancellationToken);',
        ))
        for index, raw in enumerate(lines):
            with self.subTest(line=index):
                self.assertEqual(redact_code(raw), raw)
        blob = "\r\n".join(lines)
        self.assertEqual(redact_code(blob), blob)

    def test_binding_window_and_comparisons_do_not_consume_next_statement(self):
        for raw, expected in (
            ('apiKey := "Xk9pL2"; const title = "Searchable";',
             'apiKey := "[ĐÃ CHE]"; const title = "Searchable";'),
            ('public string ApiKey => "Xk9pL2"; public string Title => "Searchable";',
             'public string ApiKey => "[ĐÃ CHE]"; public string Title => "Searchable";'),
            ('public string ApiKey\n{ get; }\n= "Xk9pL2";',
             'public string ApiKey\n{ get; }\n= "[ĐÃ CHE]";'),
            ('const apiKey: Record<string, string> | null = "Xk9pL2";',
             'const apiKey: Record<string, string> | null = "[ĐÃ CHE]";'),
            ('if (password == "Xk9pL2") return BadRequest("Invalid token");',
             'if (password == "[ĐÃ CHE]") return BadRequest("Invalid token");'),
            ('if ("Xk9pL2" === password && token == 0) return "Searchable";',
             'if ("[ĐÃ CHE]" === password && token == 0) return "Searchable";'),
            ('const apiKey = "Xk9pL2\nconst title = "Searchable";',
             'const apiKey = "[ĐÃ CHE]\nconst title = "Searchable";'),
            ('const apiKey = lookup()\n\n  ?? "Searchable after blank line";',
             'const apiKey = lookup()\n\n  ?? "Searchable after blank line";'),
            ('const apiKey = lookup();\n  + "Searchable after semicolon";',
             'const apiKey = lookup();\n  + "Searchable after semicolon";'),
            ('const apiKey = lookup()\nconst title = "Searchable new declaration";',
             'const apiKey = lookup()\nconst title = "Searchable new declaration";'),
        ):
            with self.subTest(example=raw):
                result = redact_code(raw)
                self.assertEqual(result, expected)
                self.assertEqual(redact_code(result), result)

    def test_value_shapes_and_lowercase_sql_prefix(self):
        for raw, hidden in (
            ("VALUES (n'SmtpPassword', n'Xk9pL2''after')", "Xk9pL2''after"),
            ("SET @Password = N'Xk9pL2';", "Xk9pL2"),
            ('client.connect("Server=fixture.invalid;Password=Xk9pL2;Database=sample")', "Xk9pL2"),
            ('// Server=fixture.invalid;Password=Xk9pL2;Pwd=Q8tmp9;Database=sample', "Xk9pL2"),
            ('api.get("https://fixture.invalid/?sig=Xk9pL2&sp=r");', "Xk9pL2"),
        ):
            with self.subTest(example=raw):
                safe = redact_code(raw)
                self.assertNotIn(hidden, safe)
                self.assertNotIn("Q8tmp9", safe)
                self.assertEqual(redact_code(safe), safe)

    def test_named_yaml_fields_mask_only_the_next_value_in_that_item(self):
        raw = """env:
  - "key": 'JwtSecret'
    'value': "Xk9pL2"
  - name: JwtSecret
    unrelated: ordinary
    value: not-the-next-sibling
  - name: locale
    value: vi-VN
"""
        safe = redact_code(raw)
        self.assertEqual(safe, raw.replace('"Xk9pL2"', REDACTED))
        self.assertEqual(redact_code(safe), safe)

    def test_sensitive_expression_masks_all_literal_kinds_and_unquoted_property(self):
        raw = """token = first ?? 'fake-single' || "`fake-double" || `fake-template`;"""
        safe = redact_code(raw)
        for value in ("fake-single", "fake-double", "fake-template"):
            self.assertNotIn(value, safe)
        self.assertEqual(redact_code(safe), safe)
        self.assertNotIn("fake-bare", redact_code("public string ApiKey { get; set; } = fake-bare;"))
        continued = 'const token = lookup() ||\n  /* unmatched quote " */ "fake-continuation";'
        masked = redact_code(continued)
        self.assertNotIn("fake-continuation", masked)
        self.assertEqual(masked.count("\n"), continued.count("\n"))
        self.assertEqual(redact_code(masked), masked)
        self.assertEqual(redact_code('Phone = "0901234567";'), 'Phone = "0901234567";')

    def test_split_key_value_forms_and_secret_containers_preserve_physical_lines(self):
        cases = (
            ('<add\n value="fake-add" key="SmtpPassword"/>', ("fake-add",)),
            ("<key>ApiSecret</key>\r\n<string>fake-plist</string>", ("fake-plist",)),
            ('<string name="app_secret">\nfake-android\n</string>', ("fake-android",)),
            ('env:\n  - name: "DB_PASSWORD"\n    value: fake-yaml,"fake-comma-tail"\n  - name: LANG\n    value: en',
             ("fake-yaml", "fake-comma-tail")),
            ('env:\r\n  - name: API_KEY\r\n    value: |-\r\n      fake-yaml-first\r\n      fake-yaml-next\r\nnext: 1',
             ("fake-yaml-first", "fake-yaml-next")),
            ('{"Secrets":\n {\n "Stripe":"fake-brace}", "Nested":[{"key":"fake-child"}]\n }, "after":"safe"}',
             ("fake-brace", "fake-child")),
        )
        for index, (raw, values) in enumerate(cases, 1):
            with self.subTest(form=index):
                safe = redact_code(raw)
                for value in values:
                    self.assertNotIn(value, safe)
                self.assertEqual(re.findall(r"\r\n|\r|\n", safe), re.findall(r"\r\n|\r|\n", raw))
                self.assertEqual(redact_code(safe), safe)
        self.assertIn("value: en", redact_code(cases[3][0]))
        self.assertIn('"after"', redact_code(cases[5][0]))

    def test_webhook_tokens_masked_independently_of_entropy_or_key_context(self):
        samples = (
            ("https://hooks.slack.com/services/TFAKE/BFAKE/", "fake-slack", "?note=fixture"),
            ("https://discord.com/api/webhooks/1234567890/", "fake-discord", ""),
            ("https://canary.discordapp.com/api/v10/webhooks/1234567890/", "fake-legacy", "/messages/@original"),
        )
        for base, token, suffix in samples:
            with self.subTest(base=base):
                safe = redact_code(base + token + suffix)
                self.assertEqual(safe, base + REDACTED + suffix)
                self.assertEqual(redact_code(safe), safe)

    def test_signature_and_entropy_fixtures_are_local_and_fake(self):
        fake = (
            "ghp_FAKEgithub", "gho_FAKEgithub", "ghu_FAKEgithub", "ghs_FAKEgithub", "ghr_FAKEgithub",
            "github_pat_FAKEgithub", "AKIA" + "FAKE" * 4,
            "sk_live_FAKEstripe", "rk_live_FAKEstripe", "AIzaFAKEgoogle",
            "xoxb-FAKE-slack", "SG.FAKE.foo", "eyJmYWtlIjoxfQ.eyJmYWtlIjoyfQ.ZmFrZQ",
            "0123456789abcdef" * 2, "Ab0+cD1/eF2_gH3-iJ4kL5mN6oP7qR8s",
        )
        for sample in fake:
            self.assertEqual(redact_code(sample), REDACTED, sample)
        self.assertEqual(redact_code("a" * 40), "a" * 40)
        self.assertEqual(redact_code("const printReport = true;"), "const printReport = true;")

    def test_mask_whole_multiline_values_before_paging(self):
        raw = (
            "before\r\n-----BEGIN FAKE PRIVATE KEY-----\r\nfakepart1\nfakepart2\r"
            "-----END FAKE PRIVATE KEY-----\nclient_secret: |-\n  fakescalar\n  fakecontinuation\n"
            'private_key = """fake-toml\nmore-fake\n"""\nnext: 7\r\n'
        )
        result = redact_code(raw)
        self.assertEqual(re.findall(r"\r\n|\r|\n", result), re.findall(r"\r\n|\r|\n", raw))
        for chunk in ("fakepart", "fakescalar", "fakecontinuation", "fake-toml", "more-fake"):
            self.assertNotIn(chunk, result)
        self.assertEqual(redact_code(result), result)
        self.assertIn("next: 7", result)
        self.assertEqual(redact_code("-----BEGIN PRIVATE KEY-----\nfake\ntail"), REDACTED + "\n\n")
        self.assertEqual(redact_code('{\n  "ClientSecret":\n  "z"\n}'),
                         '{\n  "ClientSecret":\n  "[ĐÃ CHE]"\n}')
        self.assertEqual(redact_code('const string token =\r\n    "fake-one";'),
                         'const string token =\r\n    "[ĐÃ CHE]";')

    def test_o9_contact_probe_is_kept_verbatim_in_code_and_text(self):
        self.assertEqual(redact_code(O9_CONTACT), O9_CONTACT)
        self.assertEqual(redact_text(O9_CONTACT), O9_CONTACT)
        self.assertFalse(contains_secret(O9_CONTACT))
        self.assertTrue(contains_secret("src/token=fake.ts"))
        self.assertFalse(contains_secret("src/user@example.invalid.txt"))
        self.assertFalse(contains_secret("src/phone/0901234567.txt"))
        self.assertRegex(POLICY_DIGEST, r"^[a-f0-9]{64}$")

    def test_o9_entropy_keeps_account_data_without_weakening_credential_checks(self):
        opaque = "0123456789abcdef" * 2
        email = "Ab0cD1eF2gH3iJ4kL5mN6oP7qR8sT9uV@example.invalid"
        for plain in (email, f'merchantId = "{opaque}"', f"Account ID {opaque}"):
            with self.subTest(plain=plain):
                self.assertEqual(redact_code(plain), plain)
                self.assertFalse(contains_secret(plain))
        self.assertEqual(redact_code(opaque), REDACTED)
        self.assertEqual(redact_code(f'Password="{email}"'), f'Password="{REDACTED}"')
        self.assertEqual(redact_text('merchantId="ghp_FAKEfixture"'), f'merchantId="{REDACTED}"')
        url = "https://fixture-user:fixture-pwd@fixture.invalid/login"
        self.assertEqual(redact_code(url), f"https://{REDACTED}@fixture.invalid/login")
        self.assertTrue(contains_secret(url))

    def test_input_that_cannot_be_scanned_is_not_returned(self):
        for text in (b"DB_PASSWORD=fake", "bad\ud800text"):
            with self.assertRaisesRegex(RedactError, "^redact_failed$"):
                redact_code(text)

    def test_hierarchy_does_not_create_a_spurious_base64_secret(self):
        path = "backend/src/Application/Features/PointOfSale/Queries/TicketUpdate.cs"
        self.assertFalse(contains_secret(path))
        self.assertTrue(contains_secret("src/features/branch/" + "0123456789abcdef" * 2 + ".ts"))
