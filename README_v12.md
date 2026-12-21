# Tydemark v12

Tydemark records cashback rates and turns them into a rate history site. The code lives in the GitHub repository `tydemark/tydemark.github.io` (account: tydemark), which runs collection every hour on free GitHub Actions.

## What's running

| Site | Checked |
|---|---|
| ShopBack New Zealand | Every store, 40 an hour |
| ShopBack Australia | Every store, in hourly batches (ShopBack asks for 30 seconds between pages) |
| ShopBack Singapore | Every store, in hourly batches. Stores that only offer ShopBack Pay in-store deals are set aside for 30 days |
| Kiwiwallet New Zealand | Every store, once a day, from one page |
| ShopBack Malaysia, Indonesia, Philippines, Thailand, Taiwan, Hong Kong, South Korea | Every store, 40 an hour, 30 seconds between pages. Most stores are read about once a day |
| ShopBack United States, Germany | Every store, 45 an hour. About 2,300 US stores (each read about every 2 to 3 days) and 1,400 German stores (about every day and a half) |
| Mr. Rebates (United States) | Every store, every 6 hours, from its store list (one page per letter, about 27 pages, 30 seconds apart) |
| Sunshine Rewards (United States) | Every store page in its sitemap, 30 an hour. Stores it says it cannot pay cashback on (such as Walmart) are set aside after three checks |
| Refunder (Sweden) | Every store, once a day, from its one store list page |

Added in version 12. Before each site was added its robots.txt and terms were read again: ShopBack's nine markets ask for 30 seconds between pages and allow store pages; Mr. Rebates' terms only bar earning rebates by automated means and running several accounts; Sunshine Rewards' terms say nothing about reading its pages; Refunder's robots.txt allows everything except its click, search and API paths and its terms only bar passing yourself off as Refunder. None of the four needs permission to be read. No referral links were added.

Fanli was looked at and left out. Its store pages are marked noindex, it has no store list or sitemap, and most of its store pages show no rate yet ("rebate information not yet provided").

ShopBack's markets write rates in their own languages and currencies (< 18% 現金回贈, 최대 2만 9천원 캐시백, Bis zu 10% Cashback, Cashback s/d 1,4%). `parse_shopback.py` reads these, including Korean 만/천 amounts, decimal commas and thousands dots. Some ShopBack Germany pages have no rate in their title, so the line under the store's name is read instead.

## The design

The site uses the Tideline look, version 5: navy and sea green, Space Grotesk headings, Inter text with even-width figures, and a wave logo. Version 5 adds a sticky header that marks the page you are on, a line icon for every category (`site/icons.py`), initials badges for stores, a stats strip, side-by-side lists of the highest rates and the latest rate changes, designed empty states and a full footer. Numbers on the home page and category pages follow the region selector. The look lives in `site/build.py`, `site/icons.py` and `site/static/style.css`.

## Store logos

`collector/logos.py` runs as its own job each hour and looks up about 150 stores a run. For each store it guesses the store's own domain from its name and the cashback site's country (drmartens.co.nz, then drmartens.com), keeps the guess only when that home page's title names the store and is not a domain sale page, and saves the icon the home page declares: the Apple touch icon first, then the largest icon, then /favicon.ico. Every domain's robots.txt is honoured. If the store's country domain (such as bonds.com.au) exists but refuses the request or is closed to robots, the lookup stops there instead of trying a .com of the same name, which may belong to another business. Logos found before this rule on a domain outside the store's country are looked up again first, and a logo is dropped if the store's country site now refuses the lookup. No store logo is taken from ShopBack or Kiwiwallet. Logos are saved in `data/logos/` with `index.json`, looked up again after 30 days, and copied into the site at build time. Stores with no logo keep their lettermark.

