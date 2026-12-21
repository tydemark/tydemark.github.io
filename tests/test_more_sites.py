"""Parsing for ShopBack's other markets, Mr. Rebates, Sunshine Rewards and Refunder."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
sys.path.insert(0, str(ROOT / "site"))
import parse_shopback as p  # noqa: E402
import parse_others as o  # noqa: E402
import build  # noqa: E402

MR_ROWS = """
<a class="BadgeLetteringX" href="all_merchants.asp?letter=a">&nbsp;A&nbsp;</a>
<a class="BadgeLetteringX" href="all_merchants.asp?letter=b">&nbsp;B&nbsp;</a>
<div class="row Odd" style="line-height:34px;"> <div class="columns large-1"><i class="fi-dollar-bill"></i></div>
<div class="columns small-7 medium-3 large-3"><a href="/click/nw.asp?merchant_id=14088" target="_blank" class="StoreName">A.L.C.</a></div>
<div class="columns medium-3 large-3 show-for-medium"><a href="/merchant.asp?id=14088" class="SmallCoupons">1 Coupon</a></div>
<div class="columns small-5 medium-3 large-3 CashBackSmaller">3% Cash Back </div></div>
<div class="row Even"><div class="columns small-7 medium-3 large-3"><a href="/click/nw.asp?merchant_id=12140" target="_blank" class="StoreName">AARP</a></div>
<div class="columns medium-3 large-3 show-for-medium"><a href="/merchant.asp?id=12140" class="SmallCoupons">1 Coupon</a></div>
<div class="columns small-5 medium-3 large-3 CashBackSmaller">$10.00 Cash Back </div></div>
"""

RF_CARDS = """
<a href="/butiker/kategori/barn-1">Barn</a>
<a href="/butiker/about-you-5532" class="card"><img alt=""><div><h3 class="x">ABOUT YOU</h3>
<div class="flex"> <p> <!--[if BLOCK]><![endif]-->Upp till <!--[if ENDBLOCK]><![endif]-->
<span class="text-refunder-brand">7,5%</span> <!--[if BLOCK]><![endif]-->cashback<!--[if ENDBLOCK]><![endif]--> </p></div></div></a>
<a href="/butiker/adidas-2723"><h3>adidas</h3><p><span>Tidigare</span> <del>3%</del> <span>4%</span> cashback</p></a>
<a href="/butiker/allente-8231"><h3>Allente</h3><p>Upp till 350 kr cashback</p></a>
<a href="/butiker/apple-music-11615"><h3>Apple Music</h3><p>43 kr cashback</p></a>
"""

SR_KOHLS = """<meta property="og:title" content="Kohl's - Cash Back and Coupons" />
<h1>Kohl's Cash Back and Deals</h1>
<p align="center"><font color="#FF0000" face="Arial" size="2">Earn 2% back on purchases, including physical gift cards
but excluding Nutribullets, KitchenAid and Apple. * </font></p>"""
SR_WALMART = """<meta property="og:title" content="Walmart - Cash Back and Coupons" />
<h1>Walmart Cash Back and Deals</h1><font color="#FF0000" face="Arial" size="2">We are unable to provide cash back
due to Walmart's terms and conditions.</font>"""
SR_SITEMAP = """<url><loc>https://www.sunshinerewards.com/shopping/Kohls/</loc></url>
<url><loc>https://www.sunshinerewards.com/shopping/1-800CONTACTS/</loc></url>
<url><loc>https://www.sunshinerewards.com/category/toys-and-games</loc></url>"""


class IntlRates(unittest.TestCase):
    def check(self, text, value, unit, up_to):
        r = p.parse_rate_text(text)
        self.assertIsNotNone(r, text)
        self.assertEqual((r["value"], r["unit"], r["up_to"]), (value, unit, up_to), text)

    def test_markets(self):
        self.check("< 18% 現金回贈", 18, "%", True)
        self.check("< $50 現金回贈", 50, "$", True)
        self.check("최대 2만 9천원 캐시백", 29000, "$", True)
        self.check("รับเงินคืนสูงสุด 4%", 4, "%", True)
        self.check("Cashback s/d 1,4%", 1.4, "%", True)
        self.check("Cashback Rp250.000", 250000, "$", False)
        self.check("6,5% Cashback", 6.5, "%", False)
        self.check("Bis zu 10% Cashback", 10, "%", True)
        self.check("Upp till 7,5% cashback", 7.5, "%", True)
        self.check("350 kr cashback", 350, "$", False)
        self.check("Up to 8% cashback", 8, "%", True)
        self.assertIsNone(p.parse_rate_text("Cashback naik"))

    def test_money_format(self):
        self.assertEqual(build.fmt({"value": 350, "unit": "$", "up_to": True}, "kr"), "Up to 350 kr")
        self.assertEqual(build.fmt({"value": 29000, "unit": "$"}, "₩"), "₩29,000")


class OtherSites(unittest.TestCase):
    def test_mrrebates(self):
        found = o.parse_mrrebates_list(MR_ROWS)
        self.assertEqual(found["a-l-c"]["headline"]["value"], 3)
        self.assertEqual(found["a-l-c"]["path"], "/merchant.asp?id=14088")
        self.assertEqual(found["aarp"]["headline"], {"value": 10.0, "unit": "$", "up_to": False})
        self.assertEqual(o.mrrebates_letter_paths(MR_ROWS)[1], "/merchants/all_merchants.asp?letter=b")
        self.assertNotIn("/click/", str(found))

    def test_refunder(self):
        found = o.parse_refunder_list(RF_CARDS)
        self.assertEqual(set(found), {"about-you", "adidas", "allente", "apple-music"})
        self.assertEqual(found["about-you"]["headline"], {"value": 7.5, "unit": "%", "up_to": True})
        self.assertEqual(found["adidas"]["headline"]["value"], 4)
        self.assertEqual(found["allente"]["headline"], {"value": 350, "unit": "$", "up_to": True})
        self.assertEqual(found["apple-music"]["path"], "/butiker/apple-music-11615")

    def test_sunshine(self):
        k = o.parse_sunshine_page(SR_KOHLS)
        self.assertEqual((k["name"], k["status"], k["headline"]["value"]), ("Kohl's", "ok", 2))
        self.assertIn("excluding", k["terms"][0])
        w = o.parse_sunshine_page(SR_WALMART)
        self.assertEqual((w["name"], w["status"]), ("Walmart", "no_rate"))
        self.assertEqual(o.sunshine_store_paths(SR_SITEMAP),
                         {"kohls": "/shopping/Kohls/", "1-800contacts": "/shopping/1-800CONTACTS/"})


if __name__ == "__main__":
    unittest.main()
