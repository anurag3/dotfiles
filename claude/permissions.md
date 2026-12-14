# `permissions` reference

This file explains each rule in the `permissions` block of `settings.json`. JSON cannot hold comments, so the explanations are in this file.

The built-in read-only commands (`ls`, `cat`, `grep`, `find`, `wc`, `pwd`, `cd`) need no rule.

## `allow`

Claude runs these commands without a prompt.

| Rule | What it allows |
|---|---|
| `Bash(tree *)` | Print a directory tree |
| `Bash(git *)` | Run a `git` subcommand |
| `Bash(gh pr view *)` | View a pull request |
| `Bash(gh pr diff *)` | Show the diff of a pull request |
| `Bash(gh pr checks *)` | Show the CI check status of a pull request |
| `Bash(gh pr list *)` | List pull requests |
| `Bash(gh pr status *)` | Show the pull requests that relate to the current branch |
| `Bash(gh run view *)` | View a workflow run |
| `Bash(gh run list *)` | List workflow runs |
| `Bash(gh repo view *)` | View a repository |
| `Bash(gh auth status)` | Show GitHub login status, without the token |
| `Bash(sbt *)` | Run an `sbt` (Scala build tool) subcommand |
| `Bash(mkdir -p ~/.claude/plans/**)` | Make plan directories through the `~` path |
| `Bash(mkdir -p /Users/anurag.desai/.claude/plans/**)` | Make plan directories through the absolute path |
| `Bash(mkdir -p ~/.claude/specs/**)` | Make spec directories through the `~` path |
| `Bash(mkdir -p /Users/anurag.desai/.claude/specs/**)` | Make spec directories through the absolute path |
| `Edit(~/.claude/plans/**)` | Write and edit files in the plans directory |
| `Edit(~/.claude/specs/**)` | Write and edit files in the specs directory |
| `Bash(defaults read *)` | Read macOS preferences with `defaults read` |

Other gh commands, for example gh api and gh pr edit, have no allow rule. Auto mode decides them.

## `ask`

Claude asks for approval before it runs these commands. An ask rule has priority over the allow rules.

| Rule | Why it asks |
|---|---|
| `Bash(gh pr create *)` | Approve each new pull request |

An ask rule matches the plain command text only. The `git-safety-guard.py` hook asks for approval for all other forms of `gh pr create` and `gh pr new`, for example `gh -R o/r pr create`. The hook also asks for the first `git commit` and the first `git push` in each session, in all forms, for example `git -C . push`.

## `deny`

Claude cannot run these commands.

| Rule | What it blocks |
|---|---|
| `Bash(git push --force *)` | Force push |
| `Bash(git push -f *)` | Force push (short flag) |
| `Bash(git reset --hard *)` | Hard reset that removes local changes |
| `Bash(git clean -f *)` | Removal of untracked files |
| `Bash(git branch -D *)` | Forced removal of a branch |
| `Bash(gh pr merge *)` | Pull request merge |
| `Bash(gh repo delete *)` | Repository removal |

A deny rule matches the command text only. The `git-safety-guard.py` hook also blocks the forms that text matching misses, for example `git -C . reset --hard` and `git push origin +main`.

## Hook tiers

Hooks add rules that `settings.json` cannot express. Hook decisions combine as deny, then ask, then allow. A `deny` or `ask` rule in `settings.json` still has priority over a hook allow. The user runs a denied command with `!`.

### Databricks (`databricks-guard.py`)

| Tier | Commands |
|---|---|
| Deny | Prod: profile `PROD`, the prod host, bundle or dbt target `prod` |
| Deny | SQL `DROP`, `TRUNCATE`, `DELETE`, `VACUUM`, also in `api post .../sql/statements` |
| Deny | CLI verbs `delete`, `permanent-delete`, `destroy`, `rm`, `trash`, `delete-*`, and `api delete` |
| Ask once for each session and kind | `bundle deploy`, `run`, `validate`; `jobs run-now`, `submit`, `repair-run`; `pipelines start-update`; `warehouses` and `clusters` start or create; `apps` create, deploy, start; `api` writes; SQL writes; dbt |
| Ask once for the exact command | Each other uncommon command, for example `jobs reset` and `fs cp` |
| Ask each time | Ambiguous commands, file inputs (`@file`, `--file`, `-f`), and runners |
| Allow | `discover-schema`, read-only `aitools` query, `genie ask`, `list` and `get` verbs, and read-only commands piped into read-only shell commands |

The approval key includes the profile, the target, and each force flag.

### Bash (`bash-guard.py`)

| Tier | Commands |
|---|---|
| Deny | `rm` with `-r` or `-f` outside a temp folder, and `find -delete` |
| Deny | `sudo`, `doas`, `diskutil` (except `list` and `info`), `dd of=`, `mkfs*`, `newfs*` |
| Deny | `chmod`, `chown`, `chgrp` with `-R` |
| Deny | A line with a trigger word and shell syntax that can hide the command name |
| Ask | None. The hook asks only after an internal error on a line with a trigger word |
| Allow | A line where each command only reads |
| No vote | Each other command. Auto mode decides |

## Other keys

| Key | Value | What it does |
|---|---|---|
| `defaultMode` | `auto` | Start each session in auto mode |
| `additionalDirectories` | `~/.claude/plans/`, `~/.claude/specs/` | Give Claude access to the plans and specs directories from all projects |
