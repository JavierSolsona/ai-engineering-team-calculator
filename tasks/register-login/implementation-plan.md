# Implementation Plan

Feature: **register-login** (revision 3: includes the human answers to the questions from revisions 1 and 2)
Backend worktree: `workspaces/register-login/backend` (branch `ai/register-login-backend`, base `1ae1f05`)
Frontend worktree: `workspaces/register-login/frontend` (branch `ai/register-login-frontend`, base `225a1b1`)

### Decisions approved by the human (revision 2)

| # | Decision |
|---|---|
| D1 | The backend uses **Django REST Framework** (DRF) for the new endpoints. |
| D2 | Frontend: import **only the UI components used** (per-component path imports, no barrel import of the whole library). |
| D3 | **Login uses email + password** (not name). The name is only shown, not used to log in, and does not need to be unique. |
| D4 | UI library: **Material UI** (`@mui/material`). shadcn/ui was also acceptable, and both are actively maintained (see Risks R9). |
| D5 | After registering, go to **Login** with a **success message**. Errors are handled cleanly: validation errors appear **inside the form under each field**, and backend errors also show a **pop-up (snackbar)**. |
| D6 | Keep Django's extra password validators (common, all-numeric, too similar to the user's attributes) on top of the 16-character minimum. |
| D7 | Password hashing: Django default **PBKDF2-SHA256**. |
| D8 | Router: **`react-router`** (it was compared with TanStack Router; see F1). |
| D9 | **Logout is in scope**: a backend endpoint plus a "Log out" button on Home. |
| D10 | Keep the shared shell (`AI Calculator` heading + backend status card) on every page, Home included. |
| D11 | (rev 3) **Move `/api/health/` to DRF too**, keeping its external contract exactly as it is (B5a). |
| D12 | (rev 3) **DRF throttling on login and register** (B1, B5). The frontend handles 429 (F3, F5). |
| D13 | (rev 3) **Email at most 50 characters**, in the backend and the frontend. |
| D14 | (rev 3) **Retry when the backend does not answer**: always started by the user (a Retry button), never automatic. See F5 for the reasoning. |

## Feature overview

- **Register**: `name`, `email`, `password`.
  - `name`: required, 3 to 150 characters after trimming. Not unique.
  - `email`: required, valid email, at most **50** characters (D13), unique (case-insensitive).
  - `password`: required, at least 16 characters, plus Django's password validators.
  - The same rules are checked in the frontend and in the backend. The backend is authoritative.
- **Login**: `email` + `password`. Creates a Django session.
- **Home** (`/home`): shows only the logged-in user's **name** and a **Log out** button, inside the existing app shell.
- **Logout**: ends the session and returns to Login with a message.
- **Passwords** are stored only as salted PBKDF2-SHA256 hashes and never returned or logged.
- **Error UX**: client-side errors appear inline under each field. Backend errors appear inline when they belong to a field, and also as a snackbar pop-up. Network, timeout and server errors appear as a snackbar.

- **Rate limiting**: login and register are throttled per client IP. The UI shows a clear "too many attempts" message.
- **Health endpoint**: moved to DRF with no visible change for clients.

Out of scope unless approved: password reset, email verification, "remember me", profile editing, account lockout.

## Existing architecture

### Backend (`ai-calculator-back`)

- Django 6.1, Python 3.12, managed by **uv** (`pyproject.toml`, `uv.lock`). Runtime dependencies today: `dj-database-url`, `Django`, `django-cors-headers`, `python-dotenv`. **DRF is not installed yet.**
- `config/settings.py` reads its values from environment variables through the `config/env.py` helpers (`env_bool`, `env_int`, `env_list`). `config/urls.py` mounts `path('api/', include('core.urls'))`.
- `core/`: `views.health` (a plain Django view, `GET/HEAD /api/health/`, `API_VERSION = '1'`); `middleware.SlashRedirectCommonMiddleware` (missing trailing slash: 301 for GET/HEAD, 308 for other methods); `tests.py` (`SimpleTestCase`).
- Installed already: `django.contrib.auth`, `sessions`, `SessionMiddleware`, `CsrfViewMiddleware`, `AuthenticationMiddleware`, `corsheaders`.
- **Missing for cookie auth**: `CORS_ALLOW_CREDENTIALS` (off) and `CSRF_TRUSTED_ORIGINS` (empty by default).
- `AUTH_PASSWORD_VALIDATORS`: Django defaults (minimum 8).
- Database: SQLite `db.sqlite3` by default. No project models or migrations. The developer's local DB has very likely already run the `auth` migrations, so **swapping in a custom user model is not safe** (it would need a DB reset, which the team rules forbid). Use the built-in `auth.User`.
- Quality gates: `ruff check`, `ruff format --check`, `mypy .` (django-stubs plugin), coverage `fail_under = 80` with `source = ["config", "core"]`, `makemigrations --check --dry-run`, `check --deploy`.

### Frontend (`ai-calculator-front`)

