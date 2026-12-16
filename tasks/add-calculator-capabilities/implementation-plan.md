# Implementation Plan

Feature: **add-calculator-capabilities** (task dir `tasks/add-calculator-capabilities/`)
Backend branch: `ai/add-calculator-capabilities-backend` (base `7c94c6d`)
Frontend branch: `ai/add-calculator-capabilities-frontend` (base `34d4fb8`)

Revision 2 (2026-12-16). Includes the product owner's answers (see "Decisions" at the
end): "up to 5 operations" means **up to 5 numbers**; the breaking API change is accepted;
`=` with unclosed parentheses shows a hint. Points still marked **[Default]** were not
contested and stand as written.

## Feature overview

Today the calculator only takes **one operation between two numbers** (`a op b`). The
requirement is:

1. **Parentheses**: the user can group parts of the expression with `(` and `)`, e.g.
   `(2 + 3) × 4`.
2. **More operations**: one calculation can have **up to 5 numbers** (so up to 4
   operators), e.g.
   `(7 + 5) × 2 − 4 ÷ 2`.

What stays the same:

- The **backend computes** the result (the frontend never calculates). It uses `Decimal`,
  rounds the final result half-even to 10 decimal places, and normalizes `-0` to `0`.
- Every successful calculation is **stored** for the user and appears in History. Failed
  calculations are not stored and are explained inline and in the snackbar.
- The limits on each number (at most 15 integer digits, 10 decimal places), chaining the
  last result into the next calculation, Clear, the History table, date filter, pagination
  and soft delete.

Rules of the new expressions:

- **Operators:** `+`, `-`, `*`, `/` (shown as `+ − × ÷`). Usual precedence: `*` and `/`
  before `+` and `-`; operators of the same precedence are evaluated **left to right**;
  parentheses first.
- **"Up to 5 operations"** means **at most 5 numbers** in one expression (product owner
  decision), i.e. at most 4 binary operators. At least **2** numbers (1 operator) are
  required (a bare number such as `5` or `(5)` is not a calculation, as today). Parentheses
  and a unary minus do not count.
- **Parentheses** can be nested. Empty parentheses `()` and implicit multiplication
  (`2(3)`, `(2)(3)`, `(2)3`) are **not** allowed.
- **Negative numbers:** a unary minus is only accepted **directly in front of a number**
  (`-3`, `2 * -3`, `(-3 + 1)`). The keypad has no negative key; it appears only when a
  negative result is chained (e.g. result `-3`, then `+ 2` sends `-3 + 2`). The API accepts
  it anywhere a number may appear. Unary minus before `(` (`-(2 + 3)`) and unary plus are
  **not** accepted **[Default]**.

Out of scope: a backspace key, functions (`%`, `√`, powers), keyboard input, editing stored
operations, and changing History filters/pagination.

## Existing architecture

### Backend (`ai-calculator-back`): Django 6.1 + DRF, PostgreSQL, uv, ruff, mypy

- `operations/models.py`: `Operation` model: `user`, `operand_a` (Decimal 25/10),
  `operator` (`Operator` TextChoices `+ - * /`, `max_length=1`), `operand_b`, `result`
  (Decimal 40/10), `created_at`, `deleted_at` (soft delete via `OperationQuerySet`).
  Constants `OPERAND_MAX_DIGITS = 25`, `RESULT_MAX_DIGITS = 40`, `DECIMAL_PLACES = 10`.
- `operations/calculator.py`: pure logic. `compute(a, op, b)` with a `Context(prec=60,
  ROUND_HALF_EVEN)`, raises DRF `ValidationError` (`operand_b: Cannot divide by zero.`,
  `non_field_errors: Result is out of range.`); `format_decimal()` gives plain notation.
- `operations/serializers.py`: `OperationCreateSerializer` (validates `operand_a`,
  `operator`, `operand_b`; `validate()` calls `compute`), `OperationSerializer`
  (`id, operand_a, operator, operand_b, result, created_at`, with `PlainDecimalField`),
  `OperationFilterSerializer` (date filter).
- `operations/views.py`: `OperationListCreateView` (GET paginated list, POST create, POST
  throttled per user), `OperationDetailView` (DELETE soft delete). `operations/urls.py`
  under `/api/operations/`.
