# API contract: register-login

Source of truth: the backend implementation in `workspaces/register-login/backend`
(`accounts/` app, `core/views.py`, `config/settings.py`). Every behaviour below is covered
by `accounts/tests.py` or `core/tests.py`.

## General rules

| Topic | Rule |
|---|---|
| Base URL | `{API_BASE_URL}/api/auth/` (dev: `http://localhost:8000` or `http://127.0.0.1:8000`) |
| Trailing slash | Required. A POST without it gets **308** to the slashed URL (GET/HEAD get 301) |
| Format | JSON only. Requests with a body send `Content-Type: application/json`; any other content type → **415**. Responses are `Content-Type: application/json` (except 204) |
| Auth | Django session cookie `sessionid` (HttpOnly, `SameSite=Lax`). Send `credentials: 'include'` on **every** `/api/auth/` request |
| CSRF | Every POST needs the `csrftoken` cookie **and** header `X-CSRFToken: <token>`. Get the token from `GET /api/auth/csrf/`. Login and logout **rotate** the token: fetch a fresh one before each POST. Applies to anonymous register/login too |
| CORS | Origins in `CORS_ALLOWED_ORIGINS` (default `http://localhost:5173`, `http://127.0.0.1:5173`, `http://localhost:3000`, `http://127.0.0.1:3000`) get `Access-Control-Allow-Credentials: true`. Preflight allows `content-type` and `x-csrftoken` headers. Responses carry `Access-Control-Expose-Headers: Retry-After`, so the page can read `Retry-After` on a 429 with `response.headers.get('Retry-After')` (no need to parse the `detail` text). The same list is the default for `CSRF_TRUSTED_ORIGINS`: a POST whose `Origin` is not in it gets 403 `CSRF Failed: Origin checking failed - …` |
| Same site | The page host and the API host must match (`localhost` with `localhost`, `127.0.0.1` with `127.0.0.1`; ports may differ), or the `SameSite=Lax` cookie is not sent |
| Throttling | Only `register/` and `login/`, counted **per client IP** (all requests, successful or not; logged-in or not) |

### Error body shapes (DRF standard)