- React 19, TypeScript 6, Vite 8, pnpm 11. No router, no UI library, no state library. Plain CSS with variables (light and dark) in `src/index.css`, and co-located component CSS.
- `src/api/client.ts`: `getJson` (GET only, 10 s timeout) and typed errors `ApiError` (error body never parsed), `NetworkError`, `TimeoutError`, `InvalidResponseError`. `API_BASE_URL` comes from `VITE_API_BASE_URL` (dev default `http://localhost:8000`).
- `src/api/health.ts`: endpoint module with a shape check (`parseHealthResponse`). New endpoint modules follow this pattern.
- `src/hooks/useHealthCheck.ts`: data hook with a discriminated-union state and abort on unmount. New hooks follow this pattern.
- `src/components/HealthStatus.tsx` (+ CSS, test): accessible card with `role="status"` and `role="alert"`.
- `src/App.tsx`: `<main className="app">`, `<h1>AI Calculator</h1>`, `<HealthStatus />`.
- Unit tests: Vitest + Testing Library + `src/test/fetchMock.ts`, with an 80% coverage threshold on all four metrics.
- Playwright (`e2e/`, base URL `http://127.0.0.1:5173`):
  - project `chromium`: `*.spec.ts`, backend mocked (`health.spec.ts`, `robustness.spec.ts`, `mobile.spec.ts`).
  - project `live`: `*.live.spec.ts` against real Django on `:8000` (`health.live.spec.ts`).
- Quality gates: Prettier, `tsc -b`, ESLint (strictTypeChecked + jsx-a11y), **Knip** (unused files, exports and dependencies), coverage, build, mocked e2e.

### Repositories that change

**Both.** The backend adds the DRF auth API. The frontend adds routing, MUI forms, notifications and the API client. The frontend depends on the backend contract (`api-contract.md`).

## Backend tasks

All work happens in `workspaces/register-login/backend`.

**B0. Dependencies (uv)**
- `uv add "djangorestframework~=3.17"` (runtime) and `uv add --dev djangorestframework-stubs` (mypy types, in the version line matching DRF and django-stubs).
- **Compatibility gate**: I could not confirm that DRF officially supports **Django 6.1** (R8). After installing, run the existing test suite and `check`. If DRF fails to resolve or breaks on Django 6.1, **stop and report**. Do not downgrade Django or vendor DRF.

**B1. Settings (`config/settings.py`)**
- `INSTALLED_APPS`: add `'rest_framework'` (Third party) and `'accounts'` (Local apps).
- `REST_FRAMEWORK`:
  - `DEFAULT_AUTHENTICATION_CLASSES`: `['accounts.authentication.SessionAuthentication']` (B3).
  - `DEFAULT_PERMISSION_CLASSES`: `['rest_framework.permissions.IsAuthenticated']` (secure by default; public views opt out with `AllowAny`).
  - `DEFAULT_RENDERER_CLASSES`: `['rest_framework.renderers.JSONRenderer']` (no browsable API, so no templates or static files are added).
  - `DEFAULT_PARSER_CLASSES`: `['rest_framework.parsers.JSONParser']`.
  - `DEFAULT_THROTTLE_RATES` (D12): `'auth_login': env('AUTH_LOGIN_THROTTLE_RATE', '5/min')` and `'auth_register': env('AUTH_REGISTER_THROTTLE_RATE', '20/hour')`. Read them with `os.environ.get` in the style of `config/env.py`, and document both variables in the README.
  - `NUM_PROXIES`: `env_int('DRF_NUM_PROXIES', 0)`. With `0`, DRF identifies the client by `REMOTE_ADDR` and **ignores `X-Forwarded-For`**, which a client could fake to avoid the limit. Set it to the number of trusted proxies when deployed behind one (R10).
  - No default throttle classes. Throttling is set per view, and only on login and register.
- `AUTH_PASSWORD_VALIDATORS`: `MinimumLengthValidator` with `OPTIONS: {'min_length': 16}`. Keep the other three validators (D6).
- `CORS_ALLOW_CREDENTIALS = True`.
- `CSRF_TRUSTED_ORIGINS = env_list('CSRF_TRUSTED_ORIGINS', <same default string as CORS_ALLOWED_ORIGINS>)`. Without it, Django rejects cross-origin POSTs with 403 "Origin checking failed".
- Keep the PBKDF2 hasher (D7), `SameSite=Lax` and HttpOnly session cookie defaults.
- Update `README.md` (variables table, API table, the new DRF dependency) and `.env.example` if it lists `CSRF_TRUSTED_ORIGINS`. Never read or create `.env`.

**B2. New `accounts` app** (`apps.py`, `authentication.py`, `serializers.py`, `views.py`, `urls.py` with `app_name = 'accounts'`, `tests.py`). Mount it in `config/urls.py` with `path('api/auth/', include('accounts.urls'))`. Add `"accounts"` to coverage `source` in `pyproject.toml`.
- **User storage** (built-in `auth.User`, **no migrations**):
  - `username` holds the normalized email: trimmed and **fully lower-cased**. `username` is unique at database level, which gives case-insensitive email uniqueness for free.
  - `email` holds the same normalized email.
  - `first_name` holds the name.
  - The email limit is **50** characters (D13), well within `username`'s 150-character column.
