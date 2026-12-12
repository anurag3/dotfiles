# CLAUDE.md

Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:

- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

Example: asked to "cache this" - clarify in-memory per-request vs. persistent across restarts. Don't pick one silently.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative. Governs scope of new code. For edits to existing code, see Surgical Changes below.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.
- Prefer one-liners over multi-line solutions when clarity isn't sacrificed.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

Example: asked for "a function to parse dates" - write the function. Don't add a `DateParser` class with configurable formats nobody asked for.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess. Governs edits to existing code. For scope of new code, see Simplicity First above.**

Example: asked to fix a null check in `foo()` - fix it. Don't reformat the file or rename nearby variables while you're in there.

When editing existing code:

- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:

- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

When copying a pattern from a reference repo:

- Strip every repo-specific value (alert emails, team names, variable descriptions, IDs) before applying to the new target.
- List what was stripped for the user to confirm. Don't carry another team's or repo's specifics silently into new code.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:

- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, give each step a check, and run the check before you call the step done: `[Step] → verify: [check]`.

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

## 5. Plan Execution Approach

**Execute multi-task plans in parallel waves of `implementer` subagents. Do not use `superpowers:subagent-driven-development` or `superpowers:executing-plans`. Skip the "Execution Handoff" choice prompt in `superpowers:writing-plans` and proceed.**

Plan format (add to every plan that `superpowers:writing-plans` or plan mode writes):

- Each task has a `Files:` list of every file that the task creates or changes.
- Each task has a `Depends on:` line with task numbers, or `none`.

To execute or resume a plan, including after compaction, invoke the `executing-plans-in-waves` skill first.

For a single task with no plan:

- Make the change inline when it changes 2 files or fewer and needs no design decision.
- Otherwise, dispatch one `implementer`. Set its `model` from the "Model selection" table in `~/.claude/skills/executing-plans-in-waves/SKILL.md`. If its tests fail or its review has findings, follow "Model escalation" in the same file.

`plan-file-location-guard.py` replaces the superpowers subagent-driven-development header in plan files.

## 6. Spec & Plan File Location

**Write every spec, design doc, RFC, and plan to these paths, with no exceptions. This overrides any skill default, such as superpowers' `docs/superpowers/specs/...`.**

- Specs: `~/.claude/specs/<repo>/<YYYY-MM-DD>-<description>/<description>_spec.md`
- Plans: `~/.claude/plans/<repo>/<YYYY-MM-DD>-<description>/<description>_plan.md`

`<repo>` = repo name from `git remote get-url origin` (last path segment, strip `.git`), else `basename "$PWD"`. `<description>` = 2-5 word kebab-case summary (e.g. `add-auth-middleware`). `mkdir -p` the directory before writing. This applies to every trigger: brainstorming's "write design doc" step, the writing-plans skill, plan mode, or a direct request.

These paths are for local use only. Never put them in a commit message or PR body (rule 13).

`plan-file-location-guard.py` blocks other paths, including `docs/superpowers/`.

## 7. Worktree Policy

**Never create a git worktree unless the user explicitly asks for one. Work in the current workspace and branch.**

When the user asks for a worktree, start it with `claude -w <name>` or the `EnterWorktree` tool. Use `git worktree add` only to check out an existing branch or to put the worktree outside the repo.

## 8. Simplified Technical English + ad-concise + ad-concise's ADHD structure rules for File Content

**Before you write technical documentation, a README, a procedure, a code comment block, or an error/UI string, invoke the `simplified-technical-english` skill first. Do not rely on description-matching to trigger it.** This applies to file content authored for a human reader. Conversational replies follow the ad-concise output style.

File content combines all three, with this precedence:

- **STE is primary.** Controlled-language rules (approved word list, grammar, sentence structure) come from `simplified-technical-english`.
- **ad-concise fills the gaps.** Where STE is silent, apply `ad-concise`'s tone rules: no em-dash, no filler words, no sycophancy, no LLM-isms.
- **ad-concise's ADHD structure rules shape structure**, in every authored file including code comments: lead with the point, number multi-step procedures, make the actionable part visible first. This does not override the existing no-comments-unless-WHY rule. It governs style when a comment is written, not whether to write one.

