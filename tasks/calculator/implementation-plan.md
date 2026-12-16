# Implementation Plan

Feature: **calculator** (task dir `tasks/calculator/`)
Backend worktree: `workspaces/calculator/backend` (branch `ai/calculator-backend`, base `959a2a5`)
Frontend worktree: `workspaces/calculator/frontend` (branch `ai/calculator-frontend`, base `2b8e090`)

Revision 3 (2026-12-14). This revision includes the product owner's answers to both rounds of questions (see "Decisions" at the end).

## Feature overview

After logging in, the user lands on an authenticated area with a **lateral (side) panel** that holds:

1. A link to the **Calculator** route (`/calculator`, the "home page" after login).
2. A link to the **History** route (`/history`).
3. A **Log out** button.

- **Calculator**: a simple calculator with two-number operations (`a + b`, `a − b`, `a × b`, `a ÷ b`). Each completed operation (pressing `=`) is **stored in the database** for that user, and the result shown is the one the backend returns. **Failed operations** (e.g. division by zero, invalid or too-large numbers, server unreachable) are **not stored**, and the user gets clear feedback: an inline message in the calculator plus a snackbar.
- **History**: a **table** of the logged-in user's stored operations, newest first, with **backend pagination** and a **date filter**. The user can filter by a single date or by a date range (From/To). The user can **remove** an operation after confirming it in a **confirmation dialog**. Removal is a **soft delete**: the row stays in the database with a deletion timestamp and no longer appears in the list.
- **Logged-in users opening `/login` or `/register`** (or `/`, which redirects to `/login`) are redirected to `/calculator`.
- **Session check without a console error:** the frontend checks the session with a new endpoint, `GET /api/auth/session/`, which **always answers 200** (`authenticated: true/false`). A logged-out visit to `/login`, `/register` or a protected page therefore produces no 401, and Chrome logs nothing.
  - A `try/catch` alone cannot do this: Chrome's network layer prints "Failed to load resource: … 401" itself, whatever the JavaScript does.
  - There is no frontend session cache.
- **Remove the health check from the frontend only**: the "Backend status" card (`HealthStatus`) and every frontend file, test and call that exists only for it go away. The backend `GET /api/health/` endpoint **stays unchanged**, because the backend Docker healthcheck uses it.

Out of scope: editing operations, restoring deleted operations, "clear all", full expressions (parentheses, precedence), scientific functions (%, √), sorting options other than newest first, and any admin UI.

## Existing architecture

### Backend (`ai-calculator-back`): Django 6.1 + DRF 3.18, PostgreSQL

- `config/settings.py`:
  - DRF defaults are **SessionAuthentication** (`accounts.authentication.SessionAuthentication`, which returns 401 + `WWW-Authenticate: Session`) and **IsAuthenticated** (secure by default).
  - JSON-only renderer and parser; other content types get 415.
  - **No pagination is configured globally**, and no default throttles.
  - `TIME_ZONE = 'UTC'`, `USE_TZ = True`.
- `config/urls.py`: `api/` → `core.urls` (health), `api/auth/` → `accounts.urls`.
- `core/`:
  - `HealthView` (`GET/HEAD /api/health/`, public, no session).
  - `SlashRedirectCommonMiddleware`: a missing trailing slash gets a 301 (GET/HEAD) or a 308 (other methods).
  - `API_VERSION = '1'`.
- `accounts/` (the pattern to follow):
  - Class-based `APIView`s (`CsrfView`, `RegisterView`, `LoginView`, `LogoutView`, `MeView`), with serializers in `serializers.py`.
  - Responses are wrapped in a named key (`{"user": {...}}`).
  - Errors use DRF shapes: `{"field": [...]}` for 400, `{"detail": "..."}` otherwise.
  - CSRF: `CsrfEnforcedMixin` covers anonymous POSTs. For logged-in users, `SessionAuthentication` already enforces CSRF on unsafe methods.
- Users: built-in `auth.User`. **There are no project models or migrations yet.** This feature adds the first ones.
- Tests:
  - `django.test` / DRF `APITestCase` in `<app>/tests.py`. They need PostgreSQL (`docker compose up -d db`).
  - Coverage must stay ≥ 80% over `source = ["config", "core", "accounts"]` in `pyproject.toml`.
  - Ruff (single quotes, line length 100) and mypy with django-stubs.
- `docker-compose.yml`: the backend container healthcheck calls `http://localhost:8000/api/health/`. The endpoint stays, so nothing changes here.
- CI runs:
  - lint, format and mypy
  - tests with coverage
  - `migrate`
  - the migrations check
  - `check --deploy`

### Frontend (`ai-calculator-front`): React 19 + Vite 8 + TypeScript, MUI 9, react-router 8

- App structure:
  - `src/main.tsx` → `BrowserRouter` → `App.tsx`.
  - `App.tsx` renders `ThemeProvider` → `NotificationProvider` → `<main className="app">`, which holds `<h1>AI Calculator</h1>`, `<HealthStatus />` and then `<Routes>`.
  - Routes: `/` → `/login`, `/login`, `/register`, `/home`, `*` → `/login`.
- `src/api/client.ts`:
  - `request(method, …)` is exposed only through `getJson` / `postJson`; there is **no DELETE helper** yet.
  - Errors are mapped to `ApiError` / `NetworkError` / `TimeoutError` / `InvalidResponseError`.
  - 10 s timeout; a 204 resolves to `undefined`.
- `src/api/auth.ts`, the endpoint module pattern:
  - Hand-written response validators (`parseUserResponse`).
  - Private `fetchCsrfToken` + `postWithCsrf`, which get a fresh token before every unsafe request.
  - `toFormErrors` maps any error to user messages, including 403 CSRF, 429 and unreachable.
- Health check files, to be removed: `src/api/health.ts`, `src/hooks/useHealthCheck.ts`, `src/components/HealthStatus.{tsx,css,test.tsx}`.
- `src/hooks/useCurrentUser.ts` loads `/api/auth/me/` and aborts on unmount. Its pattern is `{status:'loading'|'ok'|'error'} & {retry}`.
- `src/pages/HomePage.tsx` is the protected page:
  - A 401 renders `<Navigate to="/login">`.
  - It shows the user name and Log out.
  - Logout errors: a 401 means already logged out; other errors go to the snackbar.