- `UserSerializer` (read-only): `id`, `name` (source `first_name`), `email`.

**B3. `accounts/authentication.py`**
- `class SessionAuthentication(rest_framework.authentication.SessionAuthentication)` with `authenticate_header()` returning `'Session'`. With this, unauthenticated requests get **401** (with `WWW-Authenticate: Session`) instead of DRF's default 403. That lets the frontend tell "not logged in" (401) apart from "forbidden or CSRF" (403).
- `class CsrfEnforcedMixin` (for the `AllowAny` POST views): DRF's `APIView` is `csrf_exempt`, and `SessionAuthentication` only checks CSRF for **already authenticated** users. Register and login must still be CSRF-protected (against login CSRF), so this mixin overrides `initial()` to call `SessionAuthentication().enforce_csrf(request)` for every unsafe method. A failure returns a JSON 403 `{"detail": "CSRF Failed: …"}`.
- **Never** use `csrf_exempt` on a POST view.

**B4. Serializers (`accounts/serializers.py`)**
- `RegisterSerializer`:
  - `name = CharField(min_length=3, max_length=150, trim_whitespace=True)`.
  - `email = EmailField(max_length=50)`, normalized to lower case. `validate_email` rejects an existing `username` with the message "An account with this email already exists."
  - `password = CharField(min_length=16, write_only=True, trim_whitespace=False, style={'input_type': 'password'})`.
  - `validate()` calls `django.contrib.auth.password_validation.validate_password(password, user=User(username=email, email=email, first_name=name))` and maps its `ValidationError` to the `password` field.
  - `create()` calls `User.objects.create_user(username=email, email=email, password=password, first_name=name)`. An `IntegrityError` from a race becomes the same `email` "already exists" error.
- `LoginSerializer`: `email = EmailField()` (normalized to lower case) and `password = CharField(write_only=True, trim_whitespace=False)`. Fields are only required; no length rules, so the response does not reveal the policy.
- Messages are clear English sentences, because they are shown in the UI.

**B5. Views (`accounts/views.py`, DRF `APIView` classes)**

| View | Path | Permission | Behaviour |
|---|---|---|---|
| `CsrfView` | `GET csrf/` | `AllowAny` | `@method_decorator(ensure_csrf_cookie)`; returns `{"csrfToken": get_token(request)}` |
| `RegisterView` | `POST register/` | `AllowAny`, `CsrfEnforcedMixin`, `ScopedRateThrottle` scope `auth_register` | validate and create; returns **201** `{"user": …}`; **does not log in** |
| `LoginView` | `POST login/` | `AllowAny`, `CsrfEnforcedMixin`, `ScopedRateThrottle` scope `auth_login` | validate, `authenticate(request, username=email, password=password)` (ModelBackend runs the hasher even for unknown users, so timing is the same). Wrong credentials: raise `AuthenticationFailed('Invalid email or password.')`, which returns 401. Success: `django.contrib.auth.login()`, returns 200 `{"user": …}` |
| `LogoutView` | `POST logout/` | `IsAuthenticated` (CSRF checked by `SessionAuthentication`) | `django.contrib.auth.logout()`; returns **204** |
| `MeView` | `GET me/` | `IsAuthenticated` | 200 `{"user": …}` |

- `http_method_names` is limited to what each view needs, so other methods get 405 with `Allow`.
- Never return or log the password or its hash.
- **Throttling** (D12):
  - It counts **every** request to the scope (successful or not), per client IP.
  - When the limit is exceeded, DRF returns **429** `{"detail": "Request was throttled. Expected available in N seconds."}` with a `Retry-After: N` header.
  - Throttle state lives in Django's cache. No `CACHES` is configured, so it uses the default local-memory cache: per process, reset on restart (R10).

**B5a. Move health to DRF (D11)**, in `core/views.py`:
- `class HealthView(APIView)` with:
  - `authentication_classes = []` and `permission_classes = [AllowAny]` (no session or CSRF involvement, public).
  - `throttle_classes = []`.
  - `http_method_names = ['get', 'head']`. DRF then answers every other method, **including OPTIONS**, with 405 and `Allow: GET, HEAD`. Without this, DRF answers OPTIONS with a 200 metadata response, which would break the current test.
  - `get()` returns `Response({'status': 'ok', 'service': 'ai-calculator-back', 'version': API_VERSION})`.
- `core/urls.py`: `path('health/', views.HealthView.as_view(), name='health')`. The URL name `core:health` stays.
- Remove the `@csrf_exempt` / `@require_safe` decorators and their comment. DRF views are CSRF-exempt by design, and `http_method_names` does the method check.
- **The contract must not change**:
  - `Content-Type: application/json` exactly.
  - Same JSON body.
  - HEAD returns 200 with an empty body.
  - 405 + `Allow: GET, HEAD` for POST, PUT, PATCH, DELETE and OPTIONS, with and without CSRF enforcement.
  - Slash redirects (301/308) and CORS headers behave as before.
