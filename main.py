"""Task workspaces: create worktrees, branches and prompts; open one developer.

    uv run python main.py start --task <name> --description "<what to build>"
    uv run python main.py run --task <name> --role backend|frontend
    uv run python main.py publish --task <name> [--only backend|frontend]
    uv run python main.py clean --list | --task <name> [--dry-run] [--records] [--force]
"""

import argparse

from team_config import slugify


def start_task(task, description):
    from git_utils import GitError
    from workspace import WorkspaceError, create_workspace

    try:
        create_workspace(task, description)
    except (WorkspaceError, GitError) as error:
        raise SystemExit(f"\nERROR: {error}") from None
    except KeyboardInterrupt:
        raise SystemExit("\nCancelled.") from None


def launch_agent(task, role):
    from agent_runner import AgentRunError, run_developer

    try:
        run_developer(slugify(task), role)
    except AgentRunError as error:
        raise SystemExit(f"\nERROR: {error}") from None


def clean_task(args):
    from cleanup import CleanupError, clean, list_tasks
    from git_utils import GitError

    try:
        if args.list:
            list_tasks()
        else:
            clean(slugify(args.task), dry_run=args.dry_run, force=args.force,
                  keep_branches=args.keep_branches, records=args.records, yes=args.yes)
    except (CleanupError, GitError) as error:
        raise SystemExit(f"\nERROR: {error}") from None
    except KeyboardInterrupt:
        raise SystemExit("\nCancelled.") from None


def publish_task(args):
    from git_utils import GitError
    from publisher import PublishError, publish

    try:
        publish(slugify(args.task), only=args.only, manual=args.manual, base=args.base,
                comment=not args.no_comment)
    except (PublishError, GitError) as error:
        raise SystemExit(f"\nERROR: {error}") from None
    except KeyboardInterrupt:
        raise SystemExit("\nCancelled.") from None


def main():
    parser = argparse.ArgumentParser(description="Local AI Engineering Team")

    subparsers = parser.add_subparsers(
        dest="command",
        required=True,
    )

    start = subparsers.add_parser("start", help="Create worktrees, branches and prompts for a task")
    start.add_argument("--task", required=True)
    start.add_argument("--description", required=True)

    publish_cmd = subparsers.add_parser(
        "publish",
        help="Commit (as you), push, and open a draft PR, with an AI-drafted message you edit",
    )
    publish_cmd.add_argument("--task", required=True)
    publish_cmd.add_argument("--only", choices=["backend", "frontend"],
                             help="Publish one repository (default: both, backend first)")
    publish_cmd.add_argument("--manual", action="store_true",
                             help="No AI draft: write the commit message and PR text yourself")
    publish_cmd.add_argument("--no-comment", action="store_true",
                             help="Don't post the update comment on an existing PR")
    publish_cmd.add_argument("--base", metavar="BRANCH",
                             help="Target branch of a new PR (default: the repository's default branch)")

    clean_cmd = subparsers.add_parser(
        "clean",
        help="Remove a finished task's worktrees and merged branches (shows the plan, asks first)",
    )
    clean_target = clean_cmd.add_mutually_exclusive_group(required=True)
    clean_target.add_argument("--task", help="Task to clean up")
    clean_target.add_argument("--list", action="store_true",
                              help="Show every task's worktrees and branches (merged or not)")
    clean_cmd.add_argument("--dry-run", action="store_true", help="Show the plan, change nothing")
    clean_cmd.add_argument("--records", action="store_true",
                           help="Also delete the task's logs, runs, drafts and saved progress "
                           "(feature.md, implementation-plan.md, api-contract.md, final-review.md are kept)")
    clean_cmd.add_argument("--keep-branches", action="store_true", help="Don't delete local task branches")
    clean_cmd.add_argument("--force", action="store_true",
                           help="Also throw away uncommitted changes and unmerged branches "
                           "(you confirm by typing the task name)")
    clean_cmd.add_argument("--yes", "-y", action="store_true",
                           help="Don't ask for confirmation (never skips the --force confirmation)")

    agent = subparsers.add_parser("run", help="Open one developer interactively")
    agent.add_argument("--task", required=True)
    agent.add_argument(
        "--role",
        choices=["backend", "frontend"],
        required=True,
    )

    args = parser.parse_args()

    if args.command == "start":
        start_task(
            args.task,
            args.description,
        )

    elif args.command == "run":
        launch_agent(
            args.task,
            args.role,
        )

    elif args.command == "clean":
        clean_task(args)

    elif args.command == "publish":
        publish_task(args)

if __name__ == "__main__":
    main()
