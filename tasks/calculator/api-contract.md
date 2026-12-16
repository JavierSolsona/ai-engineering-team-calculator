# API contract: calculator

As built in `ai-calculator-back` (branch `ai/calculator-backend`). Every response below is
covered by tests in `operations/tests.py` and `accounts/tests.py`.

## General rules

- Base URL in development: `http://localhost:8000` (or `http://127.0.0.1:8000`).
- **All paths end with a slash.** A missing slash is redirected: `301` for GET/HEAD and
  `308` for other methods.
- JSON only. Request bodies must be `Content-Type: application/json`; other content types
  get `415 {"detail": "Unsupported media type …"}`. Malformed JSON gets
  `400 {"detail": "JSON parse error - …"}`.
- **Authentication:** the Django session cookie. Send every request with
  `credentials: 'include'`.
- **Unauthenticated** requests to protected endpoints get
  `401 {"detail": "Authentication credentials were not provided."}` with the header
  `WWW-Authenticate: Session`.
- **CSRF:** every **POST** and **DELETE** needs the header `X-CSRFToken: <token>`, plus the
  `csrftoken` cookie. Get both from `GET /api/auth/csrf/` (`{"csrfToken": "…"}`). Fetch a
  fresh token before each unsafe request (login and logout rotate it). A missing or wrong
  token gets `403 {"detail": "CSRF Failed: …"}`.
- **Error shapes** (DRF): validation errors are `400 {"<field>": ["message", …]}`, where
  errors that are not tied to one field use the key `non_field_errors`. Every other error is
  `{"detail": "message"}`.
- Unsupported methods get `405 {"detail": "Method \"X\" not allowed."}` with an `Allow`
  header.

## Operation object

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
| `id` | integer | Primary key |
| `operand_a` | string | Decimal, see "Decimal strings" |
| `operator` | string | One of `"+"`, `"-"`, `"*"`, `"/"` |
| `operand_b` | string | Decimal |
| `result` | string | Decimal, computed by the backend |
| `created_at` | string | ISO 8601 in UTC with a `Z` suffix and microseconds (e.g. `2026-12-14T10:15:30.123456Z`). The microseconds part is omitted by DRF when it is exactly 0 (e.g. `2026-12-14T10:15:30Z`) |

`user` and `deleted_at` are never returned.

**Decimal strings:** plain notation, never an exponent, no trailing zeros, no trailing
`.`, a leading `-` for negatives, and `"0"` for zero (never `"-0"`). Examples: `"5"`,
`"100"`, `"-2.5"`, `"0.3333333333"`, `"0.0000000001"`.

**Calculation rules:**

- Computed with `Decimal` (never floating point): `0.1 + 0.2` is exactly `"0.3"`.
- The result is rounded **half-even** to **10 decimal places**: `10 / 3` → `"3.3333333333"`,
  `2 / 3` → `"0.6666666667"`, `0.000001 * 0.00001` → `"0"`.
- A negative zero result is returned as `"0"`.

## `GET /api/auth/session/` (new)

Session status. **Public** (no login needed), **always 200** while the server works, not
throttled, no CSRF token needed. Send it with `credentials: 'include'` so the session
cookie is read.

Responses:

- Logged in:

  ```json
  {"authenticated": true, "user": {"id": 1, "name": "Ada Lovelace", "email": "ada@example.com"}}
  ```

  `user` has the same shape as in `/api/auth/me/` and `/api/auth/login/` (never a
  password or hash).
- Not logged in, session expired, after logout, or the user was deactivated:

  ```json
  {"authenticated": false, "user": null}
  ```

