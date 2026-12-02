# Borrowed Demand Radar

Early warning for luxury houses' Asia-Pacific teams: when tourist demand in Japan is about to move, and why.

Group C07, Statistics and Financial Data Analysis, International University of Monaco.

## What it is

- **Installable app (PWA)** for phone and desktop. It has six screens: Today (Claude's morning brief, flight-flow globe, forecast, alerts), Copilot, Signals, Forecast and scenarios, Evidence, and Settings.
- **Live backend (FastAPI).** Every morning it pulls ECB exchange rates and news in Chinese, Korean, Japanese and English. Claude reads the news, the server updates events and the model, then sends push alerts and writes the brief.
- **Statistical pipeline** (`pipeline/`). It is the single source of truth for every number, and the corrected Part 3 workbook reproduces its results.

## Where AI is used, and where it is not

| Job | Model | How |
|---|---|---|
| Triage | Claude Haiku 5.5 | Screens every headline in batches of 40. Is it about travel from CN/KR/TW to Japan? Forced tool call, JSON output. |
| Shock reader | Claude Sonnet 5.5 | Reads each relevant article. Extracts five yes/no facts, origin, direction and persistence, and says whether the article reports a known event. A fixed rule (`severity = 1 + [warning or mass cancellations] + [airlines act]`) gives the score. |
| Morning brief | Claude Sonnet 5.5 | Writes 120 words from the model's numbers only. |
| Copilot | Claude Sonnet 5.5 | Agent with read-only tools: status, series, scenario, forecast, backtest, evidence, news search. Every number comes from a tool call, shown to the user as a chip. |
| **Forecast** | **No AI: regression** | Season + yen + shock index. In Part 2 it beat random forest and gradient boosting out of sample. |

The models are set by environment variables (`MODEL_TRIAGE`, `MODEL_READER`, `MODEL_COPILOT`, `MODEL_BRIEF`).

## Run it

```bash
cp .env.example .env            # add ANTHROPIC_API_KEY and an ADMIN_TOKEN
docker compose up --build       # http://localhost:8000
```

Or without Docker:

```bash
pip install -r server/requirements.txt
cd server && uvicorn app.main:app --reload
```

On first boot the server copies the seed data and the 2016–2026 event corpus into its data folder (`/data` in Docker). The pipeline then runs every day at `DAILY_RUN_HOUR_UTC`. To trigger it straight away, use Settings → Admin → Run the pipeline now, or:

```bash
curl -X POST localhost:8000/api/admin/run -H "Authorization: Bearer $ADMIN_TOKEN"
```

JNTO arrivals and JDSA duty-free figures come out once a month. Enter them in Settings → Admin, and the model refits immediately.

### Deploy

- **Render.com:** New → Blueprint → this repo (`render.yaml`). Add `ANTHROPIC_API_KEY`. A persistent disk keeps the database.
- **Any Docker host** (Fly.io, Railway, a VM): use the `Dockerfile` and mount a volume on `/data`.
- **Static only** (GitHub Pages, via the workflow in `.github/workflows/pages.yml`): the app runs in demo mode on the bundled data. Set `window.RADAR_API` in `site/config.js` to your server's URL to make it live, and add the Pages origin to `ALLOWED_ORIGINS`.

### Without a server

The app still works on the bundled data:
- The globe, forecast, scenarios and evidence screens all run.
- If you paste an Anthropic API key in Signals, the copilot and the shock reader call Claude directly from the browser, using the same tools in JavaScript.
- Without a key, the copilot answers the suggested questions using the tools only, and labels those answers as such.

## Tests

```bash
cd server && python -m pytest -q
```

These are end-to-end tests with a fake Claude client and fixture feeds. They cover ingest → triage → reading → new event → model refit → alert → brief, plus the copilot's tool calls and chart streaming, plus admin upload.

## Layout

```
site/        app.html (the app), index.html (landing), sw.js, manifest, assets/, data/
server/app/  main.py (API), jobs.py (daily run), llm.py (all Claude calls), copilot.py, tools.py,
             feeds.py (news), data_feeds.py (ECB, monthly uploads), model.py (bridge to pipeline), push.py, db.py
pipeline/    core.py, shock.py, backtest.py, export.py, prompt.md, data/ (raw data + event corpus)
workbook/    GroupC07_P3_Workbook.xlsx and the script that patched it
```

## Results (test months Jan 2025 – Aug 2026)

| Series | Yen regression | + AI shock signal |
|---|---|---|
| China arrivals, mean error Nov 2025 – Mar 2026 | −24.7% | −3.5% (response learned from Korea 2019 only) |
| Arrivals CN+KR+TW, RMSE | 12.4% | 11.3% (booking-lag model), DM p = 0.17 |
| Duty-free sales, RMSE | 9.2% | 8.8%, DM p = 0.11 |
| Spend per shopper, RMSE | 4.6% | no gain: the yen drives spend, shocks drive visitor numbers |

There was only one major shock in the test window, so the overall gains are not statistically significant. The booking-lag model was added after the pre-specified same-month model was tested; both are reported.
