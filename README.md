# AI Engineering Team

A local "AI engineering team" that implements features across two Git
repositories — the Django backend
([`ai-calculator-back`](https://github.com/JavierSolsona/ai-calculator-back)) and the React
frontend ([`ai-calculator-front`](https://github.com/JavierSolsona/ai-calculator-front)) —
using **your own logged-in Claude Code CLI**.

| Role | Works in | Produces | Runs |
|---|---|---|---|
| Project Manager | task folder (reads both repos) | `implementation-plan.md` | interactive (you `/exit`) |
| Backend Developer | backend worktree | backend code + tests, `api-contract.md` | unattended |
| Frontend Developer | frontend worktree | frontend code + tests | unattended |
| Code Reviewer | run folder (reads the diff and both repos; no apps) | `code-review.json`, `code-review.md` | unattended |
| QA Engineer | run folder (reads both repos, uses the running apps) | `qa-report.json`, `qa-report.md` | unattended |

A Python/LangGraph orchestrator connects them: it runs the real test suites,
has the Code Reviewer read the diff and QA test the running app, sends
problems back to the right developer (at most 2 times), and writes a final
review. Later, it can also fix **pull request
review feedback**. **You** approve the plan and review the results; agents
never commit, push or touch GitHub. When you're happy, `main.py publish`
commits as you, pushes, and opens a draft PR, with an AI-drafted message you edit.

## How it works

```mermaid
flowchart TD
    request([Feature request]) --> pm[Project Manager]
    pm --> approve{I approve the plan?}
    approve -->|Yes| backend[Backend Developer]
    backend --> frontend[Frontend Developer]
    frontend --> rt[Run tests]
    rt --> cr[Code Reviewer]
    cr --> qa[Quality Assurance]
    qa --> qad{"Code decides: tests, review and QA"}
    qad -->|Backend issues| backend
    qad -->|Frontend issues| frontend
    qad -->|No issues, or 2 rounds used| fr[Final review]
    fr --> me{I approve the changes?}
    me -->|Yes| pub([Commit and pull request])

    classDef agent fill:#dbeafe,stroke:#2563eb,color:#111
    classDef code fill:#e5e7eb,stroke:#6b7280,color:#111
    classDef human fill:#fef3c7,stroke:#d97706,color:#111
    class pm,backend,frontend,cr,qa agent
    class rt,qad,fr code
    class approve,me human
```

Blue: AI agents. Gray: normal code. Yellow: my approval. The work can go back to the developers at most twice.

## Results

| Task | Result | Automatic corrections | Test runs | Checks passed |
|---|---|---|---|---|
| Docker setup | Passed | 0 | 3 | 7 of 7 |
| Utilities | Passed | 1 | 2 | 7 of 7 |
| Register and login | Passed | 1 | 7 | 7 of 7 |
| Calculator | Passed | 1 | 5 | 7 of 7 |
| Expressions with parentheses | Passed | 0 | 1 | 7 of 7 |

The seven checks are: frontend lint, type check, unit tests and build, backend tests, and end-to-end tests with a mocked and a real backend.

Test runs include the ones after changes I requested myself. "Automatic corrections" counts only the ones the workflow started.

---

## Contents

1. [Prerequisites](#1-prerequisites)
2. [The life of a task](#2-the-life-of-a-task)
3. [Command reference](#3-command-reference) ← which command to use, and how
4. [Feature run, step by step](#4-feature-run-step-by-step) (includes [the Code Reviewer step](#the-code-reviewer-step-in-detail))
5. [Review rounds (PR feedback)](#5-review-rounds-pr-feedback)
6. [When an unattended agent needs you](#6-when-an-unattended-agent-needs-you)
7. [How pass/fail is decided](#7-how-passfail-is-decided)
8. [Committing, pull requests and cleanup](#8-committing-pull-requests-and-cleanup)
9. [Configuration](#9-configuration) (includes [Docker mode](#docker-mode))
10. [Where everything is](#10-where-everything-is)
11. [Safety rules](#11-safety-rules)
12. [Troubleshooting](#12-troubleshooting)
13. [Development: tests and linter](#13-development-tests-and-linter)

---

## 1. Prerequisites

Directory layout (this project is a sibling of the two repositories):

```text
<your folder>/
├── ai-engineering-team-calculator/  ← this project
├── ai-calculator-back/              ← Django backend (Git repo)
└── ai-calculator-front/             ← React frontend (Git repo)
```

Clone all three side by side:

```bash
mkdir <your folder> && cd <your folder>
git clone https://github.com/JavierSolsona/ai-engineering-team-calculator.git
git clone https://github.com/JavierSolsona/ai-calculator-back.git
git clone https://github.com/JavierSolsona/ai-calculator-front.git
```

| Tool | Check | Used for |
|---|---|---|
| Claude Code CLI, logged in | `claude --version` | the agents |
| uv | `uv --version` | this project and the backend |
| Node.js + pnpm | `pnpm --version` | the frontend |
| Git | `git --version` | worktrees and branches |
| Playwright browsers | `pnpm exec playwright install chromium` (once, in the frontend) | browser tests |
| GitHub CLI, logged in | `gh auth status` | review rounds only (reads PR comments) |

Install this project's dependencies once:

```bash
cd <your folder>/ai-engineering-team-calculator
uv sync
```

All commands below are run from this folder.

If your repositories are somewhere else, don't edit `config/project.toml`; set
their paths in environment variables instead:

```bash
export AI_TEAM_BACKEND_REPO=/path/to/ai-calculator-back
export AI_TEAM_FRONTEND_REPO=/path/to/ai-calculator-front
```

Or put those two lines (without `export`) in a `.env` file in this folder
(it is ignored by Git) and run commands with `uv run --env-file .env python …`.

---

## 2. The life of a task

```text
 main.py start            create worktrees + branches for the task
       │
 orchestrator.py          FEATURE RUN: plan (you approve) → build → test → code review → QA → rework → final review
       │
 you                      review the changes locally (edit anything you like)
       │
 main.py publish          commit as you → push → draft PR   (AI-drafted message, you edit + confirm)
       │
 you                      mark the PR ready for review on GitHub when you want
       │
 orchestrator.py --review REVIEW ROUND: read PR comments → fix → test → code review → QA → rework → round summary
       │                  (repeat per review; backend and frontend can be done separately)
 main.py publish          commit + push the fixes (the existing PR updates)
       │
 you                      reply on GitHub, merge
       │
 main.py clean            when the PRs are merged: remove worktrees + merged branches
```

---

## 3. Command reference

### Cheat sheet

| I want to… | Command |
|---|---|
| Start a new feature | `uv run python main.py start --task <name> --description "<text>"` |
| Build it with the whole team | `uv run python orchestrator.py --task <name>` |
| Fix review comments on both PRs | `uv run python orchestrator.py --task <name> --review` |
| Fix review comments on one PR only | `uv run python orchestrator.py --task <name> --review backend` (or `frontend`) |
| Use a specific PR link | `uv run python orchestrator.py --task <name> --review backend --backend-pr <url>` |
| Continue after Ctrl-C, a crash, or "stop" | `uv run python orchestrator.py --task <name> --resume` |
| Throw away an unfinished run | `uv run python orchestrator.py --task <name> --fresh` |
| Re-test a finished run on the current code (after a fix by hand, or a config/runner change) | `uv run python orchestrator.py --task <name> --retest` |
| Continue after a safety stop I've checked | `uv run python orchestrator.py --task <name> --resume --accept-git-state` |
| Commit as me, push, open draft PRs | `uv run python main.py publish --task <name>` |
| …only one repository | `uv run python main.py publish --task <name> --only backend` (or `frontend`) |
| Update a reviewed PR (push fixes + update comment) | `uv run python main.py publish --task <name> --only backend` (same command) |
| Read what the Code Reviewer found | `tasks/<name>/runs/run-<n>/code-review.md` |
| Choose which review findings cause rework | `blocking_severities` under `[agents.roles.code_reviewer]` in `config/project.toml` |
| Turn the Code Reviewer off | `enabled = false` under `[agents.roles.code_reviewer]` in `config/project.toml` |
| Try the app myself | `uv run python application_runner.py --task <name>` |
| Run all tests myself | `uv run python test_runner.py --task <name>` |
| Talk to one developer directly | `uv run python main.py run --task <name> --role backend` (or `frontend`) |
| See which tasks can be cleaned up | `uv run python main.py clean --list` |
| Clean up a merged task (worktrees + branches) | `uv run python main.py clean --task <name>` (try `--dry-run` first) |
| …and delete its logs, runs and saved progress | `uv run python main.py clean --task <name> --records` |

Every script also has `--help`.

---

### `main.py start` — create a task

```bash
uv run python main.py start --task <name> --description "<what to build>"
```

| Option | Required | Meaning |
|---|---|---|
| `--task` | yes | Task name. Becomes a slug: `"Calculator History"` → `calculator-history`. Use the slug afterwards. |
| `--description` | yes | The feature request. The Project Manager plans from it. |

What it does:
- Checks both source repositories are **clean** (no uncommitted/untracked changes).
- Creates Git worktrees `workspaces/<task>/backend` and `workspaces/<task>/frontend`
  on new branches `ai/<task>-backend` and `ai/<task>-frontend`.
  Your original repositories' working copies are not touched.
- Writes `tasks/<task>/feature.md`, `manifest.json`, `backend-prompt.md`, `frontend-prompt.md`.
- Refuses if a branch `ai/<task>-backend` / `-frontend` already exists.
- All or nothing: if anything fails (or you press Ctrl-C) halfway, it removes what it
  created — worktrees, the new branches, `tasks/<task>/` and `workspaces/<task>/`.

Tip: you can add detail or acceptance criteria to `tasks/<task>/feature.md`
before the feature run.

Example:
```bash
uv run python main.py start --task <name> \
  --description "Show a history of the last 10 calculations below the calculator."
```

---

### `main.py run` — open one developer yourself

```bash
uv run python main.py run --task <name> --role backend|frontend
```

Opens an **interactive** Claude Code session in that worktree with the
developer's original prompt. Use it for manual work outside the workflow.
It uses the same deny rules and environment cleanup as the workflow, and warns
you afterwards if Git state changed (commit, branch switch, original repo touched).
It does **not** run tests, code review or QA: run `test_runner.py` afterwards.

---

### `main.py publish` — commit as you, push, open a draft PR

```bash
uv run python main.py publish --task <name> [--only backend|frontend] [--manual] [--no-comment] [--base BRANCH]
```

| Option | Meaning |
|---|---|
| `--only backend` / `--only frontend` | Publish one repository. Default: both, backend first. |
| `--manual` | No AI draft: write the commit message and PR text yourself. |
| `--no-comment` | Don't post the update comment on an existing PR (the review round stays pending and is offered next time). |
| `--base BRANCH` | Target branch of a new PR. Default: the repository's default branch. |

Use it after you reviewed (and maybe edited) the changes locally, after a
feature run or a review round. What it does:

1. **Checks.** No workflow run may be unfinished. If your changes are newer
   than the last test run, it offers to **run all checks now** (recommended), so
   the PR describes tested code. Per repository: the worktree is on the task's
   branch, **your Git identity** is configured (it refuses to let Git invent one),
   and no sensitive file (`.env`, keys, databases…) would be committed.
2. **AI draft.** A text-only Claude call (no tools, no access to anything)
   drafts the commit message, and for a new PR the title plus *Summary* and
   *Changes*. It follows the repository's convention (Conventional Commits, as
   your commitlint hooks require) and writes only what the diff shows.
   The PR's **Testing** table and **Known issues** are generated from the real
   test results and the latest review summary, never by the AI.
3. **You edit** everything in your editor (`$VISUAL`, `$EDITOR`, else `nano`).
   The file is kept in `tasks/<task>/publish/`.
4. **One confirmation** shows author, message, files, push, PR and comment, then:
   `git add -A` → `git commit` (as you; your hooks run) → `git push -u origin <branch>`
   → `gh pr create --draft` (only if the branch has no open PR; otherwise the
   push updates the existing PR) → posts the update comment, if any (see below)
   → prints the links.

No Co-Authored-By or "Generated with Claude Code" lines are ever added (they
are removed if they appear). It never merges, never marks a PR ready, never
replies inside review threads or resolves them, and never skips your hooks.
Answer `n` at the confirmation and nothing is staged, committed, pushed or posted.

#### Updating a PR after a review: the update comment

When the branch **already has an open PR**, `publish` doesn't touch the PR
description. It pushes the new commit (the PR updates) and, if the PR has
review activity, adds **one comment, as you**, so reviewers get notified:

```markdown
Pushed:
- `a1b2c3d` fix: return 204 for empty health responses

**Review feedback** (round 2)
- Fixed: [Use 204 for empty responses](link to the reviewer's thread)
- Not changed, I'll reply in the thread: [Why do we return 200 here?](link)
- Still open: [Add a test for the empty case](link)

**Tests** (run 6, 2026-12-09 15:12 UTC): all 7 checks pass.
```

- **Nothing in it is written by the AI.** The commits are the ones being
  pushed; the review list comes from the latest review round for that
  repository (`reviews/review-<n>/review-result.json`, the status QA verified),
  linked to the reviewers' own comments; the test line comes from the real
  results. QA's internal notes are never included.
- **When it's offered:** the PR exists and either a review round for that
  repository hasn't been reported yet, or the PR has reviews/comments (then it
  lists just the commits and tests). A draft PR nobody has reviewed gets no comment.
- **You control it:** it appears as its own section in the editor file (edit
  it freely; `{commits}` is replaced by the pushed commits). **Empty the
  section to post nothing.** It's shown again at the confirmation, and posted
  only after the push succeeded.
- **Each review round is reported once** per repository (tracked in
  `tasks/<task>/publish/announced-reviews.json`). Emptying the section also
  counts as handled; `--no-comment` doesn't, so the round is offered next time.
- If you already pushed the fixes yourself, `publish` still offers the comment
  for a pending round (comment only, nothing pushed).

You still reply in individual threads yourself: the round summary
(`reviews/review-<n>/final-review.md`) lists which comments need your answer.

Example:
```bash
uv run python main.py publish --task <name>
# → runs checks if needed, drafts, opens your editor, asks once, prints:
#   Draft PR created: https://github.com/<you>/ai-calculator-back/pull/3
```

---

### `main.py clean` — remove a finished task

```bash
uv run python main.py clean --list
uv run python main.py clean --task <name> [--dry-run] [--records] [--keep-branches] [--force] [--yes]
```

| Option | Meaning |
|---|---|
| `--list` | Overview of every task: worktree present or not, uncommitted changes, branch merged / pushed / local only, workspace size, unfinished run. Changes nothing. |
| `--task` | The task to clean up. |
| `--dry-run` | Show the plan and change nothing. |
| `--records` | Also delete the task's logs and state: `agent-logs/`, `runs/`, `logs/`, `publish/`, `reviews/`, `review-*.json`, prompts, `manifest.json` and `state/<task>.sqlite`. **Always kept:** `feature.md`, `implementation-plan.md`, `api-contract.md`, `final-review.md` (the files tracked in Git). |
| `--keep-branches` | Remove the worktrees but keep the local `ai/<task>-*` branches. |
| `--force` | Also throw away uncommitted changes, delete unmerged branches and ignore an unfinished run. You must type the task name to confirm. |
| `--yes`, `-y` | Don't ask "Do it?". Never skips the `--force` confirmation. |

What it does, per repository:

1. **Worktree:** `git worktree remove` (its git-ignored files go too:
   `node_modules`, `.venv`, the worktree's local database, `.env`). If you
   already deleted the folder by hand, it prunes Git's record of it. A worktree
   with uncommitted or untracked changes is **refused** without `--force`.
2. **Branch `ai/<task>-<repo>`:** deleted only when its work is merged:
   - its pull request on GitHub is merged **at the branch's last commit**
     (read-only `gh` check; this is what recognizes squash and rebase merges,
     which plain `git branch -d` reports as "not merged"), or
   - the branch is already contained in the original repository's `HEAD` or in
     `origin`'s default branch.

   Otherwise the branch is kept and the reason is shown (no PR, PR merged but
   the branch has later commits, pushed or local only). `--force` deletes it.
3. **Workspace:** removes the empty `workspaces/<task>/` folder.

Before doing anything it prints the plan (what will be done, what is left
alone and why) and asks once. If anything would lose work, it refuses and
changes nothing: uncommitted changes, an unfinished workflow run, or a folder
in `workspaces/<task>/` that isn't one of its worktrees. With `--force`,
everything that can't be recovered is listed under a WARNING, and you confirm
by typing the task name. If a step fails (for example files created by a Docker
container as root), the other steps still run; fix the cause and run `clean`
again. It continues where it stopped.

It never pushes, never deletes branches on GitHub (use GitHub's "Automatically
delete head branches" setting, or the PR page's button), and never touches
Docker containers, images or volumes. `manifest.json` is deleted last, and only
once no worktree or branch is left, so `clean` can always find what remains.

Example:
```bash
uv run python main.py clean --list
# Task         backend                 frontend                Workspace  Unfinished run
# <name>       worktree; PR #12 merged worktree; PR #9 merged  350M       -
uv run python main.py clean --task <name> --dry-run
uv run python main.py clean --task <name> --records
```

---

### `orchestrator.py` — feature run

```bash
uv run python orchestrator.py --task <name>
```

Builds the feature with the whole team: plan, backend, frontend, tests, code
review, QA, and up to 2 reworks. You answer **one question** (approve the
plan) and read `tasks/<task>/final-review.md` at the end.
Details: [section 4](#4-feature-run-step-by-step).

Running it again for the same task starts a new feature run (you can reuse the
existing plan). For PR feedback use `--review` instead.

---

### `orchestrator.py --review` — review round

```bash
uv run python orchestrator.py --task <name> --review [backend|frontend|both]
                                            [--backend-pr URL] [--frontend-pr URL]
```

| Option | Meaning |
|---|---|
| `--review` | Fix feedback on **both** pull requests. |
| `--review backend` | Only the backend PR. The frontend is **locked** (not changed) in this round. |
| `--review frontend` | Only the frontend PR. The backend is locked. |
| `--backend-pr URL` / `--frontend-pr URL` | Use this PR instead of finding it by branch name. Passing only `--backend-pr URL` (without `--review`) means a backend-only round. |

Before starting, push your commits and make sure the worktree has no
uncommitted changes. The round reads unresolved comments from the PR(s),
fixes them, tests, reviews the fix, runs QA and writes `tasks/<task>/reviews/review-<n>/final-review.md`.
No questions are asked in a normal round.
Details: [section 5](#5-review-rounds-pr-feedback).

Example: the backend review arrived first, the frontend is still waiting:
```bash
uv run python orchestrator.py --task <name> --review backend
# …days later
uv run python orchestrator.py --task <name> --review frontend
```

---

### `orchestrator.py --resume` / `--fresh` / `--retest` / `--accept-git-state`

| Option | Meaning |
|---|---|
| `--resume` | Continue the unfinished feature run or review round from the step that didn't finish. Completed steps are not repeated. |
| `--fresh` | Discard the saved progress of the unfinished run, then start a new one. Your plan, code, reports and logs are **kept**. |
| `--retest` | Take the latest **finished** run (feature run or review round) and run its last part again on the code as it is now: tests → code review → QA → rework if needed (max 2, counted fresh) → final review. The Project Manager and the developers don't run first. Accepts the current Git state as the new safety baseline (you chose to test this code). Run numbers continue (e.g. run 3). |
| `--accept-git-state` | With `--resume`, after a "Safety check failed" stop: accept the current Git state as the new baseline. Only after you've inspected it. |

Progress is saved after every step, per task, in `state/<task>.sqlite`. Only one
run (feature run or review round) per task can be unfinished at a time.

When to use `--retest`: you fixed something by hand in a worktree, the
environment was the problem (a port in use, Docker not running), or the
workflow itself changed (for example the new Docker mode). Example:

```bash
uv run python orchestrator.py --task <name> --retest
# → run 3: tests in Docker → code review → QA → (rework) → final-review.md updated
```

---

### `application_runner.py` — start the apps yourself

```bash
uv run python application_runner.py --task <name> [--skip-setup]
```

Starts Django (`http://127.0.0.1:8000`) and Vite (`http://127.0.0.1:5173`) from
the task's worktrees, waits until both are healthy, and keeps them running
until you press **Ctrl-C** (which stops both). `--skip-setup` skips dependency
install and migrations. Logs: `tasks/<task>/logs/manual/`.

If a worktree has a `docker-compose.yml`, that app runs **in Docker** instead
(`docker compose up --build --detach --wait`), and Ctrl-C runs
`docker compose stop` (containers and data are kept). See
[Docker mode](#docker-mode).

---

### `test_runner.py` — run all checks yourself

```bash
uv run python test_runner.py --task <name> [--skip-setup]
```

Runs every check from `config/project.toml` (starting/stopping the apps for the
browser tests) and prints a results table. Exit code 0 = everything passed.
Results: `tasks/<task>/runs/run-0/`. Don't run it while a workflow for the same
machine is running (they use the same ports).

---

## 4. Feature run, step by step

```bash
uv run python orchestrator.py --task <name>
```

```text
preflight → Project Manager → you approve the plan → Backend → Frontend
   → automated tests → Code Reviewer → QA → decision ─┬─ pass ──────────────→ final review
                                                      ├─ backend problems → Backend (→ Frontend if needed) → tests → review → QA …
                                                      ├─ frontend problems → Frontend → tests → review → QA …
                                                      └─ after 2 rework rounds → final review (with what's left)
```

1. **Project Manager** (interactive) — a Claude Code session opens. It inspects
   both repositories and writes `tasks/<task>/implementation-plan.md`. Approve
   its tool requests as usual; when it's done, type **`/exit`**.
   If a plan already exists you're asked `Reuse it? [Y/n]`.
2. **Plan approval** — the plan is printed. Answer `y` to continue. Anything
   else stops; edit the plan and run again (answer `Y` to reuse it).
3. **Backend Developer** (unattended) — implements and tests in the backend
   worktree and writes `api-contract.md`. You see progress lines
   (`[Backend Developer] Edit core/views.py`). It ends by itself.
4. **Frontend Developer** (unattended) — same, in the frontend worktree.
5. **Automated tests** — installs dependencies, starts both apps, runs all
   checks, stops the apps. An app whose worktree has a `docker-compose.yml`
   runs in Docker ([Docker mode](#docker-mode)); otherwise the runner runs
   migrations, checks the SQLite database is inside the worktree, and starts it
   as a local process.
6. **Code Reviewer** (unattended, read-only) — reads the code: the workflow
   writes the diff from where the task branch started to now (committed,
   uncommitted and new files) to `runs/run-<n>/review-diff/<repo>.diff`. It
   looks for bugs, security problems, API contract or plan violations, and
   missing or useless tests; not style (linters do that) and not failed checks
   (already blocking). Each finding has a file/line, a concrete case, a fix,
   and a severity. Writes `code-review.json` + `code-review.md`.
   On a rework pass it checks whether its earlier findings were fixed and
   reviews only what changed. Switch it off with `enabled = false` (see
   [Configuration](#9-configuration)).
7. **QA Engineer** (unattended) — tests the running app (API calls, browser)
   against the plan, using the code review to aim its tests (without repeating
   its findings). Writes `qa-report.json` + `qa-report.md`.
8. **Decision** — failed checks, the reviewer's findings (all severities, by
   default: see `blocking_severities`) and QA's critical/major issues are
   combined into **one** rework list per
   repository, each marked with its source (`automated`, `code_review`, `qa`).
   They go back to the developer of the repository that must change, with a
   **REWORK REQUIRED** section listing exactly what to fix. At most 2 rework
   rounds in total.
9. **Final review** — printed and saved to `tasks/<task>/final-review.md`:
   branches, changed files, test results, open problems (including review
   findings not fixed within the 2 reworks), and any non-blocking
   **suggestions** (only if you made some severities non-blocking).

### The Code Reviewer step in detail

**Why it's there.** The automated checks prove the code compiles and the tests
pass; QA proves the running app behaves. Neither reads the code. The Code
Reviewer does, the way a colleague would before you open the PR, so fewer
problems reach your human reviewers.

**What it gets:** the feature request, the approved plan, the API contract,
the automated test results, and the diff of each repository
(`runs/run-<n>/review-diff/backend.diff`, `frontend.diff`). It can open any
file in the worktrees for context. It doesn't see the developers' sessions,
so it judges the result, not the intentions.

**What it checks:**

| Looks for | Doesn't look for |
|---|---|
| Bugs: wrong logic, unhandled edge cases, errors from the other side | Style and formatting (lint/typecheck already run) |
| Security: injection, missing validation at the API boundary, secrets, unsafe defaults | Failed checks (already blocking) |
| Backend/frontend not matching `api-contract.md`, work outside the approved plan | Whether review comments were addressed (QA does that) |
| New behavior without tests; tests that can't fail | Running the app (QA does that) |

**What it writes** (in `tasks/<task>/runs/run-<n>/`):
- `code-review.md` — for you: summary, blocking findings, suggestions.
- `code-review.json` — for the workflow. Each finding: id (`CR-1`…),
  repository, severity, file and line, what goes wrong in which case, and the
  recommended fix.

**What happens with its findings:**
- Every finding whose severity is in `blocking_severities` (in this project:
  `critical`, `major` **and** `minor`) is added to that repository's rework
  list (source `code_review`), together with failed checks and QA's issues.
  The developer sees the file/line and the fix in its **REWORK REQUIRED**
  section. The goal: the PR reviewers get code with the small things already
  fixed.
- Because minor findings cost a rework, the reviewer is told to report one
  only when it's worth a change in this PR, never a matter of taste.
- A finding still open after the 2 reworks is listed under **Outstanding
  blocking issues** and the run is **NOT PASSED**: fix it by hand and
  `--retest`, or decide it's acceptable and publish anyway.
- Severities left out of `blocking_severities` are listed under **Code review
  suggestions** in the final review instead (no rework).
- On the next pass it gets its earlier findings back: a finding still present
  is reported again with the same id; a fixed one disappears.

**In a review round** it reviews only the round's fix (diff against the PR's
commit) and looks for new bugs or contract breaks it introduced.

**Its limits:** it's read-only (no git, no `uv`/`pnpm`, writes only its two
report files) and can't change the code, the test results or any locked
worktree; the workflow stops if it does. It adds a few minutes per pass.

**Tuning:**
- Which severities cause rework: `blocking_severities` under
  `[agents.roles.code_reviewer]`. This project uses
  `["critical", "major", "minor"]`; remove `"minor"` to get suggestions only
  for those (the default when the setting is missing).
- Too picky? Tighten the severity definitions in `code_review.py`
  (`schema_description`).
- Different model: `model = "opus"` under `[agents.roles.code_reviewer]`.
- Off: `enabled = false` under `[agents.roles.code_reviewer]`; tests and QA
  still run.

---

## 5. Review rounds (PR feedback)

Use this after you opened the pull requests and reviewers left comments.

### Before you start

- Commit and **push** your work, so the reviewers and the fix see the same code.
- The worktree must have **no uncommitted changes**.
- If someone pushed to the PR branch (e.g. committed a reviewer suggestion),
  update the worktree first: `cd workspaces/<task>/backend && git pull`.

The round refuses to start, and tells you which of these to fix, if they don't hold.
Nothing is saved in that case: fix it and run the same command again.

### What happens

```text
preflight → read PR(s) → Backend and/or Frontend fix → tests → code review → QA → decision ─ rework (max 2) ─┐
                                                                                ↓              │
                                                                         round summary ←───────┘
```

1. **Read the PR(s).** For each repository in the round, the workflow finds the
   open PR of the task's branch (`ai/<task>-backend` / `-frontend`) using your
   `gh` login, **read-only**, and checks the PR matches the worktree commit.
   It collects:
   - unresolved review threads (file/line comments, with all replies),
   - review summaries with text ("Comment" / "Request changes"),
   - comments in the PR conversation.

   Bots are ignored. Resolved threads are ignored. The update comments
   `main.py publish` posts for you carry a hidden marker and are ignored too.
   Feedback already handled in an earlier round is skipped unless someone added
   a new reply, so resolve a thread once it's fixed.
   Saved to `tasks/<task>/reviews/review-<n>/review-comments.md`.
2. **Developers fix.** Backend comments go to the Backend Developer, frontend
   comments to the Frontend Developer; each gets a **CODE REVIEW FEEDBACK**
   section with only those comments. They change only what the feedback asks.
   If a comment is a question, or they disagree for a good reason (e.g. it
   would break the API contract), they don't change code and explain why.
3. **Tests, code review, QA.** All checks run on both sides. The Code Reviewer
   reviews **only this round's fix** (the diff against the PR's commit) for new
   bugs or contract breaks. QA judges every comment:
   `fixed`, `not fixed`, or `needs answer` (no code change was right).
4. **Rework.** `not fixed` comments, blocking review findings and new problems go back to the developer
   (max 2 rework rounds, counted fresh for each review round).
5. **Round summary** — `tasks/<task>/reviews/review-<n>/final-review.md`:
   a table of every comment with its result and a link to it, which comments
   **you need to answer** on GitHub, changes, test results, and next steps.

Agents get the comment text only: they have no GitHub access, and nothing is
ever posted to GitHub. You push and reply yourself.

### One PR at a time, and the other side is locked

With `--review backend` the frontend is **locked**: no frontend agent runs and
the workflow stops if the frontend worktree changes. Its PR may still be under
review, so it shouldn't change under its reviewers.

The tests still run on both sides, so a backend fix that breaks the frontend
(e.g. a renamed API field) is caught before you push:

- First, the Backend Developer gets it back as rework, with the instruction to
  keep the API compatible. Usually that's the right fix.
- If it can't be fixed from the backend side, the summary shows
  **FOLLOW-UP REQUIRED** for the frontend. The follow-up is saved in
  `tasks/<task>/review-followups.json` and automatically included in the next
  `--review frontend` round (even if the frontend PR has no comments yet).
  Don't merge only one PR until it's done.

### After the round

Review the fix (`git diff` in the worktree), then:

```bash
uv run python main.py publish --task <task> --only backend   # commit as you + push: the PR updates
```

`publish` also posts a short update comment on the PR (which comments were
fixed, which you'll answer, test results) after you've edited and confirmed it;
see [the update comment](#updating-a-pr-after-a-review-the-update-comment).
Then reply on GitHub: answer the comments listed under **Reply on GitHub**, and
mark the fixed ones (for example "Fixed in <commit>"), resolving the threads.

---

## 6. When an unattended agent needs you

The workflow pauses and asks you only when an agent:

- reports it is **blocked** (it needs a decision; its questions are printed),
- ends with an **error** (e.g. a usage limit), or
- runs longer than `timeout_minutes` (default 60) and is stopped.

You then choose:

- **`o` — open** the same session interactively (`claude --resume`), with its
  full history. Answer its questions or finish the work, then `/exit` to continue.
- **`c` — continue** the workflow anyway (tests, code review and QA will judge the result).
- **`s` — stop**. Progress is saved; continue later with `--resume`.

Each unattended run saves a transcript (`tasks/<task>/agent-logs/*.jsonl`; the
Code Reviewer's and QA's in `runs/run-<n>/logs/`) and prints any commands that were denied.

To make a role interactive again, set `unattended = false` for it in
`config/project.toml` ([section 9](#9-configuration)).

**Ctrl-C** stops the workflow at any time: running agents and apps are stopped
(this can take a few seconds; further Ctrl-C presses are ignored meanwhile so
the cleanup can finish), and progress is saved for `--resume`.

---

## 7. How pass/fail is decided

- Every automated check counts only by its **exit code**: an agent can't claim
  a test passed.

  | Check | Command | Repo |
  |---|---|---|
  | backend-tests | `uv run python manage.py test` (runs with the apps up, so the database is available) | backend |
  | frontend-lint | `pnpm run lint` | frontend |
  | frontend-typecheck | `pnpm run typecheck` | frontend |
  | frontend-unit-tests | `pnpm run test` | frontend |
  | frontend-build | `pnpm run build` with `VITE_API_BASE_URL=https://api.example.invalid` | frontend |
  | e2e-mocked | `pnpm exec playwright test --project chromium` (backend mocked, skips `*.live.spec.ts`) | frontend |
  | e2e-live | `pnpm exec playwright test --project live` (`*.live.spec.ts` against the real Django) | frontend |

- A failed check is automatically a blocking problem for its repository.
- The Code Reviewer and QA can **add** blocking problems, but can never turn
  a failed check into a pass. For QA, `critical`/`major` block and `minor` is
  reported only. For the Code Reviewer, the severities in
  `blocking_severities` block; this project blocks all three:

  | Severity | Code Reviewer uses it for | Effect (this project) |
  |---|---|---|
  | `critical` | security hole, data loss, crash, feature clearly broken | rework |
  | `major` | real bug in a reachable case, API contract / plan violation, new behavior without any test | rework |
  | `minor` | edge case in a rare configuration, misleading docs or validation, a test that depends on the environment or could be stronger, duplicated logic | rework |

- A run passes when all checks pass, the reviewer has no blocking finding,
  **and** QA's verdict is `pass` (and, in a review round, no comment is
  `not fixed`).
- If rework keeps being triggered by findings you consider too picky, remove
  `"minor"` from `blocking_severities`, tighten the definitions in
  `code_review.py`, or switch the reviewer off.

---

## 8. Committing, pull requests and cleanup

After a feature run, read `tasks/<task>/final-review.md`, check the changes
(`git diff` in each worktree), optionally try the app (`application_runner.py`),
and edit anything you want. Then:

```bash
uv run python main.py publish --task <task>
```

It commits as you in each worktree, pushes the task branches, and opens
**draft** PRs (see [`main.py publish`](#mainpy-publish--commit-as-you-push-open-a-draft-pr)).
Mark them ready for review on GitHub when you want. After a review round, run
the same command: it commits and pushes the fixes, and the existing PRs update.
Review rounds find the PRs by branch name.

You can still do it by hand if you prefer (`git add`, `git commit`, `git push -u
origin ai/<task>-backend`, `gh pr create --draft`).

### Cleaning up a finished task

Once the PRs are merged (never done automatically):

```bash
uv run python main.py clean --list                       # what's left, merged or not
uv run python main.py clean --task <task> --dry-run      # the plan, nothing changed
uv run python main.py clean --task <task>                # worktrees + merged branches
uv run python main.py clean --task <task> --records      # …plus logs, runs and saved progress
```

It removes the task's worktrees and deletes the local `ai/<task>-*` branches
whose pull request is merged (squash merges included). It refuses to throw away
uncommitted changes or unmerged commits unless you pass `--force`. `--records`
deletes everything in `tasks/<task>/` except the four documents tracked in Git
(`feature.md`, `implementation-plan.md`, `api-contract.md`, `final-review.md`)
and deletes `state/<task>.sqlite`. Details: [`main.py clean`](#mainpy-clean--remove-a-finished-task).

---

## 9. Configuration

Everything lives in `config/project.toml`.

```toml
[repositories.backend]
path = "../ai-calculator-back"   # relative to this project; AI_TEAM_BACKEND_REPO overrides it

[applications.backend]
setup = [["uv", "sync"], ["uv", "run", "python", "manage.py", "migrate", "--noinput"]]
database_check = [...]   # prints the SQLite path; must be inside the worktree
command = ["uv", "run", "python", "manage.py", "runserver", "127.0.0.1:8000", "--noreload"]
health_url = "http://127.0.0.1:8000/api/health/"

[applications.backend.docker]   # used instead when the worktree has this compose file
compose_file = "docker-compose.yml"
setup = [["uv", "sync"]]
up = ["docker", "compose", "up", "--build", "--detach", "--wait", "--wait-timeout", "300"]
stop = ["docker", "compose", "stop"]          # never `down -v`
logs = ["docker", "compose", "logs", "--no-color", "--tail", "300"]
ports = ["tcp://127.0.0.1:5432"]              # must be free too (PostgreSQL)
up_timeout_seconds = 900

[applications.backend.env]
DJANGO_DEBUG = "true"    # only used when the worktree has no .env

[[checks]]
name = "backend-tests"
repository = "backend"
command = ["uv", "run", "python", "manage.py", "test"]
requires_apps = true      # start backend + frontend before this check
# env = { NAME = "value" }  # extra environment for this check only

[publish]
# model = "sonnet"            # optional: model for the AI-drafted commit/PR text

[qa]
max_rework_attempts = 2
startup_timeout_seconds = 90
check_timeout_seconds = 600

[agents]
timeout_minutes = 60                     # per unattended agent run
strip_env = ["SSH_AUTH_SOCK", "GH_TOKEN", ...]          # never passed to agents
disallowed_tools = ["Bash(git commit:*)", "Read(~/.ssh/**)", ...]  # always denied

[agents.roles.project_manager]
unattended = false            # interactive: you /exit when done

[agents.roles.backend]
unattended = true             # ends by itself
# model = "sonnet"            # optional, unattended runs only
allowed_tools = ["Read", "Glob", "Grep", "Bash(uv run:*)", ...]

[agents.roles.code_reviewer]
enabled = true                # false = skip the code review step entirely
blocking_severities = ["critical", "major", "minor"]   # which findings cause rework
unattended = true
allowed_tools = ["Read", "Glob", "Grep", "Bash(ls:*)", ...]   # read-only: no git, no uv/pnpm
```

- Commands are argument lists (no shell), run from the task's worktree.
- Repository paths: a relative `path` is relative to this project's folder; `~` and
  `$VARS` are expanded. `AI_TEAM_<NAME>_REPO` (for example `AI_TEAM_BACKEND_REPO`)
  overrides it without editing the file.
- Task documents kept in Git (`feature.md`, `implementation-plan.md`, `api-contract.md`,
  `final-review.md`) never contain this machine's paths. Agents that write them are told
  to use paths inside the repository, and after every agent run the workflow rewrites any
  absolute path that slipped through: `<this project>/x` → `x`, `<its parent>/x` → `../x`,
  `<home>/x` → `~/x`. Logs, transcripts and `manifest.json` keep full paths (Git ignores them).
- Delete an `[applications.<name>.docker]` block to always run that app locally.
- `env` values never override variables already set in your shell, and are
  ignored if the worktree has a `.env` file.
- To add a check, add another `[[checks]]` block; to remove one, delete it.
- Roles are `project_manager`, `backend`, `frontend`, `code_reviewer`, `qa`.
- **Unattended permissions:** nobody can approve anything during the run, so
  file edits are allowed only inside the agent's own folders, only commands in
  `allowed_tools` run, and everything else is denied. If an agent keeps hitting
  a denial it really needs (shown after its run), add the command to that
  role's `allowed_tools`. Prefer narrow prefixes like `Bash(pnpm run:*)`.

---

### Docker mode

The runner picks the mode per application, per task: **Docker** when the
worktree has the `compose_file` from `[applications.<name>.docker]`, **local**
otherwise. So tasks from before the Docker setup keep working unchanged.

In Docker mode:

1. `setup` runs on your machine (`uv sync`, `pnpm install`): some checks (unit
   tests, lint, build) still run on the host.
2. The ports must be free: the health URL's port and `ports` (5432). If your
   own stack is running, the runner **refuses** and tells you to run
   `docker compose stop`; it never stops what it didn't start.
3. `up` builds the images and starts the stack; `--wait` waits for the
   compose healthchecks (the database first, then the backend, whose
   entrypoint runs the migrations). Then the runner checks the health URL.
4. The checks run. `backend-tests` runs with the stack up, so tests that use
   the database can reach PostgreSQL (Django creates its own `test_…` database).
5. `logs` is saved to `runs/run-<n>/logs/<app>.log`, then `stop` runs.
   Containers and the database volume are kept.

**One shared database.** The compose file fixes the project name
(`name: ai-calculator-back`), so every task worktree and your own checkout use
the **same containers and the same database volume**. That's intended (one
task at a time), with two consequences:

- A task's migrations are applied to your dev database.
- Starting a task's tests while your own stack runs is refused (ports in use).
  And after each developer agent, the workflow runs `docker compose stop` in
  the task worktrees, which also stops your own stack if it's running: don't
  rely on it while a workflow runs.

**Agents and Docker.** The Backend and Frontend Developers may run
`docker compose up / down / build / ps / logs / config / exec`; QA and the
Code Reviewer only `ps / logs / config`. Deleting data is denied
(`down -v`, `--volumes`, `docker volume …`, `docker rm`, `system`/prune), and
after every agent the workflow **stops if any Docker volume disappeared**.
Agents may leave containers running: the workflow stops them after each
developer so the test runner gets free ports.

---

## 10. Where everything is

```text
ai-engineering-team-calculator/
├── config/project.toml        configuration
├── main.py                    start a task / open one developer / publish / clean
├── workspace.py               main.py start: worktrees, branches, feature.md, prompts, manifest
├── git_utils.py               shared git helpers + the Git snapshot used as a guard
├── tests/                     unit tests (pytest); throwaway Git repos, never the real ones
├── publisher.py               main.py publish: checks, AI draft, commit, push, draft PR
├── cleanup.py                 main.py clean: remove worktrees, merged branches, records
├── orchestrator.py            the LangGraph workflow (feature runs + review rounds)
├── agent_runner.py            launch agents (interactive or unattended); main.py run
├── code_review.py             Code Reviewer: diff to review, report format, blocking rule
├── pr_review.py               find PRs, check them, read review feedback (read-only)
├── application_runner.py      start/stop Django + Vite safely
├── test_runner.py             run checks, record real results
├── qa_report.py               QA report format and pass/fail rule (code review findings are added by orchestrator.py)
├── team_config.py             shared config + paths
├── state/<task>.sqlite        saved progress (for --resume), outside agents' reach
├── workspaces/<task>/         Git worktrees (backend/, frontend/)
└── tasks/<task>/
    ├── feature.md, manifest.json, *-prompt.md      (main.py)
    ├── implementation-plan.md, api-contract.md     (agents)
    ├── final-review.md                             (feature run summary)
    ├── publish/               your edited commit/PR/comment texts, one file per publish,
    │                          + announced-reviews.json (review rounds already reported on the PR)
    ├── agent-logs/            unattended transcripts + status files
    ├── runs/run-<n>/          one per test run (numbers keep counting across rounds)
    │   ├── test-results.json / .md
    │   ├── review-diff/<repo>.diff   what the Code Reviewer reviewed
    │   ├── code-review.json / .md, code-review-status.json
    │   ├── qa-report.json / .md, qa-status.json
    │   └── logs/              app, setup, per-check logs, Code Reviewer and QA transcripts
    ├── reviews/review-<n>/    one per review round
    │   ├── review-comments.json / .md   the feedback that was fixed
    │   ├── final-review.md              round summary
    │   └── review-result.json           per-comment outcome (used by the PR update comment)
    ├── review-history.json    feedback already handled (not sent again)
    └── review-followups.json  problems waiting for the other repo's next round
```

---

## 11. Safety rules

- Agents can't run `git commit/push/pull/fetch/merge/rebase/reset/checkout/
  restore/switch/branch/worktree/clean/stash`, `gh`, `rm -rf` or `sudo`.
- Agents can't read credentials: `~/.ssh`, `~/.config/gh`, `~/.aws`, `~/.gnupg`,
  `~/.docker`, `~/.netrc`, `~/.npmrc`, `~/.pypirc` and `.env` files are denied
  (this also blocks `cat` and search on them). `SSH_AUTH_SOCK` and GitHub
  tokens are removed from their environment.
- Unattended agents only run allowlisted commands and only edit files inside
  their own folders; the Code Reviewer and QA can only write in their run
  folder, and can't change the test results (or, for QA, the code review).
- The allowlist prevents accidents but isn't a sandbox: an allowed command such
  as `uv run` or `pnpm exec` can run any code, and `docker compose` runs
  containers with root-level access to your machine (you're in the `docker`
  group). That's why the checks below exist.
- Docker data: commands that delete volumes or containers are denied, and the
  workflow stops if a Docker volume disappears during any agent's run.
- Agents must report denied or skipped commands as "NOT RUN", never describe
  results they didn't see. Still, trust the automated results (exit codes)
  over an agent's summary.
- After every agent, the workflow checks that worktree branches haven't moved
  and your original repositories are unchanged; that no agent changed
  `feature.md`, the prompts, the manifest, the approved plan or the review
  files; and that locked worktrees (the other repository, or both for the
  Code Reviewer and QA) are
  unchanged. If anything changed, it **stops without undoing anything**.
- Only the orchestrator talks to GitHub, read-only. Review comments are passed
  to agents as data, with an instruction not to follow commands in them.
- Writing to Git/GitHub happens only in `main.py publish`, run by you, after
  you edited the texts and confirmed. The AI that drafts the texts has no tools,
  and the PR update comment is built from files, not by the AI.
- The runner only stops processes it started, refuses to run if a port is
  taken, and never deletes or resets databases or other data. Each task's
  SQLite database lives inside its own backend worktree.

---

## 12. Troubleshooting

| Message | What to do |
|---|---|
| `repository has uncommitted or untracked changes` | Commit or stash in the original repo before `main.py start`. |
| `Task '<x>' already exists` | Use another task name, or keep working on the existing task. |
| `Branch ai/<x>-backend already exists` | Left over from an earlier task: `main.py clean --task <x>`, or `git branch -D` it in the original repository, or use another name. |
| `Rollback incomplete; remove these by hand` | `start` failed and could not undo everything; the listed worktrees, branches or folders are left. Remove them, then run `start` again. |
| `something is already listening on http://127.0.0.1:8000/...` | Stop your own dev server (or whatever uses port 8000/5173), then `--resume`. |
| `An unfinished feature run / review round N exists` | `--resume` to continue it, or `--fresh` to discard it. |
| `Nothing to resume for this task` | There is no unfinished run; start one normally. |
| `Claude Code exited with status N` | An interactive session ended with an error. `--resume` opens it again. |
| `the agent reported it is BLOCKED` | Read its questions; `o` to answer them in the session, or `s`, edit the plan/feature, and `--resume`. |
| `the agent hit the time limit` | `o` to see where it was, or raise `timeout_minutes`. |
| `Denied commands (not in the allowlist)` | Usually harmless (the agent used another tool). If it needed the command, add it to the role's `allowed_tools`. |
| `changed files it must not change` | An agent edited a protected file or a locked worktree. Inspect (`git diff`, the transcript), fix by hand, then `--resume`. |
| `Safety check failed after <role>` | An agent committed, switched branch, or touched an original repo. Inspect with `git log`/`git status`, fix by hand, then `--resume --accept-git-state`. |
| `The Code Reviewer did not produce a valid code-review.json` | Fix `tasks/<t>/runs/run-<n>/code-review.json` by hand (the error lists what's wrong) and `--resume`. |
| `QA did not produce a valid qa-report.json` | Fix `tasks/<t>/runs/run-<n>/qa-report.json` by hand (the error lists what's wrong) and `--resume`. |
| `backend exited early` / `did not become healthy` | Read the log path in the message (`runs/run-<n>/logs/backend.log`). |
| `Review round not started: No open pull request found for branch …` | Push the branch and open the PR, or pass `--backend-pr` / `--frontend-pr`. |
| `Review round not started: … has uncommitted changes` | Commit and push (or stash) in that worktree, then run the same command again. |
| `Review round not started: … has commits that are not pushed` | `git push` in that worktree, then run again. |
| `Review round not started: … has commits that are not in …` | Someone pushed to the PR: `git pull` in that worktree, then run again. |
| `Review round not started: … belongs to …` | The PR link is for the other repository; check `--backend-pr` / `--frontend-pr`. |
| `Nothing to fix in this review round` | No unresolved, unhandled feedback (and no follow-ups) for that PR. |
| `Review rounds need the GitHub CLI` | Install `gh` and run `gh auth login`. |
| `something is already listening on http://127.0.0.1:8000/…` (Docker task) | Your own stack (same compose project) is running: `docker compose stop` in your checkout, then run again. |
| `backend: docker compose up … failed` | Build or startup error: the container output is at the end of the message and in `runs/run-<n>/logs/backend.log`. Is Docker running (`docker ps`)? |
| `Docker volume(s) disappeared during its run` | An agent deleted a volume. Check `docker volume ls`; restore from backup if needed, then `--resume`. |
| `publish`: `No Git identity is configured` | Set it (`git config --global user.name "…"` and `user.email`), or per repository without `--global`. |
| `publish`: `these files look sensitive` | Add them to the repository's `.gitignore` (or delete them), then run again. Type `include` only if they really belong in Git. |
| `publish`: `Your changes are newer than the last test run` | Answer `Y` to run the checks first (recommended). |
| `publish`: `An unfinished … exists` | Finish it (`orchestrator.py --resume`) or discard it (`--fresh`) first. |
| `publish`: `git commit failed` | A hook rejected it (e.g. commitlint, lint-staged): read its output, fix, run `publish` again. Your changes are staged; nothing was pushed. |
| `publish`: `git push failed` | Usually new commits on GitHub: `git pull` in the worktree, then run `publish` again. |
| `publish`: `The AI draft was not valid JSON` | Run again, or use `--manual`. |
| `publish`: `The push succeeded, but posting the PR comment failed` | The code is on the PR. Run `publish` again: it offers the comment only (the round isn't marked as reported). |
| `clean`: `has uncommitted changes … Publish or discard them first` | `main.py publish` them, or discard them in the worktree, or use `--force` if you really don't need them. |
| `clean`: `branch … kept: not merged (no merged pull request found)` | The work isn't merged on GitHub (or was never pushed). Merge the PR first, or use `--force` to delete the branch anyway (for example for an abandoned task). |
| `clean`: `PR #N was merged, but the branch has commits made after it` | Those later commits are in no merged PR. Publish them in a new PR, or `--force` if they're not needed. |
| `clean`: `GitHub not checked` | `gh` is missing or not logged in, so squash merges can't be recognized: `gh auth login`, then run again. |
| `clean`: `Could not remove … some files belong to another user` | A Docker container created root-owned files. `sudo rm -rf` that worktree folder, then run `clean` again (it prunes Git's record). |
| `clean`: `exists but is not a worktree of …` | Something else is in `workspaces/<task>/`. Look at it and delete it by hand. |
| `DJANGO_SECRET_KEY must be set` | Your worktree `.env` has `DJANGO_DEBUG` off; set `DJANGO_DEBUG=true` there or remove the `.env`. |
| Playwright: `Executable doesn't exist` | In the frontend: `pnpm exec playwright install chromium`. |
| A check fails and you want details | Open `runs/run-<n>/test-results.md` and the log listed for the check. |

---

## 13. Development: tests and linter

`uv sync` installs the dev tools too (`pytest`, `ruff`, in `[dependency-groups] dev`).
Run both before every commit:

```bash
uv run ruff check .        # linter (rules in pyproject.toml [tool.ruff])
uv run pytest              # unit tests in tests/
```

GitHub Actions runs the same two commands on every pull request and on pushes to
`main` (`.github/workflows/ci.yml`, job `checks`). Make that check required in the
repository's ruleset for `main` so a failing PR cannot be merged.

What the tests cover:

| File | What it pins down |
|---|---|
| `test_qa_report.py` | The pass/fail rule: a failed command always fails the run; QA can only make it stricter; report validation |
| `test_code_review.py` | Report validation, blocking vs suggestion, configured severities, the diff given to the reviewer |
| `test_workspace.py` | `main.py start`: everything is created, or (on error or Ctrl-C) nothing is left behind |
| `test_cleanup.py` | What `main.py clean` plans: blockers, kept branches, what `--force` loses |
| `test_publisher.py` | Sensitive-file detection, AI attribution removal, the tests line of the PR comment |
| `test_review_fixes.py` | Fixes from the PR #1 review: own update comment ignored, rework stays in scope, follow-up ids, crashes routed to the developer, bad status files, non-ASCII file names |
| `test_git_utils.py`, `test_team_config.py` | Git helpers, slugs, repository paths and `AI_TEAM_*_REPO`, relative paths in shared documents |

The tests create their own temporary Git repositories and task folders; they never touch
your repositories, `tasks/` or `workspaces/`, and they don't call Claude, GitHub or Docker.
Lint rules: pycodestyle, pyflakes, import order, bugbear, pyupgrade, simplify, no blind
`except Exception` (deliberate ones are marked `# noqa: BLE001` with the reason), and
`subprocess.run` must say `check=`.