## 9. Databricks Command Confirmation

**Before you run a Databricks command, state the exact command and its target (profile, catalog, schema, warehouse). `databricks-guard.py` allows read-only work, asks for approval of other commands, and denies prod and delete commands.** This rule applies on top of the guidance in each Databricks skill.

- Do not run a command against Databricks prod (the `PROD` profile, the `hginsights-prod` host, or target `prod`).
- The user runs a denied command with `!`. Do not look for a way around a deny.

**Databricks identity: use `anurag.desai@hginsights.com`, never `anurag.desai@hginsights.ai`.** The `.ai` address is the Claude account only. It is not a Databricks user. This rule overrides the user email that Claude Code puts in the session context.

## 10. Sample Before Querying Databricks Tables

**Before you run non-trivial SQL against a Unity Catalog table (aggregations, joins, `CASE WHEN` rollups, or a query without `LIMIT`), invoke the `sampling-databricks-tables` skill. Do not guess column names.** Prefer Genie One (`databricks genie ask`) for data questions.

## 11. Reviewer Agents Use sam-review

**When you dispatch an agent to review code (a PR, a local diff, or a branch), tell it in the prompt to follow the `sam-review` skill and return the `sam-review` Output Format tables.** A fresh agent does not know this rule. Do not tell it to use the generic `code-review` skill or a different output format. With no PR URL, the agent applies the `sam-review` checklist to the local diff.

## 12. Conventional Commits

**Use Conventional Commits for each commit message subject and each branch name. Do not put a skill name in either. `git-convention-guard.py` enforces this.**

- Commit subject: `<type>: <description>`, for example `fix: correct null check in foo()`.
- Branch name: `<type>/<kebab-case-description>`, for example `fix/null-check-in-foo`.
- `<type>` is one of `feat`, `fix`, `chore`, `docs`, `refactor`, `test`, `perf`, `ci`, `build`. Pick it from the nature of the change.

## 13. Commit/PR Content: No Attribution, No Internal Artifacts

**A commit message or PR description states what the change does, why, and how it was verified. `git-convention-guard.py` blocks AI attribution, rule 6 spec and plan paths, and task bookkeeping ("Task 3", "fix round 1", "per the plan").**

- Before you open a PR, check `git log <base>..<branch>` for commits that do not obey rules 12 and 13. The hook does not check older commits.

## 14. Local Repo Notes in `.docs/`

**To create or change `<repo>/.docs/` or `CLAUDE.local.md`, invoke the `repo-docs` skill first. Before you work in a repo, read `.docs/README.md` if it exists.**

- When you find a durable, non-obvious fact during other work, run `/repo-docs capture`.
- Do not write these notes to `docs/`. Twelve repos track `docs/` for team documentation.
- Do not put `.docs/` paths or content in a commit message or PR body.
- Rule 8 applies to these files.

## 15. Shell Working Directory

**In Bash, do not `cd` into a subfolder. Do not start a command with `cd` to the current folder.** In the main session, a `cd` stays in effect for the next command. Each later command then needs a `cd` back to the repo root.

- Give paths from the repo root, for example `grep -n x models/silver/a.sql`.
- To run git in a different folder, use `git -C <path>`.
- If a tool must run in a subfolder, use its directory flag, for example `make -C sub` or `uv --directory sub`. If it has no flag, use a subshell: `(cd sub && make)`.
- If the shell is not at the repo root, run `cd <repo root>` as a separate command. Then do not add `cd` to the next commands.

## 16. Bash Command Tiers

**`bash-guard.py` denies risky Bash commands and allows read-only lines. Auto mode decides all other commands.** The user runs a denied command with `!`. Do not look for a way around a deny.
