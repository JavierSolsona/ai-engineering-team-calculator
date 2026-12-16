# Implementation Plan

Feature: **utilities**. Add code-quality and commit-guard tooling to the backend
(`ai-calculator-back`) and frontend (`ai-calculator-front`).

> **Status: approved by the human on 2026-12-03** with these decisions:
> - Keep backend mypy and coverage thresholds.
> - Keep the pre-push hooks.
> - **No** commit-message or PR-title checks in CI.
> - **Add** to the frontend: React accessibility lint rules (`eslint-plugin-jsx-a11y`), the stricter
>   `typescript-eslint` presets, and dead-code detection (Knip).
> - **Not included:** Dependabot/Renovate, dependency audits, stricter mypy settings.
> - Coverage threshold: **80% minimum** in both repos.

## Feature overview

Both projects were just scaffolded. Each one already has a linter, a formatter and a CI
workflow (details below). Nothing stops bad code or bad commit messages **locally, before
they reach CI**, and some standard tools are still missing. This feature adds them:

1. **Git hooks ("guards")** in both repos:
   - `pre-commit`: lint and format the staged files.
   - `commit-msg`: enforce the [Conventional Commits](https://www.conventionalcommits.org/)
     format. Both repos' history already follows it (`feat:`, `fix(a11y):`, `ci:`, `build:`,
     `docs:`, `chore:`).
   - `pre-push`: run the fast checks (type check and unit tests) before code leaves the machine.
2. **Shared editor standard**: an `.editorconfig`, identical in both repos.
3. **Backend static type checking** (mypy with django-stubs), to match `tsc` on the frontend.
4. **Test coverage reporting with an 80% minimum** in both repos (coverage.py and
   `@vitest/coverage-v8`), enforced in CI.
5. **Frontend lint hardening**: React accessibility rules (`eslint-plugin-jsx-a11y`) and the
   `strictTypeChecked` + `stylisticTypeChecked` presets of `typescript-eslint`.
6. **Frontend dead-code detection** with Knip (unused files, exports and dependencies),
   enforced in CI.
7. **Docs and CI** updated to match.

This is a tooling-only change. No application behaviour, endpoint or UI changes.

### Already present (do NOT replace or duplicate)

| Concern | Backend | Frontend |
|---|---|---|
| Package manager | uv (`uv.lock`, `[dependency-groups].dev`) | pnpm 11.10 (`packageManager`, `pnpm-lock.yaml`) |
| Linter | Ruff (`E,F,W,I,B,UP,DJ,S`), `pyproject.toml` | ESLint 10 flat config, type-aware (`eslint.config.js`) |
| Formatter | `ruff format` (single quotes, 100 cols) | Prettier (`.prettierrc.json`: no semi, single quotes, 100 cols) |
| Type check | none | `tsc -b` (`pnpm typecheck`) |
| Unit tests | Django `manage.py test` (14 tests) | Vitest + Testing Library (36 tests) |
| E2E | n/a | Playwright: `chromium` (mocked) and `live` (`*.live.spec.ts`) projects |
| CI | `.github/workflows/ci.yml`: ruff check, format check, tests, makemigrations check, `check --deploy` | `.github/workflows/ci.yml`: format check, typecheck, lint, unit, build, mocked e2e |
| Git hooks / commit lint / coverage / editorconfig | **missing** | **missing** |

Baseline checked by the PM on 2026-12-03 in both worktrees, all green:
`ruff check`, `ruff format --check`, `manage.py test` (14 OK), `pnpm format:check`,
`pnpm typecheck`, `pnpm lint`, `pnpm test` (36 passed).

## Existing architecture

**Backend** (`workspaces/utilities/backend`, branch `ai/utilities-backend`)
- Django 6.1.4, Python 3.12 (`.python-version`), managed by uv (`[tool.uv] package = false`).
- `config/` holds settings, the env helpers (`config/env.py`), urls and wsgi/asgi. `core/`
  is the only app: the `/api/health/` view, `SlashRedirectCommonMiddleware`, `tests.py`.
