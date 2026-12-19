# Cashback rate history: wider scope and new name, plan v2

Researched 19 December 2026. Replaces the scope and name sections of plan_v1. Nothing has been registered, bought, published or sent.

## Decisions

- **Name chosen (19 Dec 2026):** Tydemark, Daan's pick. tydemark.com and tydemark.app look unregistered. tydemark.co.nz still needs checking at dnc.org.nz.
- **First set built:** ShopBack NZ, ShopBack AU, ShopBack SG and Kiwiwallet NZ.

## Recommendation (before the name was chosen)

- **Name:** Crestback. A crest is the highest point of a wave, which is what the site shows for every store's cashback rate. crestback.com and crestback.app both look unregistered.
- **First set to track:** ShopBack in New Zealand, Australia and Singapore, plus Kiwiwallet in New Zealand. Same code for every ShopBack market, so more ShopBack countries can follow with a config line each.
- **Main market:** Australia. ShopBack AU has about 2.5 million members, Cashrewards closed in September 2025, and no Australian tool keeps rate history.
- **Later, with permission:** TopCashback, Rakuten and Quidco pay the best referral bonuses, but their terms ban crawling. Ask them first, ideally through their publisher programmes.

## Portals checked

| Portal | Markets | Rate readable from public HTML | Terms on automated reading | Referral bonus | Verdict |
|---|---|---|---|---|---|
| ShopBack | NZ, AU, SG and 10 more | Yes, page title | Personal-use licence; no scraping clause. robots.txt allows crawling with a 30 second gap | NZ "Get $20 Give $10"; SG S$5; AU not published | Track now |
| Kiwiwallet | NZ | Yes, all ~450 stores on one page (/Retailer/GetAll) | "Personal and non-commercial use only"; no copying without consent. robots.txt allows everything | NZ$5 | Track now, one request a day; ask before publishing |
| BeFrugal | US | Yes, page title | Personal use only; commercial reproduction needs consent; no scraping clause | US$15 | Possible later; US is crowded |
| TopCashback | UK, US, AU | Yes, meta description | Bans "pages being spidered" and automatic scripts | UK £20 to £25; US $10; AU about $20 | Ask first |
| Rakuten | US, CA, UK | US and CA yes, on some pages | Bans bots, scraping, crawling and spidering by name | US $50, unlimited | Ask first |
| Quidco | UK | Yes, page title | Bans scraping and text and data mining by name | £20 to £25 | Ask first |
| Cashrewards | AU | n/a | n/a | n/a | Closed 8 Sep 2025 |


## Where the gap is

| Market | Existing tools | Gap |
|---|---|---|
| US | Cashback Monitor (best-rate history, 15 months, alerts, old design, roughly 0.9 to 1.2 million visits a month on Semrush estimates), Evreward, Cashbackholic, Savewise | Small. Only a modern design and full per-portal history are missing |
| UK | Scrimpr (11 portals, nightly, per-shop history since June 2026) | Closing |
| Canada | None found | Wide open, but Rakuten.ca bans scraping |
| Australia | Rewardist (comparison, no history), RewardRadar (extension), OzBargain posts | History and alerts are missing |
| NZ and Singapore | None | Few portals, but "is today's rate good?" still has no answer |

## What widening does to the build

- **Code:** the collector already reads ShopBack pages. ShopBack AU and SG need a config entry each. Kiwiwallet needs a small new reader for its all-stores page. Store pages gain a "same store on other portals" block where a store appears on more than one.
- **Crawl budget:** ShopBack asks for 30 seconds between pages, which allows about 2,880 pages a day per country. NZ (about 450 stores) is checked daily. AU has thousands of stores, so each AU store is checked every one to two days, with stores on the all-stores page and recent movers checked first.
- **GitHub Actions:** one job per portal and country, running in parallel each hour. Minutes stay free because the repository is public. Each job stays far under the 6 hour job limit, and 4 jobs sit well inside the 20 that can run at once.
- **Risk:** GitHub's terms for Actions expect jobs to relate to the repository's project. Collecting the data that the repository publishes fits that, and many public projects do it, but it is GitHub's call. If GitHub objected, the same code runs on a small paid server.

## Earnings estimate by Christmas 2027

| Case | NZ only (v1) | NZ, AU and SG |
|---|---|---|
| Low | about NZ$300 | about NZ$500 |
| Central | about NZ$1,000 | about NZ$2,500 |
| High | about NZ$3,000 | about NZ$8,000 |