- **All of `core/tests.py` must pass unchanged.**
  - One expected difference: 405 bodies are now JSON (`{"detail": …}`) instead of empty. No backend test or frontend code reads that body.
  - Change the tests only if a framework difference forces it, and report any such change.
- `SimpleTestCase` stays valid: health touches no database (it has no authentication, so there is no session or user lookup).

**B6. Tests**: `accounts/tests.py` (DRF `APITestCase` / `APIClient`). See Testing strategy.

**B7. Write `tasks/register-login/api-contract.md`** from the implementation, matching the contract below. Report any deviation; do not change it silently.

## API contract requirements

- Base path: `{API_BASE_URL}/api/auth/`. Trailing slash required (POST without it gets a 308).
- Requests and responses are JSON. Requests send `Content-Type: application/json`; other content types get 415.
- Authentication is the Django session cookie (`sessionid`, HttpOnly, SameSite=Lax). The frontend sends `credentials: 'include'` on **every** auth request.
- **CSRF**: every POST needs the `csrftoken` cookie and the header `X-CSRFToken: <token>`. The token comes from `GET /api/auth/csrf/`. Login and logout **rotate** the token, so the frontend fetches a fresh token before each POST.

### Error bodies (DRF standard)
- Validation (400): `{"<field>": ["message", …], "non_field_errors": ["…"]}`. Fields: `name`, `email`, `password`.
- Everything else (400 parse error, 401, 403, 405, 415): `{"detail": "message"}`.
  - Malformed JSON: 400 `{"detail": "JSON parse error - …"}`.

### `GET /api/auth/csrf/`
- 200 `{"csrfToken": "<string>"}` and sets the `csrftoken` cookie.

### `POST /api/auth/register/`
- Request: `{"name": string, "email": string, "password": string}`
- **201**: `{"user": {"id": number, "name": string, "email": string}}`. The name is trimmed and the email lower-cased. The user is **not** logged in.
- **400** for any of:
  - `name` missing, blank, under 3 or over 150 characters.
  - `email` missing, invalid, over 50 characters, or already registered ("An account with this email already exists.").
  - `password` missing, under 16 characters, too common, entirely numeric, or too similar to the name or email.
- **403**: `{"detail": "CSRF Failed: …"}`.
- **405**: any method other than POST.
- **429**: same shape as for login, with `Retry-After`. The default limit is 20 requests per hour per IP.

### `POST /api/auth/login/`
- Request: `{"email": string, "password": string}`. The email is matched case-insensitively.
- **200**: `{"user": {...}}`. Sets `sessionid` and rotates `csrftoken`.
- **400**: missing or invalid fields.
- **401**: `{"detail": "Invalid email or password."}`, the same for an unknown email and a wrong password.
- **429**: `{"detail": "Request was throttled. Expected available in N seconds."}` with header `Retry-After: N`. The default limit is 5 requests per minute per IP.
- **403**: CSRF failure.
- **405**: any method other than POST.

### `POST /api/auth/logout/`
- Request: no body (or `{}`).
- **204**: no content. The session is ended.
- **401**: `{"detail": "Authentication credentials were not provided."}` when not logged in.
- **403**: CSRF failure.

### `GET /api/auth/me/`
- **200**: `{"user": {"id": number, "name": string, "email": string}}`.
- **401**: when not logged in.

### Unchanged
- `GET /api/health/`: now implemented with DRF (B5a), with the **same contract** (body, `Content-Type`, HEAD, 405 + `Allow: GET, HEAD`, redirects). The only difference: a 405 now has a JSON `{"detail": …}` body instead of an empty one.
- The new endpoints are additive, so `API_VERSION` stays `'1'`.

## Frontend tasks

All work happens in `workspaces/register-login/frontend`.

**F1. Dependencies (`pnpm add`)**
- `@mui/material` (MIT, current major v9; confirm the peer range accepts React 19.3) plus its required peers `@emotion/react` and `@emotion/styled`. No MUI X, no `@mui/icons-material`, and no second UI kit.
- `react-router` (MIT, declarative mode with `BrowserRouter` and `<Routes>`). TanStack Router was also considered: its type-safe routes are nice, but its usual setup needs a code-generation plugin and more files. With three routes, React Router is the simpler choice.
- **Per-component imports only (D2)**: use paths like `import Button from '@mui/material/Button'`, never `import { Button } from '@mui/material'`.
  - Enforce it with ESLint `no-restricted-imports`, restricting `@mui/material` (bare) with the message "Import MUI components by path, e.g. @mui/material/Button".
  - The same rule applies to `@mui/material/styles` usage: import only what is used.
- Do **not** add `CssBaseline` globally: it would change the fonts and margins that the existing `mobile.spec.ts` checks.

**F2. API client (`src/api/client.ts`)**
- Extract one internal request function, keep `getJson` unchanged in behaviour, and add `postJson(path, body?, options)`.
- `RequestOptions` gains `credentials?: RequestCredentials` and `headers?: Record<string, string>`.
- Health still sends **no** credentials; an existing test asserts this.
- `ApiError` gains `body?: unknown`, parsed **only** when the error response's `Content-Type` is JSON. HTML error pages are still never parsed, so the existing test still holds.
- `ApiError` also gains `retryAfterSeconds?: number`, read from the `Retry-After` header (used for 429).
- A 204 response returns `undefined` (no JSON parse).
- Update README "API client behaviour".