- Headers: `Cache-Control` includes `no-store` (Django's `never_cache`: `max-age=0,
  no-cache, no-store, must-revalidate, private`), on both answers.
- `405` for POST, PUT, PATCH and DELETE (`Allow: GET`).

`GET /api/auth/me/` is **unchanged** (it still returns 401 when anonymous).

## `GET /api/operations/`

The logged-in user's **non-deleted** operations, **newest first** (`created_at`
descending, then `id` descending), paginated and optionally filtered by date.

Query parameters (all optional):

| Param | Type | Meaning |
|---|---|---|
| `page` | integer ≥ 1 | Page number. Default `1`. The string `last` is also accepted (DRF) |
| `page_size` | integer | Rows per page. Default `10`. Values above `100` are clamped to `100`. `0`, negative and non-integer values fall back to the default `10` (no error) |
| `from` | ISO 8601 datetime **with a timezone offset or `Z`** | **Inclusive** lower bound: `created_at >= from` |
| `to` | ISO 8601 datetime **with a timezone offset or `Z`** | **Exclusive** upper bound: `created_at < to` |

- Either bound may be sent alone (open-ended range).
- An **empty** value (`from=` or `to=`) is treated as **not sent** (DRF behaviour).
- In a query string, the `+` of a positive offset **must be URL-encoded as `%2B`**
  (`URLSearchParams` does this). An unencoded `+` decodes to a space and gets a 400 format
  error.
- Accepted examples: `2026-12-14T00:00:00Z`, `2026-12-14T00:00:00%2B01:00`,
  `2026-12-14T00:00:00-05:00`, `2026-12-14T00:00:00.000Z`.

How the frontend should map calendar dates (local days):

- Single date `2026-12-14`: `from` = local 2026-12-14 00:00, `to` = local 2026-12-15 00:00,
  each with its own offset, e.g.
  `?from=2026-12-14T00:00:00%2B01:00&to=2026-12-15T00:00:00%2B01:00`.
- Range 2026-12-01 → 2026-12-14 (both days inclusive): `from` = local 12-01 00:00 and
  `to` = local 12-15 00:00.
- UTC values (`toISOString()`) are equally valid for the backend, as long as they are the
  right instants.

### 200 OK

```json
{
  "operations": [Operation, …],
  "count": 37,
  "page": 2,
  "page_size": 10,
  "total_pages": 4
}
```

| Field | Type | Notes |
|---|---|---|
| `operations` | array of Operation | The rows of this page |
| `count` | integer | Total matching rows (after the date filter) |
| `page` | integer | The page returned |
| `page_size` | integer | The page size actually used (after clamping / fallback) |
| `total_pages` | integer | `0` when `count` is `0` |

No matches: `{"operations": [], "count": 0, "page": 1, "page_size": 10, "total_pages": 0}`
(page 1 of an empty list is valid, not 404).

Headers: `Cache-Control` includes `no-store` and `private` (Django's `never_cache`), so
browsers and proxies never reuse a user's history after logout. The list is not throttled.

### Errors

- `400` invalid filter:
  - `{"from": ["Datetime has wrong format. Use one of these formats instead: YYYY-MM-DDThh:mm[:ss[.uuuuuu]][+HH:MM|-HH:MM|Z]."]}`
    (unparseable value, or an unencoded `+`). The same for `to`.
  - `{"to": ["Include a timezone offset."]}`: a datetime or date without an offset
    (e.g. `2026-12-14T00:00:00` or `2026-12-14`). The same for `from`.
  - `{"non_field_errors": ["\"from\" must be earlier than \"to\"."]}`: both given and
    `from >= to` (compared as instants).
- `404 {"detail": "Invalid page."}`: `page` past the last page, `page=0`, or a non-integer
  `page`. The frontend should reset to page 1.
- `401` not logged in.
- `405` for PUT, PATCH, DELETE on this path (`Allow: GET, POST`).

## `POST /api/operations/`

Compute an operation and store it for the logged-in user. Needs `X-CSRFToken`.

Request body:

```json
{"operand_a": "10", "operator": "/", "operand_b": "3"}
```

| Field | Type | Rules |
|---|---|---|
| `operand_a` | string (recommended) or number | Decimal with at most **15 digits before** the decimal point, **10 decimal places**, and 25 digits in total. Surrounding whitespace is trimmed. Exponent notation (`"1e5"`) is accepted. NaN and Infinity are rejected |
| `operator` | string | One of `"+"`, `"-"`, `"*"`, `"/"` |
| `operand_b` | string or number | Same as `operand_a` |

Other fields in the body (e.g. `result`, `user`) are ignored.

### 201 Created

```json
{"operation": {"id": 42, "operand_a": "10", "operator": "/", "operand_b": "3", "result": "3.3333333333", "created_at": "2026-12-14T10:15:30.123456Z"}}
```

The stored row, with the backend-calculated `result`. Operands are echoed back in the
canonical decimal format (e.g. `" 50 "` → `"50"`, `"2.50"` → `"2.5"`).

### Errors (nothing is stored)

- `400`, examples (each key appears only for the fields that failed):
  - `{"operand_b": ["Cannot divide by zero."]}` (also for `-0` and `0.000`)
  - `{"operator": ["\"%\" is not a valid choice."]}`
  - `{"operand_a": ["A valid number is required."]}` (non-numeric, empty string, `true`,
    NaN, Infinity)
  - `{"operand_a": ["This field may not be null."]}` (`null`)
  - `{"operand_a": ["Ensure that there are no more than 15 digits before the decimal point."]}`
  - `{"operand_a": ["Ensure that there are no more than 10 decimal places."]}`
  - `{"operand_a": ["Ensure that there are no more than 25 digits in total."]}` (checked
    before the two above, so e.g. 16 integer digits + 10 decimals gives this one)
  - missing fields: `{"operand_a": ["This field is required."], "operator": [...], "operand_b": [...]}`
  - `{"non_field_errors": ["Result is out of range."]}`: the result does not fit 30
    integer digits. Unreachable with the operand limits above, but handled.
- `401` not logged in.
- `403 {"detail": "CSRF Failed: …"}` missing or invalid CSRF token.
- `415` non-JSON body.
- `429 {"detail": "Request was throttled. Expected available in N seconds."}` with a
  `Retry-After` header (exposed to the frontend by CORS): too many operations created by
  this user. The limit is counted **per user** (default `60/min`, set with
  `OPERATIONS_CREATE_THROTTLE_RATE`). Only POST is throttled; GET and DELETE are not.
  The frontend can show it like any other "not saved" server error (e.g. reuse the
  `toFormErrors` 429 wording).

## `DELETE /api/operations/{id}/`

Soft-delete one of the logged-in user's operations. Needs `X-CSRFToken`. No body.

- `204 No Content`, empty body. The row stays in the database with `deleted_at` set and is
  never returned by `GET /api/operations/` again.
- `404 {"detail": "Not found."}`: the id does not exist, belongs to another user, or is
  already deleted (the same answer for all three; nothing leaks). A second DELETE of the
  same id is therefore `404`; the frontend may treat it as "already gone".
- `401` not logged in.
- `403 {"detail": "CSRF Failed: …"}` missing or invalid CSRF token (nothing changes).
- `405` for GET, POST, PUT, PATCH (`Allow: DELETE`).
- `{id}` must be an integer; a non-integer path segment does not match the route and gets
  Django's 404 (not JSON in DEBUG; the frontend only builds integer ids).

## Unchanged endpoints used by the frontend

See `tasks/register-login/api-contract.md`:

- `GET /api/auth/csrf/` → `{"csrfToken": "…"}`
- `POST /api/auth/login/` → `{"user": {…}}`
- `POST /api/auth/logout/` → `204`
- `GET /api/auth/me/` → `{"user": {…}}` or `401` (unchanged; no longer needed by the frontend)
- `GET /api/health/` stays on the backend (Docker healthcheck), unchanged. The frontend no
  longer calls it.

## Deviations from the plan

None in behaviour. Details the plan left open, now fixed by the implementation:

- Empty `from=` / `to=` values are ignored (treated as not sent), not a 400.
- `page=last` is accepted (DRF built-in).
- The "25 digits in total" message can appear before the "15 digits before the decimal
  point" one when both apply.
- `created_at` omits the fraction when the microseconds are exactly 0.