- `LoginPage` navigates to `/home` on success.
- Notifications: `src/hooks/useNotify.ts` + `components/NotificationProvider.tsx` provide a global snackbar (`.notification`).
- Styling:
  - Plain CSS files co-located with components (`AuthPage.css`, `App.css` with `.app { max-width: 48rem; margin: 0 auto }`).
  - CSS variables in `index.css` (light/dark).
  - MUI components for controls. MUI already includes `Table`, `TablePagination`, `Dialog` and `Drawer`.
  - There is **no date-picker library**. Use `TextField type="date"`; no new dependency.
- Unit tests:
  - Vitest + Testing Library in `src/**/*.test.tsx`.
  - `renderApp(path)` renders the full App in a MemoryRouter. `stubRoutes()` lives in `src/test/fetchMock.ts`.
  - **`stubRoutes` answers `/api/health/` by default** and fails unmocked paths.
  - Coverage thresholds are 80% for lines, branches, functions and statements.
- E2E (Playwright, `e2e/`):
  - Project `chromium` runs `*.spec.ts` with a mocked backend (`page.route('**/api/...')`).
  - Project `live` runs `*.live.spec.ts` against real Django on `127.0.0.1:8000`.
  - Existing specs: `health.spec.ts`, `health.live.spec.ts`, `robustness.spec.ts` (all health-based), `auth.spec.ts`, `auth.live.spec.ts`, `mobile.spec.ts` (partly health-based).
- Tooling: ESLint (jsx-a11y), Prettier, `tsc -b`, and **Knip, which fails on unused files or exports**.

### Repositories that change

| Repo | Changes |
|---|---|
| Backend | New `operations` app: model, migration, calculation, serializers, pagination, filtering, views, urls, tests. URL include, settings, coverage config, README. New `GET /api/auth/session/` in `accounts`. **Health endpoint untouched.** |
| Frontend | Remove the health UI. New side-panel layout. Redirect logged-in users away from `/login`. New Calculator page. History page with a paginated table, date filter and delete confirmation. Operations API module and DELETE support in the client. Route changes, tests, README. |

## Backend tasks

B1. **Create the app `operations`** (`uv run python manage.py startapp operations`). Trim it to match the existing apps: `apps.py`, `models.py`, `calculator.py`, `serializers.py`, `pagination.py`, `views.py`, `urls.py`, `tests.py`, `migrations/`. Add `'operations'` to `INSTALLED_APPS` under "Local apps".

B2. **Model `Operation`** (`operations/models.py`):
   - `user = ForeignKey(settings.AUTH_USER_MODEL, on_delete=CASCADE, related_name='operations')`
   - `operand_a = DecimalField(max_digits=25, decimal_places=10)`
   - `operator = CharField(max_length=1, choices=[('+','add'),('-','subtract'),('*','multiply'),('/','divide')])`
   - `operand_b = DecimalField(max_digits=25, decimal_places=10)`
   - `result = DecimalField(max_digits=40, decimal_places=10)`
   - `created_at = DateTimeField(auto_now_add=True)`
   - `deleted_at = DateTimeField(null=True, blank=True, default=None)`: the soft delete marker.
   - `Meta.ordering = ['-created_at', '-id']`. Add an index on `(user, deleted_at, created_at)` to serve the filtered and paginated list.
   - Add a queryset method `alive()` (`deleted_at__isnull=True`) and a `soft_delete()` method that sets `deleted_at = timezone.now()` and saves only that field. **Never call `.delete()`** on an operation from the API.

B3. **Migration** `operations/migrations/0001_initial.py`, created with `uv run python manage.py makemigrations operations` on the host, with `docker compose up -d db` running. It must pass the CI migrations check.

B4. **Calculation logic** as a pure function, `operations/calculator.py: compute(a: Decimal, op: str, b: Decimal) -> Decimal`:
   - Use `Decimal` with a local context of enough precision (e.g. `prec=50`), never `float`.
   - Quantize the result to 10 decimal places with `ROUND_HALF_EVEN`. Normalize `-0` to `0`.
   - Division by zero raises a validation error on `operand_b`: `"Cannot divide by zero."`.
   - A result that does not fit `max_digits=40` raises a `non_field_errors` error: `"Result is out of range."`. The operand limits should make this unreachable, but guard against it anyway.

B5. **Serializers** (`operations/serializers.py`):
   - `OperationCreateSerializer`:
     - `operand_a` and `operand_b` are `DecimalField(max_digits=25, decimal_places=10)`. DRF already rejects NaN/Infinity and too many digits.
     - `operator` is a `ChoiceField(['+','-','*','/'])`.
     - `validate()` runs `compute()` and stores `result`.
     - `create()` saves with `user=request.user`.
   - `OperationSerializer` (read): `id`, `operand_a`, `operator`, `operand_b`, `result`, `created_at`.
     - Decimals are output as **strings in plain notation, with trailing zeros stripped and no exponent** (`"5"`, `"0.3333333333"`, `"-2.5"`, `"100"`).
     - Write a small custom field for this. DRF's `normalize_output=True` alone can produce `"1E+2"`, which is not allowed.
     - Never expose `user` or `deleted_at`.
   - `OperationFilterSerializer` (query params, not a model serializer):
     - `from` and `to` are optional `DateTimeField`s and must be ISO 8601 **with a timezone offset or `Z`**. Reject naive datetimes with `"Include a timezone offset."`.
     - Map them to `created_at__gte=from` and `created_at__lt=to`: `from` is inclusive, `to` is exclusive.
     - If both are given and `from >= to`, return 400 `{"non_field_errors": ["\"from\" must be earlier than \"to\"."]}`.
     - Use `source`/aliases as needed, because `from` is a Python keyword.

