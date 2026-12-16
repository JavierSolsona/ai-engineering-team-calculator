# API contract: add-calculator-capabilities

As built in `ai-calculator-back` (branch `ai/add-calculator-capabilities-backend`). Every
response below is covered by tests in `operations/tests.py`.

Only **`POST /api/operations/`** and the **Operation object** change. Everything else
(general rules, authentication, CSRF, trailing slashes, `GET /api/operations/` query
parameters and pagination, `DELETE /api/operations/{id}/`, throttling, auth endpoints) is
unchanged and documented in `tasks/calculator/api-contract.md` and
`tasks/register-login/api-contract.md`.

**Breaking change:** `operand_a`, `operator` and `operand_b` are no longer accepted in the
request nor returned in responses. Backend and frontend must be deployed together.

Backend files: `operations/calculator.py` (parser and evaluator), `operations/models.py`
(limits), `operations/serializers.py`, `operations/migrations/0002_operation_expression.py`.

## General rules (unchanged, summary)

- Base URL in development: `http://localhost:8000` (or `http://127.0.0.1:8000`).
- All paths end with a slash (`308` redirect for POST without it).
- JSON only (`Content-Type: application/json`, otherwise `415`).
- Authentication: the Django session cookie; send requests with `credentials: 'include'`.
  Not logged in → `401 {"detail": "Authentication credentials were not provided."}`.
- CSRF: every POST and DELETE needs `X-CSRFToken: <token>` plus the `csrftoken` cookie
  (from `GET /api/auth/csrf/`). Missing/wrong → `403 {"detail": "CSRF Failed: …"}`.
- Validation errors: `400 {"<field>": ["message"]}`; errors not tied to a field use
  `non_field_errors`. Every other error is `{"detail": "message"}`.

## Operation object (changed)