**F3. `src/api/auth.ts`** (pattern from `health.ts`)
- Types: `User { id: number; name: string; email: string }`, `RegisterInput`, `LoginInput`.
- `parseUserResponse(body)` throws `InvalidResponseError` on a bad shape.
- `toFormErrors(error: unknown): { fields: Partial<Record<'name'|'email'|'password', string[]>>; message?: string }`:
  - DRF field arrays go to `fields`.
  - `non_field_errors` or `detail` go to `message`.
  - `NetworkError`, `TimeoutError`, other HTTP statuses and invalid responses get friendly messages (same wording style as `HealthStatus`).
  - **429** becomes "Too many attempts. Please try again in N seconds." (N from `retryAfterSeconds`; if it is missing, "Please try again later.").
  - It also returns `retryable: boolean`. This is true **only** for `NetworkError` / `TimeoutError` (the backend did not answer). It is false for any HTTP response, 429 included.
- `fetchCsrfToken()`, `register(input)`, `login(input)`, `logout()`, `fetchCurrentUser(options)`.
  - Every call uses `credentials: 'include'`.
  - Each POST first fetches a fresh CSRF token, then sends `X-CSRFToken` and `Content-Type: application/json`.

**F4. Client validation (`src/auth/validation.ts`)**
- Constants: `NAME_MIN_LENGTH = 3`, `NAME_MAX_LENGTH = 150`, `EMAIL_MAX_LENGTH = 50`, `PASSWORD_MIN_LENGTH = 16`.
- `validateRegister` / `validateLogin` return per-field messages. The name is trimmed. The email uses a simple `local@domain.tld` pattern. The password is not trimmed. The login password is only checked as required.
- Validation runs on submit, then again on change for fields that already show an error. If it fails, **no request is sent**.
- The common, numeric and similarity checks stay backend-only (D6), and their messages come back as field errors.

**F5. Notifications (snackbar pop-up)**
- `src/components/NotificationProvider.tsx` + `useNotify()` hook: one MUI `Snackbar` + `Alert` (path imports) mounted **above `<Routes>`**, so a message survives navigation.
  - API: `notify({ severity: 'success' | 'error' | 'info', message })`.
  - Success and info close after 6 s. Errors stay until closed (close button) or replaced.
- When it is used:
  - Every backend or network error on submit raises an error snackbar. Backend field errors are **also** shown inline under their field.
  - Register success: `notify(success, 'Account created. Please log in.')`, then `navigate('/login')`.
  - Logout success: `notify(info, 'You have been logged out.')`, then `navigate('/login')`.
  - Login 401: inline form message plus snackbar "Invalid email or password."
  - 429 on login or register: an error snackbar with the wait time. The submit button stays enabled (the backend enforces the limit). No Retry action.
- **Retry when the backend does not answer (D14).** This answers the question "is a second attempt a good idea?": yes, but **started by the user, not automatic**.
  - `notify()` accepts an optional `action: { label: 'Retry', onClick }`, shown as a button inside the snackbar `Alert`.
  - Login and Register: on `NetworkError` / `TimeoutError`, show "Could not reach the server. Check your connection and try again." with a **Retry** action that re-submits the same form values. It is the same as pressing the submit button again, and it re-runs client validation.
  - Home (`GET me/`): on a network or timeout failure, show an inline error with a **Retry** button (the same pattern and focus handling as `HealthStatus`), not a redirect.
  - Why **not automatic**:
    - Register is not idempotent: if the first request reached the server but the answer was lost, an automatic retry gets "email already exists". The register snackbar after a retried attempt adds the hint "If your account was already created, try logging in."
    - Each retry counts against the login and register throttle.
    - A timed-out request has already waited 10 s, so a silent automatic retry would double the wait with no feedback.
    - The existing app already uses user-started Retry (`HealthStatus`), so this keeps the UX consistent.

**F6. Pages (`src/pages/`, co-located `.test.tsx`)**, built with MUI `TextField`, `Button`, `Stack`, `Link` (path imports):
- `RegisterPage` (`/register`):
  - Fields: Name, Email (`type="email"`, `autoComplete="email"`), Password (`type="password"`, `autoComplete="new-password"`, helper text "At least 16 characters").
  - Inline errors use `error` + `helperText`, which MUI links via `aria-describedby`.
  - The submit button is disabled while sending.
  - Link to Login.
- `LoginPage` (`/login`):
  - Fields: Email and Password (`autoComplete="current-password"`).
  - On 200: `navigate('/home', { replace: true })`.
  - Link to Register.
- `HomePage` (`/home`):
  - `useCurrentUser()` (new hook in `src/hooks/`, same pattern as `useHealthCheck`) calls `GET /api/auth/me/`.
  - Shows **only** the user's name (heading) and a **Log out** button.
  - On 401: `navigate('/login', { replace: true })`.
  - Logout: a 204 or 401 (already logged out) both lead to Login. Other errors raise an error snackbar and keep the user on Home.