- `config/settings.py` raises `ImproperlyConfigured` when `DJANGO_DEBUG` is off and the secret
  key is weak. **Any tool that imports settings (tests, mypy's django plugin) needs
  `DJANGO_DEBUG=true` or a `.env`.** CI sets `DJANGO_DEBUG: 'true'` at job level.
- Tool config lives in `pyproject.toml` (`[tool.ruff]`). New tool config goes there too.

**Frontend** (`workspaces/utilities/frontend`, branch `ai/utilities-frontend`)
- React 19, TypeScript 6, Vite 8, Vitest 5, Playwright 1.65, ESLint 10, Prettier 3. ESM
  (`"type": "module"`).
- `src/api` (fetch client and endpoints), `src/hooks`, `src/components`, `src/test`. `e2e/`
  holds the Playwright specs.
- Vitest config is inside `vite.config.ts` (`test:` block). ESLint lints `**/*.js` config
  files with node globals, so new `*.config.js` files are covered automatically.
- README documents every script in a table. New scripts must be added there.

**Git layout (important for this feature).** Both worktrees are linked worktrees. Their
common git dir is the **original repository's** `.git`
(`../ai-calculator-back/.git` and `.../ai-calculator-front/.git`).
Git hooks and `core.hooksPath` live in that shared dir. Today neither repo has an installed hook
or a `core.hooksPath`. Installing hooks from the worktree **would modify the original
repository** (see Risks R1).

## Backend tasks

Work only in `workspaces/utilities/backend`.

**B1. `.editorconfig`** (new, repo root). Same content as F1:
`root = true`; `[*]` utf-8, `lf`, `insert_final_newline`, `trim_trailing_whitespace`,
2-space indent; `[*.py]` 4-space indent, `max_line_length = 100`; `[*.md]`
`trim_trailing_whitespace = false`; `[Makefile]` tab indent.

**B2. Dev dependencies** with `uv add --dev pre-commit mypy django-stubs coverage`. Keep them in
`[dependency-groups].dev`, use compatible version specifiers like the existing ones, and
commit `uv.lock` changes. Do **not** add `django-stubs[compatible-mypy]` unless needed to
resolve. Check that django-stubs supports Django 6.1 (Risk R3).

**B3. `.pre-commit-config.yaml`** (new). Set
`default_install_hook_types: [pre-commit, commit-msg, pre-push]` and
`default_stages: [pre-commit]`. Hooks:
- `https://github.com/pre-commit/pre-commit-hooks` (pinned `rev`): `trailing-whitespace`,
  `end-of-file-fixer`, `mixed-line-ending --fix=lf`, `check-yaml`, `check-toml`,
  `check-merge-conflict`, `check-added-large-files`, `detect-private-key`,
  `check-case-conflict`. Exclude `uv.lock`.
- **Ruff through a `repo: local` hook** (`language: system`, `entry: uv run ruff check --fix`
  and `uv run ruff format`, `types_or: [python, pyi]`). Using local hooks keeps the Ruff version
  equal to `uv.lock`, so hooks and CI cannot drift. Do not use `astral-sh/ruff-pre-commit`.
- Conventional commit check on `commit-msg`: `compilerla/conventional-pre-commit` (pinned),
  with the allowed types listed explicitly so they match the frontend's commitlint
  (`feat fix docs style refactor perf test build ci chore revert`). Scopes optional.
- `pre-push` stage, local hooks with `pass_filenames: false`, `always_run: true`:
  `uv run mypy .` and `uv run python manage.py test`. These rely on `.env` (or
  `DJANGO_DEBUG=true`), as the README already says for tests.

**B4. mypy config** in `pyproject.toml`:
```toml
[tool.mypy]
python_version = "3.12"
plugins = ["mypy_django_plugin.main"]
strict = false               # start non-strict; see Risks R4
check_untyped_defs = true
warn_unused_ignores = true
warn_redundant_casts = true
no_implicit_optional = true
exclude = ['^\.venv/']

[tool.django-stubs]
django_settings_module = "config.settings"
```
Fix any errors mypy reports in `config/` and `core/` **with type annotations only**. Do not
change behaviour. If a fix would change behaviour, stop and report.

**B5. Coverage config** in `pyproject.toml`: `[tool.coverage.run]` with `branch = true` and
`source = ["config", "core"]`, omitting `manage.py`, `*/wsgi.py`, `*/asgi.py`, `*/migrations/*`.
`[tool.coverage.report]` with `show_missing = true`, `skip_covered = true` and
**`fail_under = 80`** (approved minimum). The PM measured about 94% (branch coverage over
`config` and `core`, including `tests.py`), so no new tests should be needed. Report the
number you measure with the final config. Run it with `uv run coverage run manage.py test` and then `uv run coverage report`.
`.coverage` and `htmlcov/` are already git-ignored.

**B6. CI** (`.github/workflows/ci.yml`), in the existing `test` job:
- Add a `Type check` step (`uv run mypy .`) after "Check formatting".
- Replace `Run tests` with `uv run coverage run manage.py test` followed by
  `uv run coverage report`. CI fails below `fail_under`.
- Keep every other step unchanged. Do not run `pre-commit` in CI: CI already runs the same
  checks directly. **No** commit-message linting in CI (decision Q3).

**B7. README.md**, "Development" section:
- One-time hook setup: `uv run pre-commit install` (installs all three hook types through
  `default_install_hook_types`).
- New commands: `uv run mypy .`, the coverage commands, and
  `uv run pre-commit run --all-files`.
- A short commit-message convention section with examples, plus the emergency bypass
  (`git commit --no-verify`), noting that CI still enforces the checks.

**B8. Normalise existing files.** Run `uv run pre-commit run --all-files` once. If the
whitespace or EOF fixers change any existing file, keep the change (formatting only) and list
the files in the report.

## API contract requirements

**No API changes.** This feature must not touch any endpoint, payload, status code, header,
CORS or redirect behaviour. The current contract stays as it is:

| Method | Path | Response |
|---|---|---|
| GET, HEAD | `/api/health/` | `200` `{"status": "ok", "service": "ai-calculator-back", "version": "1"}` |
| other methods | `/api/health/` | `405`, `Allow: GET, HEAD` |
| any | `/api/health` | `301` (GET/HEAD) or `308` (others) to `/api/health/` |

`API_VERSION` stays `'1'`. Type annotations added in B4 must not change runtime behaviour.
The frontend's `parseHealthResponse` and the `@live` Playwright test must keep passing
unchanged.

## Frontend tasks

Work only in `workspaces/utilities/frontend`.

> **Every `pnpm install` / `pnpm add` in the worktree must be run with `HUSKY=0`**, for example
> `HUSKY=0 pnpm add -D husky`. Otherwise the new `prepare` script runs `husky`, which writes
> `core.hooksPath` into the original repo's shared git config. See R1.

**F1. `.editorconfig`** (new). Same content as B1 (the `[*.py]` section is harmless here).
2-space indent matches the Prettier defaults.

**F2. Dev dependencies** with `HUSKY=0 pnpm add -D husky lint-staged @commitlint/cli
@commitlint/config-conventional @vitest/coverage-v8 eslint-plugin-jsx-a11y knip`.
`@vitest/coverage-v8` must match the installed `vitest` major (5.x). Check that the
`eslint-plugin-jsx-a11y` release supports ESLint 10 flat config (Risk R8). Commit the
`pnpm-lock.yaml` changes.

**F3. `package.json` scripts**
- `"prepare": "husky"`. If production installs skip devDependencies, use the documented
  husky guard instead. Report which one you used.
- `"test:coverage": "vitest run --coverage"`.
- `"knip": "knip"`.
- `"lint-staged"` config, either in `package.json` or in `lint-staged.config.js` (prefer the
  JS file, which ESLint and Prettier already cover):
  - `*.{ts,tsx,js}` → `eslint --fix --max-warnings=0`, then `prettier --write`
  - `*.{json,md,css,html,yml,yaml}` → `prettier --write`

**F4. Husky hooks** (new directory `.husky/`, files without a shebang, husky v9 style):
- `.husky/pre-commit` → `pnpm exec lint-staged`
- `.husky/commit-msg` → `pnpm exec commitlint --edit "$1"`
- `.husky/pre-push` → `pnpm typecheck && pnpm test`. Keep e2e out of pre-push because it is
  slow and needs a browser.

**F5. `commitlint.config.js`** (new, ESM):
`export default { extends: ['@commitlint/config-conventional'] }`. The default types match B3's
list. Keep the default header length (100). Prettier and ESLint must pass on this file.

**F6. Vitest coverage**, in the `test:` block of `vite.config.ts`:
`coverage: { provider: 'v8', include: ['src/**/*.{ts,tsx}'], exclude: ['src/**/*.test.{ts,tsx}', 'src/test/**', 'src/main.tsx', 'src/vite-env.d.ts'], reporter: ['text', 'html'], thresholds: {...} }`.
Set **every threshold (lines, branches, functions, statements) to 80** (approved minimum). If
the measured baseline is below 80 for any metric, add meaningful unit tests in the existing
co-located `*.test.ts(x)` style until it reaches 80. Do not lower the threshold, and do not
exclude real source files to reach it. Report the measured numbers. `coverage/` is already in `.gitignore`,
`.prettierignore` and the ESLint ignores.

**F6a. Stricter TypeScript lint rules** (`eslint.config.js`). In the `**/*.{ts,tsx}` block,
replace `...tseslint.configs.recommendedTypeChecked` with
`...tseslint.configs.strictTypeChecked, ...tseslint.configs.stylisticTypeChecked`. Keep
`projectService`, the react-hooks and react-refresh rules, and the other blocks unchanged.
- Fix the new findings in `src/` and `e2e/` **without changing behaviour** (types, `type`
  imports, nullish handling, template literal types and similar).
- If a rule clashes with an existing deliberate pattern, you may turn it off or adjust it in
  `eslint.config.js`, but only with a one-line comment explaining why, and list each such
  change in the report. Blanket `eslint-disable` comments in source files are not allowed.
- If a fix would change runtime behaviour or tested UI, stop and report it.

**F6b. React accessibility rules** (`eslint.config.js`). Add `eslint-plugin-jsx-a11y` with its
flat `recommended` config, scoped to `src/**/*.tsx`. Fix any findings without changing the
visible UI. The Playwright suites (role-based selectors, `role="status"`) must keep passing.
The project has already fixed one accessibility issue (`fix(a11y): avoid nested live regions`),
so the rules must not push that pattern back.

**F6c. Dead-code detection** (Knip). Add `knip.json` (or `knip.config.ts`) declaring:
- entry points: `src/main.tsx`, `e2e/**/*.spec.ts`, the config files (`vite.config.ts`,
  `playwright.config.ts`, `eslint.config.js`, `commitlint.config.js`, `lint-staged.config.js`);
- `project: ['src/**/*.{ts,tsx}', 'e2e/**/*.ts']`;
- Knip's built-in plugins (vite, vitest, playwright, eslint, husky, commitlint, lint-staged)
  should be auto-detected. Only add `ignore` or `ignoreDependencies` entries when there is a
  clear reason, and give each one a comment or list it in the report.

`pnpm knip` must exit 0. **If Knip reports truly unused code or dependencies, do not delete
anything on your own.** List the findings in the report for PM approval, and add them to
`ignore` with a TODO only if the PM approves.

**F7. CI** (`.github/workflows/ci.yml`):
- Replace the `Unit tests` step with `pnpm test:coverage`.
- Add a `Dead code (Knip)` step (`pnpm knip`) after `Lint`.
- Leave the other steps alone. `prepare` → `husky` runs harmlessly on the CI checkout.
- **No** commit-message linting in CI (decision Q3).

**F8. README.md**: add `pnpm test:coverage` and `pnpm knip` to the scripts table. Mention that
lint now includes the strict typescript-eslint and jsx-a11y rules. Add a "Git hooks and commit
messages" section covering: hooks install automatically on `pnpm install`, what each hook runs,
the Conventional Commits format with examples (`feat(api): …`, `fix(a11y): …`), and
`--no-verify` as the emergency bypass (CI still enforces the checks).

**F9. Formatting check**: `pnpm format:check` and `pnpm lint` must pass on every new or changed
file (`.husky/*` hook files are plain shell, not Prettier targets).

## Dependencies and execution order

- **The two repos are independent**: no API or code dependency. The backend and frontend
  developers can **work in parallel**.
- **Shared conventions** (both developers must match exactly):
  1. `.editorconfig` content (B1 = F1).
  2. Commit types: `feat fix docs style refactor perf test build ci chore revert`, optional
     scope, header ≤ 100 chars (B3 = F5).
  3. Coverage threshold: 80% in both repos.
- Order inside each repo:
  - Backend: B1 → B2 → B4 (fix mypy) → B5 (measure coverage) → B3 → B8 → B6 → B7
  - Frontend: F1 → F2 → F6a (strict TS rules) → F6b (a11y) → F6c (Knip) → F5 → F3 → F4 →
    F6 (coverage, add tests if < 80) → F7 → F8 → F9. Lint hardening comes before lint-staged
    and hooks so the hooks run on the final ruleset.
- Neither developer runs `pre-commit install`, `husky`, or a plain `pnpm install` in the worktree
  (R1). Hooks are verified without installing them (see Testing strategy).

## Testing strategy

There are no new feature tests, because this is tooling. The aim is to show that (a) the
existing suites still pass unchanged and (b) each new guard accepts good input and rejects bad
input.

**Backend** (run with `.env` or `DJANGO_DEBUG=true`)
| Check | Command | Expected |
|---|---|---|
| Lint / format | `uv run ruff check .` and `uv run ruff format --check .` | pass |
| Type check | `uv run mypy .` | 0 errors |
| Unit tests + coverage | `uv run coverage run manage.py test` and `uv run coverage report` | 14 tests OK, ≥ 80% (PM measured about 94%) |
| Django checks | `uv run python manage.py makemigrations --check --dry-run` and the prod `check --deploy --fail-level ERROR` from CI | pass |
| All hooks, all files | `uv run pre-commit run --all-files` | pass (on the second run if fixers changed files) |
| commit-msg accepts | write `feat(core): add x` to a temp file in the scratchpad, then `uv run pre-commit run conventional-pre-commit --hook-stage commit-msg --commit-msg-filename <file>` | pass |
| commit-msg rejects | same with `added stuff` | fail |
| pre-push stage | `uv run pre-commit run --hook-stage pre-push --all-files` | pass |
| Config validity | `uv run pre-commit validate-config` | pass |

**Frontend**
| Check | Command | Expected |
|---|---|---|
| Existing gates | `pnpm format:check`, `pnpm typecheck`, `pnpm lint`, `pnpm build` (with `VITE_API_BASE_URL=https://api.example.invalid`) | pass |
| Unit tests + coverage | `pnpm test:coverage` | 36+ tests pass, all metrics ≥ 80% |
| Strict TS + a11y lint | `pnpm lint` (with the new presets) | 0 errors, 0 warnings |
| a11y rule is active | `pnpm exec eslint --print-config src/App.tsx \| grep jsx-a11y` | rules present |
| Dead code | `pnpm knip` | exit 0 (findings reported, not deleted) |
| commitlint accepts | `echo "feat(api): add x" \| pnpm exec commitlint` | exit 0 |
| commitlint rejects | `echo "added stuff" \| pnpm exec commitlint` | exit ≠ 0 |
| lint-staged config | `pnpm exec lint-staged --diff=HEAD --no-stash` (or run each configured command directly on the changed files) | pass, no unexpected rewrites |
| Hook scripts | `sh -n .husky/pre-commit .husky/commit-msg .husky/pre-push` and running their commands by hand | valid / pass |
| Playwright mocked | `pnpm test:e2e` (`e2e/health.spec.ts`, `robustness.spec.ts`, `mobile.spec.ts`) | all pass, unchanged |
| Playwright `@live` | start the backend worktree (`uv run python manage.py runserver`), then `pnpm test:e2e:live` (`e2e/health.live.spec.ts`) | pass. This proves the API contract is unchanged. |

**Isolation check (both repos, at the end)**: `git config --get core.hooksPath` is empty, and
`ls $(git rev-parse --git-common-dir)/hooks` shows only `*.sample` files. In other words, the
original repositories are untouched. `git status` shows only uncommitted changes, and `HEAD`
and the branch are unchanged. `db.sqlite3` is untouched.

## Acceptance criteria

1. Both repos contain an identical `.editorconfig`.
2. Backend: `.pre-commit-config.yaml` defines pre-commit (hygiene + Ruff through uv), commit-msg
   (Conventional Commits) and pre-push (mypy + tests) hooks. `pre-commit validate-config` and
   `pre-commit run --all-files` pass.
3. Backend: `uv run mypy .` passes with the django-stubs plugin. Coverage is configured with
   `fail_under = 80`. Both run in CI. The dev dependencies are in `uv.lock`.
4. Frontend: husky, lint-staged and commitlint are installed and configured. `.husky/pre-commit`,
   `commit-msg` and `pre-push` exist. `prepare: husky` is set.
5. Frontend: `pnpm test:coverage` passes with every v8 threshold at 80 and replaces `pnpm test`
   in CI.
5a. Frontend: ESLint uses `strictTypeChecked` + `stylisticTypeChecked` and `jsx-a11y`
   recommended. `pnpm lint` passes. Every rule turned off is justified in `eslint.config.js`.
5b. Frontend: Knip is configured, `pnpm knip` passes and runs in CI. No code is deleted
   without PM approval.
6. A non-conventional commit message is rejected and a conventional one is accepted, in both
   repos, with the same type list.
7. All existing checks still pass: 14 backend tests, 36 Vitest tests, mocked Playwright suite,
   `@live` Playwright test, `check --deploy`, build.
8. No application behaviour, UI or API contract change. Backend code edits are type
   annotations only. Frontend source edits are limited to lint fixes that keep behaviour the
   same, plus new tests.
9. READMEs document the hook setup, new commands, commit convention and bypass.
10. Nothing committed or pushed. No hooks or `core.hooksPath` installed in the original
    repositories. HEAD and branches unchanged.

## Risks and questions

**Risks**
- **R1 – Hook installation leaks into the original repos (high).** Both worktrees share the
  original repo's `.git`. `pre-commit install`, `husky`, and any `pnpm install`/`pnpm add` without
  `HUSKY=0` (through `prepare`) write hooks or `core.hooksPath` there. This breaks the rule "do not
  modify the original repositories". *Mitigation:* always use `HUSKY=0`, never run
  `pre-commit install`, verify hooks without installing them, and run the isolation check at the
  end. A human installs the hooks after merging.
- **R2 – Fixers rewrite existing files.** `end-of-file-fixer` and `trailing-whitespace` may change
  files. Accept formatting-only diffs and list them. Exclude lock files.
- **R3 – django-stubs and Django 6.1 compatibility.** If no released django-stubs supports Django
  6.1, the plugin may fail or report false errors. *Fallback:* report it to the PM. Do not
  downgrade Django and do not silently drop type checking.
- **R4 – mypy strictness.** Starting with `strict = true` could force large annotation churn on
  scaffold code. The plan starts non-strict with `check_untyped_defs`. Raising strictness is a
  later decision.
- **R5 – Hooks and tests need `.env`.** The backend pre-push hook imports settings. Without `.env`
  it fails with `ImproperlyConfigured`. This is documented. Developers can bypass with
  `--no-verify`, and CI still guards.
- **R6 – Hook speed.** Type-aware ESLint on staged files and the pre-push tests take a few
  seconds today (unit suites run in about 1 s). Watch this as the projects grow.
- **R7 – pnpm 11 / husky in production installs.** `prepare: husky` fails if devDependencies are
  not installed (for example in a production image). Use the husky-documented guard if
  deployments do that.
- **R8 – ESLint 10 plugin compatibility.** `eslint-plugin-jsx-a11y` may not declare ESLint 10
  in its peer range yet. If it fails to load, report it. Don't downgrade ESLint, and don't
  install with `--force` without approval.
- **R9 – Strict preset churn.** `strictTypeChecked` and `stylisticTypeChecked` may flag a lot of
  existing code (for example `restrict-template-expressions`, `no-non-null-assertion`,
  `prefer-nullish-coalescing`). The fixes must keep behaviour the same. The mocked and live
  Playwright suites plus the unit tests are the safety net.
- **R10 – Knip false positives.** Config-only dependencies (for example `@types/*`, `globals`,
  `jsdom`) may be reported as unused if a plugin misses them. Prefer fixing the Knip config
  over adding ignores, and never delete code to silence Knip without approval.

**Resolved decisions (2026-12-03)**
- Q1 scope: keep mypy and coverage thresholds. ✔
- Q2 pre-push hook: yes, in both repos. ✔
- Q3 commit-message / PR-title check in CI: **no**. ✔
- Q4 extras: add jsx-a11y, strict typescript-eslint presets and Knip. Dependabot/Renovate,
  dependency audits and stricter mypy stay **out of scope**. ✔
- Q5 coverage: 80% minimum in both repos. ✔

**Open points the developers must report back on (no new decisions needed up front)**
- Measured frontend coverage, and any tests added to reach 80%.
- Every ESLint rule turned off or adjusted under the strict presets, with the reason.
- Every Knip finding (unused files, exports or dependencies) for PM approval before removal.
- Whether django-stubs supports Django 6.1 (R3) and jsx-a11y supports ESLint 10 (R8).