The rise comes mostly from Australia's larger ShopBack base. ShopBack AU doesn't publish its referral amount; third-party guides put the new-member bonus at $10 to $30. Search traffic takes 3 to 6 months to build. Even the high case would leave most of the NZ$10k goal to Parking Fine Fighter. The stronger long-term play is permission from TopCashback, Rakuten or Quidco, whose bonuses are 2 to 5 times larger, and Canada, where no tool exists.

## Name shortlist

| Name | Meaning | .com | Alternative |
|---|---|---|---|
| **Crestback** | The crest is the peak of a wave: the best rate a store has reached | Looks unregistered | crestback.app looks unregistered |
| Backvane | A weather vane shows which way rates are moving | Looks unregistered | backvane.app looks unregistered |
| Backlark | Short and playful; a lark rises early | Looks unregistered | Not checked |
| Rebatelog | Plain and descriptive: a log of rebates | Looks unregistered | rebatelog.app looks unregistered |
| Tydemark (your suggestion) | Same meaning as Tidemark | Looks unregistered | tydemark.app looks unregistered; tydemark.co.nz not checked (the .nz lookup page needs a human check) |

Tydemark keeps the meaning, but anyone who hears the name will type tidemark.com, which another owner has held since 1996. Search results for the word are also crowded by existing Tidemark businesses, including Tidemark Systems (business analytics software, US trademark) and Tidemark Footwear (US trademark application filed June 2026). Those are different fields, so a legal clash is unlikely, but the confusion costs visits. Crestback has neither problem.

How I checked: I looked each name up on the official registry lookup services (RDAP) on 19 December 2026. That's Verisign for .com and Google Registry for .app. A registered name returns its record. An unregistered name returns an error, which I confirmed with a made-up name. A web search found no business using any of the four names. A lookup doesn't reserve anything, so the registrar's own search at checkout is the final word. Trademarks are not checked.

Names already taken on .com: tidemark, cashtrail, peakback, boostlog, ratepeak, cashcurve, backpeak, cashbacklog, ratecrest, backchart, backtide, kickchart, rebatory, rateowl, tallyback, backcrest, cashowl, cashcrest, kickcrest, rateapex, backtally, rebatery, spikewatch, crestrate, ratevane, cashvane, backrise, riseback, rebato, ratelark, cashlark, crestly.

## Research notes and sources

- ShopBack robots.txt (NZ, AU, SG): crawling allowed, Crawl-delay 30. Terms: https://support.shopback.com/hc/en-us/articles/33321351340307-Terms-of-use
- ShopBack SG referral: https://support.shopback.sg/hc/en-gb/articles/360025957033-Refer-a-friend-for-bonus-Cashback
- Kiwiwallet terms: https://www.kiwiwallet.co.nz/TermsAndConditions. Referral: https://www.kiwiwallet.co.nz/ReferaFriend
- TopCashback terms: https://www.topcashback.co.uk/terms/, https://www.topcashback.com.au/terms/, https://www.topcashback.com/terms/. UK referral: https://www.topcashback.co.uk/referrals/terms/
- Rakuten US terms: https://www.rakuten.com/help/article/terms-conditions. Referral: https://www.rakuten.com/referral/default.htm. Canada terms: https://www.rakuten.ca/help/terms-conditions-popup
- Quidco terms: https://www.quidco.com/terms-and-conditions
- BeFrugal terms: https://www.befrugal.com/help/termsandconditions/. Referral: https://www.befrugal.com/refer-a-friend/
- Cashrewards closure: https://dynamicbusiness.com/topics/news/cashrewards-pulls-the-plug-what-two-million-members-need-to-know-now.html
- Cashback Monitor: https://upgradedpoints.com/travel/cashback-monitor-review/, https://www.semrush.com/website/cashbackmonitor.com/overview/
- Scrimpr: https://scrimpr.co.uk/cashback-comparison/
- Rewardist: https://reward.ist and https://www.ozbargain.com.au/node/900073
- ShopBack AU members (third party): https://thechampagnemile.com.au/deals/guides/cashback-sites-australia/
- TopCashback UK members: https://www.topcashback.co.uk/guides/topcashback-21st-birthday/
- Rakuten Canada members: https://rakuten.ca/static/about-rakuten
