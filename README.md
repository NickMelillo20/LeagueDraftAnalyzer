# League Draft Analyzer

A champion-select assistant for League of Legends. You enter both teams' picks as the draft happens (no bans: they add nothing to the advice) and lanes fill in automatically. The app recommends the strongest available champions for your role, says in plain words why each one is (or isn't) a good pick, and predicts each team's win probability once the draft is complete. Every number comes from real NA Emerald+ match data collected through the Riot Games API, never from hardcoded stats.

## Tech stack

| Layer | Tools |
|---|---|
| Frontend | Next.js (App Router), React, TypeScript, Tailwind CSS |
| Engine (API, data pipeline, recommender, ML) | Python 3.12, FastAPI, SQLAlchemy, Alembic, scikit-learn |
| Database | PostgreSQL (Docker locally) |
| Data sources | Riot Games API (Match-V5, League-V4), Data Dragon |
| CI | GitHub Actions |

## Repository layout

```
leaguedraftanalyzer/
├── web/                  Next.js app (UI only; no recommendation logic lives here)
│   ├── src/app/          Routes: pages and API route handlers
│   ├── src/components/   React components
│   ├── src/lib/          Plain TypeScript logic (engine client, draft state)
│   └── tests/            Vitest tests
├── engine/               Python service
│   ├── src/engine/       api/, db/, ingest/ (Data Dragon sync), config.py (riot/, stats/, recommend/, predict/ come later)
│   ├── migrations/       Alembic database migrations
│   ├── models/           Trained model files (git-ignored)
│   └── tests/            pytest tests
├── docs/architecture.md  How everything fits together, and why
├── docker-compose.yml    Local PostgreSQL
├── start.cmd / stop.cmd  One-click start and stop on Windows
├── .env.example          Required environment variables (names only)
└── .github/workflows/    CI: lint and test both halves on every push
```

## Prerequisites

