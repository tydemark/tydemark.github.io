import json, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "site"))
import build  # noqa: E402


class SearchConsoleTag(unittest.TestCase):
    def test_no_tag_when_empty(self):
        html = build.page({"name": "T", "google_site_verification": ""}, ["ShopBack"], "t", "<p>x</p>", "d")
        self.assertNotIn("google-site-verification", html)

    def test_tag_when_set(self):
        html = build.page({"name": "T", "google_site_verification": "abc_123"}, ["ShopBack"], "t", "<p>x</p>", "d")
        self.assertIn('<meta name="google-site-verification" content="abc_123">', html)

    def test_config_has_key(self):
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        self.assertIn("google_site_verification", cfg["brand"])


if __name__ == "__main__":
    unittest.main()
