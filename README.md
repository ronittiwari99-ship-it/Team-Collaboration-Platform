# Team Sync AI

**A team collaboration and project intelligence platform** for planning, assigning and completing projects together.

[Open the live app](https://team-sync-ai-weld.vercel.app)

Team Sync combines shared project workspaces, task tracking, group and private chat, files, GitHub commit activity and explainable project insights. This is a functional academic MVP, built with Python, Flask, JavaScript, HTML/CSS, SQLite for local use and Neon PostgreSQL on Vercel.

## Features

- Project creation, deadlines, owner-managed team membership and project-level permissions.
- Kanban task board with priorities, assignees, due dates, comments and status transitions.
- Shared project chat and private direct messages, with periodic live refresh.
- File sharing within the project (local up to 8 MB; hosted up to 3 MB).
- Progress analytics, project health, workload analysis and rule-based deadline risk.
- Work distribution suggestions based on skills and existing assignments.
- Meeting-to-task drafts, task description suggestions, priority ordering, discussion digest and weekly report.
- Read-only public GitHub commit activity.
- Responsive desktop and mobile interface.

The local intelligence features use transparent rules, not a trained prediction model. An optional, explicitly selected OpenAI API integration can generate task descriptions and meeting drafts; the default requires no AI API key.

## Run locally

Python 3.10 or later is required.

```bash
python server.py
```

Open http://localhost:8000. On Windows, double-click `run-windows.bat`.

To try the local Flask interface:

```bash
python -m pip install -r requirements.txt
flask --app app run --port 8000
```

SQLite stores local accounts and project data in a separate local database. Create an account, create a project, then add a teammate using their registered email. Local demo setup is optional: `run-demo-windows.bat` seeds an isolated, sample-only database. Never deploy the demo credentials publicly.

## Vercel + Neon

1. Import the project into your own Vercel account using the Flask preset.
2. Connect a Neon PostgreSQL database via Marketplace; choose a plan appropriate for your usage. The Neon integration adds `DATABASE_URL` or `POSTGRES_URL` to the selected Vercel environment.
3. Redeploy after connecting the database.
4. Open `/api/health`; a working hosted database returns `{"status":"ok","storage":"postgres"}`.

Production uses the database URL from the environment and refuses to fall back to ephemeral SQLite on Vercel. The database schema is initialized on the first successful API request. Account passwords are hashed; session cookies are HttpOnly, SameSite and Secure on Vercel. The hosted and local databases are separate.

Never commit actual credentials, production database files, Vercel configuration secrets, or users' personal project content. Set environment variables directly in Vercel Project Settings. The sample environment file uses empty placeholders only.

## Project structure

```text
app.py              Flask WSGI / Vercel entry point
server.py           API, authentication, database and intelligence rules
static/             HTML, CSS, JavaScript and icon
requirements.txt    Hosted Flask and PostgreSQL dependencies
vercel.json         Vercel framework configuration
tests/              API and optional browser integration tests
```

## Verify

```bash
python -m unittest discover -s tests -p 'test_api.py' -v
node --check static/app.js
```

The multi-user tests cover authentication, project boundaries, task status, comments, private messages, file access, reports and recommendation drafts. A local PostgreSQL integration smoke test passed. The production Vercel deployment returned a successful PostgreSQL health check and HTTP 200 for the login page and assets; an actual user created a project and confirmed it persisted after refreshing.

Optional browser smoke test: install Playwright and Chromium, set `CHROME_PATH` to the browser executable and run `python tests/test_browser.py`. Tests use temporary SQLite data; do not configure them against production.

This is an academic MVP rather than an enterprise-ready product. Email ownership verification, password recovery, private GitHub OAuth, advanced quotas, comprehensive security review and automated production backups would be important future additions.
