# Tidemark setup v1

Tidemark records ShopBack NZ cashback rates every day and turns them into a public rate history site. Everything runs on free GitHub services, so nothing needs to stay on at home.

## Start collecting (about 25 minutes)

1. **GitHub account (5 min).** Sign up at github.com if you don't have one. Turn on two-factor sign-in when it asks.
2. **New repository (2 min).** Click New repository, name it `tidemark`, set it to **Public**, tick "Add a README", then Create.
3. **Upload the code (5 min).** In the repository, choose Add file, then Upload files. Unzip `tidemark_v1.zip` and drag in everything inside the `tidemark` folder (`collector`, `site`, `tests`, `data`, `docs`, `config.json`, `README_v1.md`, `.gitignore`). Commit.
4. **Add the schedule file (3 min).** Finder and File Explorer hide folders that start with a dot, so the schedule usually doesn't upload. Choose Add file, then Create new file. Name it `.github/workflows/collect.yml`, paste in the contents of the `collect.yml` file that sits next to the `tidemark` folder in the zip, and commit.
5. **Let the schedule save data (1 min).** Settings, then Actions, then General. Under Workflow permissions choose **Read and write permissions** and save.
6. **First run (about 12 min, mostly waiting).** Actions tab, Collect rates, Run workflow. When it turns green, a `data/shopback-nz` folder appears with the first 20 stores. From then on it runs every hour by itself, and every store has its first reading within about 24 hours.

If the run turns red within a minute or two, ShopBack has probably refused GitHub's servers. Send me the error and I'll set up the fallback.

## Publish the site (later, about 10 minutes)

Wait until there are about four weeks of history so store pages show real changes.

1. Edit `config.json`: set `site_url` to `https://YOURNAME.github.io/tidemark` (or your domain), and add a contact email if you want one shown.
2. Settings, then Pages. Under Build and deployment, set Source to **GitHub Actions**.
3. Settings, then Secrets and variables, then Actions, then the Variables tab. Add `PUBLISH_SITE` with the value `true`.
4. The next hourly run publishes the site.

## Add your referral link

In `config.json`, fill in `referral.url` with your ShopBack NZ refer-a-friend link and `referral.you_get` with the bonus new members get, for example `$10`. The referral box then appears on every page, clearly labelled. Leave it empty and the box stays hidden.

## What's in the folder

| Path | Purpose |
|---|---|
| `collector/collect.py` | Reads robots.txt, picks the stores due for a check, fetches them 30+ seconds apart, records changes |
| `collector/parse_shopback.py` | Reads the rate from a ShopBack store page |
| `site/build.py`, `site/static/` | Builds the static site from the data |
| `data/shopback-nz/` | `stores.json` (latest per store), `history/` (every change per store), `runs.jsonl` (one line per run) |
| `.github/workflows/collect.yml` | Hourly schedule, saves data, publishes the site when `PUBLISH_SITE` is on |
| `tests/` | Parser tests and a full run against a fake site: `python3 -m unittest discover -s tests` |
| `docs/plan_v1.md` | Sources, rules check, costs, income estimate, roadmap |
| `docs/copy_v1.md` | All site copy in one place for review |

## When something breaks

GitHub emails you when a run fails.

- **Exit code 2:** ShopBack refused or rate limited a request. The run stops straight away. One or two of these are normal; several in a row means a block.
- **Exit code 3:** pages loaded but most had no readable rate. ShopBack has changed its page layout and `parse_shopback.py` needs an update.

To pause collecting, open Actions, then Collect rates, then the three dots menu, and choose Disable workflow.
