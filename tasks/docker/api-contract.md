# API contract — feature `docker`

**No HTTP API change in this feature.** The API contract version stays `"1"`. The only
endpoint is the existing health check. This document records it as implemented in
`core/views.py`, `core/urls.py`, `config/urls.py` and `core/middleware.py` of
`ai-calculator-back`, plus the runtime contract between the two Docker Compose setups.

## Base URL

| Context | Base URL |
|---|---|
| Backend Docker Compose (`docker compose up` in ai-calculator-back) | `http://localhost:8000` (published on `127.0.0.1:8000`) |
| Host `uv run python manage.py runserver` | `http://localhost:8000` |

All API routes are under `/api/`. The frontend calls `http://localhost:8000` directly
(dev fallback in `src/api/client.ts`, overridable with `VITE_API_BASE_URL`). No proxy.

## Authentication

None. The endpoint is public; no cookies, tokens or headers are required.

## `GET /api/health/` and `HEAD /api/health/`

Liveness check. **Does not touch the database**: it returns `200` even if PostgreSQL is
down (the compose health check relies on this).

### Request

- Path parameters: none
- Query parameters: none (ignored if sent)
- Request body: none
- Headers: none required. Cross-origin requests send `Origin` (see CORS).

### Response `200 OK`

`Content-Type: application/json`

```json
{"status": "ok", "service": "ai-calculator-back", "version": "1"}
```

| Field | Type | Value / meaning |
|---|---|---|
| `status` | string | Always `"ok"` |
| `service` | string | Always `"ai-calculator-back"` |
| `version` | string | API contract version, currently `"1"` (not the package version) |

`HEAD` returns the same status and headers with an empty body.

### Errors and other responses

| Case | Status | Details |
|---|---|---|
| `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS` (non-CORS) | `405 Method Not Allowed` | Header `Allow: GET, HEAD`; empty body. CSRF does not apply (never `403`) |
| Missing trailing slash, `GET`/`HEAD` `/api/health` | `301 Moved Permanently` | `Location: /api/health/` (query string kept) |
| Missing trailing slash, other methods | `308 Permanent Redirect` | `Location: /api/health/` (method and body kept) |
| Unknown path under `/api/` | `404 Not Found` | Django's default 404 (HTML with DEBUG on in Docker), not JSON |
| Backend not running / unreachable | — | Network error in the browser; the frontend shows "Backend unavailable" + Retry |
| `Host` header not in `DJANGO_ALLOWED_HOSTS` | `400 Bad Request` | Compose allows `localhost,127.0.0.1` |

### CORS

- Allowed origins in the backend compose (`CORS_ALLOWED_ORIGINS`):
  `http://localhost:5173`, `http://127.0.0.1:5173`.
  (Settings default without the variable additionally includes the `:3000` origins.)
- An allowed `Origin` gets `Access-Control-Allow-Origin: <origin>`; others get no CORS
  header (the browser blocks the response).
- Preflight `OPTIONS` with `Origin` + `Access-Control-Request-Method: GET` from an allowed
  origin → `200` with `Access-Control-Allow-Origin`.
- No credentials (`Access-Control-Allow-Credentials` is not sent).

## Runtime contract between the compose files

| Item | Value |
|---|---|
| Backend host port | `8000` → container `8000` (`runserver 0.0.0.0:8000`) |
| Frontend host port | `5173` (frontend compose) |
| Backend `DJANGO_DEBUG` | `true` (local development only) |
| Backend `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` |
| Backend `CORS_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` |
| Database | PostgreSQL 17 (`db` service), not exposed to the frontend |

The compose files do not reference each other; they only meet through these published
host ports.