- `operations/migrations/0001_initial.py` is the only migration.
- `operations/tests.py`: `ComputeTests` (pure logic), `CreateTests`, `ListTests`,
  `DateFilterTests`, `DeleteTests`, `CsrfTests`, `CreateThrottleTests`.
- Contract of the current API: `tasks/calculator/api-contract.md`.
- Checks (CI): `ruff check`, `ruff format --check`, `mypy`, `makemigrations --check`, tests.

### Frontend (`ai-calculator-front`): React 19 + TypeScript, Vite, MUI, React Router, Vitest, Playwright, pnpm

- `src/api/operations.ts`: `Operator`, `Operation` and `OperationInput` types,
  `OPERATOR_SYMBOLS`, `formatExpression(op)` (`10 ÷ 3`), response parsers
  (`parseOperation` checks every field and throws `InvalidResponseError`),
  `createOperation`, `listOperations`, `deleteOperation`, `validationMessages`.
- `src/pages/CalculatorPage.tsx`: keypad state machine. `Entry = {a, op, b}`; `KEYS` grid
  (Clear spans 3 columns, `0` spans 2); `appendChar` enforces the digit limits while
  typing; `fitsOperand` blocks chaining a too-large result; `send()` POSTs and handles
  validation / network / timeout / 401 errors; display shows `expression` and `value`.
  Styles in `src/pages/CalculatorPage.css` (4-column grid).