```json
{
  "id": 42,
  "expression": "(7 + 5) * 2 - 4 / 2",
  "result": "22",
  "created_at": "2026-12-16T10:15:30.123456Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | integer | Primary key (unchanged) |
| `expression` | string | **New.** The calculation in canonical form (see below). Never empty |
| `result` | string | Decimal string computed by the backend (unchanged format: plain notation, no exponent, no trailing zeros, rounded half-even to 10 decimal places, never `"-0"`) |
| `created_at` | string | ISO 8601 in UTC with `Z` (unchanged; the fraction is omitted when the microseconds are 0) |

**Removed:** `operand_a`, `operator`, `operand_b`. `user` and `deleted_at` are still never
returned.

### Canonical `expression`

- ASCII operators only: `+`, `-`, `*`, `/` (never `×`, `÷`, `−`).
- **Exactly one space on each side of every binary operator**: `2 + 3`, `(7 + 5) * 2`.
- A **unary minus** is written directly before its number, with no space: `-3 + 2`,
  `2 * -3`, `5 - -2`. A binary operator always has a space on both sides, so the
  frontend can tell them apart by the surrounding spaces (`" - "` is binary, a `-`
  without a space after it is unary).
- Parentheses with no space inside: `(2 + 3) * 4`. The user's parentheses are **kept as
  sent**, including redundant ones (`((5)) + 1`).
- Numbers in the same decimal-string format as `result`: `2.50` → `2.5`, `007` → `7`,
  `.5` → `0.5`, `5.` → `5`, `-0` → `0`.
- Example: request `" ( 2.50+3 )*4/-1 "` → stored and returned `"(2.5 + 3) * 4 / -1"`.
- Sending the canonical form again gives the same canonical form and result.

**Rows created before this feature** (two-number operations) were backfilled by migration
`0002` as `"<a> <op> <b>"` with the same number format, e.g. `"10 / 3"`, `"5 - -2"`,
`"2.5 * 4"`. They follow the same canonical rules, so the frontend needs no special case.
Rows inserted by the previous code during a rolling deploy (stored with an empty
`expression`, see "Database migration") are returned in the same `"<a> <op> <b>"` form.

## `POST /api/operations/` (changed)

Compute an expression and store it for the logged-in user. Needs `X-CSRFToken`.
Throttled per user (unchanged: `429` with `Retry-After`).

### Request body

```json
{"expression": "(7 + 5) * 2 - 4 / 2"}
```

| Field | Type | Rules |
|---|---|---|
| `expression` | **string** (JSON numbers, booleans, lists and objects are rejected) | Required. Surrounding whitespace is trimmed, then at most **255 characters**. Syntax below |

Other fields in the body are ignored (including `operand_a`, `operator`, `operand_b`,
`result`, `user`, `deleted_at`).

### Expression syntax

```
expression := term (('+' | '-') term)*
term       := factor (('*' | '/') factor)*
factor     := NUMBER | '-' NUMBER | '(' expression ')'
NUMBER     := digits | digits '.' digits? | '.' digits      (ASCII digits 0-9 only)
```

- Operators `+ - * /`, usual precedence (`*` and `/` before `+` and `-`), operators of
  the same precedence evaluated **left to right**, parentheses first. `2 + 3 * 4` = `14`,
  `10 - 4 - 3` = `3`, `100 / 10 / 5` = `2`.
- **2 to 5 numbers** per expression (that is 1 to 4 binary operators). Parentheses and the
  unary minus do not count. `5`, `(5)` and `-5` alone are rejected.
- Parentheses can be nested, at most **50 levels** open at the same time (deeper is
  `Invalid expression.`). Empty parentheses `()` and implicit multiplication
  (`2(3)`, `(2)(3)`, `(2)3`) are rejected.
- **Unary minus** only directly before a number (whitespace between them is allowed and
  ignored: `2 * - 3` is `2 * -3`). Rejected: `-(2 + 3)`, unary plus `+3`, `--3`.
- Whitespace (spaces, tabs, newlines) anywhere is ignored.
- Anything else is rejected: letters, exponent notation (`1e5`), `,`, `%`, `^`, `**`,
  Unicode operators (`×`, `÷`, `−`), non-ASCII digits.
- Each number: at most **15 digits before** the decimal point, **10 decimal places** and
  **25 digits in total** (leading zeros do not count), as for the old operands.

### Calculation rules

- `Decimal` arithmetic, never floating point (`0.1 + 0.2` = `"0.3"`).
- Intermediate values are **not** rounded to 10 places (`+ - *` are exact; divisions keep
  200 significant digits). Only the **final** result is rounded **half-even to 10 decimal
  places**: `1 / 3 * 3` = `"1"`, `10 / 3` = `"3.3333333333"`, `2 / 3` = `"0.6666666667"`.
- A negative zero result is returned as `"0"` (`-1 * 0` = `"0"`).
- The final result must fit **30 integer digits** (checked before and after rounding),
  otherwise `Result is out of range.` This is now reachable, e.g.
  `999999999999999 * 999999999999999 * 999999999999999`.

### 201 Created

```json
{"operation": {"id": 42, "expression": "(7 + 5) * 2 - 4 / 2", "result": "22", "created_at": "2026-12-16T10:15:30.123456Z"}}
```

The stored row: the canonical `expression` and the backend-computed `result`.

### 400 errors (nothing is stored)

Each error body has exactly one key with exactly one message. Messages are final and
verbatim:

| Case | Body |
|---|---|
| `expression` missing (also the legacy body `{"operand_a", "operator", "operand_b"}`) | `{"expression": ["This field is required."]}` |
| `null` | `{"expression": ["This field may not be null."]}` |
| empty or only whitespace | `{"expression": ["This field may not be blank."]}` |
| not a JSON string (number, boolean, list, object) | `{"expression": ["Not a valid string."]}` |
| more than 255 characters after trimming (or, practically unreachable, a canonical form longer than 255) | `{"expression": ["Ensure this field has no more than 255 characters."]}` |
| invalid character, or a syntax error: empty `()`, implicit multiplication, missing or misplaced operator (`2 +`, `* 2`, `2 + * 3`, `(2) +`), unary minus not before a number, two numbers in a row (`1.2.3`), more than 50 nested parentheses, etc. | `{"expression": ["Invalid expression."]}` |
| unbalanced parentheses: a `(` never closed (`(2 + 3`, `(2 +`) or a `)` without its `(` (`2 + 3)`) | `{"expression": ["Parentheses are not balanced."]}` |
| a single number (no operator) | `{"expression": ["Enter at least one operation."]}` |
| more than 5 numbers | `{"expression": ["Use at most 5 numbers."]}` |
| a number with too many digits | `{"expression": ["Ensure that there are no more than 25 digits in total."]}`, `{"expression": ["Ensure that there are no more than 10 decimal places."]}` or `{"expression": ["Ensure that there are no more than 15 digits before the decimal point."]}` (checked in this order, same texts as before) |
| a zero divisor anywhere, also computed (`5 / 0`, `5 / 0.000`, `5 / (2 - 2)`) | `{"expression": ["Cannot divide by zero."]}` |
| final result does not fit | `{"non_field_errors": ["Result is out of range."]}` |

Order of the checks (only the first failure is reported): string/blank/length → characters
→ syntax (parentheses) → number count (at least 2, then at most 5) → each number's digit
limits (left to right) → evaluation (division by zero, left to right) → result range.
Example: `1 + 2 + 3 + 4 + 5 + 6 / 0` gives `Use at most 5 numbers.`

Other status codes are unchanged: `401` not logged in, `403` CSRF, `415` non-JSON body,
`429` throttled (with `Retry-After`), `405` other methods, `308` missing trailing slash.

## `GET /api/operations/`

Unchanged parameters, pagination, headers and errors (see
`tasks/calculator/api-contract.md`). Each item in `operations` is the new Operation
object `{"id", "expression", "result", "created_at"}`, including rows created before this
feature (backfilled).

## `DELETE /api/operations/{id}/`

Unchanged.

## Database migration

`operations/migrations/0002_operation_expression.py`:

- Adds `expression` (`varchar(255)`, NOT NULL, database default `''`) and backfills
  **every** existing row (soft-deleted ones too) as `"<a> <op> <b>"`. The database default
  is kept so that, during a rolling deploy, replicas still running the previous code can
  insert (their INSERT has no `expression`). The new code always stores a non-empty
  expression; a row inserted by old code in that window is stored with `expression` `''`
  but still has its legacy columns, and the API **returns** it as `"<a> <op> <b>"` (the same
  text the backfill writes; backend: `operations/serializers.py`,
  `OperationSerializer.to_representation`). So the API never returns an empty
  `expression`.
- Makes `operand_a`, `operator`, `operand_b` nullable. They are **kept** with their data
  (no column dropped, no row deleted); new rows leave them `NULL`. Dropping them is a
  later, separate decision.
- Reversible only while every row still has its legacy values: the reverse refuses
  (`RuntimeError`) once any row was created from an expression.

## Deviations from the plan

None in behaviour. Details the plan left open, now fixed by the implementation:

- The plan's optional specific message for parentheses is implemented:
  `Parentheses are not balanced.` is used for unclosed `(` and stray `)`. Other
  parenthesis mistakes (empty `()`, `)(`, implicit multiplication) are
  `Invalid expression.`
- JSON numbers are rejected with `Not a valid string.` (DRF's `CharField` would otherwise
  turn `5` into `"5"`).
- Whitespace between a unary minus and its number is accepted (`2 * - 3`), as the plan's
  test list requires; the canonical form removes it.
- Only ASCII digits are numbers (`２`, `٣` are invalid characters).
- The plan said nesting was bounded only by the length limit; code review asked for an
  explicit cap, so more than 50 nested parentheses is `Invalid expression.` (keeps the
  parser far from Python's recursion limit; 5 numbers never need that many).
- The legacy `operator` column keeps its choices and becomes nullable like the operands.