Since version 11 a lookup also tries a store's name without its last word (Surfshark VPN, surfshark.com), drops text after a dash, colon or "by" (Pelago by Singapore Airlines), tries the bare domain when the www address does not answer, reads icons of 96 pixels or more from the site's web app manifest, and tries the hand-checked addresses in `collector/logo_domains.json` first for stores whose name differs from their address (Platypus, platypusshoes.co.nz). Each lookup records why it found nothing (`why`) and what each address answered (`tried`), so a store whose site refuses automated requests shows as "store site refused". Logos under 32 pixels wide are not shown, because they blur at badge size; the store keeps its lettermark until a larger icon is found. Stores with no logo and small logos are looked up again first. To add an address, put the store's key (its name in lower-case letters and digits) and the address in `logo_domains.json`; it is still checked against robots.txt and for domain sale pages.

Where a store's own site gave no usable logo, `collector/commons_logos.py` can fill the gap from Wikimedia Commons. It is run by hand, not each hour, and the files it finds are saved with the site in `data/logos/commons/` and listed in `data/logos/commons.json`, so the site never loads anything from Wikimedia. It looks the store up on Wikidata and keeps a logo only when the item's official website matches the store's name, or its label is the store's name and its description says it is a company or brand. Only public domain files are kept (simple wordmarks are usually public domain on Commons, though still trademarks). Each entry records the Commons file, its licence and its Commons page. These logos are shown in place of a site icon and the hourly lookup skips those stores. To remove one, delete its entry and file, or set the store's `status` to `removed` in `index.json`. The footer says that names and logos belong to their owners and how to ask for a logo to be removed. The first full run on 21 December 2026 saved 88 logos.

## Cashback site icons

`collector/platform_logos.py`, run by hand, saves the site icon from each cashback site's own home page (ShopBack, Kiwiwallet) into `data/logos/platforms/`, listed in `data/logos/platforms.json`. The icon is shown only at label size beside the site's name: in the small site line under a store, in the Cashback site column, on the cashback site cards and beside the site name on a store's other-sites cards. It is never used as a heading or in the site's own logo. The footer says Tydemark is not affiliated with these sites and that store and cashback site names and logos belong to their owners. To stop showing one, delete its entry and file.

## Rate caps

Where a cashback site lists a cap on the most cashback paid, the cap is shown under the rate everywhere the current rate appears: each site's store list, category pages, Highest rates today, Paying more than usual, Latest rate changes and Movers (for the latest change), Top this week, the home page feature card, the Free after cashback list and a line on the store page. The cap comes from the rate table when it gives one (only the rows paying today's rate count), otherwise from a condition that is only a cap, such as "Capped at $33.33 per order". Where several caps are listed it shows the range. In Highest rates today, stores on the same rate are listed uncapped first, then by the higher cap. Kiwiwallet's store list gives no caps, so Kiwiwallet rates show none.

## Deal features

| Page | What it shows |
|---|---|
| `free.html` | Stores paying 100% or more right now, highest first, with the offer conditions read from each ShopBack store page (who qualifies, stated caps). Kiwiwallet gives no conditions, so those rows point people to Kiwiwallet's terms. |
| Store pages and lists | A "Free after cashback" badge at 100% or more, and a "Best on record" badge when today's rate beats every earlier rate for that store. After four weeks of history, a store page notes the weekday it usually goes above its usual rate, once that has happened at least three times and one weekday accounts for 60% or more. |
| `weekly.html` | The highest rate each store reached this week and last week, top 15 each. Weeks run Monday to Sunday, New Zealand time. |
| `weekly.xml` | The same list as an RSS feed, one item per week for the last four weeks. |
| `movers.html` | The largest rate increases and drops in the last 24 hours, top 15 each, ranked by relative change, with the old and new rate and the time of the change. |
| `categories.html`, `category/{name}.html` | Stores grouped by the category ShopBack shows above each store's name. Kiwiwallet stores take the category of the same store on ShopBack. Categories fill in as each store is rechecked, so the first day or two is sparse. |
| `{site}/store/{store}.xml` | An RSS feed for each store with its last 20 rate changes, linked from the store page. Readers can follow one store. |
| `weekly.txt` | The latest full week's top 10 as plain text, ready to paste into a post. Before the first full week ends it holds this week so far. Nothing is posted anywhere automatically. |

