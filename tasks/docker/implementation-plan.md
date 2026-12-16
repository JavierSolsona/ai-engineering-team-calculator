# Implementation Plan

Feature: **docker** — run the backend and the frontend in Docker, start the services with
Docker Compose, and replace SQLite with PostgreSQL in the backend.

- Backend worktree: `workspaces/docker/backend` (branch `ai/docker-backend`)
- Frontend worktree: `workspaces/docker/frontend` (branch `ai/docker-frontend`)
- Tooling available on the host: Docker 29.8.2, Docker Compose v5.6.0.

Revision 4 (2026-12-09): the containers are for **local development only**, so both run
their dev servers with **hot reload** (source bind-mounted). The frontend no longer builds a
production bundle or uses nginx. **CI does not use Docker.** Playwright keeps port 5173.
D5 replaced, D6–D7 added.

### Decisions approved by the human

| # | Topic | Decision |
|---|---|---|
| D1 | Compose location | **Each repo is self-contained**: its own `Dockerfile` **and** its own `docker-compose.yml`. Backend compose = `db` + `backend`; frontend compose = `frontend`. No cross-repo build paths. |
| D2 | SQLite | **Replace** with PostgreSQL (new default everywhere). Do **not** add code that blocks a `sqlite://` URL. |
| D3 | Debug mode | The Docker setup is for **local development**: `DJANGO_DEBUG=true` in the backend compose. |
| D4 | Dependencies | **No gunicorn.** The container runs Django's own server (`manage.py runserver 0.0.0.0:8000`). Only **`psycopg`** is added. |
| D5 (rev 4) | Playwright | Playwright stays on **`http://127.0.0.1:5173`** with `webServer: pnpm dev` and `reuseExistingServer` locally. If the frontend container is running, Playwright reuses it; otherwise (and always in CI) it starts `pnpm dev` itself. |
| D6 (rev 4) | Hot reload | Both containers run **dev servers with the source bind-mounted**: Django `runserver` autoreload, Vite dev server with HMR. No production build, no nginx. |
| D7 (rev 4) | CI | **No Docker in CI.** No `docker build`/`docker compose` steps in either workflow. The backend CI uses a GitHub Actions `services: postgres` database (see B7). |

**Why `psycopg` is needed (D4):** `dj-database-url` only turns `DATABASE_URL` into a
settings dict; Django's `django.db.backends.postgresql` engine imports the `psycopg` driver
to open a connection. Without it the backend fails at `migrate`/first query with
`Error loading psycopg2 or psycopg module`.

## Feature overview

1. **PostgreSQL instead of SQLite** (backend): add the `psycopg` driver and make
   PostgreSQL the default database for local dev, Docker and CI.
2. **Backend Docker setup** (backend repo): `Dockerfile` + `docker-compose.yml` with a
   PostgreSQL `db` service and the Django `backend` service (`runserver` with autoreload,
   source bind-mounted, port 8000, migrations applied on start).
3. **Frontend Docker setup** (frontend repo): `Dockerfile` (Node + pnpm dev dependencies) +
   `docker-compose.yml` with the `frontend` service running the Vite dev server (HMR, source
   bind-mounted) on port 5173.
4. **Playwright unchanged in behaviour**: still `http://127.0.0.1:5173`; it reuses the
   container when running, otherwise starts `pnpm dev`. Comments/docs updated.

Full local stack = `docker compose up --build` in the backend repo, then
`docker compose up --build` in the frontend repo. Editing files on the host reloads the
running servers without rebuilding.

Out of scope (do not add): new API endpoints, a DB check in `/api/health/`, a reverse proxy
joining both apps on one origin, nginx/production images, gunicorn, HTTPS, a combined compose
file across repos, migrating data from any existing `db.sqlite3` (no app models exist; only
Django built-in tables), Docker steps in CI.

## Existing architecture

### Backend (`ai-calculator-back`) — Django 6.1, Python 3.12, uv
- `config/settings.py`: all settings from env vars (helpers in `config/env.py`:
  `env_bool`, `env_int`, `env_list`, `weak_secret_key_reason`). Loads `<repo>/.env` via
  python-dotenv; real env vars win.