- Forms use `noValidate`, so browser-native popups don't replace our messages.

**F7. App shell and routes (`src/App.tsx`, `src/main.tsx`)**
- `main.tsx` wraps `<App />` in `<BrowserRouter>`. Tests use `<MemoryRouter>`.
- `App` renders `<main className="app">`, `<h1>AI Calculator</h1>`, `<HealthStatus />` (D10), `NotificationProvider`, and `<Routes>`:
  - `/` redirects to `/login`.
  - `/login`, `/register`, `/home`.
  - Anything else (`*`) redirects to `/login`.
- **Loading `/` or `/login` must call no API except `/api/health/`.** The existing mocked specs only mock health, and the "no console errors" test would fail on an unmocked request. CSRF is fetched only on submit.
- The snackbar `Alert` has `role="alert"`. It must not be present on a plain page load, because the existing specs use `getByRole('alert')` / `getByRole('status')` in strict mode. New tests should locate messages by text or inside the snackbar.

**F8. Test helpers**: extend `src/test/fetchMock.ts` (`USER_OK`, `CSRF_OK`, DRF error builders). Update `App.test.tsx` to wrap with `MemoryRouter`.

**F9. Playwright**
- New `e2e/auth.spec.ts`, `e2e/auth.live.spec.ts`, and mobile checks for the forms.
- `playwright.config.ts`: `webServer.env: { VITE_API_BASE_URL: 'http://127.0.0.1:8000' }` (R1).
- Update the README e2e list.

**F10.** Keep `pnpm knip`, `lint`, `typecheck` and `format:check` clean, and coverage at or above 80%.

## Dependencies and execution order

1. Plan approved (revision 2).
2. **Backend B0**: install DRF and pass the compatibility gate. **If it fails, stop and escalate.**
3. **Backend B1–B7**: implement and test, then publish `tasks/register-login/api-contract.md`. **This blocks the frontend's API work.**
4. **Frontend F1–F10**:
   - F1, F4, F5 and page layouts may start in parallel with step 3, using this plan's contract.
   - F2, F3 and the tests must be checked against the published `api-contract.md`.
