# Tidemark plan v1

Working name: Tidemark (the mark the highest tide leaves, the best rate a store has reached). Alternatives: Peakback, Highwater. The name lives in `config.json`, so changing it later takes one edit. Check trademark and domain availability before you settle on one.

Written 15 December 2026.

## 1. What it tracks first

ShopBack NZ, every store, once a day.

- About 447 pages are listed in ShopBack NZ's sitemap. Most are store pages at `shopback.co.nz/{store}`.
- Each store page title carries the headline rate, for example "Kathmandu | 7% Cashback, Promo & Discount Codes". The page body also shows the standard and upsized tiers (Kathmandu: standard 1%, upsized 7%).
- We store a change log per store: a new entry only when the rate changes, plus the last date each rate was seen. From that the site works out the usual rate, the best rate and whether today's rate beats them.

Kiwiwallet is the next source. Its robots.txt allows everything and its sitemap lists about 499 store pages, but the store rate does not appear in the page HTML, so it needs a different reader. Planned for phase 2.

## 2. Is collecting allowed

| Check | What it says | What we do |
|---|---|---|
| ShopBack NZ robots.txt | Allows `/` for all crawlers. Blocks account, payment, API and `/deals/` paths. Asks for a 30 second gap between requests. | The collector reads robots.txt on every run, skips anything it blocks and waits at least 30 seconds between requests. |
| ShopBack terms of use (global version, support.shopback.com) | Gives a licence for personal use and reserves all other rights. No clause found that names scraping or crawling. Bans bidding on "ShopBack" keywords and using ShopBack marks in ads without written consent. | No logos, no ads that name ShopBack, a clear "not affiliated" line on every page. We only record rates, which are facts, not ShopBack's text or images. |
| NZ-specific ShopBack terms | Not found online. | Open risk. See below. |
| Referral programme rules (ShopBack help centre, April 2026) | Bans disguising a referral link as a generic link inside web pages, keyword bidding to pages with referral links, and posting referral links on merchants' pages. | Every referral link is labelled as a referral link, marked `rel="sponsored"`, and the About page explains it. No paid search. |

Collecting public rates at the pace robots.txt asks for is low risk, but the terms' "personal use" licence means ShopBack could object to a commercial site. If they did, the likely outcome is a request to stop or a block, not a claim for money. The safest step, when you are ready, is to tell ShopBack NZ's partnerships team what the site does and ask them to confirm they are happy with it. That is your call; I haven't contacted anyone.

Another real risk: ShopBack's bot protection may refuse requests from GitHub's servers. The first manual run will show this within minutes. If it happens, the fallback is a small always-on device at home or a paid host, which I'd plan with you then.

## 3. Hosting and cost

- Code and data: a public GitHub repository. Free. Public is needed because the collector runs about 260 minutes a day, which is free for public repositories and well past the 2,000 free minutes a month for private ones. The data will be visible to anyone, which is acceptable for public rate history.
- Schedule: GitHub Actions, every hour, about 20 stores per run. Every store is checked once a day. No computer of yours needs to be on.
- Site: GitHub Pages, free, at `yourname.github.io/tidemark` until you buy a domain. A domain is optional.
- Alerts: GitHub emails you when a run fails. A run fails when ShopBack refuses requests, or when most pages come back without a readable rate (a sign the page layout changed and the reader needs a fix).
- Running cost: NZ$0 a month. Upkeep: a fix when ShopBack changes its page layout, which I can do in minutes from a failure email.

## 4. How it earns, with honest numbers

Market size: Semrush estimates shopback.co.nz had about 62,000 visits in November 2026, with about 9,100 from organic search. These are third-party estimates.

| Source | How | Realistic value |
|---|---|---|
| ShopBack NZ referral bonus | Labelled "join with our referral link" boxes. The NZ refer-a-friend page currently reads "Get $20 Give $10" (check the amount in your own account). Paid once your referral's cashback is confirmed. | Main earner |
| Rate alerts (phase 2) | Free email when a saved store goes above its usual rate. Brings people back, and each email can carry the referral box. | Multiplies referrals |
| Display ads | Low NZ traffic means very small amounts. | Under NZ$10 a month for the first year. Not worth the clutter early on. |
| Data | Rate history sold to retailers or researchers. | Possible later, once there is a year or more of history. |

Estimate for income by Christmas 2027 (NZ only):

| Case | Visits a month by late 2027 | Qualifying referrals a month | Total by Christmas 2027 |
|---|---|---|---|
| Low | 500 | 1 to 2 | about NZ$300 |
| Central | 2,000 | 5 to 8 | about NZ$1,000 |
| High | 6,000 | 20+ | about NZ$3,000 |

Assumptions: search traffic builds slowly over the first 3 to 6 months, many visitors already have a ShopBack account, and about 40% of sign-ups earn enough cashback for the bonus to be paid.

What this means for the NZ$10k goal: this tracker will not carry half of it in 2027. Parking Fine Fighter would need to bring in most of the NZ$10k. The tracker's value is the history it builds from today, which no one else is keeping for NZ, and the option to add Australia and other ShopBack regions using the same code.

## 5. Roadmap

1. Now: ShopBack NZ collection running daily. Site ready but not published.
2. After about 4 weeks of data: publish the site, add the referral link, submit the sitemap to Google Search Console.
3. Phase 2: Kiwiwallet reader, rate alerts by email, "best site for this store today" comparison.
4. Phase 3: ShopBack Australia and other regions, if NZ traffic shows the idea works. In Australia, OzBargain already tracks cashback history, so the angle there would be design and alerts.

## Sources

- ShopBack NZ robots.txt and sitemap.xml, read 15 Dec 2026
- ShopBack NZ Kathmandu and all-stores pages, read 15 Dec 2026
- ShopBack terms of use: https://support.shopback.com/hc/en-us/articles/33321351340307-Terms-of-use
- ShopBack refer-a-friend rules: https://support.shopback.com.au/hc/en-gb/articles/360039659593-Refer-a-friend-and-earn-rewards
- ShopBack NZ refer-a-friend page: https://www.shopback.co.nz/raf-content-system
- Kiwiwallet robots.txt and sitemap.xml, read 15 Dec 2026
- Semrush traffic estimate: https://www.semrush.com/website/shopback.co.nz/overview/
- OzBargain cashback history thread: https://ozbargain.com.au/node/862305
