# Tydemark setup v2

Tydemark records cashback rates every day and turns them into a rate history site. Version 2 tracks four cashback sites:

| Site | Checked |
|---|---|
| ShopBack New Zealand | Every store, daily |
| ShopBack Australia | Every store, every one to two days (ShopBack asks for 30 seconds between pages, and Australia has thousands of stores) |
| ShopBack Singapore | Every store, daily |
| Kiwiwallet New Zealand | Every store, daily, from one page |

Everything runs on free GitHub services, so nothing needs to stay on at home.

## Before you start (5 min)

Check tydemark.co.nz at https://dnc.org.nz/whois/search/ if you want the NZ address too. tydemark.com and tydemark.app looked unregistered on 19 December 2026. Buying a domain is optional and can wait until you publish.

## Start collecting (about 25 minutes)

1. **GitHub account (5 min).** Sign up at github.com if you don't have one. Turn on two-factor sign-in when it asks.
2. **New repository (2 min).** Click New repository, name it `tydemark`, set it to **Public**, tick "Add a README", then Create.
3. **Upload the code (5 min).** In the repository, choose Add file, then Upload files. Unzip `tydemark_v2.zip` and drag in everything inside the `tydemark` folder (`collector`, `site`, `tests`, `data`, `docs`, `config.json`, `README_v2.md`, `.gitignore`). Commit.
4. **Add the schedule file (3 min).** Finder and File Explorer hide folders that start with a dot, so the schedule usually doesn't upload. Choose Add file, then Create new file. Name it `.github/workflows/collect.yml`, paste in the contents of the `collect.yml` file that sits next to the `tydemark` folder in the zip, and commit.
5. **Let the schedule save data (1 min).** Settings, then Actions, then General. Under Workflow permissions choose **Read and write permissions** and save.
6. **First run (about 35 min, mostly waiting).** Actions tab, Collect rates, Run workflow. Four jobs start, one per site. When they turn green, a folder per site appears under `data`. From then on it runs every hour by itself.

If a job turns red within a minute or two, that site has probably refused GitHub's servers. The other sites keep running. Send me the error and I'll set up a fallback for that site.

## Publish the site (later, about 10 minutes)

Wait until there are about four weeks of history so store pages show real changes.

1. Edit `config.json`: check `site_url` (it is set to `https://tydemark.github.io`; change it if you buy a domain), and add a contact email if you want one shown.
2. Settings, then Pages. Under Build and deployment, set Source to **GitHub Actions**.
3. Settings, then Secrets and variables, then Actions, then the Variables tab. Add `PUBLISH_SITE` with the value `true`.
4. The next hourly run publishes the site.

## Add your referral links

Each site in `config.json` has its own `referral` entry, because ShopBack NZ, ShopBack AU and Kiwiwallet each give you a different link. Fill in `url` with your refer-a-friend link and `you_get` with the bonus new members get, for example `$10`. The referral box then appears on that site's pages, clearly labelled. Leave it empty and the box stays hidden.

## Turn a site on or off

Set `"enabled": false` for that site in `config.json`, and remove it from the `site:` list in `.github/workflows/collect.yml`. Adding another ShopBack country takes a copy of the `shopback-sg` entry with the new address and currency, plus its name in the same list.

## What's in the folder

| Path | Purpose |
|---|---|
| `collector/collect.py` | Reads robots.txt, picks the stores due for a check, fetches them at the pace each site asks for, records changes |
| `collector/parse_shopback.py` | Reads the rate from a ShopBack store page |
| `collector/parse_kiwiwallet.py` | Reads every rate from Kiwiwallet's all-retailers page |
| `site/build.py`, `site/static/` | Builds the static site from the data |
| `data/{site}/` | `stores.json` (latest per store), `history/` (every change per store), `runs.jsonl` (one line per run) |
| `.github/workflows/collect.yml` | Hourly schedule, one job per site, saves data, publishes the site when `PUBLISH_SITE` is on |
| `tests/` | Parser tests and a full run against a fake site: `python3 -m unittest discover -s tests` |
| `docs/plan_v2.md` | Sites checked, their rules, the name shortlist, costs and the earnings estimate |
| `docs/copy_v2.md` | All site copy in one place for review |
| `docs/plan_v1.md`, `docs/copy_v1.md`, `README_v1.md` | Earlier versions, kept for reference |

## When something breaks

GitHub emails you when a job fails.

- **Exit code 2:** the site refused or rate limited a request. The job stops straight away. One or two of these are normal; several in a row means a block.
- **Exit code 3:** pages loaded but the rates couldn't be read. The site has changed its page layout and its reader needs an update.

To pause everything, open Actions, then Collect rates, then the three dots menu, and choose Disable workflow.
