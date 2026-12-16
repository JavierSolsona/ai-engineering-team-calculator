# API Contract: utilities

Feature: **utilities** (code-quality and commit-guard tooling).
Backend: `ai-calculator-back`, branch `ai/utilities-backend`.
Status: **unchanged.** This feature adds tooling only: git hooks, mypy, coverage,
`.editorconfig`, CI and docs. It adds, removes or changes no endpoint, payload, status
code, header, CORS rule or redirect. The backend code under `config/` and `core/` was not
edited: mypy reported 0 errors, so no type annotations were needed.

This document records the API **as it is** after the change. It was checked against the
source (`core/views.py`, `core/urls.py`, `core/middleware.py`, `config/settings.py`), the
14 backend tests, and a Django test-client probe with DEBUG on and off. The frontend needs
no changes.

## Summary

| Item | Value |
|---|---|
| Base path | `/api/` (mounted in `config/urls.py`) |
| API contract version | `"1"` (`core.views.API_VERSION`, independent of the package version) |
| Authentication | None. The endpoint is public and needs no credentials, cookies or tokens |
| CSRF | Not applicable: the endpoint only accepts safe methods (`csrf_exempt` only makes unsafe methods return a clean 405 instead of a CSRF 403) |
| CORS | `django-cors-headers`. Origins come from `CORS_ALLOWED_ORIGINS` (default `http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000`). No credentials |
| Content type | `application/json` for successful responses. Error and redirect responses have an empty body except 404 |

## Endpoints

### `GET /api/health/` (also `HEAD`)

Liveness check for the frontend, load balancers and uptime monitors.

**Parameters:** none. No path, query or body parameters. Query strings are ignored.

**Request headers:** none required. If an `Origin` header is sent, it is checked against
`CORS_ALLOWED_ORIGINS`.

**Success response: `200 OK`**, `Content-Type: application/json`

```json
{"status": "ok", "service": "ai-calculator-back", "version": "1"}
```

| Field | Type | Value / meaning |
|---|---|---|
| `status` | string | Always `"ok"` when the service answers |
| `service` | string | Always `"ai-calculator-back"` |
| `version` | string | API contract version, currently `"1"`. Changes only on an incompatible API change. The frontend displays and checks it |

`HEAD` returns the same status and headers with an empty body.

**Error and redirect responses**

| Case | Status | Headers | Body |
|---|---|---|---|
| Any other method (`POST`, `PUT`, `PATCH`, `DELETE`, a plain `OPTIONS` without CORS preflight headers), with or without CSRF enforcement | `405 Method Not Allowed` | `Allow: GET, HEAD` | empty (`text/html; charset=utf-8`) |
| Missing trailing slash, `GET` or `HEAD` `/api/health` | `301 Moved Permanently` | `Location: /api/health/` (query string kept) | empty |
| Missing trailing slash, any other method (`/api/health`) | `308 Permanent Redirect` (keeps the method and body) | `Location: /api/health/` (query string kept, e.g. `?x=1`) | empty |
| CORS preflight: `OPTIONS` with `Origin` in the allowed list and `Access-Control-Request-Method` | `200 OK` | `Access-Control-Allow-Origin: <origin>`, `Access-Control-Allow-Methods: DELETE, GET, OPTIONS, PATCH, POST, PUT` | empty |
| `Origin` not in the allowed list | normal status (e.g. 200) | **no** `Access-Control-Allow-Origin` header, so the browser blocks the response | normal body |

The redirects behave the same with DEBUG on or off (`core.middleware.SlashRedirectCommonMiddleware`).

### Other paths

| Case | Status | Body |
|---|---|---|
| Unknown route under `/api/` (e.g. `/api/does-not-exist/`) | `404 Not Found` | HTML (Django's default page with DEBUG off, debug page with DEBUG on). Not JSON |
| `/admin/` | `404 Not Found` | The Django admin is not installed |

There are no other endpoints.

## Error format

There is no JSON error envelope yet. Clients should branch on the HTTP status code and not
parse error bodies.

## Frontend impact

None. `parseHealthResponse` and the `@live` Playwright test (`e2e/health.live.spec.ts`)
should keep passing without changes. To run the live test, start the backend with
`DJANGO_DEBUG=true` (or a `.env`) using `uv run python manage.py runserver` (port 8000).