- **Git**
- **Node.js 22+** ([nodejs.org](https://nodejs.org))
- **uv**, the Python package manager. It installs Python 3.12 for you:
  `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
- **Docker Desktop**, for running PostgreSQL locally

## First-time setup (Windows PowerShell)

Run these from the repository root.

```powershell
# 1. Create your local env file, then open .env and paste your Riot API key
Copy-Item .env.example .env

# 2. Start PostgreSQL in the background
#    (If this fails on port 5432, a Windows-installed Postgres is already using it:
#     stop that service, or change the left-hand port in docker-compose.yml and DATABASE_URL.)
docker compose up -d

# 3. Engine: install deps, apply migrations, load champion data, start the API on http://localhost:8000
cd engine
uv sync
uv run alembic upgrade head
uv run python -m engine.ingest.ddragon
uv run uvicorn engine.api.main:app --reload
```

Then, in a **second** terminal:

```powershell
# 4. Web: install the exact locked deps and start the dev server on http://localhost:3000
cd web
npm ci
npm run dev
```

The web app talks to the engine at `http://localhost:8000` by default. To change that, copy `web/.env.example` to `web/.env.local` (Next.js only reads env files from `web/`, not the repo root).

Open http://localhost:3000. The badge should read **"Engine and database online"**. The engine's interactive API docs are at http://localhost:8000/docs.

## Quick start (every time)

After the first setup, you never need the steps above again. **Double-click `start.cmd`** in the project folder, or run it from a terminal. It:

1. starts Docker Desktop if it isn't running, then PostgreSQL (waiting until it's healthy)
2. installs web dependencies when they're missing or `package-lock.json` has changed (the engine's Python packages are kept in sync automatically by `uv run`)
3. applies any new database migrations
4. refreshes champion data from Data Dragon (if you're offline it warns you and carries on)
5. opens the engine and the web app in two windows, **LDA Engine** and **LDA Web**
6. opens http://localhost:3000 in your browser when it's ready

It's safe to run twice: anything already running is skipped. If port 8000 or 3000 is taken by a *different* program, it stops and tells you which one instead of guessing.

- **Desktop icon:** right-click `start.cmd` → *Show more options* → *Send to* → *Desktop (create shortcut)*.
- **Shut down:** close the two windows, or double-click `stop.cmd`. It stops only this app's own Python/Node processes on ports 8000 and 3000 (anything else on those ports is left alone), then stops PostgreSQL. Your data is kept. You may need to close the two now-idle windows yourself.
- **Faster starts:** in Docker Desktop, go to *Settings* → *General* and turn on *Start Docker Desktop when you sign in*. The Postgres container uses `restart: unless-stopped`, so it comes back automatically with Docker.

## Checks and tests

| | Engine (`cd engine`) | Web (`cd web`) |
|---|---|---|
| Lint | `uv run ruff check .` | `npm run lint` |
| Format | `uv run ruff format .` | — |
| Type check | — | `npm run typecheck` (generates Next's route types first, then runs `tsc`) |
| Tests | `uv run pytest` | `npm test` |
| Production build | — | `npm run build` |

CI runs all of these on every push to `main` and on every pull request.

**Engine database tests** need PostgreSQL running (`start.cmd`, or `docker compose up -d`); without it they're skipped locally. They never touch your real data: they use a separate `lda_test` database, which is created and migrated automatically on the first run, and every test's changes are rolled back.

## Secrets

- `RIOT_API_KEY` lives **only** in `.env`, which is git-ignored. Never commit it, paste it into code, or put it in a screenshot.
- Riot **development keys expire every 24 hours**. Regenerate yours at https://developer.riotgames.com and update `.env`.
- The browser never talks to Riot. Only the engine holds the key. The key and `DATABASE_URL` are both `SecretStr`, so they're masked if settings are ever printed or logged.
- `DATABASE_URL` has no default: if it's missing, the engine refuses to start rather than guessing credentials.
- Postgres in Docker listens on `127.0.0.1` only, so it isn't reachable from other devices on your network.
- Never give a secret a `NEXT_PUBLIC_` prefix. Next.js bundles those variables into browser code, where anyone can read them.
- CI never needs a real key, because tests use recorded fixtures.

## Champion data

Champion names, titles, class tags and portraits come from **Data Dragon**, Riot's free static-data CDN. It needs no API key. `start.cmd` syncs it on every launch. To sync by hand:

```powershell
cd engine
uv run python -m engine.ingest.ddragon
```

The sync is safe to run any time. It picks up the newest patch and updates rows in place, never duplicating them.

**After changing an API response shape**, regenerate the shared types (CI fails if you forget):

```powershell
cd engine; uv run python -m engine.api.export_openapi
cd ..\web; npm run gen:api
```

## Collecting match data

The recommender learns from real ranked games, so the engine can crawl NA Emerald+ matches from the Riot API. Everything is stored in your local Postgres and nothing leaves your machine.

1. Create a **development key** at [developer.riotgames.com](https://developer.riotgames.com). It expires every 24 hours, so you repeat this each day you crawl.
2. Put it in `.env` as `RIOT_API_KEY=...`. Never commit `.env` and never paste the key into chat, issues or code. It is only sent to Riot in a request header.
3. Run the steps in order (from `engine/`):

```powershell
uv run python -m engine.ingest.crawl players --max-players 500   # Emerald+ ladder players, spread evenly across Challenger..Emerald
uv run python -m engine.ingest.crawl matches --max-players 200   # queue their recent ranked match ids
uv run python -m engine.ingest.crawl fetch --max-matches 1000    # download and store the matches
uv run python -m engine.ingest.crawl status                      # progress (needs no key)
```

`run` does the first three in one go. You can press Ctrl+C at any time: progress is saved after every player and every match, and running the command again continues where it stopped.

`players` shares its budget across the tiers (Challenger, Grandmaster, Master, Diamond, Emerald), so even a small crawl reaches Emerald. Re-running it with a bigger `--max-players` adds the new players and keeps the old ones.

Development keys are limited to 20 requests per second and 100 per 2 minutes, and the client stays under that on its own. That means roughly 50 matches per minute, so a large crawl takes hours: start small, check `status`, then leave it running. Remakes, other queues and incomplete matches are skipped and counted, not stored.

## Statistics

**Keep matches coming:** double-click `crawl-matches.cmd` and leave it running (overnight is fine). It is the matches, not the players, that limit your data: a development key allows about 3,000 matches an hour. With an approved production key, set `RIOT_KEY_TYPE=production` in `.env` and the crawl downloads 10 matches at a time under the much higher limits (tens of thousands of matches an hour).

**Online:** see [DEPLOY.md](DEPLOY.md) to put the app on a public URL for free.

**One click:** double-click `update-data.cmd` after any crawl. It rebuilds the statistics, retrains the win model and shows the model report. The running app picks up the new numbers on a page refresh.

Or by hand:

Turn the collected matches into win-rate tables (run from the `engine` folder, no Riot key needed):

```powershell
uv run python -m engine.stats rebuild    # recompute stats from all matches, safe to repeat
uv run python -m engine.stats report     # data-quality report: sample sizes, coverage, warnings
```

Three tables hold raw counts per patch: a champion's record in a lane, lane matchups (champion vs. the opposing laner) and teammate pairs. Rates are smoothed when they are read, never when they are stored, so a 6-1 record is not treated as an 86% champion. Re-run `rebuild` after each crawl. The report tells you where the data is still too thin to trust.

## Win prediction

Once you have a few thousand matches and have run `python -m engine.stats rebuild`, train the win-probability model (from the `engine` folder):

```powershell
uv run python -m engine.predict train    # trains, evaluates honestly, saves engine\models\win_model.json
uv run python -m engine.predict report   # shows the last evaluation again
```

The draft board shows the predicted win chance once both teams have five champions in five different lanes. Retraining takes effect without restarting anything.

How the accuracy is measured, so the number can be trusted:

- The model is scored only on the **newest** games, which it never saw. Games are never shuffled.
- The statistics used as inputs for each game exclude that game itself, so a match can't leak its own result into its features.
- The result is compared with a coin flip and with "the team with the better champions wins", and comes with a 95% range. If that range includes 50%, the report says so plainly.
- The 60% goal is reported as met only if the evidence supports it. Draft-only prediction is hard, so a small edge over the baselines is a realistic outcome.

## Status

- [x] **M0 – Skeleton:** both apps boot, Postgres via Docker, env handling, CI, tests
- [x] **M1 – Champions:** Data Dragon sync, `GET /champions`, searchable champion grid, one-click launcher
- [x] **M2 – Draft board:** both teams, ranked snake pick order (10 picks, no bans), automatic lane assignment with manual override, undo and reset, everything on one screen
- [x] **M3 – Data collection:** rate-limited Riot client, Emerald+ ladder crawl, resumable ingestion
- [x] **M4 – Stats:** per-patch win-rate tables, smoothing, data-quality report
- [x] **M5 – Recommender v1:** `POST /recommend`, scored picks with plain-language reasons, recommendation panel on the draft board
- [x] **M6 – Prediction v1:** logistic regression with honest time-split evaluation, `POST /predict`, win-chance bar

See [docs/architecture.md](docs/architecture.md) for the full design and roadmap.
