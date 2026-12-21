"""Tests: parser on fixture pages, plus a full collect-and-build run against a
local fake site. Run: python3 -m unittest discover -s tests -v
"""
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "shopback-nz"
sys.path.insert(0, str(ROOT / "collector"))
import parse_shopback as p  # noqa: E402
import parse_kiwiwallet as kw  # noqa: E402
import robots  # noqa: E402
import collect  # noqa: E402

KW = ROOT / "tests" / "fixtures" / "kiwiwallet-nz"


def read(name):
    return (FIX / name).read_text(encoding="utf-8")


sys.path.insert(0, str(ROOT / "site"))
import build  # noqa: E402
import logos  # noqa: E402
import commons_logos  # noqa: E402


def run(frm, value, unit="%", to=None):
    return {"from": frm, "to": to or frm, "headline": {"value": value, "unit": unit, "up_to": False}}


class FeatureTests(unittest.TestCase):
    def test_free_after_cashback(self):
        self.assertTrue(build.is_free({"value": 100.0, "unit": "%"}))
        self.assertTrue(build.is_free({"value": 120.0, "unit": "%"}))
        self.assertFalse(build.is_free({"value": 99.5, "unit": "%"}))
        self.assertFalse(build.is_free({"value": 150.0, "unit": "$"}))

    def test_best_on_record(self):
        self.assertFalse(build.record_high([run("2026-12-01T00:00:00Z", 5)]))
        self.assertTrue(build.record_high([run("2026-12-01T00:00:00Z", 5), run("2026-12-03T00:00:00Z", 8)]))
        self.assertFalse(build.record_high([run("2026-12-01T00:00:00Z", 8), run("2026-12-03T00:00:00Z", 5),
                                            run("2026-12-05T00:00:00Z", 8)]))

    def test_weekday_pattern(self):
        now = build.parse_iso("2027-02-01T00:00:00Z")
        hist = [run("2026-12-01T00:00:00Z", 5)]
        # boosts start on Fridays NZ time (Thursday evening UTC), back to 5% two days later
        for day in ("2026-12-10", "2026-12-17", "2026-12-24", "2027-01-07"):
            t = build.parse_iso(day + "T20:00:00Z")
            hist.append(run(build.iso(t), 10))
            hist.append(run(build.iso(t + build.dt.timedelta(days=2)), 5))
        usual = build.usual_rate(hist, now)
        note = build.boost_pattern(hist, usual, now)
        self.assertIn("Friday", note)
        self.assertEqual(build.boost_pattern(hist, usual, build.parse_iso("2026-12-20T00:00:00Z")), "")

    def test_weekly_peak(self):
        hist = [run("2026-12-01T00:00:00Z", 5, to="2026-12-14T00:00:00Z"), run("2026-12-15T00:00:00Z", 12, to="2026-12-16T00:00:00Z"),
                run("2026-12-16T00:00:00Z", 6, to="2026-12-19T00:00:00Z")]
        a = build.week_start(build.parse_iso("2026-12-17T00:00:00Z"))
        self.assertEqual(build.peak_in(hist, a, a + build.dt.timedelta(days=7))["value"], 12)
        old = a - build.dt.timedelta(days=14)
        self.assertEqual(build.peak_in(hist, old, old + build.dt.timedelta(days=7))["value"], 5)

    def test_offer_conditions(self):
        page = ("<html><head><title>Apple Music | 100% Cashback, Promo &amp; Discount Codes</title></head><body>"
                "<p>Limited time offer for new subscribers redeeming on eligible devices.</p>"
                "<p>Check carefully for Cashback exclusions and caps before you buy.</p>"
                "<p>Upsized 98% Cashback on Adobe for new customers.</p></body></html>")
        r = p.parse_store_page(page)
        self.assertEqual(r["terms"], ["Limited time offer for new subscribers redeeming on eligible devices."])


    def test_conditions_kept_whole_with_lead_in(self):
        # Moomoo: list items keep the sentence that introduces their list, and "e.g." never cuts a line
        terms = p.parse_store_page(read("moomoo.html"))["terms"]
        self.assertEqual(terms[0], {"lead": "You won't get Cashback on:",
                                    "text": "Did not register through ShopBack as a first time new user."})
        self.assertIn({"lead": "Moomoo terms and conditions",
                       "text": "Avoid repeat registration on other Moomoo new user promotions "
                               "(e.g. on GoogleAds, YouTube, Finder.com.au)."}, terms)
        for t in terms:
            text = t["text"] if isinstance(t, dict) else t
            self.assertEqual(text.count("("), text.count(")"), text)
        page = ("<html><head><title>Acme | 5% Cashback, Promo &amp; Discount Codes</title></head><body>"
                "<p>Valid for new customers only (e.g. those who have not ordered before). Ends soon.</p>"
                "<p>New customers get it if (some cut</p></body></html>")
        self.assertEqual(p.parse_store_page(page)["terms"],
                         ["Valid for new customers only (e.g. those who have not ordered before)."])

    def test_members_rate_column_is_not_todays_rate(self):
        # FairPrice SG: "Standard" plus an unlabelled ShopBack Plus column; the standard rate is today's
        page = ("<html><head><title>FairPrice Online | Up to 5% Cashback, Promo &amp; Discount Codes</title></head>"
                "<body><h1>FairPrice Online</h1><table><tr><th></th><th>Standard</th><th><img alt=''></th></tr>"
                "<tr><td>FairPrice New Customers</td><td>5%</td><td>5.4%</td></tr>"
                "<tr><td>Capped at $5 per order</td></tr>"
                "<tr><td>FairPrice Existing Customers</td><td>0.24%</td><td>0.34%</td></tr>"
                "<tr><td>Capped at $2.47 per order</td></tr></table></body></html>")
        tiers = p.parse_store_page(page)["tiers"]
        self.assertEqual([(t["label"], t["rate"]["value"], t.get("cap_amount")) for t in tiers],
                         [("FairPrice New Customers", 5.0, 5.0), ("FairPrice Existing Customers", 0.24, 2.47)])
        self.assertNotIn("standard", tiers[0])

    def test_conditions_only_from_terms_area(self):
        # store guides and FAQs on the page are editorial, and the rate table's labels are tiers
        page = ("<html><head><title>Acme | 40% Cashback, Promo &amp; Discount Codes</title></head><body>"
                "<h1>Acme</h1><table><tr><th></th><th>Standard</th><th>Upsized</th></tr>"
                "<tr><td>New Customer</td><td><del>10%</del></td><td>40%</td></tr>"
                "<tr><td>Capped at $40 per item</td></tr></table>"
                "<h2>Does Acme have a new customer discount?</h2>"
                "<p>New customers usually get 10% off a first order with Acme's own sign-up code.</p>"
                "<ul><li>Free delivery on your first order over the minimum spend</li></ul>"
                "<h3>Terms and exclusions</h3><h4>Other terms and conditions</h4>"
                "<p>Valid for new customers only.</p></body></html>")
        self.assertEqual(p.parse_store_page(page)["terms"],
                         ["Capped at $40 per item", "Valid for new customers only."])

    def test_detail_only_differences_are_not_changes(self):
        # early readings stored standard and upsized figures; dropping them is not a rate change
        import collect
        hist = [{"from": "2026-12-19T03:26:43Z", "to": "2026-12-19T04:51:47Z",
                 "headline": {"value": 42.5, "unit": "%", "up_to": False}, "upsized": {"value": 98.0, "unit": "%"}},
                {"from": "2026-12-20T06:04:55Z", "to": "2026-12-20T06:04:55Z",
                 "headline": {"value": 42.5, "unit": "%", "up_to": False}},
                {"from": "2026-12-20T09:08:27Z", "to": "2026-12-20T09:08:27Z",
                 "headline": {"value": 5.5, "unit": "%", "up_to": False}}]
        merged = collect.merge_history(hist)
        self.assertEqual([h["headline"]["value"] for h in merged], [42.5, 5.5])
        self.assertEqual(merged[0]["to"], "2026-12-20T06:04:55Z")
        self.assertNotIn("upsized", merged[0])
        self.assertTrue(collect.same_rate({"headline": {"value": 5, "unit": "%", "up_to": True}},
                                          {"headline": {"value": 5, "unit": "%", "up_to": False}}))

    def test_chart_leaves_room_after_a_recent_change(self):
        now = build.dt.datetime(2026, 12, 20, 10, 0, tzinfo=build.dt.timezone.utc)
        hist = [{"from": "2026-12-19T07:06:56Z", "headline": {"value": 10.0, "unit": "%"}},
                {"from": "2026-12-20T09:08:27Z", "headline": {"value": 5.5, "unit": "%"}}]
        svg = build.chart_svg(hist, now, "$", W=400, H=190)
        self.assertIn("10% to 5.5%", svg)
        dot = build.re.search(r'class="line"/>.*?<circle cx="([\d.]+)"[^>]*class="dot"', svg)
        self.assertLess(float(dot.group(1)), 400 - 12 - 10)

    def test_rate_changes_ignore_tier_updates(self):
        a = run("2026-12-01T00:00:00Z", 5)
        b = dict(run("2026-12-02T00:00:00Z", 5), standard={"value": 1.0, "unit": "%"})
        c = run("2026-12-03T00:00:00Z", 9)
        changes = build.rate_changes([a, b, c])
        self.assertEqual(len(changes), 1)
        self.assertEqual((changes[0][0]["headline"]["value"], changes[0][1]["headline"]["value"]), (5, 9))

    def test_category(self):
        page = ("<html><head><title>Kathmandu | 7% Cashback, Promo &amp; Discount Codes</title></head><body>"
                "<a href='/'>Home</a><a href='/category/fashion'>Fashion</a><h1>Kathmandu</h1>"
                "<span>7% Cashback</span></body></html>")
        self.assertEqual(p.parse_store_page(page)["category"], "Fashion")
        self.assertNotIn("category", p.parse_store_page(page.replace("Fashion", "Up to 7% Cashback")))
        self.assertEqual(build.slugify("Travel & Holidays"), "travel-and-holidays")


    def test_region_tags(self):
        build.REGION_OF.clear()
        build.REGION_OF.update({"shopback-nz": "NZ", "shopback-sg": "SG"})
        html = ('<table><tbody><tr><td><a href="shopback-sg/store/x.html">X</a></td></tr>'
                '<tr><td><a href="../shopback-nz/store/y.html">Y</a></td></tr><tr><td>No link</td></tr></tbody></table>'
                '<a class="site-card" href="shopback-nz/index.html">NZ</a>')
        out = build.tag_regions(html)
        self.assertIn('<tr data-region="SG"><td><a href="shopback-sg', out)
        self.assertIn('<tr data-region="NZ"><td><a href="../shopback-nz', out)
        self.assertIn("<tr><td>No link</td></tr>", out)
        self.assertIn('class="site-card" href="shopback-nz/index.html" data-region="NZ"', out)


    def test_category_icons(self):
        import icons
        names = ["Fashion", "Travel", "Cosmetics", "Home & Living", "Tools & Services", "Lifestyle", "Tech",
                 "Health & Beauty", "Survey & Services", "Marketplace", "Activities", "Electronics", "Beauty Services",
                 "Fitness", "Telco", "Online Learning", "Health", "Investment", "Pets", "Baby & Kids",
                 "Furniture & Decor", "Insurance", "Transport", "Food Delivery", "Utilities", "Alcohol",
                 "Books & Stationery", "Games", "Groceries", "Grocery", "Bank", "Top-Ups", "Dine Out"]
        for n in names:
            self.assertNotEqual(icons.category_icon_name(n), "tag", n)
        self.assertEqual(icons.category_icon_name("Something new"), "tag")
        self.assertEqual(icons.category_icon_name("Health & Beauty"), "lipstick")
        self.assertEqual(icons.category_icon_name("Food Delivery"), "scooter")
        self.assertIn('viewBox="0 0 24 24"', icons.category_icon("Travel"))

    def test_store_avatar(self):
        self.assertIn(">BC<", build.avatar("Booking.com"))
        self.assertIn(">K<", build.avatar("Kathmandu"))
        self.assertEqual(build.avatar("Kathmandu"), build.avatar("Kathmandu"))
        self.assertEqual(build.nz_when("2026-12-20T09:08:00Z"), "20 Dec, 10:08 pm")

    def test_short_change_times(self):
        now = build.parse_iso("2026-12-20T12:00:00Z")
        self.assertEqual(build.ago("2026-12-20T11:20:00Z", now), "40m ago")
        self.assertEqual(build.ago("2026-12-20T07:00:00Z", now), "5h ago")
        self.assertEqual(build.ago("2026-12-18T07:00:00Z", now), "18 Dec")
        cell = build.when_cell("2026-12-20T09:08:00Z", now)
        self.assertIn('title="20 Dec 2026, 10:08 pm NZ time"', cell)
        self.assertIn(">2h ago<", cell)

    def test_store_logo(self):
        build.LOGOS["kathmandu"] = "kathmandu.png"
        try:
            a = build.avatar("Kathmandu", "lg")
            self.assertIn('src="/logos/kathmandu.png"', a)
            self.assertIn("av logo lg", a)
            self.assertIn(">BC<", build.avatar("Booking.com"))
        finally:
            build.LOGOS.clear()


    def test_rate_cap_shown_beside_the_rate(self):
        pct = lambda v: {"value": v, "unit": "%"}
        cinch = {"headline": pct(60.0), "tiers": [{"label": "All Customers", "rate": pct(60.0), "cap_amount": 33.33,
                                                    "cap": "Capped at $33.33 per order"}]}
        cap = build.rate_cap(cinch, ["Capped at $33.33 per order"])
        self.assertEqual(build.cap_text(cap, "S$"), "capped at S$33.33 per order")
        # a cap listed only in the conditions
        self.assertEqual(build.cap_text(build.rate_cap({"headline": pct(2.5)}, ["Capped at $17.50 per order"]), "$"),
                         "capped at $17.50 per order")
        self.assertEqual(build.cap_text(build.rate_cap({"headline": pct(5.0)}, ["Capped at $5 per order", "Capped at $2.47 per order"]), "S$"),
                         "capped at S$2.47 to S$5 per order")
        self.assertEqual(build.cap_text(build.rate_cap({"headline": pct(7.0)}, ["Capped at $50 per item", "Cashback is capped at $50 per transaction."]), "$"),
                         "capped at $50")
        # a sentence that mentions a cap among other things is not read as the cap
        self.assertIsNone(build.rate_cap({"headline": pct(1.0)}, ["For upsizes with a defined cashback cap, the cashback is capped at $10 per user per day."]))
        # rate table: only the rows paying today's rate count
        two = {"headline": pct(100.0), "tiers": [{"label": "New", "rate": pct(100.0), "cap_amount": 40.0, "cap": "Capped at $40 per item"},
                                                 {"label": "Existing", "rate": pct(25.0), "cap_amount": 20.0, "cap": "Capped at $20 per item"}]}
        self.assertEqual(build.cap_text(build.rate_cap(two, []), "$"), "capped at $40 per item")
        open_row = {"headline": pct(10.0), "tiers": [{"label": "A", "rate": pct(10.0)}, {"label": "B", "rate": pct(4.0), "cap_amount": 5.0}]}
        self.assertIsNone(build.rate_cap(open_row, ["Capped at $5 per order"]))
        self.assertIsNone(build.rate_cap({"headline": {"value": 20.0, "unit": "$"}}, ["Capped at $5"]))
        self.assertEqual(build.money(1000.0), "1,000")
        self.assertEqual(build.money(17.5), "17.50")