- Database: `dj_database_url.config(default=f'sqlite:///{BASE_DIR / "db.sqlite3"}', conn_max_age=env_int('DATABASE_CONN_MAX_AGE', 0))`.
  `DATABASE_URL` is supported, but **no PostgreSQL driver is installed**.
- Apps: `core` only (no models, no migrations). Installed: auth, contenttypes, sessions,
  messages, staticfiles, corsheaders. No admin.
- API: `GET|HEAD /api/health/` → `{"status":"ok","service":"ai-calculator-back","version":"1"}`.
- With `DJANGO_DEBUG=true`: empty `DJANGO_SECRET_KEY` falls back to a dev key; SSL redirect,
  secure cookies and HSTS are off — suitable for plain-HTTP localhost in Docker.
- CORS default allow-list already contains `http://localhost:5173`, `http://127.0.0.1:5173`
  (and the `:3000` origins).
- Tests: `core/tests.py` — all `SimpleTestCase` (no DB access). Coverage ≥ 80 % over
  `config`, `core`.
- Quality: ruff (`E,F,W,I,B,UP,DJ,S`), mypy + django-stubs, pre-commit (check-yaml,
  detect-private-key, …), CI `.github/workflows/ci.yml` (lint, format, mypy, tests +
  coverage, `makemigrations --check`, `check --deploy` with DEBUG off).

### Frontend (`ai-calculator-front`) — React 19, TypeScript 6, Vite 8, pnpm 11 (corepack), Node ≥ 22
- `src/api/client.ts`: `API_BASE_URL` from `VITE_API_BASE_URL`; in dev mode it falls back to
  `http://localhost:8000` — exactly what the Docker setup needs, so **no `src/` change**.
- `vite.config.ts`: dev server `host: '127.0.0.1'`, `port: 5173`, `strictPort: true`.
  Production builds require `VITE_API_BASE_URL` (unchanged; not used by Docker).
- Only feature: health status card ("Connected to ai-calculator-back (API v1)").
- `package.json` `prepare: husky` runs on `pnpm install` (no `.git` inside Docker).
- `playwright.config.ts`: `baseURL http://127.0.0.1:5173`, `webServer: pnpm dev`,
  `reuseExistingServer: !process.env.CI`; projects `chromium` (ignores `*.live.spec.ts`) and
  `live` (only `*.live.spec.ts`).
- Tests: Vitest unit tests (coverage ≥ 80 %); Playwright `e2e/health.spec.ts`,
  `e2e/robustness.spec.ts`, `e2e/mobile.spec.ts` (mock `**/api/health/` with `page.route`),
  `e2e/health.live.spec.ts` (real backend on `:8000`).
- Quality: Prettier (`format:check` covers YAML/JSON/MD too), ESLint, Knip, CI
  `.github/workflows/ci.yml` (… build, Playwright `chromium`).

### Cross-repo relationship
Two independent repositories. The browser loads the frontend from `localhost:5173` and
calls the backend directly at `localhost:8000` (CORS). Each repo's compose file is
independent; they only meet through published host ports.

## Backend tasks

All paths relative to the backend worktree.

### B1. PostgreSQL driver
- `uv add "psycopg[binary]~=3.2"` (keep the `~=` style of `pyproject.toml`). `uv.lock`
  regenerated; `uv sync --locked` must succeed. **No other new dependency.**

