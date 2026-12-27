# Smart Farming Assistant

Phase 3 local development project for Indian agriculture news. The collector reads publisher feeds, filters articles to a rolling 24-hour publication window, and stores original article URLs in SQLite. Local NLP ranks and groups stories and produces extractive summaries. The React dashboard reads the FastAPI API.

## Windows setup

Open PowerShell in this project directory. The existing `.venv` and `frontend/node_modules` are already installed on the development laptop. If setting up a fresh copy, run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-lock.txt
Set-Location frontend
npm.cmd ci
Set-Location ..
```

## Run

For the built dashboard, run this from the project directory

```powershell
.\scripts\start-dashboard.ps1
```

Open http://127.0.0.1:8000 and select **Briefings**. The server must be running to view the dashboard. The scheduled collection task operates independently.

## Development mode

From the project directory, open a backend terminal

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

Open a frontend terminal from the project directory

```powershell
Set-Location frontend
npm.cmd run dev
```

Visit http://localhost:5173 and http://127.0.0.1:8000/docs.

## Collect news

From the project directory

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m app.collectors.runner
```

The command prints a per-source report and writes to `data/farming.db`. Repeat runs update existing URL records. The dashboard refreshes its API data every minute while open.

The first release requires a publisher-supplied publication time. Date-only, future, older and unrelated records are excluded. PIB's listing supplies dates without times, so its records are currently skipped. Business Standard and The Hindu may have no qualifying recent items. No article is fabricated to fill an empty feed.

## Local scheduled briefings

The scheduler creates an in-app briefing with up to five distinct, relevant stories every two hours, aligned to even hours in IST. Each item contains its extractive summary and original URL. Notifications are stored in SQLite and appear under **Briefings** in the dashboard. No email or operating-system notification is sent.

On Windows, install the per-user scheduled task from the project directory

```powershell
.\scripts\install-scheduler.ps1
```

The task runs at the next two-hour boundary and at user logon. After a missed interval it collects once on the next run. It requires the laptop to be on and the user logged in. A sleeping or switched-off laptop cannot collect news. The task retries failed runs up to three times.

For a manual due check, run `..\.venv\Scripts\python.exe -m app.scheduler` from the backend directory. The database prevents repeated notifications for the same slot. Logs are in `data/scheduler.log`. Remove the task with `.\scripts\uninstall-scheduler.ps1`.

The scheduler API is available at `GET /api/v1/scheduler/status` and `GET /api/v1/notifications`. Mark a briefing read with `POST /api/v1/notifications/{id}/read`.

## Tests

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\python.exe -m pip check
Set-Location ..\frontend
npm.cmd run build
```

To check stored publisher links with internet access, run `python -m app.collectors.check_links` using the project virtual environment from the backend directory.

For isolated Chrome end-to-end tests, run `npm.cmd run test:e2e` from the frontend directory. The test creates a temporary database with six synthetic articles and checks that five ranked articles, summaries and links appear in the inbox. It also checks read state, search and sorting. Google Chrome must be installed.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/health` | API and database connection |
| `GET /api/v1/sources` | Configured publishers |
| `GET /api/v1/articles` | Articles published in the past 24 hours |

Article query parameters include `q`, `category`, `source_id`, `limit`, `offset`, `sort` (relevance or latest), `group_stories` and `min_relevance`. By default, results are ranked by relevance, grouped by story and filtered at 55/100. Use `group_stories=false` to see individual articles. `GET /api/v1/stories/{id}` returns recent coverage with original links. Publication timestamps are stored in UTC and displayed in IST.

## Phase 3 processing

The collector runs processing after each collection. To reprocess existing records from the backend directory, run

```powershell
..\.venv\Scripts\python.exe -m app.processing
```

Relevance uses explicit India, agriculture and specific topic signals, with penalties for unrelated headlines. Scores of 75 or above are high, 55–74 medium, and below 55 low. Low scores remain in the database for inspection and are hidden from the default feed.

Story grouping uses headline TF-IDF cosine similarity and token overlap within 48 hours. A minimum of three shared terms and a similarity score of 62/100 are required. Grouping is heuristic and can miss paraphrases or group unrelated reports. Original articles remain separate records.

Summaries use local TextRank over publisher-provided RSS excerpts, capped at 25 words. They are extractive, can be fragments, and do not use a hosted language model. If no excerpt is available, the AI summary is unavailable. No full article text is fetched for summarization.

## Live verification

On 27 December 2026, the first live run examined 225 records and inserted four qualifying articles from BusinessLine, ET Agriculture and Rural Voice. A repeat run inserted zero and detected four duplicates. All four stored article URLs returned HTTP 200. These counts describe the test run and will change as the 24-hour window moves.

Source definitions live in `backend/app/collectors/sources.py`. Collection rules live in `pipeline.py`. Publisher access and feed formats can change. Source status and failures are recorded in `source_runs` and `collection_runs`.

When a feed excerpt lacks an explicit India reference, the collector can check the publisher's public page description for context. It retains only a short context excerpt and limits checks to five per feed per run.

The current local briefing can be refreshed after a collection correction with `python -m app.scheduler --refresh-current` from the backend directory using the virtual environment. This updates the current slot's existing notification.
# GitHub Pages deployment

The Pages workflow publishes a static dashboard and collects fresh articles on a two-hour schedule. GitHub Actions schedules are best effort and can be delayed. Each run uses a temporary database. Briefing read status is stored in the browser. The hosted dashboard does not run the local API or Windows scheduled task.

The workflow expects the repository name `smart-farming-assistant`. For another name, update `FARM_PAGES_BASE` in `.github/workflows/pages.yml`. Enable GitHub Actions and GitHub Pages with GitHub Actions as the source. The workflow can also be started manually from the Actions tab.

The Dockerfile provides an alternative full API deployment. Use one instance with a persistent volume mounted at `/data` to retain the SQLite database. The hosted scheduler is enabled in the container. Hosting costs depend on the provider.

