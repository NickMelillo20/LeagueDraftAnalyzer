# Architecture

This document explains how the League Draft Analyzer is put together and *why*. When a decision changes, update this file in the same commit.

## 1. Goals and scope

- Recommend the strongest available champion for a role during champion select, with a short explanation for each recommendation (and for each champion that's flagged as a bad pick).
- Predict each team's win probability once both drafts are complete.
- Log every draft the user runs and collect their feedback, so the app can be measured on real games (see §7).
- **Data scope:** NA ranked solo/duo, **Emerald and above**. Higher elo means cleaner, more consistent data.
- **Rule:** no champion statistic is ever hardcoded. Every number comes from the database and is keyed by patch.

## 2. System overview

```
 Browser (React draft board)
     │  POST /api/recommend, /api/predict, /api/drafts   (JSON)
     ▼
 Next.js route handlers        ← thin proxy; browser never sees the engine URL or any secret
     │  HTTP JSON
     ▼
 FastAPI engine ──reads/writes──► PostgreSQL ◄──writes── Ingestion jobs (Python CLI / scheduled)
     │                                                        │
     │ loads model file at startup                            ▼
     ▼                                                  Riot API + Data Dragon
 engine/models/draft_model_vX.joblib ◄── training job reads Postgres, writes model
```

**Why it's built this way**

- **Recommendation and ML logic live only in Python.** The data tools are there, and the UI stays a pure display layer.
- **Only the engine talks to Postgres.** One schema owner means one ORM (SQLAlchemy) and one migration history (Alembic).
- **Riot API calls happen only in offline jobs, never during a user request.** Recommendations stay fast, and the rate limit is spent on data collection alone.
- **Next.js route handlers act as a backend-for-frontend.** They keep the engine private and give us one place for caching later.
- **Draft state lives in the browser** (`useReducer`) until the draft is complete. Changes are debounced before they're sent to the engine.
- **Types are shared across languages without duplication.** FastAPI's Pydantic models generate an OpenAPI schema, and `openapi-typescript` generates `web/src/types/api.ts` from it. If a response shape changes in Python, the TypeScript compiler flags every place the frontend breaks. The schema is exported to `engine/openapi.json` and the types to `web/src/types/api.ts`, and both are committed. CI regenerates both and fails on any diff, so they can't drift.
- **Server fetches, client filters.** A Server Component fetches `/champions` (so `ENGINE_URL` stays server-only) and passes the list as props to a client grid component. Search and filter logic is pure TypeScript in `web/src/lib/champions.ts`, tested on its own.

## 3. Riot API constraints

- **Development keys expire every 24 hours** and are rate-limited to 20 requests per second and 100 per 2 minutes. That's roughly 2,500–3,000 match downloads an hour, so ingestion must be **resumable** (it keeps a cursor) and **idempotent** (re-running never duplicates rows).
- A public deployment needs a **production key**, which Riot grants to near-complete apps with a website, Terms of Service and Privacy Policy. Read Riot's General and Game policies on champion-select tools before applying.
- Data Dragon (champion names, images, tags) is public and needs no key.

## 4. Data model

There are three layers. Raw data is kept so new features can be derived later without downloading matches again.

**Static data (Data Dragon, synced every patch)**: *built in M1*
- `patches`: version (PK), synced_at. The newest patch is found by `synced_at`, because version strings don't sort as text ("15.10.1" < "15.9.1"). `synced_at` is set with `clock_timestamp()`, not `now()`: in Postgres `now()` is the *transaction's* start time, so two syncs in one transaction would tie.
- `champions`: id (Riot's numeric champion key, PK, which is what match data uses), slug (Data Dragon's string id; not always the name, e.g. `MonkeyKing` = Wukong), name, title, tags, image_file, patch (FK → patches). `tags` are classes (Fighter, Mage…), **not lanes**: lane data comes from real matches in M4.

**Sync flow** (`engine/src/engine/ingest/ddragon.py`): fetch (httpx, client injected so tests use `MockTransport`) → parse (Pydantic-validated, so a format change fails loudly) → upsert (`INSERT … ON CONFLICT DO UPDATE`, so re-running is idempotent).

**Raw and normalized match data (Riot API)**
- `players`: puuid, region, tier (used to crawl the Emerald+ ladder)
- `matches`: match_id (primary key), patch, queue, start time, duration, winning side, `raw` JSONB
- `match_participants`: match_id, side, champion_id, role (`teamPosition`), win, physical/magic damage share
- `match_bans`: match_id, side, champion_id, pick turn
- `ingest_cursor`: where each crawl stopped

**Aggregates (recomputed by a job, then read by the recommender)**
- `champion_role_stats`: patch, champion, role, games, wins
- `matchup_stats`: patch, role, champion, opponent (same role), games, wins
- `synergy_stats`: patch, champion A + role, champion B + role (same team), games, wins

**User data (see §7)**
- `draft_sessions`, `draft_feedback`

**Smoothing.** Raw win rates from small samples are misleading. A 6–1 record is not an 86% champion. Every rate is Bayesian-smoothed toward 50% in proportion to its sample size, and every result keeps its raw game count so explanations can flag "low data".

## 5. Recommendation engine (`engine/recommend/`)

These are pure functions: `(draft state, stats) → ranked candidates`. They make no database or HTTP calls, so they're easy to test. For each available champion in the open role, the score adds up:

1. its smoothed role win rate, relative to 50%
2. its matchup edge vs. the enemy laner (weighted heavily), plus smaller weights vs. the other enemies
3. its synergy with allies already locked in
4. composition checks (for example, a penalty if the team has no magic damage)

**The explanation *is* the score breakdown**, rendered as text (for example: "+3.1% into Darius (1,240 games); strong with your Nautilus; adds needed magic damage"). Because the text is built from the actual score, it can never drift from the real reasoning. "Not recommended" flags come from strongly negative terms.

## 6. Win prediction (`engine/predict/`)

- **Baseline:** logistic regression on draft features (summed role edges, lane matchup edges, synergy totals, composition). It's interpretable and quick to train.
- **v2:** LightGBM plus probability calibration, so that "62%" really means about 62%.
- **Evaluation uses a time split.** Train on earlier matches and test on later ones.
- **Leakage warning:** the stat tables used as features must be computed **only from the training period**. If test matches feed into the matchup stats, the model has effectively seen the answers and the reported accuracy is inflated. This is the most common mistake in projects like this one.

### The 60% target

- **Definition:** on held-out matches the model never saw, the model's predicted winner actually wins ≥ 60% of the time.
- **Baselines to beat:** a coin flip (50%), and "the team with the higher average smoothed champion win rate wins".
- **Also report:** log loss and Brier score (calibration), plus the hit rate on the user's own logged games (§7).
- **Expectation:** draft-only prediction is noisy, and the mid-50s is a realistic floor. 60% is a stretch goal. Clear lift over the baselines is the real success measure.

## 7. Draft history and feedback

Every draft the user runs is saved, so they can later report what happened and the app can be measured against real games.

### Tables

**`draft_sessions`**

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| created_at | timestamptz | |
| patch | text | |
| user_side | text | blue / red |
| user_role | text | TOP / JUNGLE / MIDDLE / BOTTOM / UTILITY |
| draft_state | JSONB | full picks, bans and role assignments for both teams |
| recommendations | JSONB | what was shown: champion, score, score breakdown, explanation |
| model_version | text | which recommender and model produced the output |
| predicted_win_prob | numeric | user team's predicted win probability |
| picked_recommended_champion | int, nullable | the recommended champion the user locked, or null if they went off-list |

**`draft_feedback`**

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| session_id | uuid FK → draft_sessions | |
| outcome | text | win / loss / remake |
| verdict | text | helpful / not_helpful |
| note | text, nullable | free-text feedback |
| match_id | text, nullable | Riot match ID, if linked |
| created_at | timestamptz | |

### Flow

1. When a draft completes, the frontend calls `POST /drafts`, and the engine saves the session along with exactly what it recommended and predicted.
2. After the game, the user opens their draft history and calls `POST /drafts/{id}/feedback` with the outcome, a verdict and an optional note.
3. *(Later)* Fill in the outcome automatically: using the user's own Riot ID (PUUID), fetch their recent matches through Match-V5 and match them to sessions by time and champions.

### How the app "learns" from this

Improvement comes from the app's data and retraining jobs, not from an AI assistant remembering things. There are three uses:

1. **Real-world evaluation set.** Track the model's hit rate on the user's own games over time, by patch and by model version. This is the most honest measure of whether the tool works.
2. **Retraining input.** Periodic training jobs include logged games, optionally up-weighted to personalize the model to the user's elo and playstyle.
3. **Error analysis.** "Not helpful" verdicts and notes show systematic misses in the heuristic, such as a matchup the stats undervalue, which then feed into weight or feature changes.

**Be realistic:** a few hundred personal games can't meaningfully retrain a model built on tens of thousands of matches by themselves. Their main value is evaluation and personalization.

### Privacy

The app stores only the user's own sessions and feedback. Feedback adds no other players' identities beyond what public match data already contains.

## 8. Testing strategy

| Area | What's tested |
|---|---|
| Draft reducer (TS) | Turn order (10 picks, no bans), no duplicate picks, manual lane locks, undo |
| Smoothing and scoring (Py) | Known inputs give expected scores; low-sample champions don't dominate |
| Explanations (Py) | Text matches the score breakdown |
| Data Dragon sync (Py) | Validated parsing, mocked HTTP, idempotent upsert, newest-patch tracking |
| Champion grid (TS) | Name/slug search normalization, class filter, component behavior |
| Riot client (Py) | Rate limiter, retry on 429, parsing recorded fixtures (never the live API) |
| Ingestion (Py) | Idempotent re-runs; resumes from the cursor |
| API (Py) | Request/response contracts via FastAPI `TestClient` |
| Model (Py) | Time-split evaluation, leakage guard, metrics vs. baselines |
| Draft history (Py) | Sessions and feedback round-trip; feedback rejected for unknown sessions |

**Database tests use their own database.** `engine/tests/conftest.py` targets `TEST_DATABASE_URL`, or the dev URL with `_test` appended (`lda_test`). It creates that database if needed and migrates it with Alembic, so the migrations themselves are exercised. Each test then runs in a transaction that is rolled back. Your dev data can never affect test results, and tests can never change it. CI also runs `alembic check`, which fails if a model changes without a matching migration.

## 9. Running locally

After the one-time setup in the README, double-click **`start.cmd`** at the repo root. It's a plain batch file, so it doesn't change PowerShell's execution policy. It starts Docker Desktop if needed, brings up Postgres (`docker compose up -d --wait`), installs dependencies on first run, applies migrations, syncs champion data, starts the engine and web app in their own windows, and opens the browser. **`stop.cmd`** stops the app servers and the database container; your data stays in the Docker volume.

## 10. Secrets

- `RIOT_API_KEY` and `DATABASE_URL` live only in the engine's environment (`.env`, git-ignored). `.env.example` lists names only.
- The key and `DATABASE_URL` are typed as `SecretStr`, so they're masked whenever settings are printed or serialized. `DATABASE_URL` is required, with no fallback credentials.
- Local Postgres is bound to `127.0.0.1`. Web settings (`ENGINE_URL`) live in `web/.env.local`, because Next.js reads env files only from its own folder.
- The browser never calls Riot. Nothing secret ever gets a `NEXT_PUBLIC_` prefix.
- CI uses fixtures and needs no key. GitHub secret scanning stays on.

## 11. Roadmap

| # | Milestone | Done when | Status |
|---|---|---|---|
| M0 | Skeleton | Both apps boot, Postgres via Docker, env handling, CI green | ✅ Done |
| M1 | Champions | Data Dragon sync, `GET /champions`, searchable champion grid with images | ✅ Done |
| M2 | Draft board | Both teams, ranked pick order (no bans), automatic lanes, one-screen layout, reducer tests | ✅ Done |
| M3 | Data collection | Rate-limited Riot client, Emerald+ ladder crawl, resumable ingestion | ✅ Done |
| M4 | Stats | Aggregation jobs, smoothing, data-quality report | ✅ Done |
| M5 | Recommender v1 | `POST /recommend`, scores and explanations, recommendation panel | ✅ Done |
| M6 | Prediction v1 | Logistic regression baseline, honest evaluation report, win-probability bar | ✅ Done |
| M7 | Draft history and feedback | `draft_sessions` / `draft_feedback`, history page, outcome and verdict form | Skipped (not needed) |
| M8 | Model v2 | LightGBM, calibration, evaluation on logged games, backtest vs. the 60% target | |
| M9 | Ship | Deploy, scheduled ingestion, README results, optional production-key application | |