class LogoTests(unittest.TestCase):
    def test_candidates(self):
        self.assertEqual(logos.candidates("Dr Martens", "NZ"),
                         ["drmartens.co.nz", "drmartens.com", "drmartens.nz", "dr-martens.co.nz", "dr-martens.com", "dr-martens.nz"])
        self.assertEqual(logos.candidates("Booking.com", "AU")[0], "booking.com")
        self.assertEqual(logos.candidates("Amazon SG", "SG"), ["amazon.com.sg", "amazon.sg", "amazon.com"])
        self.assertEqual(logos.candidates("Shopee Official Store", "SG")[0], "shopee.com.sg")
        self.assertEqual(logos.name_label("H&M"), "handm")

    def test_page_must_name_store(self):
        page = ('<html><head><title>Dr. Martens Official NZ Site</title>'
                '<link rel="icon" href="/fav-32.png" sizes="32x32"><link rel="icon" href="/fav-192.png" sizes="192x192">'
                '<link rel="apple-touch-icon" href="https://cdn.example.com/touch.png"></head></html>')
        head = logos.read_head(page)
        self.assertTrue(logos.names_store(head, "drmartens"))
        self.assertFalse(logos.names_store(head, "kathmandu"))
        self.assertEqual(logos.pick_icon(head, "https://www.drmartens.co.nz/"),
                         ["https://cdn.example.com/touch.png", "https://www.drmartens.co.nz/fav-192.png",
                          "https://www.drmartens.co.nz/fav-32.png", "https://www.drmartens.co.nz/favicon.ico"])
        sale = logos.read_head("<title>drmartens.nz is for sale</title>")
        self.assertFalse(logos.names_store(sale, "drmartens"))

    def test_country_site_refusal_stops_search(self):
        class W:
            def __init__(self):
                self.got = []

            def allowed(self, url):
                return True

            def get(self, url, limit):
                self.got.append(url)
                if "bonds.com.au" in url:
                    return 403, url, b"", ""
                return 200, url, b"<title>Bonds trading platform</title>", "text/html"

        w = W()
        self.assertEqual(logos.find_logo(w, "Bonds", "AU")["status"], "none")
        self.assertEqual(w.got, ["https://www.bonds.com.au/"])

    def test_old_com_logos_rechecked(self):
        self.assertTrue(logos.needs_recheck({"file": "bonds.png", "domain": "bonds.com"}))
        self.assertFalse(logos.needs_recheck({"file": "dyson.png", "domain": "www.dyson.co.nz"}))
        self.assertFalse(logos.needs_recheck({"file": "temu.ico", "domain": "www.temu.com", "rule": 2}))
        self.assertTrue(logos.needs_recheck({"status": "none"}))
        self.assertFalse(logos.needs_recheck({"status": "none", "rule": 3}))
        self.assertTrue(logos.needs_recheck({"file": "kathmandu.png", "domain": "www.kathmandu.co.nz", "rule": 2, "px": 16}))
        self.assertFalse(logos.needs_recheck({"file": "dyson.png", "domain": "www.dyson.co.nz", "rule": 2, "px": 180}))
        self.assertFalse(logos.needs_recheck({"status": "removed"}))

    def test_shorter_names_and_bare_domains(self):
        self.assertEqual(logos.candidates("Surfshark VPN", "NZ")[-3:], ["surfshark.co.nz", "surfshark.com", "surfshark.nz"])
        self.assertEqual(logos.candidates("Viator \u2013 A Tripadvisor Company", "NZ"), ["viator.co.nz", "viator.com", "viator.nz"])
        self.assertEqual(logos.candidates("Pelago by Singapore Airlines", "SG")[0], "pelago.com.sg")
        png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (180).to_bytes(4, "big") * 2 + b"0" * 200

        class W:
            def __init__(self):
                self.got = []

            def allowed(self, url):
                return True

            def get(self, url, limit):
                self.got.append(url)
                if url == "https://www.surfshark.com/":
                    return 0, url, b"", ""
                if url == "https://surfshark.com/":
                    return 200, url, b'<title>Surfshark</title><link rel="apple-touch-icon" href="/t.png">', "text/html"
                if url == "https://surfshark.com/t.png":
                    return 200, url, png, "image/png"
                return 0, url, b"", ""

        res = logos.find_logo(W(), "Surfshark VPN", "NZ")
        self.assertEqual((res["status"], res["domain"], res["px"]), ("ok", "surfshark.com", 180))

    def test_listed_domain_tried_first(self):
        class W:
            def allowed(self, url):
                return True

            def get(self, url, limit):
                if url == "https://www.platypusshoes.co.nz/":
                    return 200, url, b'<title>Platypus Shoes NZ</title><link rel="manifest" href="/m.json">', "text/html"
                if url == "https://www.platypusshoes.co.nz/m.json":
                    return 200, url, b'{"icons":[{"src":"/i512.png","sizes":"512x512","purpose":"maskable"},{"src":"/i192.png","sizes":"192x192"}]}', ""
                if url.endswith("/i192.png"):
                    return 200, url, b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (192).to_bytes(4, "big") * 2 + b"0" * 200, ""
                return 404, url, b"", ""

        res = logos.find_logo(W(), "Platypus", "NZ", ["www.platypusshoes.co.nz"])
        self.assertEqual((res["status"], res["px"]), ("ok", 192))
        self.assertIn("platypus", logos.load_domains())

    def test_commons_item_must_be_the_store(self):
        def ent(label, desc, site=None, logo="X logo.svg"):
            claims = {}
            if logo:
                claims["P154"] = [{"mainsnak": {"datavalue": {"value": logo}}}]
            if site:
                claims["P856"] = [{"mainsnak": {"datavalue": {"value": site}}}]
            return {"labels": {"en": {"value": label}}, "descriptions": {"en": {"value": desc}}, "claims": claims}

        labels = {"adidas"}
        self.assertEqual(commons_logos.accepts(ent("Adidas AG", "German sportswear maker", "https://www.adidas.com/"), "Adidas", labels), "website")
        self.assertEqual(commons_logos.accepts(ent("Adidas", "German multinational corporation"), "Adidas", labels), "name")
        self.assertIsNone(commons_logos.accepts(ent("Adidas", "family name"), "Adidas", labels))
        self.assertIsNone(commons_logos.accepts(ent("Adidas", "company", logo=None), "Adidas", labels))
        self.assertEqual(commons_logos.thumb_url("https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1b/A.svg/250px-A.svg.png?utm_source=x"),
                         "https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1b/A.svg/250px-A.svg.png")
        self.assertEqual(commons_logos.thumb_url("https://upload.wikimedia.org/a.png"), "https://upload.wikimedia.org/a.png")
        self.assertEqual(commons_logos.thumb_url("https://thumb.wikimedia.org.evil.example/a.png"), "")
        self.assertEqual(commons_logos.thumb_url("http://upload.wikimedia.org/a.png"), "")
        self.assertTrue(commons_logos.public_domain({"license": "pd", "license_name": "Public domain"}))
        self.assertFalse(commons_logos.public_domain({"license": "cc-by-sa-4.0", "license_name": "CC BY-SA 4.0"}))
        self.assertEqual(commons_logos.search_terms("Viator \u2013 A Tripadvisor Company"), ["Viator"])
        idx = {"a": {"file": "a.png", "px": 180}, "b": {"status": "none"}, "c": {"file": "c.ico", "px": 16}, "d": {"status": "removed"}}
        stores = {k: (k.upper() + "store", "NZ", 1) for k in "abcde"}
        self.assertEqual(commons_logos.wanted(idx, {"e": {}}, stores), ["b", "c"])
        stores["f"] = ("Fstore", "NZ", 3)
        self.assertEqual(commons_logos.wanted(idx, {"e": {}}, stores), ["b", "c", "f"])

    def test_refused_com_reported(self):
        class W:
            def allowed(self, url):
                return True

            def get(self, url, limit):
                return (403 if ".com/" in url else 0), url, b"", ""

        res = logos.find_logo(W(), "GetYourGuide", "NZ")
        self.assertEqual(res["why"], "store site refused")
        self.assertIn("www.getyourguide.com 403", res["tried"])

    def test_image_types(self):
        self.assertEqual(logos.image_ext(b"\x89PNG\r\n\x1a\n" + b"0" * 200), "png")
        self.assertEqual(logos.image_ext(b"\x00\x00\x01\x00" + b"0" * 200), "ico")
        self.assertEqual(logos.image_ext(b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'), "svg")
        self.assertIsNone(logos.image_ext(b"<svg><script>alert(1)</script></svg>"))
        self.assertIsNone(logos.image_ext(b"<html>not an image</html>"))


class ParserTests(unittest.TestCase):
    def test_store_with_tiers(self):
        r = p.parse_store_page(read("kathmandu.html"))
        self.assertEqual(r["name"], "Kathmandu")
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["headline"], {"value": 7.0, "unit": "%", "up_to": False})
        self.assertEqual(r["standard"]["value"], 1.0)
        self.assertEqual(r["upsized"]["value"], 7.0)

    def test_tiered_offer(self):
        # HelloFresh: 100% for new customers capped at $40, 25% for existing customers capped at $20
        r = p.parse_store_page(read("hellofresh.html"))
        self.assertEqual(r["headline"]["value"], 100.0)
        tiers = r["tiers"]
        self.assertEqual([t["label"] for t in tiers], ["New HelloFresh Customers", "Existing HelloFresh Customers"])
        self.assertEqual([t["rate"]["value"] for t in tiers], [100.0, 25.0])
        self.assertEqual([t["standard"]["value"] for t in tiers], [15.0, 5.0])
        self.assertEqual([t["cap_amount"] for t in tiers], [40.0, 20.0])
        # a single-rate table with no cap gives no breakdown
        self.assertNotIn("tiers", p.parse_store_page(read("kathmandu.html")))

    def test_other_stores_upsized_ignored(self):
        page = ("<html><head><title>4S eSIM | 12% Cashback, Promo &amp; Discount Codes</title></head><body>"
                "<p>Standard 12%</p><p>Similar stores</p><p>Upsized 98% Cashback on Adobe</p></body></html>")
        r = p.parse_store_page(page)
        self.assertEqual(r["headline"]["value"], 12.0)
        self.assertNotIn("upsized", r)
        self.assertNotIn("standard", r)

    def test_up_to_and_was(self):
        r = p.parse_store_page(read("agoda.html"))
        self.assertEqual(r["headline"], {"value": 20.0, "unit": "%", "up_to": True})
        self.assertEqual(r["was"], {"value": 5.5, "unit": "%"})

    def test_flat_dollar(self):
        r = p.parse_store_page(read("flat.html"))
        self.assertEqual(r["headline"], {"value": 40.0, "unit": "$", "up_to": False})

    def test_no_rate(self):
        r = p.parse_store_page(read("travel.html"))
        self.assertEqual(r["status"], "no_rate")

    def test_listing_tiles(self):
        page = ('<div><a href="https://www.shopback.co.nz/agoda?content_uid=x"></a><span>Upsized</span>'
                '<p><span>Up to <strong>20</strong>% Cashback</span></p><p><del>5.5%</del></p></div>'
                '<div><a href="https://www.shopback.co.nz/jd-sports?c=1"></a><p><strong>2.5</strong>% Cashback</p></div>'
                '<div><a href="/prime-survey"></a><p>Up to $<strong>10</strong></p></div>'
                '<a href="/disney-plus"><div>Upsized</div><p>Up to $34 Cashback</p><del>$16</del></a>')
        cards = p.parse_store_cards(page, "https://www.shopback.co.nz")
        self.assertEqual(cards["agoda"], {"rate": {"value": 20.0, "unit": "%", "up_to": True}, "upsized": True,
                                          "was": {"value": 5.5, "unit": "%", "up_to": False}})
        self.assertEqual(cards["jd-sports"]["rate"]["value"], 2.5)
        self.assertFalse(cards["jd-sports"]["upsized"])
        self.assertNotIn("prime-survey", cards)
        self.assertEqual(cards["disney-plus"]["was"]["unit"], "$")

    def test_read_listings(self):
        base = "https://www.shopback.co.nz"
        pages = {base + "/upsizes-today": ('<a href="/agoda"></a><span>Upsized</span><p>Up to 20% Cashback</p><del>5.5%</del>'
                                           '<a href="/trip-com"></a><span>Upsized</span><p>Up to 18% Cashback</p><del>6%</del>'),
                 base + "/all-stores": ('<a href="/kathmandu"></a><p>Up to 9% Cashback</p>'
                                        '<a href="/new-shop"></a><p>3% Cashback</p>')}

        class F:
            def get(self, url):
                return (200, pages[url]) if url in pages else (404, "")

        stores = {"agoda": {"current": {"headline": {"value": 20.0, "unit": "%", "up_to": False}}},
                  "trip-com": {"current": {"headline": {"value": 6.0, "unit": "%", "up_to": False}}},
                  "kathmandu": {"current": {"headline": {"value": 4.0, "unit": "%", "up_to": True}}}}
        run = {"new_stores": 0}
        cfg = {"listing_paths": ["/upsizes-today", "/all-stores"], "skip_slugs": [], "skip_slug_patterns": []}
        got = collect.read_listings(cfg, base, F(), lambda u: True, stores, run, collect.now())
        self.assertEqual(got, ["trip-com", "kathmandu", "new-shop"])
        self.assertEqual((run["listed"], run["listed_moved"], run["new_stores"]), (4, 3, 1))
        self.assertEqual(collect.listing_paths({"hot_list_path": "/all-stores"}), ["/all-stores"])

    def test_hot_list(self):
        h = p.parse_hot_list(read("all-stores.html"), "https://www.shopback.co.nz")
        self.assertEqual(set(h), {"agoda", "kathmandu", "hellofresh"})
        self.assertTrue(h["agoda"]["up_to"])

    def test_shopback_au_titles(self):
        r = p.parse_store_page("<html><head><title>Sephora | &lt; 4% Cashback, Discount Codes &amp; Vouchers</title></head><body></body></html>")
        self.assertEqual((r["name"], r["headline"]["value"]), ("Sephora", 4.0))
        r = p.parse_store_page("<html><head><title>Nike | Temporarily unavailable</title></head><body></body></html>")
        self.assertEqual(r["status"], "no_rate")

    def test_shopback_pay_only(self):
        r = p.parse_store_page("<html><head><title>100percentpure | Up to $10 with ShopBack Pay Cashback, Promo &amp; Discount Codes</title></head><body></body></html>")
        self.assertEqual(r["status"], "pay_only")
        self.assertIsNone(r["headline"])

    def test_robots_longest_match(self):
        r = robots.Robots(read("robots.txt"), "TydemarkBot/1.0")
        self.assertTrue(r.can_fetch("https://www.shopback.co.nz/kathmandu"))
        self.assertFalse(r.can_fetch("https://www.shopback.co.nz/deals/abc"))
        self.assertFalse(r.can_fetch("https://www.shopback.co.nz/mystery"))
        self.assertEqual(r.crawl_delay, 30)

    def test_kiwiwallet_list(self):
        r = kw.parse_all_retailers((KW / "all-retailers.html").read_text(encoding="utf-8"), "https://www.kiwiwallet.co.nz")
        self.assertEqual(len(r), 5)
        self.assertEqual(r["1password"]["headline"], {"value": 20.0, "unit": "%", "up_to": False})
        self.assertEqual(r["kathmandu"]["name"], "Kathmandu")
        self.assertTrue(r["de-longhi"]["headline"]["up_to"])
        self.assertEqual(r["hellofresh"]["headline"]["unit"], "$")
        self.assertNotIn("about", r)

    def test_sitemap(self):
        s = p.parse_sitemap(read("sitemap.xml"), "https://www.shopback.co.nz")
        self.assertIn("kathmandu", s)
        self.assertEqual(len(s), 7)


class FakeSite(http.server.SimpleHTTPRequestHandler):
    pages = {}

    def do_GET(self):
        path = self.path.split("?")[0]
        body = self.pages.get(path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        ctype = "text/plain" if path.endswith(".txt") else "application/xml" if path.endswith(".xml") else "text/html"
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *a):
        pass


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        FakeSite.pages = {
            "/robots.txt": read("robots.txt"),
            "/sitemap.xml": read("sitemap.xml").replace("https://www.shopback.co.nz", "BASE"),
            "/all-stores": read("all-stores.html").replace("https://www.shopback.co.nz", "BASE"),
            "/kathmandu": read("kathmandu.html"),
            "/agoda": read("agoda.html"),
            "/hellofresh": read("flat.html"),
            "/mystery": read("kathmandu.html"),
            "/Retailer/GetAll": (KW / "all-retailers.html").read_text(encoding="utf-8").replace("https://www.kiwiwallet.co.nz", "BASE"),
        }
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeSite)
        base = f"http://127.0.0.1:{self.srv.server_port}"
        for k, v in FakeSite.pages.items():
            FakeSite.pages[k] = v.replace("BASE", base)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        cfg = json.loads((ROOT / "config.json").read_text())
        cfg["sites"]["kiwiwallet-nz"]["min_expected_stores"] = 3
        cfg["sites"]["kiwiwallet-nz"]["publish"] = True
        self.cfg_path = self.tmp / "config.json"
        self.cfg_path.write_text(json.dumps(cfg))
        self.env = dict(os.environ, TRACKER_BASE_URL_OVERRIDE=base, TRACKER_MIN_DELAY_OVERRIDE="0",
                        TRACKER_INTERVAL_HOURS_OVERRIDE="0")

    def tearDown(self):
        self.srv.shutdown()
        shutil.rmtree(self.tmp)

    def collect(self, site="shopback-nz"):
        return subprocess.run(
            [sys.executable, str(ROOT / "collector" / "collect.py"), "--site", site,
             "--config", str(self.cfg_path), "--data", str(self.tmp / "data")],
            env=self.env, capture_output=True, text=True)

    def test_collect_then_change_then_build(self):
        # crawl delay from robots is 30s; the override only lowers our floor, so patch robots
        FakeSite.pages["/robots.txt"] = FakeSite.pages["/robots.txt"].replace("Crawl-delay: 30", "")
        r = self.collect()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        stores = json.loads((self.tmp / "data/shopback-nz/stores.json").read_text())
        self.assertNotIn("travel", stores)
        self.assertNotIn("prime-survey", stores)
        self.assertEqual(stores["kathmandu"]["current"]["headline"]["value"], 7.0)
        self.assertEqual(stores["mystery"]["last_status"], "disallowed")  # robots.txt respected
        self.assertEqual(stores["old-store"]["last_status"], "gone")

        # rate drops at Kathmandu: history should gain a second entry
        FakeSite.pages["/kathmandu"] = FakeSite.pages["/kathmandu"].replace("7%", "3%")
        FakeSite.pages["/hellofresh"] = read("hellofresh.html")
        r = self.collect()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        hist = json.loads((self.tmp / "data/shopback-nz/history/kathmandu.json").read_text())
        self.assertEqual([h["headline"]["value"] for h in hist], [7.0, 3.0])
        stores = json.loads((self.tmp / "data/shopback-nz/stores.json").read_text())
        self.assertEqual(stores["kathmandu"]["best"]["value"], 7.0)

        # Kiwiwallet: one list page, one request
        r = self.collect("kiwiwallet-nz")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        kws = json.loads((self.tmp / "data/kiwiwallet-nz/stores.json").read_text())
        self.assertEqual(kws["kathmandu"]["current"]["headline"]["value"], 0.5)
        r = self.collect("kiwiwallet-nz")  # second run within 20 hours does nothing
        self.assertIn("nothing to do", r.stdout)

        out = self.tmp / "site"
        b = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--config", str(self.cfg_path),
                            "--data", str(self.tmp / "data"), "--out", str(out)], capture_output=True, text=True)
        self.assertEqual(b.returncode, 0, b.stdout + b.stderr)
        self.assertTrue((out / "index.html").exists())
        page = (out / "shopback-nz" / "store" / "kathmandu.html").read_text()
        self.assertIn("Kathmandu", page)
        self.assertIn("<svg", page)
        self.assertIn("kiwiwallet-nz/store/kathmandu.html", page)  # same store on the other NZ site
        self.assertIn("Tydemark", (out / "index.html").read_text())
        self.assertTrue((out / "kiwiwallet-nz" / "index.html").exists())
        self.assertNotIn("—", (out / "index.html").read_text())  # no em dashes in copy
        for f in ("free.html", "weekly.html", "weekly.xml", "weekly.txt"):
            self.assertTrue((out / f).exists(), f)
            self.assertNotIn("—", (out / f).read_text())
        self.assertIn("<rss", (out / "weekly.xml").read_text())
        # new pages: biggest movers, categories, a feed per store
        for f in ("movers.html", "categories.html", "category/fashion.html", "shopback-nz/store/kathmandu.xml"):
            self.assertTrue((out / f).exists(), f)
            self.assertNotIn("—", (out / f).read_text())
        movers = (out / "movers.html").read_text()
        self.assertIn("Kathmandu", movers.split("Biggest drops")[1])
        self.assertIn('href="movers.html" aria-current="page"', movers)
        self.assertIn("All recent changes", movers)
        home = (out / "index.html").read_text()
        self.assertIn("Kathmandu", home.split("Latest rate changes")[1].split("</table>")[0])
        self.assertIn('class="cat-tile" href="category/fashion.html"', home)
        self.assertIn('class="cat-tile" href="category/fashion.html"', (out / "categories.html").read_text())
        self.assertIn("No store has raised its rate", movers)
        self.assertIn("Kathmandu", (out / "category/fashion.html").read_text())
        feed = (out / "shopback-nz/store/kathmandu.xml").read_text()
        self.assertIn("<rss", feed)
        self.assertIn("7%", feed)
        self.assertIn("3%", feed)
        self.assertIn("kathmandu.xml", page)  # store page links its feed
        self.assertIn("category/fashion.html", page)
        # region selector on every page; rows and cards tagged with their country
        home = (out / "index.html").read_text()
        self.assertIn('<select id="region">', home)
        self.assertIn('<option value="ALL">All regions</option>', home)
        self.assertIn('class="site-card" href="kiwiwallet-nz/index.html" data-region="NZ"', home)
        self.assertIn('<select id="region">', page)
        self.assertIn('data-region="NZ"', movers)
        # an offer with two customer groups: labelled and capped on the free list, both rates shown
        free = (out / "free.html").read_text()
        self.assertIn("100% up to $40", free)
        self.assertIn("New customers only.", free)
        self.assertIn("Cashback is capped at $40 per item, so spending above $40 is not paid back.", free)
        self.assertIn("Existing customers get 25%, capped at $20 per item.", free)
        hf = (out / "shopback-nz/store/hellofresh.html").read_text()
        self.assertIn("Rate breakdown", hf)
        self.assertIn("Free for new customers up to $40", hf)
        self.assertIn("New customers 100%, existing customers 25%", (out / "shopback-nz/index.html").read_text())
        # a condition saved cut short is left out; list items show under their lead-in
        stores_path = self.tmp / "data/shopback-nz/stores.json"
        st = json.loads(stores_path.read_text())
        st["kathmandu"]["terms"] = [{"lead": "You won't get Cashback on:", "text": "Did not register as a first time new user."},
                                    "Avoid repeat registration on other new user promotions (e.g."]
        stores_path.write_text(json.dumps(st))
        b = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--config", str(self.cfg_path),
                            "--data", str(self.tmp / "data"), "--out", str(out)], capture_output=True, text=True)
        self.assertEqual(b.returncode, 0, b.stdout + b.stderr)
        km = (out / "shopback-nz/store/kathmandu.html").read_text()
        self.assertIn("ShopBack pays no cashback if any of these apply:", km)
        self.assertIn("Did not register as a first time new user.", km)
        self.assertNotIn("(e.g.<", km)

    def test_refusal_holds_site_without_failing(self):
        handler_get = FakeSite.do_GET

        def refuse(self):
            self.send_response(429)
            self.send_header("Retry-After", "7200")
            self.end_headers()
        FakeSite.do_GET = refuse
        try:
            r = self.collect()
        finally:
            FakeSite.do_GET = handler_get
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)  # a refusal no longer fails the job
        meta = json.loads((self.tmp / "data/shopback-nz/meta.json").read_text())
        self.assertEqual(meta["last_run"]["result"], "blocked")
        self.assertEqual(meta["refusals_in_a_row"], 1)
        hold = build.parse_iso(meta["hold_until"]) - build.parse_iso(meta["last_run"]["started"])
        self.assertGreaterEqual(hold.total_seconds(), 7190)  # Retry-After of two hours respected
        r = self.collect()  # next run stays away while on hold
        self.assertIn("On hold", r.stdout)

        # a day with no good run raises the alert, naming the site
        import health
        meta["last_ok"] = None
        meta["collecting_since"] = "2026-01-01T00:00:00Z"
        (self.tmp / "data/shopback-nz/meta.json").write_text(json.dumps(meta))
        cfg = json.loads(self.cfg_path.read_text())
        problems = health.site_problems(cfg, self.tmp / "data", build.parse_iso("2026-12-19T00:00:00Z"), 24)
        self.assertEqual([p["site"] for p in problems], ["ShopBack New Zealand"])
        text = health.alert_text(problems)
        self.assertIn("@tydemark", text)
        self.assertIn("refused requests", text)
        self.assertNotIn("\u2014", text)


