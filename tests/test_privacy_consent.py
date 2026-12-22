import json, re, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "site"))
import build  # noqa: E402

ON = {"name": "T", "consent": {"enabled": True, "version": 1, "categories": ["analytics", "ads"],
                               "scripts": [{"category": "analytics", "src": "https://example.org/a.js"},
                                           {"category": "ads", "src": "http://insecure.example/b.js"}]}}


class Consent(unittest.TestCase):
    def test_off_by_default_in_config(self):
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        self.assertFalse(cfg["brand"]["consent"]["enabled"])

    def test_off_renders_nothing(self):
        html = build.page({"name": "T", "consent": {"enabled": False}}, ["ShopBack"], "t", "<p>x</p>", "d")
        self.assertNotIn('id="consent"', html)
        self.assertNotIn("Cookie settings", html)

    def test_on_has_equal_accept_and_reject(self):
        html = build.consent_banner(ON, "../")
        markup = html.split("<script>")[0]
        accept = re.search(r'<button type="button"( class="[^"]*")? data-consent="accept">', markup)
        reject = re.search(r'<button type="button"( class="[^"]*")? data-consent="reject">', markup)
        self.assertTrue(accept and reject)
        self.assertEqual(accept.group(1), reject.group(1))  # same styling, equal prominence

    def test_on_nothing_pre_ticked_and_no_script_tags_before_consent(self):
        html = build.consent_banner(ON, "")
        markup = html.split("<script>")[0]
        self.assertNotIn("checked", markup)
        self.assertNotIn("<script src", html)
        self.assertIn("https://example.org/a.js", html)  # held in the gated list only
        self.assertNotIn("insecure.example", html)

    def test_footer_link_to_reopen(self):
        html = build.page(ON, ["ShopBack"], "t", "<p>x</p>", "d")
        self.assertIn("data-consent-open", html)

    def test_policy_text_only_when_on(self):
        self.assertEqual(build.consent_policy({"name": "T"}), "")
        self.assertIn("Cookie settings", build.consent_policy(ON))


class Privacy(unittest.TestCase):
    def test_no_third_party_fonts(self):
        html = build.page({"name": "T"}, ["ShopBack"], "t", "<p>x</p>", "d")
        self.assertNotIn("fonts.googleapis.com", html)
        self.assertNotIn("fonts.gstatic.com", html)
        self.assertTrue((ROOT / "site" / "static" / "fonts" / "inter-var.woff2").exists())

    def test_privacy_link_in_footer(self):
        html = build.page({"name": "T"}, ["ShopBack"], "t", "<p>x</p>", "d", depth=2)
        self.assertIn('href="../../about.html#privacy"', html)


if __name__ == "__main__":
    unittest.main()