5. **Integration**: backend `uv run python manage.py migrate` (applies only Django's built-in migrations, no new ones) and `uv run python manage.py runserver 127.0.0.1:8000`, then `pnpm test:e2e:live`.
6. Everything stays uncommitted in the worktrees.

## Testing strategy

### Backend
Commands:
- `uv run python manage.py test`
- `uv run coverage run manage.py test && uv run coverage report`
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run python manage.py makemigrations --check --dry-run`
- `DJANGO_DEBUG=false … check --deploy`

`accounts/tests.py` cases:
- **Register**:
  - 201 with the body shape. `first_name` is the trimmed name. `username` and `email` are lower-cased.
  - **The password is hashed**: it differs from the raw value, starts with `pbkdf2_sha256$`, and `check_password` passes.
  - No `password` key appears in any response.
  - The user is not logged in afterwards (`me` returns 401).
- **Register validation** (each returns 400 on the named field):
  - name: missing, `"ab"`, `"  ab  "`, 151 characters. `"abc"` is OK.
  - email: missing, `"not-an-email"`, a duplicate with different case (the "already exists" message), 51 characters. Exactly 50 characters is OK.
  - password: 15 characters, all digits, `"password" * 2`-style common or similar passwords, a password equal to the email local part. Exactly 16 valid characters gives 201.
- **Login**:
  - 200 + `sessionid` cookie. The email matches case-insensitively.
  - A wrong password returns 401 `{"detail": "Invalid email or password."}`. An unknown email returns the **same** body.
  - Missing fields return 400. GET returns 405.
- **Logout**: when logged in, 204 and then `me` returns 401. When anonymous, 401.
- **Me**: anonymous returns 401 with a `WWW-Authenticate` header. Logged in returns 200 with the user.
- **CSRF** (`APIClient(enforce_csrf_checks=True)`):
  - register, login and logout without a token return 403 JSON.
  - With the cookie + `X-CSRFToken` from `csrf/`, they succeed.
  - After login, the old token is rejected for logout and a fresh one works.
- **Parsing**:
  - Malformed JSON returns 400 `detail`. A form-encoded body returns 415.
  - POST without the trailing slash returns 308.
- **CORS**:
  - An allowed origin gets `Access-Control-Allow-Credentials: true`.
  - A preflight for POST with `content-type, x-csrftoken` is allowed.
  - A disallowed origin gets no CORS headers.
- **Throttling**:
  - Each test's `setUp` calls `django.core.cache.cache.clear()`, so throttle counters do not leak between tests.
  - Use `override_settings` with low rates, e.g. `'auth_login': '2/min'`, to test 429 without many requests.
  - Check that login hits 429 after the limit, with a `Retry-After` header and a `detail` body. The same for register.
  - Check that a client faking `X-Forwarded-For` with `NUM_PROXIES=0` is still limited, because the client is identified by `REMOTE_ADDR`.
  - Check that `me`, `logout`, `csrf` and `health` are **not** throttled.
- **Health (B5a)**: the existing `core/tests.py` passes **unchanged**. That covers the JSON body and `Content-Type`, HEAD with an empty body, 405 + `Allow: GET, HEAD` for POST, PUT, PATCH, DELETE and OPTIONS (with and without CSRF enforcement), the 301/308 redirects, and CORS. Add a test that health needs no session and is not throttled.
- **Settings**: `min_length` is 16. The `CSRF_TRUSTED_ORIGINS` default includes `http://localhost:5173` and `http://127.0.0.1:5173`.
- The existing `core/tests.py` passes unchanged.

### Frontend unit
Commands: `pnpm test:coverage`, `pnpm typecheck`, `pnpm lint`, `pnpm knip`, `pnpm format:check`, `VITE_API_BASE_URL=https://api.example.invalid pnpm build`.

- `src/auth/validation.test.ts`: boundaries for the name (2/3 characters, trimming, 150/151), the email (valid, invalid, 50/51) and the password (15/16 characters, no trimming).
- Client tests for `postJson`:
  - method, JSON body, headers, credentials.
  - `ApiError.body` parsed for JSON 400 and **not** for HTML 403.
  - 204 handled.
  - timeout and network errors are mapped.
  - health still sends no credentials.
- `src/api/auth.test.ts`:
  - trailing-slash paths and `credentials: 'include'`.
  - the CSRF fetch happens before each POST, with `X-CSRFToken` sent.
  - `parseUserResponse` rejects bad shapes.
  - `toFormErrors` maps DRF field arrays, `non_field_errors`, `detail`, `NetworkError` and `TimeoutError`.
- `NotificationProvider.test.tsx`: shows and closes; success auto-hides (fake timers); errors persist.
- `RegisterPage.test.tsx`:
  - inline errors appear and **fetch is not called**.
  - server 400 errors show inline **and** in the snackbar.
  - success leads to `/login` and the success snackbar.
- `LoginPage.test.tsx`:
  - validation.
  - 401 shows inline + snackbar.
  - 429 shows "Too many attempts … N seconds" with no Retry action.
  - A network error shows a snackbar **with a Retry action**. Clicking it sends the request again with the same body, and success then leads to `/home`.
  - Success leads to `/home`.
  - The button is disabled while sending.
- The Register page gets the same 429 and Retry cases, plus the "already created? try logging in" hint after a retry gets "email already exists".
- `HomePage.test.tsx` also covers: a network error on `me/` shows an inline error with Retry; Retry then shows the name.
- `HomePage.test.tsx`: shows the name; 401 redirects to `/login`; Log out (204) leads to `/login` + info snackbar; a logout failure shows an error snackbar and stays.
- `App.test.tsx`: `/` shows the shell + login form, and health reports connected.
- Optional lint check: an MUI barrel import fails `pnpm lint`. Verify it once by hand; do not leave it in the code.

### Playwright mocked (`pnpm test:e2e`, project `chromium`)
- Existing `health.spec.ts`, `robustness.spec.ts` and `mobile.spec.ts` **pass unchanged**.
- New `e2e/auth.spec.ts`. It mocks `**/api/health/`, `**/api/auth/csrf/`, `register/`, `login/`, `logout/` and `me/`.
  - Register with invalid input: inline messages under each field, and **no** register request is made.
  - Register success: lands on `/login` with the "Account created" snackbar. The request body is `{name, email, password}` with `X-CSRFToken`.
  - Register 400 for a duplicate email: the error appears under Email and in the snackbar.
  - Login success: URL `/home`, the name is visible, and so are the shell heading and health status.
  - Login 401: inline message plus snackbar, and the URL stays `/login`.
  - Login with the backend unreachable (aborted route): an error snackbar with **Retry**. Un-abort the route, click Retry, and the browser lands on `/home`.
  - Login returning 429 with `Retry-After: 30`: a snackbar containing "30 seconds", and no Retry button.
  - Logout: URL `/login` with the "logged out" snackbar.
  - Direct visit to `/home` with `me` returning 401: redirected to `/login`.
  - `/` redirects to `/login`, with no console errors.
- Mobile (375 px): the login, register and home pages have no horizontal overflow; inputs and buttons are ≥ 24 px targets; the snackbar fits the viewport.

### Playwright live (`pnpm test:e2e:live`, project `live`, real Django on `127.0.0.1:8000`)
- New `e2e/auth.live.spec.ts`:
  1. Register a unique user (`e2e-${Date.now()}@example.com`, name `E2E User`, a strong 16+ character password).
  2. See the success message on `/login`.
  3. Log in and see the name on `/home`.
  4. **Reload** `/home`; the name is still shown (the session cookie works).
  5. Log out and land on `/login`.
  6. Visit `/home` again and get redirected to `/login`.
  7. Register the same email again and see the duplicate error.
- The existing `health.live.spec.ts` still passes.
- This creates user rows in the dev database and never deletes or resets it. If the backend is not running, report "NOT RUN".

## Acceptance criteria

1. All endpoints, health included, are DRF `APIView`s, and DRF is in `pyproject.toml` / `uv.lock`. The health contract is unchanged, and the existing `core/tests.py` passes.
1b. Login and register are throttled per IP (default 5/min and 20/hour, configurable by environment variables) and return 429 with `Retry-After`. The UI shows the wait time.
1c. When the backend does not answer, the user gets a clear message and a **Retry** button. Nothing is retried automatically.
2. Register accepts only: name 3–150 characters (trimmed), a valid unique email (≤50 characters, case-insensitive), and a password ≥16 characters that passes Django's validators. Violations return 400 with DRF field errors.
3. The frontend applies the same rules (except the backend-only password validators), shows errors inline under each field, and sends no request while the input is invalid.
4. Backend errors show inline when they belong to a field, **and** as a snackbar pop-up. Network, timeout and server errors show a snackbar.
5. Passwords are stored only as `pbkdf2_sha256$…` hashes and never returned or logged.
6. Login uses **email + password**. Wrong credentials give one generic 401 message. Success redirects to `/home`.
7. After registering, the user lands on `/login` with the success message "Account created. Please log in."
8. `/home` shows the shell plus only the user's name and a **Log out** button. The name survives a reload. Without a session, `/home` redirects to `/login`.
9. Log out ends the session (then `me` returns 401) and goes to `/login` with a message.
10. Exactly one UI library (`@mui/material` + its emotion peers), imported **per component**, which lint enforces.
11. CSRF stays on for every POST (register, login, logout). CORS allows credentials only for the configured origins.
12. All existing tests pass. Backend ruff, format, mypy, coverage ≥80% and migrations check are clean. Frontend format, typecheck, lint, knip, coverage ≥80%, build and mocked e2e are clean.
13. `api-contract.md` exists and matches the implementation. Both READMEs are updated.
14. Nothing is committed or pushed, and the original repositories are untouched.

## Risks and questions

### Risks
- **R1. Cookies across hosts.** `localhost` and `127.0.0.1` are different sites, so a SameSite=Lax session cookie set by `localhost:8000` is not sent from `127.0.0.1:5173` (Playwright's base URL). The page host and the API host must match; ports don't matter.
  - Set `VITE_API_BASE_URL=http://127.0.0.1:8000` for Playwright and document it.
  - In production, the frontend and API must share a registrable domain.
- **R2. CSRF.** DRF exempts `APIView` from Django's CSRF middleware and only checks CSRF for authenticated sessions. Without `CsrfEnforcedMixin`, register and login would be open to login CSRF. Tests cover this.
- **R3. Existing e2e tests.** Routing, MUI styles, extra API calls on page load, or an extra `role="alert"` could break the current specs. F1 and F7 cover this.
- **R4. Email enumeration.** Registration reveals that an email is already registered. This is accepted for the requested UX; login does not reveal it.
- **R5. Throttling is per IP, not per account.** An attacker spread across many IPs can still try one account slowly. Account lockout is out of scope (it also lets attackers lock real users out).
- **R6. 50-character email limit (D13).** Most addresses fit, but some long real addresses (long company domains, `firstname.lastname+tag@…`) exceed 50 characters and could not register. The limit is a single constant on each side (serializer and `EMAIL_MAX_LENGTH`), so it is easy to raise up to 150 later with no migration.
- **R7. The live e2e test writes users** to the dev database. It never deletes them.
- **R8. DRF and Django 6.1 compatibility is not confirmed.** The latest DRF release I found is 3.17.x (2026), and the official support list I could check stops at Django 5.2. B0 is a hard gate: if it fails, stop and report.
- **R9. Library maintenance (answer to question 2).** Both are actively maintained; neither is deprecated.
  - **Material UI** released **v9** stable in April 2026, with v9.1.x point releases in June 2026 and a v10 alpha seen in October 2026.
  - **shadcn/ui** shipped CLI v4 (March 2026), made Base UI the default base (July 2026), and has changelog entries up to October 2026.
  - MUI stays the choice because shadcn/ui would add Tailwind, path aliases and generated component code to this plain-CSS project.

- **R10. Throttle storage and proxies.**
  - The default local-memory cache keeps counters per process, so with N server workers the real limit is N times the setting, and a restart resets it. Production with several workers should configure a shared cache (e.g. Redis). That is not part of this feature.
  - Behind a reverse proxy, `DRF_NUM_PROXIES` must be set. Otherwise every user shares the proxy's IP and one user's attempts block everyone.
- **R11. Health migration.** DRF changes small details: a JSON body on 405, and its own OPTIONS handling, which `http_method_names` neutralizes. The unchanged `core/tests.py` and the frontend health e2e suite are the safety net.
- **R12. Live e2e and throttling.** Each live run makes 2 register calls and 1 login call. Running the live suite more than about 10 times an hour from one IP hits the register limit. Raise `AUTH_REGISTER_THROTTLE_RATE` locally if needed, or restart the server (this resets the in-memory counters).

### Open questions
None blocking. Earlier questions were answered in revisions 2 and 3 (D1–D14).