- **Validation (400)**: an object of field → list of messages. Fields: `name`, `email`,
  `password`. Several fields can be present at once. Each list has one or more strings.
  ```json
  {"email": ["An account with this email already exists."], "password": ["This password is too common."]}
  ```
  (`non_field_errors` is part of DRF's standard shape but no endpoint currently produces it.)
- **Everything else** (400 parse error, 401, 403, 405, 415, 429): `{"detail": "<message>"}`.

### Status codes used by every endpoint

| Status | When | Body |
|---|---|---|
| 400 | Malformed JSON | `{"detail": "JSON parse error - <reason>"}` |
| 403 | CSRF failure on a POST | `{"detail": "CSRF Failed: <reason>"}` e.g. `CSRF Failed: CSRF token missing.` / `CSRF Failed: CSRF cookie not set.` / `CSRF Failed: CSRF token from the 'X-Csrftoken' HTTP header incorrect.` / `CSRF Failed: Origin checking failed - <origin> does not match any trusted origins.` |
| 405 | Method not allowed | `{"detail": "Method \"GET\" not allowed."}` + `Allow` header |
| 415 | Body not JSON | `{"detail": "Unsupported media type \"<type>\" in request."}` |

Unauthenticated access to a protected endpoint is **401** (with header
`WWW-Authenticate: Session`), never 403. A 403 always means CSRF/forbidden.

---

## `GET /api/auth/csrf/`

Sets the CSRF cookie and returns the token to send as `X-CSRFToken`.

- Auth: none. Not throttled. No body.
- **200**
  ```json
  {"csrfToken": "<string>"}
  ```
  Also sets cookie `csrftoken` (not HttpOnly, `SameSite=Lax`).
- **405**: any method other than GET (`Allow: GET`).

---

## `POST /api/auth/register/`

Creates an account. **Does not log the user in.**

- Auth: none (anonymous). CSRF required. Throttle scope `auth_register`.
- Request body:

  | Field | Type | Rules |
  |---|---|---|
  | `name` | string | Required. Trimmed, then 3–150 characters. Not unique |
  | `email` | string | Required. Valid email, at most **50** characters (length checked after trimming, before lower-casing). Stored trimmed and lower-cased. Unique, case-insensitive |
  | `password` | string | Required. **Not trimmed.** At least 16 characters, and passes Django's validators: not too common, not entirely numeric, not too similar to the email or the name |

  ```json
  {"name": "Ada Lovelace", "email": "Ada@Example.com", "password": "Correct-Horse-Battery-42"}
  ```
- **201**
  ```json
  {"user": {"id": 1, "name": "Ada Lovelace", "email": "ada@example.com"}}
  ```
  `name` is trimmed, `email` lower-cased. No cookie for a session is set.
- **400** field errors. Exact messages:

  | Field | Case | Message |
  |---|---|---|
  | any | missing | `This field is required.` |
  | any | `null` | `This field may not be null.` |
  | `name`, `password` | empty / only spaces (name) or empty (password) | `This field may not be blank.` |
  | `name` | < 3 after trim | `Name must be at least 3 characters.` |
  | `name` | > 150 | `Name must be at most 150 characters.` |
  | `email` | empty | `This field may not be blank.` |
  | `email` | invalid | `Enter a valid email address.` |
  | `email` | > 50 | `Email must be at most 50 characters.` |
  | `email` | already registered (any case) | `An account with this email already exists.` |
  | `password` | < 16 | `Password must be at least 16 characters.` |
  | `password` | common | `This password is too common.` |
  | `password` | all digits | `This password is entirely numeric.` |
  | `password` | similar to email | `The password is too similar to the email address.` |
  | `password` | similar to name | `The password is too similar to the first name.` |

  The Django-validator messages (common / numeric / similar) are only produced after
  `name`, `email` and `password` individually pass; one password can get several of them.
- **403** CSRF failure. **405** non-POST (`Allow: POST`). **415** non-JSON body.
- **429** throttled (default **20 per hour per IP**, env `AUTH_REGISTER_THROTTLE_RATE`):
  ```json
  {"detail": "Request was throttled. Expected available in 1800 seconds."}
  ```
  Header `Retry-After: 1800` (integer seconds), readable cross-origin (exposed via
  `Access-Control-Expose-Headers`). Use the header, not the `detail` text, for the wait
  time. When the wait is 1 second the text says `1 second.` (singular).

---

## `POST /api/auth/login/`

Starts a session.

- Auth: none (anonymous, or already logged in). CSRF required. Throttle scope `auth_login`.
- Request body:

  | Field | Type | Rules |
  |---|---|---|
  | `email` | string | Required, valid email. Matched case-insensitively (trimmed and lower-cased) |
  | `password` | string | Required, not blank. Not trimmed. No length rule (does not reveal the policy) |

  ```json
  {"email": "ada@example.com", "password": "Correct-Horse-Battery-42"}
  ```
- **200**
  ```json
  {"user": {"id": 1, "name": "Ada Lovelace", "email": "ada@example.com"}}
  ```
  Sets cookie `sessionid` and **rotates** `csrftoken` (a new `csrftoken` cookie is set;
  the old token is rejected afterwards).
- **400** field errors: `This field is required.`, `This field may not be blank.`,
  `Enter a valid email address.` on `email` / `password`.
- **401** wrong password, unknown email, or inactive account — always the same body:
  ```json
  {"detail": "Invalid email or password."}
  ```
  Header `WWW-Authenticate: Session`.
- **403** CSRF failure. **405** non-POST (`Allow: POST`). **415** non-JSON body.
- **429** throttled (default **5 per minute per IP**, env `AUTH_LOGIN_THROTTLE_RATE`):
  ```json
  {"detail": "Request was throttled. Expected available in 42 seconds."}
  ```
  Header `Retry-After: 42`.

---

## `POST /api/auth/logout/`

Ends the session.

- Auth: **logged in** (session cookie). CSRF required (use a token fetched **after** login).
  Not throttled.
- Request body: none (or `{}`).
- **204** no content. Session ended; `GET me/` then returns 401.
- **401** not logged in:
  ```json
  {"detail": "Authentication credentials were not provided."}
  ```
  (checked before CSRF, so an anonymous logout is 401 even without a token).
- **403** CSRF failure (logged in but missing/stale token). **405** non-POST (`Allow: POST`).

---

## `GET /api/auth/me/`

The logged-in user.

- Auth: **logged in**. Not throttled.
- **200**
  ```json
  {"user": {"id": 1, "name": "Ada Lovelace", "email": "ada@example.com"}}
  ```
- **401** not logged in: `{"detail": "Authentication credentials were not provided."}`,
  header `WWW-Authenticate: Session`.
- **405** non-GET (`Allow: GET`).

---

## User object

| Field | Type | Notes |
|---|---|---|
| `id` | number | Integer primary key |
| `name` | string | As registered, trimmed |
| `email` | string | Lower-cased |

The password or its hash is never returned. Passwords are stored as salted
`pbkdf2_sha256$…` hashes.

---

## `GET|HEAD /api/health/` (unchanged contract)

Now implemented with DRF; the contract is the same as before:

- **200** `{"status": "ok", "service": "ai-calculator-back", "version": "1"}`,
  `Content-Type: application/json`. HEAD: 200 with empty body.
- The `Accept` header is ignored (as before): e.g. `Accept: text/plain` still gets the
  200 JSON response, never 406.
- No authentication, no cookies, no CSRF, not throttled. No credentials needed.
- **405** + `Allow: GET, HEAD` for POST, PUT, PATCH, DELETE and OPTIONS (CORS preflights
  are still answered 200 by the CORS middleware). **Only difference**: the 405 body is now
  `{"detail": "Method \"POST\" not allowed."}` instead of empty.
- Missing slash: 301 (GET/HEAD), 308 (others).
- `version` stays `"1"`: the auth endpoints are additive.

---

## Typical frontend flow

1. Register: `GET csrf/` → `POST register/` with `X-CSRFToken` → 201 → show login.
2. Login: `GET csrf/` → `POST login/` with `X-CSRFToken` → 200 → go to home.
3. Home: `GET me/` → 200 shows `user.name`; 401 → go to login.
4. Logout: `GET csrf/` (fresh token, since login rotated it) → `POST logout/` → 204
   (or 401 if already logged out) → go to login.

All with `credentials: 'include'`.

## Deviations from the implementation plan

- **Throttle identity**: the plan named DRF's `ScopedRateThrottle`; it counts per **user**
  once a request is authenticated. To keep the approved "per client IP" rule, login and
  register use `accounts.throttling.ClientIpScopedRateThrottle`, which always counts per
  IP. Observable behaviour matches the plan.
- **Password similarity message**: the candidate user passed to Django's validators
  omits `username` (it equals the email), so the message says "the email address"
  instead of "the username". The name check message is Django's
  `The password is too similar to the first name.`
- **DRF version**: `djangorestframework~=3.18.3` (inside the plan's `~=3.17` range; it
  officially supports Django 6.1) with `djangorestframework-stubs~=3.18.2`.