### B2. Make PostgreSQL the default (`config/env.py`, `config/settings.py`)
- Add a small helper in `config/env.py`, e.g. `database_url(debug: bool) -> str`:
  - returns `DATABASE_URL` when set (stripped, non-empty);
  - unset + `debug` True → local dev default
    `postgres://ai_calculator:ai_calculator@localhost:5432/ai_calculator` (dev-only
    credentials, same idea as the existing dev-only secret key; matches the compose `db`);
  - unset + `debug` False → `ImproperlyConfigured` ("DATABASE_URL must be set, e.g.
    postgres://user:pass@host:5432/db").
- `settings.py`: `DATABASES = {'default': dj_database_url.parse(database_url(DEBUG), conn_max_age=env_int('DATABASE_CONN_MAX_AGE', 0), conn_health_checks=True)}`.
- Remove the SQLite default and SQLite comments. Do **not** reject `sqlite://` URLs (D2).
- Do **not** delete any existing `db.sqlite3`; keep it in `.gitignore`.

### B3. `Dockerfile` + `.dockerignore` + entrypoint (development image)
- Base `python:3.12-slim-bookworm`; copy `uv` from a pinned `ghcr.io/astral-sh/uv:<version>`.
- **Put the virtualenv outside `/app`**: `ENV UV_PROJECT_ENVIRONMENT=/opt/venv` and
  `PATH=/opt/venv/bin:$PATH`. The compose bind mount replaces `/app` with the host source,
  which would otherwise hide a venv at `/app/.venv` (and the host's own `.venv`, built for
  the host, must not be used inside the container).
- Layer caching: copy `pyproject.toml` + `uv.lock` → `uv sync --locked --no-install-project`
  (dev group included is fine for a dev image; `--no-dev` also acceptable) → copy source
  (so the image still works without the bind mount).
- `ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1`; non-root user; `EXPOSE 8000`.
- `docker/entrypoint.sh` (executable, `set -e`): `python manage.py migrate --noinput`, then
  `exec "$@"`.
- `CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]` — autoreload is on by default
  and picks up host edits through the bind mount.
- `.dockerignore`: `.git`, `.venv`, `venv`, `.env`, `db.sqlite3`, `__pycache__`, `*.py[cod]`,
  `.coverage`, `htmlcov`, `.ruff_cache`, `.mypy_cache`, `staticfiles`, `.idea`, `.vscode`.

### B4. `docker-compose.yml` (backend repo root)
- `db`: `postgres:17-alpine`; `POSTGRES_DB/USER/PASSWORD` = `${VAR:-ai_calculator}`; named
  volume `postgres_data:/var/lib/postgresql/data`; healthcheck
  `pg_isready -U $$POSTGRES_USER -d $$POSTGRES_DB`; ports `127.0.0.1:5432:5432` (so
  `uv run manage.py …` on the host can use it too).
- `backend`: `build: .`; `depends_on: { db: { condition: service_healthy } }`; ports
  `127.0.0.1:8000:8000`;
  - **`volumes: [".:/app"]`** (hot reload, D6);
  - environment:
    - `DJANGO_DEBUG: "true"` (D3)
    - `DATABASE_URL: postgres://${POSTGRES_USER:-ai_calculator}:${POSTGRES_PASSWORD:-ai_calculator}@db:5432/${POSTGRES_DB:-ai_calculator}`
    - `DJANGO_ALLOWED_HOSTS: localhost,127.0.0.1`
    - `CORS_ALLOWED_ORIGINS: http://localhost:5173,http://127.0.0.1:5173`
  - healthcheck: `python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health/')"`.
- `volumes: { postgres_data: {} }`.
- Must pass `docker compose config` and the pre-commit `check-yaml` hook.

### B5. `.env.example` and `README.md`
- `.env.example`: `DATABASE_URL=postgres://ai_calculator:ai_calculator@localhost:5432/ai_calculator`
  (works with `docker compose up -d db`); optional `POSTGRES_*` overrides. No real secrets.
- `README.md`: "Docker (local development)" section (`docker compose up --build`, health
  URL, edits reload automatically, rebuild only after dependency changes, `docker compose
  up -d db` for host development with `uv run`, `docker compose down` vs `down -v` which
  deletes the DB volume, note that the bind-mounted host `.env` is read inside the container
  but compose variables win, frontend has its own compose in its repo); update the env table
  (`DATABASE_URL`: Postgres dev default with DEBUG on, required with DEBUG off);
  Requirements: Docker; remove SQLite mentions.

### B6. Tests (`core/tests.py`)
- `DatabaseUrlTests(SimpleTestCase)` with `unittest.mock.patch.dict(os.environ, …)`:
  set value returned; blank treated as unset; dev default with debug on;
  `ImproperlyConfigured` with debug off.
- Assert `settings.DATABASES['default']['ENGINE'] == 'django.db.backends.postgresql'`.
- Existing tests unchanged and green; coverage ≥ 80 %.

### B7. CI (`.github/workflows/ci.yml`) — no Docker steps (D7)
- Add a `services: postgres` entry (`postgres:17-alpine`, health-checked, port 5432) and job
  env `DATABASE_URL: postgres://ai_calculator:ai_calculator@localhost:5432/ai_calculator`.
  This is GitHub's built-in service database, configured in YAML, not a Docker step we run.
- Add step `uv run python manage.py migrate --noinput` (proves the schema applies on Postgres).
- Production check step keeps working (it inherits `DATABASE_URL`).
- Do **not** add `docker build` / `docker compose` steps.

## API contract requirements

**No API contract change.** API version stays `"1"`.

| Method | Path | Response |
|---|---|---|
| GET, HEAD | `/api/health/` | `200 application/json` `{"status":"ok","service":"ai-calculator-back","version":"1"}` |

Requirements from the Docker setup (the contract between the two compose files):
- Backend published at **`http://localhost:8000`** (host port 8000 → container 8000).
- Frontend published at **`http://localhost:5173`** / `http://127.0.0.1:5173` (host 5173 →
  Vite 5173). The app calls `http://localhost:8000` (dev fallback in `src/api/client.ts`; can
  be overridden with `VITE_API_BASE_URL` in the compose environment). No proxy.
- Backend `CORS_ALLOWED_ORIGINS` must include both `:5173` origins (set in compose; already in
  the default list). `DJANGO_ALLOWED_HOSTS` must include `localhost,127.0.0.1`.
- `/api/health/` must stay DB-free so health checks pass independently of the database.

## Frontend tasks

All paths relative to the frontend worktree. **No application source changes in `src/`.**

### F1. `Dockerfile` (development image)
- `node:22-alpine` (pinned tag); `corepack enable` (uses `packageManager: pnpm@11.10.0`);
  `ENV HUSKY=0`; `WORKDIR /app`.
- Copy `package.json` + `pnpm-lock.yaml` → `pnpm install --frozen-lockfile` (all dev
  dependencies; Vite is a dev dependency) → copy source.
- Run as the image's `node` user; make sure `/app` and `/app/node_modules` belong to it so
  Vite can write its cache (`node_modules/.vite`).
- `EXPOSE 5173`;
  `CMD ["pnpm", "dev", "--host", "0.0.0.0"]` — the CLI `--host` overrides
  `server.host: '127.0.0.1'` from `vite.config.ts` inside the container only; port 5173 and
  `strictPort` stay as configured. **Do not change `vite.config.ts`** for this.

### F2. `docker-compose.yml` (frontend repo root) + `.dockerignore`
- Service `frontend`: `build: .`; ports `127.0.0.1:5173:5173`;
  - **`volumes: [".:/app", "/app/node_modules"]`** — bind-mount the source for HMR; the
    anonymous volume keeps the container's own `node_modules` (Linux/Alpine binaries) instead
    of the host's;
  - `environment: { VITE_API_BASE_URL: "${VITE_API_BASE_URL:-http://localhost:8000}" }`;
  - healthcheck `wget -qO- http://127.0.0.1:5173/ >/dev/null`.
  - No dependency on the backend (the app shows "Backend unavailable" + Retry if it is down).
- `.dockerignore`: `node_modules`, `dist`, `coverage`, `test-results`, `playwright-report`,
  `blob-report`, `playwright/.cache`, `.git`, `.env`, `.env.*`, `*.log`.
- No `docker/nginx.conf` (dropped in rev 4).

### F3. Playwright (D5 rev 4) — `playwright.config.ts`
- Keep `PORT = 5173`, `BASE_URL`, `webServer: { command: 'pnpm dev', reuseExistingServer: !process.env.CI }`.
  Behaviour: if the frontend container is up, Playwright reuses it; if not, it starts
  `pnpm dev` on the host. CI always starts `pnpm dev` (no Docker).
- Only update the header comment to explain the reuse of the container.
- Specs: no behaviour change (still the dev build with StrictMode). Update
  `e2e/health.live.spec.ts` comment: "Requires `python manage.py runserver`" → start the
  backend with `docker compose up` in ai-calculator-back (or `runserver`).

### F4. CI and docs
- `.github/workflows/ci.yml`: **no change needed** (D7). Playwright keeps starting `pnpm dev`.
- `README.md`: "Docker (local development)" section (`docker compose up --build`, app on
  `http://localhost:5173`, edits hot-reload, rebuild after `package.json`/lockfile changes —
  `docker compose up --build -V` renews the `node_modules` volume, `VITE_API_BASE_URL`
  override, backend started from the backend repo); e2e section: Playwright reuses a running
  container or starts `pnpm dev`; live tests need the backend running.
- New files must pass `pnpm format:check` (Prettier formats the compose YAML) and `pnpm knip`.

## Dependencies and execution order

1. **Backend B1 → B2 → B6** and **Frontend F1 → F2** run **in parallel** (no shared files).
2. **Backend B3 → B4** (image, then compose) after B1/B2.
3. **Frontend F3** after F2.
4. **B5, B7, F4** (docs/CI) once commands are verified.
5. **Integration**: backend compose up + frontend compose up, then Playwright `live` — needs
   both repos finished.

Cross-repo contract: backend on host port **8000**, frontend on host port **5173**, frontend
calling `http://localhost:8000`, backend CORS allowing the `:5173` origins.

## Testing strategy

### Backend (backend worktree)
- `docker compose config`
- `uv sync --locked`; `uv run ruff check .`; `uv run ruff format --check .`; `uv run mypy .`
- `DJANGO_DEBUG=true uv run coverage run manage.py test && uv run coverage report` (≥ 80 %),
  incl. `DatabaseUrlTests` and the engine test. (No DB needed: all `SimpleTestCase`.)
- `docker compose up -d db`; `uv run python manage.py migrate --noinput` and
  `makemigrations --check --dry-run` against Postgres.
- `DJANGO_DEBUG=false DJANGO_SECRET_KEY=<generated> DATABASE_URL=postgres://… uv run python manage.py check --deploy --fail-level ERROR`;
  same without `DATABASE_URL` must fail with `ImproperlyConfigured`.
- `docker compose up --build -d` → `docker compose ps` shows `db` and `backend` healthy;
  `curl -i http://localhost:8000/api/health/` → 200 + JSON;
  `curl -i -H 'Origin: http://localhost:5173' http://localhost:8000/api/health/` →
  `Access-Control-Allow-Origin: http://localhost:5173`;
  `docker compose exec backend python manage.py showmigrations` → all applied.
- No manual hot-reload test (edit/revert of source files) is required.

### Frontend (frontend worktree)
- `pnpm format:check`; `pnpm typecheck`; `pnpm lint`; `pnpm knip`
- `pnpm test:coverage` (unchanged: `src/api/health.test.ts`,
  `src/components/HealthStatus.test.tsx`, `src/App.test.tsx`)
- `VITE_API_BASE_URL=https://api.example.invalid pnpm build` (unchanged CI check)
- `docker compose config`; `docker compose up --build -d`; `curl -s http://127.0.0.1:5173/`
  returns the app's `index.html` (title "AI Calculator").
- No manual hot-reload test (edit/revert of source files) is required.
- **Playwright `chromium`** (`pnpm test:e2e`): `e2e/health.spec.ts`,
  `e2e/robustness.spec.ts`, `e2e/mobile.spec.ts` — green, run once (no separate run with and
  without the container).
- **Playwright `live`** (`pnpm test:e2e:live`): backend compose running (port 8000) and the
  frontend container up → `e2e/health.live.spec.ts` green.

### Clean-up
- `docker compose down` in each repo. Do **not** use `down -v` unless the tester intends to
  delete the dev database volume.

## Acceptance criteria

1. Backend repo: `docker compose up --build` starts `db` (PostgreSQL 17) and `backend`
   (Django `runserver` on `localhost:8000`, `DJANGO_DEBUG=true`); both healthy; migrations
   applied automatically; data persists in the `postgres_data` volume across restarts.
2. Frontend repo: `docker compose up --build` serves the Vite dev server on
   `http://localhost:5173`; with the backend running it shows "Connected to
   ai-calculator-back (API v1)" with no console errors.
3. **Hot reload is configured**: source bind mounts in both compose files, `runserver` with
   autoreload and the Vite dev server (checked by reviewing the configuration; no manual
   edit/revert test).
4. Each repo has its own `Dockerfile`, `.dockerignore` and `docker-compose.yml`; no compose
   file references the other repo's path. No nginx / production image.
5. The backend uses PostgreSQL by default (`ENGINE=django.db.backends.postgresql`); SQLite
   is no longer the default or documented; `DATABASE_URL` is required with DEBUG off.
6. Only `psycopg[binary]` added as a dependency (`pyproject.toml` + `uv.lock`); no gunicorn.
7. Images exclude `.env`, `.git`, host `node_modules`/`.venv`, `db.sqlite3`; the container's
   venv / `node_modules` are not replaced by the host's; containers run as non-root.
8. Playwright `chromium` and `live` run on `127.0.0.1:5173`, reusing the container when it is
   running and starting `pnpm dev` otherwise.
9. **CI does not need Docker**: no Docker steps in either workflow; backend CI uses a GitHub
   Actions Postgres service; frontend CI unchanged.
10. All existing checks pass (lint, format, types, unit tests ≥ 80 % coverage, Knip, build),
    plus new backend DB-config tests.
11. `/api/health/` contract unchanged.
12. READMEs, `.env.example` and the backend CI workflow updated.
13. Nothing committed or pushed; original repositories untouched.

## Risks and questions

**Resolved:** compose location (D1), SQLite strictness (D2), debug mode (D3), dependencies
(D4), Playwright target and port (D5 rev 4), hot reload (D6), no Docker in CI (D7).

**Remaining risks (defaults chosen):**
- **Bind mount brings the host `.env` into the backend container**: `load_dotenv` will read
  it. Compose-set variables (`DATABASE_URL`, `DJANGO_DEBUG`, …) win, but any other variable
  in the host `.env` applies too. Acceptable for local dev; documented in the README.
- **Hidden venv / `node_modules`**: handled by `UV_PROJECT_ENVIRONMENT=/opt/venv` (backend)
  and the anonymous `/app/node_modules` volume (frontend). After dependency changes, rebuild
  (`docker compose up --build -V` for the frontend so the stale volume is replaced).
- **File ownership**: the container user must be able to read the bind-mounted files; the
  host user here is uid 1001, the image users are 1000-ish. Read access is enough for
  `runserver` (`PYTHONDONTWRITEBYTECODE=1`); Vite writes only into `node_modules/.vite`
  (container volume). If permission errors appear, report them rather than running as root.
- **File watching**: inotify works through bind mounts on Linux (this host). On Docker
  Desktop (macOS/Windows) polling may be needed (`CHOKIDAR_USEPOLLING`/`WATCHPACK_POLLING`
  or Vite `server.watch.usePolling`); not configured now, mentioned in the README.
- **Port 5173 is shared** by the container and `pnpm dev` on the host — run one or the other
  (`strictPort` makes a clash fail loudly). Same for 8000 (container vs host `runserver`)
  and 5432 (local Postgres).
- **pnpm 11 in the image**: pinned through corepack. pnpm 11 may block dependency build
  scripts (e.g. `esbuild`); if `pnpm install --frozen-lockfile` fails because of it, report
  to the PM instead of adding pnpm settings to `package.json`.
- `husky` `prepare` inside Docker — mitigated with `HUSKY=0`.
- **Backend tests need no database** (all `SimpleTestCase`). If a `TestCase` is added later,
  the CI Postgres service covers it (the official image's user can create the test DB).
- `runserver` and the Vite dev server are for local development only; production
  deployment is out of scope.
- Existing local `db.sqlite3` is not migrated and must not be deleted (data safety rule).
- Dev-only DB credentials (`ai_calculator`) appear in compose/settings/`.env.example`;
  local placeholders only, never production secrets.