class PacingTests(unittest.TestCase):
    def setUp(self):
        self.t = build.parse_iso("2026-12-19T12:00:00Z")
        os.environ.pop("TRACKER_INTERVAL_HOURS_OVERRIDE", None)

    def test_quiet_store_checked_daily(self):
        quiet = {"changes": 0, "current_since": "2026-12-10T00:00:00Z", "last_checked": "2026-12-19T00:00:00Z"}
        self.assertFalse(collect.is_due(quiet, self.t))  # 12 hours ago
        quiet["last_checked"] = "2026-12-18T11:00:00Z"
        self.assertTrue(collect.is_due(quiet, self.t))

    def test_store_with_conditions_rechecked_once(self):
        store = {"last_checked": "2026-12-19T11:00:00Z", "changes": 0, "current_since": "2026-12-10T00:00:00Z",
                 "terms": ["Capped at $40 per item", "Capped at $20 per item"]}
        self.assertTrue(collect.is_due(store, self.t))  # checked an hour ago, but before breakdowns were read
        store["details_read"] = True
        self.assertFalse(collect.is_due(store, self.t))

    def test_busy_store_checked_every_few_hours(self):
        busy = {"changes": 2, "current_since": "2026-12-17T00:00:00Z", "last_checked": "2026-12-19T05:00:00Z"}
        self.assertTrue(collect.is_due(busy, self.t))  # 7 hours ago
        self.assertTrue(collect.is_due({"first_seen": "2026-12-19T11:00:00Z"}, self.t))  # never checked

    def test_hold_grows_and_respects_retry_after(self):
        self.assertEqual(collect.hold_for({"refusals_in_a_row": 1}, None).total_seconds(), 3600)
        self.assertEqual(collect.hold_for({"refusals_in_a_row": 3}, None).total_seconds(), 4 * 3600)
        self.assertEqual(collect.hold_for({"refusals_in_a_row": 9}, None).total_seconds(), 12 * 3600)
        self.assertEqual(collect.hold_for({"refusals_in_a_row": 1}, 18000).total_seconds(), 18000)
        self.assertEqual(collect.retry_after_seconds("120"), 120)
        self.assertIsNone(collect.retry_after_seconds("soon"))

if __name__ == "__main__":
    unittest.main()