B6. **Pagination** (`operations/pagination.py`): `OperationPagination(PageNumberPagination)` with `page_size = 10`, `page_size_query_param = 'page_size'` and `max_page_size = 100`.
   - Override `get_paginated_response` to match the project's wrapped-key style:
     `{"operations": [...], "count": N, "page": P, "page_size": S, "total_pages": T}`.
     When there are no results, `total_pages` is 0 and `page` is 1.
   - Errors:
     - An out-of-range or non-integer `page` returns DRF's standard 404 `{"detail": "Invalid page."}`.
     - `page_size` above 100 is clamped to 100 (DRF's behaviour).
     - `page_size` of 0 or a non-integer falls back to the default (DRF's behaviour). Document this.
   - The pagination is set on the view only, not globally, so `accounts` is unaffected.

B7. **Views** (`operations/views.py`), following the `accounts` APIView style. They use the default auth and permission classes, so a request without a session gets 401.
   - `OperationListCreateView` (`http_method_names = ['get', 'post']`):
     - `GET`:
       1. Validate the query params with `OperationFilterSerializer`.
       2. Filter `request.user.operations.alive()` and order newest first.
       3. Paginate with `OperationPagination`.
     - `POST`: validate, save, then return `201 {"operation": {...}}`.
   - `OperationDetailView` (`http_method_names = ['delete']`):
     - `DELETE` looks up `pk` among **the current user's alive** operations.
     - If none matches, return 404 `{"detail": "Not found."}`. This covers another user's operation and an already deleted one, so nothing leaks.
     - Otherwise call `soft_delete()` and return `204`.
   - CSRF: logged-in unsafe requests are already checked by `SessionAuthentication`. Do **not** add `csrf_exempt`.

B8. **URLs**: `operations/urls.py` with `app_name = 'operations'`, `''` → `list` and `'<int:pk>/'` → `detail`. Include it in `config/urls.py` as `path('api/operations/', include('operations.urls'))`.

B9. **Config and docs**:
   - Add `"operations"` to `[tool.coverage.run] source` in `pyproject.toml`.
   - README: add API table rows for the new endpoints (including the query params), add `operations/` to the project layout, and note the first project migration.
   - **Leave `core.HealthView`, its tests, the compose healthcheck and the README health docs as they are.** No change to `API_VERSION` (this is an additive change).

B9b. **Session status endpoint** in `accounts`, so the frontend can check the session without a 401:
   - `SessionView(APIView)` in `accounts/views.py`:
     - `permission_classes = [AllowAny]`, `http_method_names = ['get']`.
     - Keeps the default `SessionAuthentication`, so `request.user` is resolved from the cookie.
     - Logged in → `200 {"authenticated": true, "user": UserSerializer(user).data}`.
     - Anonymous → `200 {"authenticated": false, "user": null}`.
     - The view never returns 401 and is not throttled.
   - Route in `accounts/urls.py`: `path('session/', views.SessionView.as_view(), name='session')` → `/api/auth/session/`.
   - Add `Cache-Control: no-store` (e.g. `django.views.decorators.cache.never_cache` via `method_decorator`), so neither browsers nor proxies reuse an answer across login and logout.
   - Leave `GET /api/auth/me/` **unchanged** (it still returns 401 when anonymous). It stays in the contract and keeps its existing tests.
   - Add the endpoint to the README API table.
   - Tests go in `accounts/tests.py` (see Testing strategy).

B10. **API contract file**: write `tasks/calculator/api-contract.md` with exactly what was implemented. It must match the section below, and any deviation must be called out there. The frontend developer stops if it is missing or unclear.

B11. **Tests** in `operations/tests.py`, using `APITestCase`. See Testing strategy.

## API contract requirements

General rules:

- All paths keep the trailing slash. All requests and responses are JSON.
- Authentication is the session cookie (`credentials: 'include'`).
- Every **POST and DELETE** needs `X-CSRFToken` from `GET /api/auth/csrf/`. Fetch a fresh token before each unsafe request, as `auth.ts` does today.
- Unauthenticated requests get `401 {"detail": "Authentication credentials were not provided."}` with `WWW-Authenticate: Session`.
- A CSRF failure gets `403 {"detail": "CSRF Failed: …"}`.

### Operation object

```json
{
  "id": 42,
  "operand_a": "10",
  "operator": "/",
  "operand_b": "3",
  "result": "3.3333333333",
  "created_at": "2026-12-14T10:15:30.123456Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | integer | |
| `operand_a`, `operand_b`, `result` | string | Decimal in plain notation, no exponent, no trailing zeros, `-` for negatives |
| `operator` | string | One of `"+"`, `"-"`, `"*"`, `"/"` |
| `created_at` | string | ISO 8601 UTC (DRF default format) |

### `GET /api/operations/`

Returns the current user's non-deleted operations, newest first (`created_at` desc, then `id` desc), paginated and optionally filtered by date.

Query parameters (all optional):

| Param | Type | Meaning |
|---|---|---|
| `page` | integer ≥ 1 | Page number, default 1 |
| `page_size` | integer 1–100 | Default 10. Values above 100 are clamped to 100 |
| `from` | ISO 8601 datetime with offset | Inclusive lower bound on `created_at` |
| `to` | ISO 8601 datetime with offset | **Exclusive** upper bound on `created_at` |

The frontend turns calendar dates into the user's **local** day boundaries:

- **Single date** `2026-12-14`: `from` = local 2026-12-14 00:00 and `to` = local 2026-12-15 00:00, both sent with their offset, e.g. `from=2026-12-14T00:00:00%2B01:00`. URL-encode the `+` as `%2B`.
- **Range** 2026-12-01 → 2026-12-14 (both days inclusive): `from` = local 12-01 00:00 and `to` = local 12-15 00:00.
- Only one bound may be sent (open-ended range).

Responses:

- 200:

  ```json
  { "operations": [Operation, ...], "count": 37, "page": 2, "page_size": 10, "total_pages": 4 }
  ```

  With no matches: `{"operations": [], "count": 0, "page": 1, "page_size": 10, "total_pages": 0}`.
- 400 for invalid filters:
  - `{"from": ["Datetime has wrong format. …"]}`
  - `{"to": ["Include a timezone offset."]}`
  - `{"non_field_errors": ["\"from\" must be earlier than \"to\"."]}`
- 404 `{"detail": "Invalid page."}` for a page past the end or a non-integer page.
- 401 when not logged in. 405 for PUT/PATCH.

### `POST /api/operations/`

Request:

```json
{ "operand_a": "10", "operator": "/", "operand_b": "3" }
```

- Operands can be JSON **strings** (recommended, which avoids float issues) or numbers. Each has at most 15 integer digits and 10 decimal places. NaN and Infinity are rejected.
- 201 → `{"operation": Operation}`: the stored row, with the backend-calculated `result`.
- 400 → DRF field errors. **Nothing is stored.** Examples:
  - `{"operand_b": ["Cannot divide by zero."]}`
  - `{"operator": ["\"%\" is not a valid choice."]}`
  - `{"operand_a": ["A valid number is required."]}`
  - `{"operand_a": ["Ensure that there are no more than 15 digits before the decimal point."]}`
  - `{"operand_a": ["Ensure that there are no more than 10 decimal places."]}`
  - missing fields → `{"<field>": ["This field is required."]}`
  - `{"non_field_errors": ["Result is out of range."]}`
- 401 when not logged in, 403 on CSRF failure, 415 for non-JSON bodies.

### `DELETE /api/operations/{id}/`

- Soft delete: sets `deleted_at`, and the row is no longer returned by GET.
- 204 with an empty body.
- 404 `{"detail": "Not found."}` when the id does not exist, belongs to another user, or is already deleted.
- 401 when not logged in, 403 on CSRF failure, 405 for GET/PUT/PATCH/POST on this path.

### `GET /api/auth/session/` (new)

Session status for the frontend. It is public and **always 200** while the server works, so a logged-out user produces no 401 (and no browser console error).

- Logged in: `200 {"authenticated": true, "user": {"id": 1, "name": "Ada Lovelace", "email": "ada@example.com"}}`.
- Not logged in, or the session expired: `200 {"authenticated": false, "user": null}`.
- Header `Cache-Control` includes `no-store`.
- 405 for other methods. Needs no CSRF token (GET). Sends cookies with `credentials: 'include'`.

### Unchanged endpoints used by the frontend

`GET /api/auth/csrf/`, `POST /api/auth/login/` and `POST /api/auth/logout/` (204). See `tasks/register-login/api-contract.md`. `GET /api/auth/me/` stays in the backend unchanged (401 when anonymous). The frontend no longer needs it for the session check, and may drop it if Knip flags it as unused. `GET /api/health/` stays on the backend, but the **frontend no longer calls it**.

## Frontend tasks

F1. **Remove the health check from the frontend**:
   - Delete `src/components/HealthStatus.tsx`, `HealthStatus.css`, `HealthStatus.test.tsx`, `src/hooks/useHealthCheck.ts`, `src/api/health.ts` and `src/api/health.test.ts`.
   - Remove `<HealthStatus />` from `App.tsx`.
   - `src/test/fetchMock.ts`: drop `HEALTH_OK` and the default `/api/health/` route in `stubRoutes`. Keep the generic helpers. `client.test.ts` must not depend on health.
   - Delete `e2e/health.spec.ts` and `e2e/health.live.spec.ts`.
   - Port `e2e/robustness.spec.ts` (timeout + Retry, malformed 200, HTML 200, focus after Retry) to target the History load (`GET /api/operations/`) and/or `session/`. The client robustness coverage must survive.
   - In `e2e/mobile.spec.ts`, remove the health-card tests (status card, status text wrapping, Retry font). Move the "Retry is tappable and uses the page font" check to the History load error state.
   - Update comments and README mentions: the `/api/health/` examples in `client.ts` docs and the README structure and test lists. Knip must pass with no orphaned exports such as `HEALTH_OK` or `parseHealthResponse`.

F2. **API client**:
   - Add `deleteJson(path, options)` to `src/api/client.ts`, using the existing `request('DELETE', …)`, and cover it in `client.test.ts`.
   - `getJson` needs query strings. Let callers build the path with `URLSearchParams`, or add a `params` option. Either way, the path keeps its trailing slash before `?`.
   - Move the CSRF helper (`fetchCsrfToken` / `postWithCsrf`) into a shared module, e.g. `src/api/csrf.ts` exporting `sendWithCsrf(method, path, body, options)`, so both `auth.ts` and `operations.ts` can use it.
   - Auth behaviour must not change: the existing `auth.test.ts` must still pass.

F3. **`src/api/operations.ts`**:
   - Types: `Operation`, `Operator = '+' | '-' | '*' | '/'` and `OperationsPage` (`{operations, count, page, pageSize, totalPages}`).
   - Validators in the same style as `parseUserResponse`, throwing `InvalidResponseError` on a mismatch.
   - `listOperations({page, pageSize, from?, to?}, options)`: `from` and `to` are `Date` objects serialized as ISO 8601 with the local offset, not `toISOString()` UTC. UTC would also be correct for the backend, but keep the formatting in one tested helper.
   - `createOperation({operand_a, operator, operand_b}, options)` and `deleteOperation(id, options)`.
   - All requests use `credentials: 'include'`. POST and DELETE get a fresh CSRF token. Operands are sent as strings.
   - Add a helper `dayRange(fromDate: string, toDate: string)`: it takes `YYYY-MM-DD` values from the date inputs and returns local `[from 00:00, (toDate + 1 day) 00:00)` `Date`s. Unit-test it, including DST boundary days.
   - Add unit tests in `operations.test.ts`.

F3b. **Session check through `GET /api/auth/session/`**. This avoids the 401 console error with no cache.
   - **Why:** a `try/catch` cannot hide Chrome's "Failed to load resource: … 401" line. The browser's network layer prints it, and `fetch` does not even throw on a 401. The fix is a request that never returns 401 for a logged-out user, which is what the new backend endpoint (B9b) provides.
   - In `src/api/auth.ts`:
     - Add `fetchSession(options): Promise<User | null>`.
     - It calls `getJson('/api/auth/session/', { credentials: 'include' })` and validates `{authenticated: boolean, user: User | null}`, reusing the `parseUserResponse` checks for the user.
     - `authenticated: true` with no valid user (or the reverse) → `InvalidResponseError`.
     - Returns the user, or `null`.
   - **Hook `useSession()`** replaces `useCurrentUser` and follows the same pattern: abort on unmount, `retry()`.
     - The states are `loading | authenticated (user) | anonymous | error`.
     - The call is wrapped in **`try/catch`**:
       - `NetworkError`, `TimeoutError`, `InvalidResponseError` and 5xx `ApiError`s → the `error` state.
       - `AbortError` is ignored.
     - A logged-out user is the normal 200 `anonymous` result, not an error.
   - Remove `fetchCurrentUser` / `useCurrentUser` and the `/api/auth/me/` frontend code if nothing else uses them (Knip will flag them). The backend endpoint stays.
   - No `localStorage`, no context cache. Each guest or protected page mount does one `session/` check, which is cheap.

F4. **Authenticated layout with the lateral panel** (`src/components/AppLayout.tsx` + `AppLayout.css`):
   - Uses `useSession()` once for the layout. Navigating between Calculator and History stays inside the layout, so the check is not repeated.
     - `anonymous` → `<Navigate to="/login" replace />` (no 401 involved).
     - `loading` → a loading state.
     - `error` → error with Retry (reusing the HomePage focus handling).
     - A 401 from an operations request on these pages (e.g. the session expired while on History) → go to `/login`. This 401 is rare (a real expiry) and acceptable.
   - The side panel is a `<nav aria-label="Main">` with:
     - `NavLink`s **"Calculator"** (`/calculator`) and **"History"** (`/history`), with the active one marked by `aria-current="page"`.
     - The user's name.
     - The **"Log out"** button. Move the logout logic from `HomePage` unchanged:
       - A 401 means already logged out.
       - Other errors go to the snackbar.
       - Success shows an info snackbar "You have been logged out." and goes to `/login`.
   - The content area renders `<Outlet />`.
   - Responsive behaviour:
     - At `md` and above: MUI `Drawer` with `variant="permanent"`.
     - Below `md`: a top bar with a menu button (`aria-label="Open navigation"`) that opens a `variant="temporary"` Drawer, which closes on navigation.
     - No horizontal overflow at 375px.
   - `App.css`: the `.app` max-width and centering must not squeeze the panel layout. Keep the centered card for the auth pages and give the layout a full-width container (History's table needs the width).

F5. **Routing and redirects** (`App.tsx`):
   - Protected layout route: `<Route element={<AppLayout />}>` with `/calculator` → `CalculatorPage` and `/history` → `HistoryPage`.
   - `/home` → `<Navigate to="/calculator" replace />`, so old links keep working. Remove `HomePage.tsx` and move its tests into the AppLayout tests.
   - `LoginPage` success navigates to **`/calculator`** (`replace`).
   - **Logged-in users on `/login` or `/register` go to `/calculator`.** Add a `GuestOnly` wrapper (e.g. `src/components/GuestOnly.tsx`) around both routes. It uses `useSession()`:
     - `authenticated` → `<Navigate to="/calculator" replace />`.
     - `anonymous` → render the page. `session/` answered 200, so there is **no console error**.
     - Any error (network, 5xx, invalid response; caught in `try/catch`) → render the page anyway, so the user is never blocked from logging in.
     - `loading` → a short "Loading…" placeholder, not the form, so the form does not flash.
     - `/` and `*` keep redirecting to `/login`, so they follow the same rule.
   - Keep the `<h1>AI Calculator</h1>` app heading.

F6. **`CalculatorPage`** (`src/pages/CalculatorPage.tsx` + CSS + test):
   - Display: an output with `aria-live="polite"` showing the current entry, the pending expression (e.g. `12 ×`) and then the result.
   - Buttons with accessible names: digits `0`–`9`, `.` ("Decimal point"), `+` ("Add"), `−` ("Subtract"), `×` ("Multiply"), `÷` ("Divide"), `=` ("Equals") and `C` ("Clear"). Keyboard input is optional (nice to have).
   - Flow:
     1. The user enters `operand_a`, picks an operator, enters `operand_b` and presses `=`.
     2. `createOperation` is called, and `operation.result` from the response is shown.
     3. The result can be used as the next `operand_a` (chaining).
     4. While the request is in flight, `=` is disabled and the display shows "Calculating…".
   - **Feedback on failed operations** (nothing is stored):
     - **400 from the backend** (e.g. "Cannot divide by zero.", too many digits, result out of range): show an inline error message in the calculator (`role="alert"`, the display marked as error) **and** an error snackbar with the same text. Keep the operands so the user can correct them. Clearing or editing removes the error.
     - **Network / timeout:** inline "Could not reach the server. The operation was not saved." plus a snackbar with **Retry**, which re-sends the same operation.
     - **401:** redirect to `/login` (session expired).
     - **403 CSRF / 5xx:** inline + snackbar message, reusing the `toFormErrors` wording and saying the operation was not saved.
     - **Client-side guards before sending** (no request is made): `=` with a missing operand or operator does nothing. Input beyond 15 integer digits or 10 decimals is blocked. Dividing by a literal `0` may be left to the backend so that the message is the same.
   - Display operators with symbols (`×`, `÷`, `−`) but send `*`, `/`, `-`.

F7. **`HistoryPage`** (`src/pages/HistoryPage.tsx` + CSS + test):
   - **Data:**
     - A hook `useOperations({page, pageSize, from, to})` following the `useCurrentUser` pattern: abort on change or unmount, and `retry()`.
     - Keep `page`, `page_size` and the date filter (`date`, or `from` + `to`) in the **URL search params** (`useSearchParams`), e.g. `/history?page=2&from=2026-12-01&to=2026-12-14` or `/history?date=2026-12-14`. Reload and back/forward then keep the view. The URL holds date-only values (`YYYY-MM-DD`); `dayRange` converts them for the API.
   - **Filter bar:**
     - A **checkbox "Date range"** (MUI `Checkbox` + `FormControlLabel`), unchecked by default.
       - **Unchecked:** **one** date field, **"Date"**. The filter covers that single local day: `from` = day 00:00 and `to` = next day 00:00.
       - **Checked:** **two** date fields, **"From"** and **"To"**. Both days are inclusive (`to` = the day after "To" at 00:00). Both fields are required in range mode.
       - When switching modes, carry the value over: single → range puts the date into "From"; range → single keeps "From".
     - **The fields are date-only:**
       - Use `TextField type="date"`, which shows the browser's native date picker with no time part.
       - The values are `YYYY-MM-DD` strings, and the URL stores only `YYYY-MM-DD`.
       - Never show or accept a time.
       - Validate the format (`/^\d{4}-\d{2}-\d{2}$/` plus a real calendar date). An invalid value in the URL is ignored and the filter is cleared.
       - Set the `max` attribute to today. Future dates are allowed by the backend but are pointless.
     - **"Apply" and "Clear" buttons.** Apply resets to page 1. Clear removes the filter, unchecks the checkbox and resets to page 1.
     - **Client-side validation, with no request sent:**
       - An empty date in single mode → "Choose a date."
       - A missing From or To in range mode → "Choose both dates."
       - From > To → "From must be on or before To."
       - Errors show inline under the field (`helperText`, `error`).
     - **URL params:**
       - Single mode: `?date=2026-12-14`.
       - Range mode: `?from=2026-12-01&to=2026-12-14`.
       - The checkbox state is derived from which params are present.
       - The frontend always converts dates to the API's `from`/`to` datetimes with the local offset via `dayRange()`.
   - **Table** (MUI `Table`):
     - Columns: **Date** (local date and time of `created_at`), **Operation** (e.g. `10 ÷ 3`), **Result** and **Actions** (a Delete button).
     - Accessible: a `<caption>` or `aria-label`, and `scope="col"` headers.
   - **Pagination:** MUI `TablePagination` driven by the backend `count`/`page`, with rows-per-page options 10, 25 and 50. Changing the page or page size triggers a new request. A 404 "Invalid page." (e.g. a stale URL) resets to page 1.
   - **States:**
     - Loading: keep the previous rows dimmed, or show a skeleton.
     - Error: message + Retry.
     - Empty: "No operations yet." without filters, "No operations in this date range." with filters.
     - Filter 400s from the backend show inline under the filter bar.
   - **Delete with confirmation:**
     1. The Delete button (`aria-label="Delete 10 ÷ 3 = 3.3333333333"`) opens an MUI `Dialog` titled "Delete operation?". It shows the operation and has the buttons **"Cancel"** and **"Delete"**.
     2. Cancel or Escape closes the dialog without a request and returns focus to the row's Delete button.
     3. Confirm sends `deleteOperation(id)`. Both buttons are disabled and the dialog shows "Deleting…" while the request runs.
     4. On success: close the dialog, show the snackbar "Operation deleted.", and **refetch the current page**. If the page is now empty and page > 1, go to the previous page.
     5. A 404 is treated as already gone: same as success, refetch.
     6. Other errors keep the dialog open with an inline error, show an error snackbar, and leave the row in place.
     7. Afterwards focus goes to the table heading or the next row's Delete button.

F8. **Docs**: update the README (structure, routes, test list, the health check removed from the UI).

## Dependencies and execution order

1. **Backend B1–B10 first.** It defines the contract, and the frontend prompt stops if `tasks/calculator/api-contract.md` is missing.
2. **Frontend work that can run in parallel** (no dependency on the new endpoints):
   - F1 (health removal)
   - F2 (DELETE, query strings, CSRF refactor)
   - F3b (session check; it needs only B9b, which is small and should be done first in the backend)
   - F4/F5 (layout, routing, the `GuestOnly` redirect for `/login` and `/register`, the logout move)
   - The keypad UI state in F6
   - The table/filter/dialog UI shell in F7, with mocked data
3. **Frontend integration once the contract file exists:** F3, then the F6 submit and error feedback, then the F7 data, pagination, filter and delete.
4. **Backend B11 tests** are written alongside B1–B10. The backend must be green before the live e2e tests.
5. **Live e2e last.** It needs the backend running on `127.0.0.1:8000` with the new migration applied; the container applies migrations on start.

Cross-repo coupling points:

- Field names `operand_a`, `operator`, `operand_b`, `result`, `created_at`.
- Wrapper keys `operations` / `operation` and the pagination fields `count`, `page`, `page_size`, `total_pages`.
- Query params `page`, `page_size`, `from` (inclusive), `to` (exclusive), as datetimes with an offset.
- Decimals as strings, the trailing slash, CSRF on DELETE, and 404 on an already deleted operation or an invalid page.

## Testing strategy

### Backend (`operations/tests.py`, `APITestCase`, PostgreSQL)

Commands:

- `uv run python manage.py test`
- `uv run coverage run manage.py test && uv run coverage report` (≥ 80%)
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run python manage.py makemigrations --check --dry-run`

The tests can also run in the container: `docker compose exec backend python manage.py test`.

Test cases:

- **URL resolution:** `reverse('operations:list')` and `reverse('operations:detail', args=[1])`.
- **`compute()`:**
  - Each operator, negatives and decimals.
  - `0.1 + 0.2 = 0.3` (no float error).
  - `10 / 3 = 3.3333333333` (rounding).
  - Division by zero.
  - `-0` → `0`.
  - Output formatting: no exponent (`100`, never `1E+2`) and trailing zeros stripped.
- **POST:**
  - 201 shape, and the stored row has `user` = the requester and a null `deleted_at`.
  - String and number operands.
  - Invalid operator, non-numeric input, NaN/Infinity, too many digits, missing fields.
  - Division by zero → 400 and **no row created**.
  - 401 anonymous, 415 form-encoded, 308 without the trailing slash.
- **GET list:**
  - Only the requester's operations; soft-deleted ones excluded; newest first.
  - Never exposes `user` or `deleted_at`.
  - Pagination: default 10, `page_size`, clamped to 100, `count`/`page`/`total_pages`, the empty result shape, 404 for a page past the end and for `page=abc`.
  - Date filter, with rows created at controlled times (patch `timezone.now` or update `created_at` after creation):
    - `from` only, `to` only, both.
    - `from` inclusive and `to` exclusive at the exact boundary.
    - Offsets other than UTC (e.g. `+05:00`) are applied correctly.
    - Naive datetime → 400, invalid format → 400, `from >= to` → 400.
    - The filter combined with pagination (`count` reflects the filter).
  - 401 anonymous.
- **DELETE:**
  - 204 with an empty body; the row is still in the DB with `deleted_at` set and is gone from GET.
  - A second DELETE → 404.
  - Another user's operation → 404 and unchanged. Unknown id → 404.
  - 401 anonymous, 405 for other methods.
- **CSRF** (`APIClient(enforce_csrf_checks=True)`, logged in): POST and DELETE without a token → 403 and no change. With a token from `/api/auth/csrf/` → success.
- **`GET /api/auth/session/`** (in `accounts/tests.py`):
  - URL resolves (`accounts:session`).
  - Anonymous → 200 `{"authenticated": false, "user": null}` and **not** 401.
  - Logged in → 200 with the user (no password).
  - After logout → `authenticated: false`.
  - `Cache-Control` contains `no-store`.
  - POST → 405.
  - Not throttled (many calls stay 200).
  - Works with `enforce_csrf_checks=True` (GET needs no token).
- The existing `core` (health) and `accounts` tests (including `me/`) stay green and unchanged.

### Frontend unit (Vitest)

Commands: `pnpm test`, `pnpm test:coverage` (80% thresholds), `pnpm lint`, `pnpm typecheck`, `pnpm knip` and `pnpm format:check`.

Test cases:

- **`client.test.ts`:** the DELETE helper (method, credentials, headers, 204 → `undefined`, error mapping) and query-string paths.
- **`operations.test.ts`:**
  - Request paths and query params (with `+` encoded).
  - CSRF before POST/DELETE, `credentials: 'include'`, operands sent as strings.
  - The validators reject malformed bodies, including pagination fields.
  - `dayRange` for a single day, a range, open bounds and DST days.
- **`auth.test.ts`:** still passes after the CSRF refactor.
- **`AppLayout.test.tsx`** (replaces `HomePage.test.tsx`):
  - The panel shows the Calculator/History links and Log out, with the active link marked.
  - `session/` anonymous → `/login`.
  - Logout flows: success, 401, 500.
  - `session/` error + Retry + focus.
  - `/home` → `/calculator`.
  - Navigating `/calculator` ↔ `/history` does not call `session/` again.
  - A 401 from `GET /api/operations/` → `/login`.
- **`auth.test.ts` / `useSession`:**
  - `fetchSession` returns the user or `null`.
  - The validator rejects inconsistent bodies (`authenticated: true` with `user: null`, missing fields).
  - `credentials: 'include'`.
  - Network error / timeout / 500 → the `error` state (caught, no crash). Abort on unmount is ignored.
- **`GuestOnly` / `App.test.tsx`:**
  - `/login` and `/register` with `session/` authenticated → `/calculator`.
  - `/` with a session → `/calculator`.
  - Anonymous → the form.
  - `session/` unreachable → the form is still shown and usable.
  - No "Backend status" anywhere, and no `/api/health/` or `/api/auth/me/` calls.
- **`CalculatorPage.test.tsx`:**
  - The keypad builds the expression; `=` POSTs the right body and shows the backend result.
  - Chaining and Clear.
  - `=` is disabled while pending.
  - Error feedback:
    - Division-by-zero 400 → inline alert + snackbar, operands kept.
    - Digit-limit 400.
    - Network error → inline message + snackbar Retry that re-sends.
    - 500 → message saying the operation was not saved.
    - 401 → `/login`.
  - Incomplete input sends no request.
- **`HistoryPage.test.tsx`:**
  - Loading, empty (with and without filters), table rows and formatting.
  - Pagination: page change and page-size change trigger requests with the right params.
  - A 404 invalid page resets to page 1.
  - Filter:
    - The checkbox is unchecked by default and shows one "Date" field. Checking it shows "From" and "To", carrying the value over. Unchecking returns to one field.
    - The inputs are `type="date"` (date only).
    - Single date → `from` = local day start and `to` = next local day start. Range → `to` = the day after "To".
    - Empty date, a missing From/To and From > To each show their inline message, with no request.
    - Clear removes the filter and unchecks the box.
    - `?date=` and `?from=&to=` restore the right mode. An invalid date in the URL is ignored.
  - Delete:
    - The button opens the dialog.
    - Cancel sends no request and returns focus.
    - Confirm sends DELETE, then shows the snackbar and refetches.
    - Deleting the last row of the last page moves to the previous page.
    - 404 is treated as success.
    - 500 keeps the dialog open with an error and keeps the row.
  - Load error + Retry.
- **`fetchMock.ts`:** no health default. Add operation and page fixtures.

### Playwright: mocked backend (project `chromium`, `pnpm test:e2e`)

New specs:

- **`e2e/calculator.spec.ts`:**
  - After a mocked login, the user lands on `/calculator` with the side panel (Calculator, History, Log out).
  - `12 × 3` sends the POST body `{"operand_a":"12","operator":"*","operand_b":"3"}` + `X-CSRFToken`, and the display shows `36`.
  - Division by zero shows the backend message inline and in the snackbar.
  - An unreachable backend shows "not saved" + Retry, and Retry succeeds.
  - Navigation via the panel to `/history` and back.
  - A logged-in user visiting `/login` or `/register` is redirected to `/calculator`.
- **New `e2e/session.spec.ts`:**
  - With `session/` mocked as anonymous (200), opening `/`, `/login`, `/register` and `/calculator` produces **no console errors**. `/calculator` ends on `/login`. The "no console errors" assertions stay strict, with no 401 exception.
  - With `session/` authenticated, `/login` and `/register` redirect to `/calculator`.
  - With `session/` aborted (unreachable), `/login` still shows the form.
- **`e2e/history.spec.ts`:**
  - The table renders the mocked page.
  - Next page sends `page=2`; the page-size change is sent too.
  - Date filter:
    - Single date (checkbox off, one date input) sends a one-day `from`/`to`.
    - Checking "Date range" shows two date inputs and sends the range.
    - From > To shows an inline error with no request.
    - The inputs have `type="date"`.
  - Delete: the dialog opens; Cancel sends no request; Confirm sends `DELETE /api/operations/{id}/` with `X-CSRFToken`, then the row is gone, the snackbar shows and the list refetches.
  - A failed delete keeps the row and shows an error.
  - Empty states.

Updated specs:

- **`e2e/auth.spec.ts`:**
  - `/home` expectations become `/calculator` and the panel.
  - Remove the health mocks and the `getByRole('status')` health assertions.
  - The "/ redirects…" test now expects only `GET /api/auth/session/` (no health, no `me/`) and no console errors.
  - The mocks replace `me` with `session` (`{authenticated, user}`).
- **`e2e/robustness.spec.ts`:** ported onto `GET /api/operations/` and `session/` (timeout + Retry, malformed 200, HTML 200, focus).
- **`e2e/mobile.spec.ts`:**
  - Drop the health-card tests.
  - Add, at 375px: the panel is collapsed behind the menu button and opens/closes; the calculator buttons are ≥ 24px targets; the History table and filters fit (the table may scroll inside its own container, but the page has no horizontal overflow); the confirmation dialog fits.
  - Keep the login/register/pop-up checks and adapt `/home` to `/calculator`.

Removed: `e2e/health.spec.ts`.

`pnpm test:e2e` must pass with **no console errors**. A logged-out visit gets 200 from `session/`, so no 401 exception is needed in the assertions.

### Playwright: live backend (project `live`, `pnpm test:e2e:live`)

- Delete `e2e/health.live.spec.ts`.
- `e2e/auth.live.spec.ts`:
  - After login, expect `/calculator`. Log out from the panel.
  - Visiting `/login` or `/register` while logged in redirects to `/calculator`.
  - A fresh page on `/login` logs no console errors.
- **New `e2e/calculator.live.spec.ts`:**
  1. Register and log in one fresh `e2e-<timestamp>@example.com` user.
  2. Compute `7 + 5` → `12`, then `8 ÷ 0` → error feedback, and check nothing was stored.
  3. Open History: one row `7 + 5 = 12`. Single-date filter on today: the row is shown. Single-date filter on a past date: the empty state. A range ending today: the row is shown.
  4. Reload: the row persists.
  5. Delete it, cancelling first, then confirming.
  6. Reload: it stays gone.
  7. Log out.
- Mind the register throttle (20/hour per IP): reuse one user per spec file.
- This needs the backend running with the migration applied. If it is not running, report **NOT RUN** with the reason.

## Acceptance criteria

1. After a successful login the user lands on `/calculator`. `/home` redirects there.
2. A logged-in user who opens `/login`, `/register` or `/` is redirected to `/calculator`. A logged-out user sees the form. If the session check fails (backend unreachable), the form is still shown.
2a. The session is checked with `GET /api/auth/session/`, which returns 200 for both logged-in and logged-out users. A logged-out user opening `/`, `/login`, `/register` or a protected page sees **no** browser console error. Network failures of the check are caught and handled: guest pages still show the form, and protected pages show Retry.
3. Every authenticated page shows a side panel with "Calculator" and "History" links (current one marked) and a "Log out" button that ends the session and returns to `/login` with "You have been logged out.".
4. Unauthenticated access to `/calculator` or `/history` redirects to `/login`.
5. The calculator supports `+ − × ÷` on decimal numbers. Pressing `=` stores the operation via `POST /api/operations/` and displays the backend's result.
6. Failed operations (division by zero, invalid or too-large numbers, result out of range, server unreachable, server error) are not stored, and the user sees an inline message and a snackbar explaining what went wrong. A network failure offers Retry.
7. `/history` shows a table (Date, Operation, Result, Actions) of only the current user's non-deleted operations, newest first, with backend pagination (page and rows-per-page). The data persists across reloads and sessions.
8. History can be filtered with **date-only** fields:
   - With the "Date range" checkbox off, one "Date" field filters a single day.
   - With it on, "From" and "To" filter a range, both days inclusive.
   - Filtering uses the user's local days.
   - Filter, mode and page survive a reload via the URL.
   - Empty or invalid input (From > To) is reported inline without a request.
9. Deleting an operation requires confirming a dialog. Cancel changes nothing. After confirming, the row disappears and the current page is refreshed. In the database the row still exists with `deleted_at` set, and it never reappears. Users cannot see or delete other users' operations (404).
10. POST/DELETE without a valid CSRF token are rejected (403).
11. The "Backend status" card and all frontend health-check code and tests are gone, and the frontend makes no `/api/health/` requests. The backend `GET /api/health/` endpoint and the Docker healthcheck are unchanged.
12. The layout works at 375px: collapsible panel, no page-level horizontal scroll, ≥ 24px targets, and the table and dialog are usable.
13. Backend: tests, ruff, format, mypy and the migrations check pass, and coverage is ≥ 80% including `operations`.
14. Frontend: unit tests, coverage thresholds, lint, typecheck, knip, prettier and `pnpm test:e2e` pass. `pnpm test:e2e:live` passes against a running backend, or is reported NOT RUN with the reason.
15. The READMEs and `tasks/calculator/api-contract.md` describe the as-built behaviour.
16. Nothing is committed or pushed. Changes stay in the two worktrees, plus the contract file.

## Decisions (answered 2026-12-14)

| # | Question | Decision |
|---|---|---|
| Q1 | Remove the healthcheck: frontend or backend? | **Frontend only.** The backend endpoint stays. |
| Q2 | Calculator scope | **Simple calculator**: two-number `+ − × ÷` operations, calculated on the backend |
| Q3 | Delete UX | **Confirmation required** (dialog) |
| Q4 | History size | **Table with backend pagination**, filterable by **a date or a date range** |
| Q5 | Failed operations | Not stored; **give the user feedback** (inline + snackbar, Retry on network errors) |
| Q6 | Logged-in user opens `/login` | **Redirect to the home page, the calculator** (`/calculator`) |
| Q7 | Naming | **History** (`/history`) |
| Q8 | `/register` while logged in | **Redirect to `/calculator`** too |
| Q9 | Page size | **10 by default**, 10/25/50 selectable |
| Q10 | Single date vs range | **"Date range" checkbox**: off → one date field, on → From/To fields. **Date-only** inputs |
| — | Console error from the `me/` 401 | A `try/catch` cannot hide the browser's network log line. **New backend endpoint `GET /api/auth/session/` that always answers 200** (`authenticated` true/false), plus `try/catch` on the frontend for network errors (B9b, F3b). No frontend cache |

## Risks and questions

No open questions remain.

Risks:

- **The session endpoint is public:** it must reveal nothing beyond the requester's own user (same fields as `me/`). It must not be cached (`no-store`), or a proxy or the browser could serve a stale "logged in" answer after logout. A 401 can still appear in the console when a session expires **during** use (e.g. an operations request on History). That is a real error, rare and acceptable.

- **Time zones:** the backend stores UTC, but users think in local days. The frontend must send local day boundaries with an offset (the `dayRange` helper) or results near midnight will be wrong. Both sides need boundary tests.
- **Removing the frontend `me/` code:** the existing `auth.live.spec.ts` and unit tests mock `me/`. Switch them to `session/` together with the code, or Knip and the tests will fail.
- **First project migration:** the CI migrations check and the container's auto-migrate must both work. The coverage `source` must include the new app.
- **Decimal formatting:** DRF's `normalize_output` can emit exponent notation (`1E+2`). A custom field and tests are needed.
- **The CSRF refactor** in `auth.ts` could break login/logout. The existing `auth.test.ts` and `auth.spec.ts` guard it.
- **Pagination after deletes:** deleting the last row on the last page must step back a page, and concurrent deletes in another tab can produce "Invalid page." (404). The frontend resets to page 1.
- **Removing health also removes the frontend's main robustness e2e target.** `robustness.spec.ts` must be ported, not deleted, or client error-path coverage drops (and Vitest coverage may fall under 80%).
- **Knip** fails on leftover exports after the health removal.
- **Layout change:** `.app` max-width 48rem and centering can break the auth page styling, the mobile tests, or the table width. Verify each.
- **Live e2e:** more register calls per run against the 20/hour per-IP throttle. The SameSite=Lax cookie needs the page and the API on the same host (`127.0.0.1`).
- **React StrictMode** double-runs effects in development. The History and `GuestOnly` loads must abort correctly, and `=` must not POST twice.
