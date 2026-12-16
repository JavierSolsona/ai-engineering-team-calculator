# API Contract — project-install

Backend: Django 6.1.4 (`ai-calculator-back`). Frontend: React 19 (`ai-calculator-front`).

This feature only scaffolds a blank project, so the API has one endpoint. The frontend uses it to confirm it can reach the backend. All responses below were checked against a running dev server.

## Base URL

| Environment | Base URL |
|---|---|
| Local dev (`uv run python manage.py runserver`) | `http://localhost:8000` |

- All API routes are under the `/api/` prefix.
- **Trailing slash is required.** A request without it, such as `/api/health`, is redirected to `/api/health/`: `301` for `GET`/`HEAD`, `308` for any other method (keeps the method and body). Always call the slashed URL.
- No authentication is needed.
- Response bodies are JSON (`Content-Type: application/json`), except for the error cases noted below.

## CORS

- The backend sends `Access-Control-Allow-Origin` only to origins in `CORS_ALLOWED_ORIGINS`.
- Default allowed origins:
  - `http://localhost:5173` and `http://127.0.0.1:5173` (Vite)
  - `http://localhost:3000` and `http://127.0.0.1:3000`
- A request from any other origin gets no CORS header, so the browser blocks it.
- Credentials (cookies) are **not** allowed cross-origin, so do not send `credentials: 'include'`.
- A CORS preflight `OPTIONS` (with `Origin` and `Access-Control-Request-Method` headers) returns `200`; the CORS middleware answers it. Allowed request headers: `accept`, `authorization`, `content-type`, `user-agent`, `x-csrftoken`, `x-requested-with`.
- If the frontend runs on a different origin, set `CORS_ALLOWED_ORIGINS` (comma-separated) in the backend environment.

## Endpoints

### `GET /api/health/` (also `HEAD`)

Liveness check: confirms the backend is up and reachable from the frontend.

**Request**
- Method: `GET` or `HEAD` (`HEAD` returns the same status and headers with no body, for load balancers and uptime monitors)
- Path parameters: none
- Query parameters: none
- Body: none

**Response `200 OK`**

```json
{
  "status": "ok",
  "service": "ai-calculator-back",
  "version": "1"
}
```

| Field | Type | Description |
|---|---|---|
| `status` | string | Always `"ok"` when the service answers |
| `service` | string | Service identifier, always `"ai-calculator-back"` |
| `version` | string | API contract version, currently `"1"` (not the backend package version) |

**Errors**

| Status | When | Body |
|---|---|---|
| `301 Moved Permanently` | `GET`/`HEAD` with the trailing slash missing (`/api/health`) | Empty; `Location: /api/health/` |
| `308 Permanent Redirect` | Any other method with the trailing slash missing | Empty; `Location: /api/health/` |
| `405 Method Not Allowed` | Any method other than `GET`/`HEAD` (`POST`, `PUT`, `PATCH`, `DELETE`, and `OPTIONS` that is not a CORS preflight) | Empty; header `Allow: GET, HEAD` |
| Network error / no response | Backend down, or origin not in CORS allow-list | n/a. The frontend should treat this as "backend unavailable" |

### Unknown routes

Any undefined path under `/api/` returns `404 Not Found`. The body is **HTML, not JSON** (the Django default page). The frontend should check the status code and must not try to parse this body as JSON.

## Example (frontend)

```js
const res = await fetch('http://localhost:8000/api/health/');
if (!res.ok) throw new Error(`Health check failed: ${res.status}`);
const data = await res.json(); // { status: 'ok', service: 'ai-calculator-back', version: '1' }
```