- `src/pages/HistoryPage.tsx` and `src/components/DeleteOperationDialog.tsx` show
  `formatExpression(op) = result` (also used in the Delete button's `aria-label`).
- Test helpers: `src/test/fetchMock.ts` (`operation()` factory) and `e2e/mocks.ts`
  (`Operation` type, `operation()` factory, route mocks).
- Unit tests: `src/api/operations.test.ts`, `src/pages/CalculatorPage.test.tsx`,
  `src/pages/HistoryPage.test.tsx`.
- Playwright: `e2e/*.spec.ts` (project `chromium`, mocked backend) and
  `e2e/*.live.spec.ts` (project `live`, real backend on `127.0.0.1:8000`). Relevant files:
  `e2e/calculator.spec.ts`, `e2e/history.spec.ts`, `e2e/mobile.spec.ts`,
  `e2e/calculator.live.spec.ts`.
- Checks (CI): `pnpm format:check`, `typecheck`, `lint`, `knip`, `test:coverage`, `build`,
  `test:e2e`.

## Backend tasks

The backend changes first because it defines the new contract.

### B1. Expression evaluator (`operations/calculator.py`)

Replace the two-number `compute` with a **safe expression evaluator**. Never use `eval`,
`ast` evaluation or any third-party parser: a small tokenizer plus a recursive-descent
parser is enough and keeps the logic pure (no Django models), as today.

- **Tokenizer:** numbers (`digits`, optionally `.digits`; also `5.` and `.5` **[Default]**:
  accept both), the operators `+ - * /`, `(`, `)`, and whitespace (ignored). Anything else
  (letters, `e`/exponents, `,`, `%`, `**`, `^`, Unicode `× ÷ −`) is an invalid expression.
  Exponent notation, which the old `operand_*` fields accepted, is not accepted in an
  expression.
- **Grammar** (left-associative):
  ```
  expression := term (('+' | '-') term)*
  term       := factor (('*' | '/') factor)*
  factor     := NUMBER | '-' NUMBER | '(' expression ')'
  ```
- **Limits** (constants in `operations/models.py` or `calculator.py`, next to the existing
  ones):
  - `EXPRESSION_MAX_LENGTH = 255` characters of input (checked first, before tokenizing).
  - `MAX_NUMBERS = 5` number tokens per expression; minimum 2. In this grammar the
    number count is always the binary-operator count + 1, so either can be checked; check
    and report it as **numbers**. Unary minus does not count.
  - Each number keeps the current operand limits: ≤ 15 integer digits, ≤ 10 decimal places,
    ≤ 25 digits in total. Same message texts as DRF's `DecimalField` today, so the frontend
    copy does not change.
  - Nesting depth is bounded by the length limit (≤ 127 levels; Python recursion is safe).
- **Arithmetic:** `Decimal` only. Use a context with enough precision that `+ - *` stay
  exact for 5 numbers of 25 digits (e.g. `prec=200`, `ROUND_HALF_EVEN`, trapping
  `InvalidOperation`, `DivisionByZero`, `Overflow`). Intermediate values are **not** rounded
  to 10 places; only the **final** result is quantized half-even to 10 decimal places (so
  `1 / 3 * 3` = `"1"`). Keep the existing out-of-range check (≤ 30 integer digits, before
  and after rounding) and the `-0` → `0` normalization on the final result.
- **Errors** are raised as DRF `ValidationError` keyed on `expression` (except
  out-of-range, which stays `non_field_errors`). Exact texts are in "API contract
  requirements". Division by zero is detected for any zero divisor, including a
  parenthesized one (`5 / (2 - 2)`).
- **Canonical form:** the evaluator also returns the normalized expression text that is
  stored and returned: numbers in `format_decimal` form (`2.50` → `2.5`, `007` → `7`,
  `.5` → `0.5`, `-0` → `0`), ASCII operators, **one space around each binary operator**,
  no space inside parentheses or after a unary minus, user parentheses **kept as typed**
  (also redundant ones). Example: ` ( 2.50+3 )*4/-1 ` → `(2.5 + 3) * 4 / -1`.
  The canonical form must parse back to the same value (property used in tests).
- Suggested API: `evaluate(text: str) -> tuple[str, Decimal]` (canonical expression,
  result). Keep `format_decimal`. Remove `compute` once nothing uses it (or keep it as a
  thin helper if the backfill migration needs it).

### B2. Model and migration (`operations/models.py`, new migration)

- Add `expression = models.CharField(max_length=255)`. Normalization can make the text
  longer than the input (added spaces, `.5` → `0.5`). **[Default]**: if the canonical text
  exceeds 255 characters, reject it with the same "no more than 255 characters" message
  (practically unreachable with 5 numbers, but handled).
- Make `operand_a`, `operator`, `operand_b` **nullable** (`null=True, blank=True`). New
  rows leave them `NULL`. Existing rows keep their values: **no data is deleted** and the
  columns are **not dropped** in this feature (dropping them is a later, separate decision).
- Migration `0002_operation_expression` (generated with `uv run python manage.py
  makemigrations` on the host, then hand-edited) in three steps: add `expression` with a
  temporary default `''`, a `RunPython` **data migration** that backfills every existing row
  (also soft-deleted ones) as `f"{format_decimal(a)} {op} {format_decimal(b)}"` (e.g.
  `5 - -2` for a negative `operand_b`; valid in the new grammar), then remove the default.
  Provide a reverse function (reverse leaves the legacy fields untouched; reversing is only
  possible while no expression-only rows exist; document that the reverse refuses if any
  row has `operand_a IS NULL`). Use `apps.get_model`, not the imported model.
- `Operation.__str__` → `f'{self.expression} = {self.result}'`.
- Update the model docstring ("two-number calculation" → expression) and the comment on
  the limits.

### B3. Serializers and view (`operations/serializers.py`, `operations/views.py`)

- `OperationCreateSerializer`: a single field `expression = serializers.CharField(
  max_length=EXPRESSION_MAX_LENGTH, trim_whitespace=True)`; `validate()` calls
  `evaluate()` and puts the canonical `expression` and `result` in `validated_data`.
  `create()` stores `user`, `expression`, `result` (legacy fields left `NULL`). Other body
  fields (including `operand_a`, `operator`, `operand_b`) are ignored as today.
- `OperationSerializer`: fields `id, expression, result, created_at` (`result` still via
  `PlainDecimalField`). `operand_a`, `operator`, `operand_b` are no longer returned.
- Views, URLs, pagination, date filter, delete, CSRF and throttling: **no change**
  (`views.py` only if a docstring mentions two-number operations).

### B4. Backend tests (`operations/tests.py`)

- Replace `ComputeTests` with `EvaluateTests` (pure `SimpleTestCase`):
  - precedence and associativity: `2 + 3 * 4` = `14`, `10 - 4 - 3` = `3`,
    `100 / 10 / 5` = `2`, `8 / 4 * 2` = `4`;
  - parentheses: `(2 + 3) * 4` = `20`, nested `((1 + 2) * (3 + 4)) / 7` = `3`, redundant
    `((5)) + 1` = `6`;
  - exactly 5 numbers accepted (`1 + 2 + 3 + 4 + 5` = `15`, also with parentheses and
    unary minus); 6 numbers rejected (`1 + 2 + 3 + 4 + 5 + 6`); a single number rejected
    (`5`, `(5)`, `-5`);
  - unary minus: `-3 + 2` = `-1`, `2 * -3` = `-6`, `5 - -2` = `7`, and `2 * - 3` = `-6`
    (whitespace is ignored by the tokenizer); rejected: `-(2)`, `+3`, `--3`;
  - syntax errors: unbalanced `(2 + 3`, `2 + 3)`, `)(`, empty `()`, `2(3)`, `(2)(3)`,
    trailing operator `2 +`, leading binary operator `* 2`, `2 + * 3`, empty/blank string,
    letters, exponent `1e5`, `2,5`, Unicode `×`;
  - division by zero direct and parenthesized (`5 / (2 - 2)`, `5 / 0.000`);
  - number limits (16 integer digits, 11 decimals, 26 total digits) with the same messages;
  - final rounding only: `1 / 3 * 3` = `1`, `10 / 3` = `3.3333333333`, `2 / 3` =
    `0.6666666667`, half-even case; `-1 * 0` = `0`;
  - out of range: e.g. `999999999999999 * 999999999999999 * 999999999999999` (result has
    45 integer digits) → `non_field_errors`; the largest in-range result still passes;
  - canonical formatting examples (from B1) and round-trip `evaluate(canonical) ==
    (canonical, result)`;
  - 255-character limit (exactly 255 ok if valid, 256 rejected).
  - Keep `test_format_decimal`.
- `CreateTests`: POST `{"expression": "(2 + 3) * 4"}` → 201 with
  `{"operation": {"id", "expression": "(2 + 3) * 4", "result": "20", "created_at"}}` and
  the row stored with `NULL` legacy fields; canonical echo (`" (2.50+3)*4 "`); each 400
  case stores nothing; missing `expression`, `null`, non-string (number `5`, list) →
  messages per the contract; legacy body `{"operand_a", "operator", "operand_b"}` → 400
  `expression: This field is required.`; extra fields ignored. Keep 401 / 415 / 308 / 405
  tests.
- `ListTests`: representation is `id, expression, result, created_at` (no `operand_*`,
  `operator`, `user`, `deleted_at`); large values still plain notation.
- Migration backfill test: call the `RunPython` function (import it from the migration
  module via `importlib`) on rows created with legacy fields, assert `expression` (e.g.
  `10 / 3`, `5 - -2`, `2.5 * 4`). Alternatively a `MigrationExecutor` test migrating from
  `0001` to `0002`.
- `DeleteTests.test_model_str` updated to the new `__str__`.
- Update the test helpers that create rows (`OperationsTestCase`) to set `expression`.

### B5. Backend documentation

- Write `tasks/add-calculator-capabilities/api-contract.md` (the full new contract, as
  built, in the style of `tasks/calculator/api-contract.md`, listing every deviation).
- `README.md` only if it describes the two-number API (check; update briefly if so).

## API contract requirements

Only `POST /api/operations/` and the **Operation object** change. Auth, CSRF, trailing
slashes, `GET /api/operations/` query params and pagination, `DELETE
/api/operations/{id}/`, throttling (`429` + `Retry-After`) and the auth endpoints stay as in
`tasks/calculator/api-contract.md` and `tasks/register-login/api-contract.md`. The backend
developer writes the final, as-built contract to
`tasks/add-calculator-capabilities/api-contract.md`; the frontend follows that file.

### Operation object (changed)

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
| `id` | integer | unchanged |
| `expression` | string | **New.** Canonical form: ASCII operators `+ - * /`, one space around each binary operator, `(`/`)` without inner spaces, unary minus attached to its number (`-3`), numbers as decimal strings (plain notation, no trailing zeros). Existing rows are backfilled as `a op b` (e.g. `10 / 3`, `5 - -2`) |
| `result` | string | unchanged (decimal string, half-even, 10 places, never `-0`) |
| `created_at` | string | unchanged |

**Removed from responses:** `operand_a`, `operator`, `operand_b`. This is a **breaking
change** for the current frontend (its parser rejects the new object), so backend and
frontend must be deployed together (see Risks).

### `POST /api/operations/` (changed request)

```json
{"expression": "(7 + 5) * 2 - 4 / 2"}
```

| Field | Type | Rules |
|---|---|---|
| `expression` | string | Required, ≤ 255 characters (surrounding whitespace trimmed first). Grammar and limits from B1: numbers, `+ - * /`, parentheses, unary minus directly before a number, 2 to 5 numbers (1 to 4 binary operators), each number ≤ 15 integer digits / ≤ 10 decimals / ≤ 25 digits |

`201 Created`: `{"operation": Operation}` with the canonical `expression` and the backend
`result`.

`400` errors (nothing stored). Each is a single message in a list. Exact wording is the
backend developer's to finalize, but it must be **short, user-facing English** and
documented verbatim in the contract; suggested texts:

| Case | Body |
|---|---|
| missing | `{"expression": ["This field is required."]}` |
| `null` | `{"expression": ["This field may not be null."]}` |
| empty / blank | `{"expression": ["This field may not be blank."]}` |
| not a string (number, list, object) | `{"expression": ["Not a valid string."]}` |
| > 255 characters | `{"expression": ["Ensure this field has no more than 255 characters."]}` |
| invalid character or syntax (unbalanced or empty parentheses, implicit multiplication, misplaced operator, exponent, …) | `{"expression": ["Invalid expression."]}` — a more specific message such as `"Parentheses are not balanced."` is welcome; document each one |
| a single number (no operator) | `{"expression": ["Enter at least one operation."]}` |
| more than 5 numbers | `{"expression": ["Use at most 5 numbers."]}` |
| a zero divisor | `{"expression": ["Cannot divide by zero."]}` (same text as today) |
| number limits | `{"expression": ["Ensure that there are no more than 15 digits before the decimal point."]}` (and the 10-decimal-places / 25-digits messages, as today) |
| final result too large | `{"non_field_errors": ["Result is out of range."]}` (now reachable, e.g. multiplying three 15-digit numbers) |

The legacy body `{"operand_a", "operator", "operand_b"}` is **not** accepted any more
(→ `expression: This field is required.`). Other status codes (401, 403 CSRF, 415, 429,
405, 308) are unchanged.

### `GET /api/operations/`

Unchanged parameters, pagination and errors; each item in `operations` is the new
Operation object.

## Frontend tasks

Start the API-layer changes against this plan; finish against the backend's
`tasks/add-calculator-capabilities/api-contract.md` (exact messages, any deviation).

### F1. API layer (`src/api/operations.ts`)

- `Operation` → `{ id: number; expression: string; result: string; created_at: string }`.
  `OperationInput` → `{ expression: string }`.
- `parseOperation`: require `expression` to be a non-empty string; drop the
  `operand_*`/`operator` checks. Remove `OPERATORS` if unused (knip will flag dead
  exports).
- `createOperation(input)` sends only `{ expression }`.
- `formatExpression(expression: string)`: turn the canonical ASCII text into the display
  form by replacing the **binary** operators only (they are always surrounded by single
  spaces): `' + '` stays, `' - '` → `' − '`, `' * '` → `' × '`, `' / '` → `' ÷ '`. A unary
  minus (`-3`) stays a hyphen, as in results. Keep `Operator` and `OPERATOR_SYMBOLS` (the
  keypad still uses them).
- Update the contract pointer comment to `tasks/add-calculator-capabilities/api-contract.md`.

### F2. Calculator page (`src/pages/CalculatorPage.tsx`, `src/pages/CalculatorPage.css`)

- **State:** replace `Entry {a, op, b}` with a list of tokens (number strings,
  operators, `(`, `)`), e.g. `type Token = { kind: 'number'; value: string } | { kind:
  'operator'; value: Operator } | { kind: 'open' } | { kind: 'close' }`. The token being
  typed is the last number token. Keep `appendChar` (per-number digit limits) and
  `fitsOperand`.
- **Keypad:** add `(` (aria-label `Open parenthesis`) and `)` (aria-label `Close
  parenthesis`) keys. Layout stays a 4-column grid: first row becomes `C ( ) ÷` (Clear no
  longer spans 3 columns); the rest unchanged (`7 8 9 ×`, `4 5 6 −`, `1 2 3 +`,
  `0`(wide) `.` `=`). Keep `min-height: 48px` touch targets.
- **Input rules** (block silently, like the digit limits today; the backend stays the
  authority):
  - digit / `.`: starts or extends a number; not allowed right after `)` (no implicit
    multiplication).
  - `(`: allowed at the start, after an operator or after `(`. Not after a number or `)`.
  - `)`: allowed only if there is an unclosed `(` and the last token is a number or `)`
    (so `()` and `(2 +)` cannot be built).
  - operator: allowed after a number or `)`; pressing an operator right after another
    operator **replaces** it (today's behaviour); not allowed at the start or right after
    `(`. Once the expression has **5 numbers**, a further operator (which would start a
    6th number) is **blocked** and a hint is shown: `Up to 5 numbers.`
  - `=`: sends only when the expression is complete: at least one operator, last token a
    number or `)`, and all parentheses closed. Parentheses are **not** auto-closed.
    - With **unclosed parentheses**, nothing is sent and a hint is shown:
      `Close all parentheses.` (product owner decision).
    - Other incomplete input (trailing operator, no operator, empty) sends nothing
      silently, as today.
  - **Hints** (both cases above): one inline line under the display, non-error style
    (not red, no snackbar, the display keeps its normal border), `role="status"` so screen
    readers announce it, e.g. `<p id="calc-hint" className="calc__hint" role="status">`.
    It disappears on the next key that changes the expression (or Clear). It is not an
    error: `error` state and `dismissError()` are untouched. Add `.calc__hint` to
    `CalculatorPage.css`.
  - A trailing `.` in a number is dropped when building the request (`5.` → `5`), as
    today.
- **Request:** `createOperation({ expression })` where `expression` is the tokens joined in
  the canonical ASCII form (binary operators with spaces, e.g. `(7 + 5) * 2 - 4 / 2`).
- **Chaining:** after a result, pressing an operator starts a new expression `[result, op]`
  (blocked with the existing `RESULT_TOO_LARGE` message if the result does not fit the
  number limits). A negative result is sent with its unary minus (`-3 + 2`). Pressing `(`
  or a digit after a result starts a new expression.
- **Display:** the expression line shows the whole expression typed so far with display
  symbols (via the same `× ÷ −` mapping), the value line shows the number being typed (or
  `0`). While pending: `<expression> =` and `Calculating…`; after success:
  `formatExpression(result.expression) =` and `result.result`. Long expressions must wrap
  inside the display (the display already has `overflow-wrap: anywhere`; check the
  expression span too).
- Error handling (`failureMessage`, Retry, timeout, 401 → login, snackbar dismissal) is
  unchanged; backend messages keyed on `expression` already come through
  `validationMessages`.
- Update the component doc comment ("Two-number calculator" → expressions).

### F3. History and delete dialog

- `src/pages/HistoryPage.tsx`: `formatExpression(op.expression)` in the Expression cell and
  in `describeOperation` (Delete button label `Delete (7 + 5) × 2 = 24`). Long expressions
  must wrap in the table cell on mobile (check `src/pages/HistoryPage.css`,
  `.history__number`).
- `src/components/DeleteOperationDialog.tsx`: same `formatExpression(op.expression)`.

### F4. Test helpers

- `src/test/fetchMock.ts` and `e2e/mocks.ts`: `operation()` factory and `Operation` type
  → `{ id, expression: '10 / 3', result, created_at }`; update the contract comment.

### F5. Frontend docs

- `README.md`: only if it describes the calculator as two-number (check).

## Dependencies and execution order

1. **PM plan** (this file, revision 2, product owner answers included).
2. **Backend B1–B4** in the backend worktree; then **B5** writes
   `tasks/add-calculator-capabilities/api-contract.md`. The migration (B2) needs a database
   to test (`manage.py test` creates a test database; never touch the dev `db.sqlite3` /
   Postgres data).
3. **Frontend F1–F4** can start in parallel against this plan's contract section with the
   backend mocked (unit tests + `chromium` Playwright project). Before finishing, align
   error texts and any deviation with the backend's `api-contract.md`.
4. **Live Playwright** (`pnpm test:e2e:live`) runs last, when the backend branch is
   running on `127.0.0.1:8000` with migration `0002` applied.
5. Deploy backend and frontend **together** (breaking response change).

Only the backend defines the contract; the frontend has no change the backend depends on.

## Testing strategy

### Backend (`ai-calculator-back`)

- `uv run python manage.py test` (or `docker compose exec backend python manage.py test`
  if the stack is already running; do not start/stop containers unless allowed).
- `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`,
  `uv run python manage.py makemigrations --check --dry-run` (after the new migration
  exists).
- New/updated tests listed in B4: `EvaluateTests`, `CreateTests`, `ListTests`, migration
  backfill test, `test_model_str`. Unchanged suites (`DateFilterTests`, `DeleteTests`,
  `CsrfTests`, `CreateThrottleTests`, `accounts`, `core`) must still pass after updating
  their row factories.

### Frontend (`ai-calculator-front`)

- `pnpm typecheck`, `pnpm lint`, `pnpm knip`, `pnpm format:check`, `pnpm test`
  (or `test:coverage`), `pnpm build`.
- **Unit (Vitest):**
  - `src/api/operations.test.ts`: `parseOperationResponse`/`parseOperationsPage` accept
    the new object and reject a missing/non-string `expression`; `createOperation` body is
    exactly `{ expression }`; `formatExpression('(7 + 5) * 2 - 4 / 2')` →
    `(7 + 5) × 2 − 4 ÷ 2`, and `-3 + 2` keeps the unary hyphen (`-3 + 2`), `5 - -2` →
    `5 − -2`.
  - `src/pages/CalculatorPage.test.tsx`: existing cases adapted (`12 × 3` now sends
    `{expression: '12 * 3'}`); new cases: parentheses build and send
    `(2 + 3) * 4`; nested parentheses; precedence is not computed locally (result is the
    mocked backend's); `)` blocked without an open `(` and after an operator; `(` blocked
    after a number; digit blocked after `)`; `=` sends nothing with unclosed parentheses,
    a trailing operator or no operator; `=` with unclosed parentheses shows
    `Close all parentheses.` (role status) and sends nothing, and the hint goes away after
    `)`; 5 numbers allowed, the operator after the 5th number blocked with
    `Up to 5 numbers.`; operator replaces operator; chaining a negative result sends `-3 + 2`; a 400
    `{"expression": [...]}` message is shown inline and in the snackbar.
  - `src/pages/HistoryPage.test.tsx` (and the dialog if tested there): rows and delete
    label show the formatted expression.
- **Playwright, project `chromium` (mocked, `pnpm test:e2e`):**
  - `e2e/calculator.spec.ts`: update `12 × 3` test to assert the POST body
    `{expression: '12 * 3'}`; new test: `( 7 + 5 ) × 2 − 4 ÷ 2 =` POSTs
    `{expression: '(7 + 5) * 2 - 4 / 2'}` with the CSRF header and shows the mocked result
    and expression (5 numbers: the maximum); new test: after 5 numbers the next operator is
    blocked (hint `Up to 5 numbers.` visible, `=` POSTs the 5-number expression); new test:
    `( 2 + 3 =` shows `Close all parentheses.` and sends no POST, then `) × 4 =` POSTs
    `(2 + 3) * 4`; a 400 `{"expression": ["Use at most 5 numbers."]}` is shown inline and
    in the snackbar. Division by zero / unreachable / Retry tests adapted to the new body.
  - `e2e/history.spec.ts`: mocked rows use `expression`; table and Delete label show
    `(7 + 5) × 2 − 4 ÷ 2`.
  - `e2e/mobile.spec.ts`: a long 5-number expression in History and in the calculator
    display wraps without horizontal page scroll.
  - `e2e/layout.spec.ts`: check the keypad still fits (new first row).
- **Playwright, project `live` (real backend, `pnpm test:e2e:live`):**
  - `e2e/calculator.live.spec.ts`: keep `7 + 5 = 12` and `8 ÷ 0`; add `( 7 + 5 ) × 2 −
    4 ÷ 2 =` → `22` (backend precedence) and `2 + 3 × 4 =` → `14`; History shows both
    expressions; delete flow uses the new label. Optionally `5 ÷ ( 2 − 2 )` → `Cannot divide
    by zero.`.
  - `e2e/auth.live.spec.ts`: unchanged, must still pass.
- Report any suite that cannot be run (e.g. no backend running for `live`) as **NOT RUN**
  with the reason.

## Acceptance criteria

1. The keypad has `(` and `)` keys; the user can build and calculate expressions such as
   `(2 + 3) × 4` and `(7 + 5) × 2 − 4 ÷ 2`, with up to 5 numbers.
2. The result follows standard precedence (`2 + 3 × 4` = `14`), left-to-right
   associativity and parentheses, computed **only by the backend** with `Decimal` and final
   half-even rounding to 10 places.
3. A 6th number cannot be entered in the UI (hint `Up to 5 numbers.`), and the API rejects
   it with a 400; a calculation with no operation is not sent and is rejected by the API.
   Pressing `=` with unclosed parentheses sends nothing and shows `Close all parentheses.`
4. Unbalanced or empty parentheses and implicit multiplication cannot be built in the UI
   and are rejected by the API (400, nothing stored).
5. Division by zero anywhere in the expression (including `5 ÷ (2 − 2)`) gives `Cannot
   divide by zero.` inline and in the snackbar, nothing stored.
6. `POST /api/operations/` accepts `{"expression": "…"}` and returns the stored operation
   with the canonical `expression` and `result`; `GET /api/operations/` returns
   `expression` for every row, including rows created before this feature (backfilled).
7. History and the delete dialog show the full expression with display symbols
   (`× ÷ −`); long expressions wrap on mobile.
8. Chaining a result (including a negative one) into a new expression still works; the
   number limits (15 integer digits, 10 decimals) still apply to every number.
9. No existing data is lost: legacy columns are kept, the migration only adds and
   backfills.
10. All backend checks (tests, ruff, mypy, makemigrations check) and frontend checks
    (typecheck, lint, knip, format, unit tests, build, Playwright `chromium`) pass; the
    `live` project passes against the updated backend.

## Risks and questions

### Decisions (product owner, 2026-12-16)

1. **"Up to 5 operations" = up to 5 numbers** (at most 4 operators). Constant
   `MAX_NUMBERS = 5` on each side.
2. **Breaking API change accepted**: `operand_a`, `operator`, `operand_b` are removed from
   responses; backend and frontend are deployed together.
3. **`=` with unclosed parentheses**: nothing is sent and a hint is shown
   (`Close all parentheses.`); no auto-closing.
4. Not contested, so they stand: the operator that would start a 6th number is blocked
   with a hint; no `±` key; no backspace key; unary minus only directly before a number.

### Open items (no answer needed to start)

- **Legacy columns**: kept nullable in this feature; dropping them later needs a separate
  decision.
- **Hint wording** (`Up to 5 numbers.`, `Close all parentheses.`, and the API's
  `Use at most 5 numbers.`) can be adjusted by the product owner without changing the
  design.

Risks:

- **Breaking API change (accepted)**: an old frontend against the new backend fails to
  parse the history and cannot create operations. Mitigation: deploy together; the live
  Playwright run validates the pair.
- **Parser safety**: user input is parsed server-side. Mitigation: hand-written tokenizer
  and parser, no `eval`, 255-character limit checked before parsing, bounded recursion,
  exhaustive negative tests.
- **Precision**: intermediate results with several divisions are not exact
  (`prec=200`); only the final result is rounded. `+ - *` stay exact for 5 numbers within
  the limits. Results that were "unreachable out of range" before are now reachable
  (`Result is out of range.`), and the frontend already shows that message.
- **Migration on existing data**: the backfill runs over all rows (including soft-deleted
  ones); it must be tested with negative and decimal operands. Reverse migration is
  limited once expression-only rows exist.
- **Canonical vs typed expression**: the stored expression is normalized (spaces, number
  format), so it may differ slightly from what the user typed (e.g. `2.50` → `2.5`); this is
  the same behaviour as today's operand echo.
- **Mobile layout**: a 5-number expression with 25-digit numbers is long; the display
  and the History cell must wrap (covered by `e2e/mobile.spec.ts`).
- **Throttling** is unchanged (per POST), so longer expressions do not change the rate
  limit.