## Offers with more than one rate

Some ShopBack offers pay different rates to different customers, for example HelloFresh at 100% for new customers capped at $40 and 25% for existing customers capped at $20. The collector reads each row of the store's rate table, with its standard rate and cap, and keeps them as `tiers` in the store's current rate and history. A change to any row's rate or cap counts as a rate change. Where the table has a Standard column and an unlabelled members' column (ShopBack Plus, as at FairPrice Online SG), the standard rate is today's rate and the members' rate is ignored.

- **Store page:** a Rate breakdown table lists each group with its rate, standard rate and cap.
- **Store lists and category pages:** a short line under today's rate, such as "New customers 100%, existing customers 25%".
- **Free after cashback:** the badge names who qualifies and the cap ("Free for new customers up to $40"), and the conditions say how much of an order is paid back.

Every store with saved conditions is checked again at the next run, so breakdowns such as HelloFresh's appear within a few hours; other stores pick it up at their next regular check.

## Offer conditions

Conditions shown on store pages and the free list come from the store's ShopBack page. Each bullet point is kept whole, with the sentence that introduces its list, so an item such as "Did not register through ShopBack as a first time new user" appears under "ShopBack pays no cashback if any of these apply:". Text is never split at abbreviations such as "e.g.", and a condition that would be cut short is left out. Up to five conditions are shown per store.

Only the terms area of the page is read. Store guides, FAQs and deal round-ups further down the page are editorial and are left out, and inside the rate table only cap lines count, because the table's labels already appear as the rate breakdown. Lines saved earlier from those parts are hidden at build time and replaced at each store's next check.

## Region

Every page has a region menu in the header with each tracked country (New Zealand, Australia, Singapore, Malaysia, Indonesia, Philippines, Thailand, Taiwan, Hong Kong, South Korea, United States, Germany, Sweden) or All regions. On each visit the site picks the visitor's own country from the browser's time zone, then its language setting (for example en-NZ), with no lookup service and nothing sent anywhere. Visitors outside these countries start on All regions. Amounts show in each site's own currency, such as RM2, ₩15,000 or 50 kr. A choice made in the menu holds until the browser tab closes, so the next visit starts on the visitor's own country again.

The region filters the home page (featured store, free after cashback count, Paying more than usual, Cashback sites), Free after cashback, Movers, Top this week and each category page. Search shows the visitor's region first. Without JavaScript every region shows. `weekly.txt` and the RSS feeds cover all regions.

## Publish the site

The site is public at https://tydemark.github.io. These are the settings that publish it:

1. Settings, then Pages. Under Build and deployment, keep Source on **GitHub Actions**.
2. Settings, then Secrets and variables, then Actions, then Variables. Add `PUBLISH_SITE` with the value `true`.
3. Each hourly run rebuilds and republishes it.

Kiwiwallet's rates are on the public site while Tydemark earns nothing. Its terms limit use of its site to personal, non-commercial use, so get Kiwiwallet's written permission before adding any referral link, advert or other income to the site. To take Kiwiwallet off the public site but keep collecting its rates, add `"publish": false` to its entry in `config.json`.

## Referral links

Each site in `config.json` has a `referral` entry. Fill in `url` with your refer-a-friend link and `you_get` with the new-member bonus, for example `$10`. The labelled referral box then appears on that site's pages. Left empty, it stays hidden.

## Turn a site on or off

Set `"enabled": false` for that site in `config.json` and remove it from the `site:` list in `.github/workflows/collect.yml`. Another ShopBack country takes a copy of the `shopback-my` entry with the new address and currency, plus its name in that list. List sites use `"kind": "list_page"` with a `list_parser` (`kiwiwallet`, `refunder` or `mrrebates`); store page sites other than ShopBack set `page_parser` (`sunshine`).

## What's in the folder

| Path | Purpose |
|---|---|
| `collector/collect.py` | Picks the stores due for a check, fetches them at each site's pace, records changes |
| `collector/health.py` | Checks each site's last good run and writes the alert text |
| `collector/logos.py`, `collector/commons_logos.py`, `collector/platform_logos.py` | Store logos from each store's own site, public domain logos from Wikimedia Commons, and the cashback sites' own icons |
| `collector/robots.py` | Reads robots.txt the standard way (longest matching rule wins) |
| `collector/parse_shopback.py`, `collector/parse_kiwiwallet.py`, `collector/parse_others.py` | Read the rates from each site's pages (`parse_others.py` covers Mr. Rebates, Sunshine Rewards and Refunder) |
| `site/build.py`, `site/static/` | Build the static site from the data |
| `data/{site}/` | `stores.json` (latest per store), `history/` (every change per store), `runs.jsonl` (one line per run) |
| `.github/workflows/collect.yml` | Hourly schedule, one job per site, saves data, publishes when `PUBLISH_SITE` is on |
| `tests/` | `python3 -m unittest discover -s tests` (52 tests) |
| `docs/copy_v7.md` | Current site copy for review |
| `docs/plan_v2.md` | Sites, rules, costs and the earnings estimate |

## Collection pace

- **Each store has its own interval.** A store whose rate has changed in the last 14 days is checked every 6 hours. Every other store is checked once a day. New stores are checked first.
- **Requests are spread out.** Each hourly run starts each site at a random minute in the first ten, then spaces its requests over about 25 minutes, never closer than the site's robots.txt crawl delay or 30 seconds.
- **Listing pages set the order.** Each run first reads two listing pages per ShopBack site: the upsize page and the store list in NZ, the home page carousel and the store list in AU and SG. Stores whose listed rate differs from the one on record, upsized ones first, take up to three quarters of that run's batch. The listed rate is only used to choose the order; a rate is recorded only from the store's own page. Each run's log line shows how many tiles were read (`listed`) and how many differed (`listed_moved`).
- **Refusals pause the site.** If a site refuses a request (401, 403, 429 or 503), collection for that site stops and waits 1 hour, then 2, 4 and up to 12 hours for refusals in a row, or longer if the site sends a Retry-After time. One good run resets it.
- **Runs never overlap.** A run that starts while another is still going waits for it, then begins from the data that run saved. Each site's save retries up to eight times, a few seconds apart at random so 16 sites do not collide, and a save that still fails marks the run as failed.
- **Honest identity.** The collector names itself as TydemarkBot with a link to the How it works page, and follows robots.txt. It uses no proxies or disguised browser details.

## Keeping the schedule on

GitHub switches off scheduled workflows in a public repository after 60 days with no repository activity. Its documentation does not say what counts as activity, so the alert job ends each run by switching Collect rates on again through GitHub's own API (`PUT /repos/{repo}/actions/workflows/collect.yml/enable`) with the workflow's built-in token. That job alone has `actions: write`. Nothing outside GitHub is used. If the call fails, the run shows a warning and nothing else changes.

GitHub's free plan runs up to 20 jobs at once. Each hourly run uses 16 collect jobs and 1 logo job, then the publish and alert jobs once those finish.

## Alerts

A refusal or layout change no longer fails the workflow, so GitHub's per-run failure emails stop. After each run, `collector/health.py` checks every site. If a site has had no good run for 24 hours, the workflow opens one GitHub issue labelled `collector-alert` in this repository and mentions @tydemark, so GitHub emails the tydemark account once. While the problem lasts, the same issue is kept up to date without new emails. When every site is collecting again, the workflow closes the issue with a short comment.

To pause everything, open Actions, then Collect rates, then the three dots menu, and choose Disable workflow.
