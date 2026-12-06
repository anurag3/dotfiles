#!/usr/bin/env python3
"""PreToolUse guard for Bash: enforces global CLAUDE.md rule 9 (Databricks
Command Confirmation).

Checks each simple command after wrappers (`env`, `nice`, `timeout`,
`bash -c`, `eval`, `$(...)`, absolute path). The hook gives a
Claude Code permission prompt ("ask"), so only the user can approve.

Denies each command that targets Databricks prod, with no session approval.
The user runs prod work with `!`. Before it parses the command, the hook
searches the command text for `hginsights-prod`, `--profile PROD`,
`DATABRICKS_CONFIG_PROFILE=PROD`, and `profile="PROD"`. The hook also denies a
`databricks` command with `-p PROD`, also through `xargs`, `watch`, `parallel`,
or `find -exec`. The hook reads only the command text.
It does not see a script file that selects PROD.

Allows these read-only commands with no prompt, also with global flags such
as `--profile X`:
  - `databricks experimental aitools tools discover-schema`.
  - `databricks experimental aitools tools query` with read-only SQL. The hook
    removes literals, quoted identifiers, and comments in one pass. Then each
    statement must start with SELECT, WITH, VALUES, DESCRIBE, DESC, SHOW, or
    EXPLAIN. A SELECT, WITH, or VALUES statement must not contain a write word,
    for example INSERT, DROP, MERGE, OPTIMIZE, or `http_request`. SQL that
    contains a backslash is not read-only.
  - `databricks genie ask`.
  - `databricks <group> list` and `databricks <group> get`, for example
    `catalogs list` and `tables get`. Other `get-*` commands, such as
    `secrets get-secret`, are not read-only commands for the hook. `api get`
    is not a read-only command for the hook, because it can return a secret.

Asks the first time in each session for each dbt target:
  - dbt `show`, `compile`, and `test`, direct or through a runner. Key:
    `dbt:<target>`. The target comes from `-t` or `--target`, else it is
    `<none>`.

With --record, the hook runs as a PostToolUse hook. A PostToolUse hook runs
only after the user approves the command. The hook then records the keys of
the command in the session store of `approvals.py`. A later command with only
approved keys gets an allow, which skips the auto-mode prompt.

An allow occurs only when each simple command in the line is a direct
`databricks` or dbt call with no env assignment. An allow skips the prompt for
the full line. An env assignment can change the workspace.

Asks each time:
  - Databricks CLI commands that deploy, run, or start billable compute, also
    with global flags such as `--profile X`: `bundle deploy`, `bundle run`,
    `bundle destroy`, `bundle validate`, `jobs run-now`, `jobs submit`,
    `jobs repair-run`, `pipelines start-update`, `warehouses start`,
    `warehouses create`, `clusters start`, `clusters create`, `clusters edit`,
    `apps create`, `apps deploy`, `apps start`, and `api post|put|patch|delete`.
  - Each other dbt subcommand that connects to a target, direct or through a
    runner (`uv run dbt ...`, `poetry run dbt ...`, `python -m dbt ...`).
    The hook does not check `deps`, `clean`, `parse`, `ls`, `list`, and `init`.
  - `databricks experimental aitools tools query` when the SQL is not
    read-only, or when the hook cannot read the SQL.
  - `xargs`, `watch`, or `parallel` with `databricks` or `dbt` in their
    arguments, and `find` with them after `-exec`, `-execdir`, `-ok`, or
    `-okdir`. The parser does not read into these commands.

The hook records no key for these commands.

A quoted mention, for example in a commit message or a grep pattern, is not
a command, and the hook does not check it. The hook also does not check a
`databricks` or `dbt` command with `-h` or `--help`.

Fails closed: if the hook input cannot be read, it denies. If the command
cannot be parsed, it denies only when the command contains `databricks` or
`dbt`. With --record, it records nothing on an error.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import approvals  # noqa: E402
import cmdparse  # noqa: E402

DATABRICKS_VALUE_FLAGS = {"-p", "--profile", "-o", "--output", "-t", "--target",
                          "--log-level", "--log-file", "--log-format", "--var"}
BLOCKED_CLI = {
    ("bundle", "deploy"), ("bundle", "run"), ("bundle", "destroy"), ("bundle", "validate"),
    ("jobs", "run-now"), ("jobs", "submit"), ("jobs", "repair-run"),
    ("pipelines", "start-update"), ("warehouses", "start"), ("warehouses", "create"),
    ("clusters", "start"), ("clusters", "create"), ("clusters", "edit"),
    ("apps", "create"), ("apps", "deploy"), ("apps", "start"),
}
# Flag names from the Databricks plugin docs. The CLI help was not read, because rule 9 needs approval for it.
AITOOLS_VALUE_FLAGS = DATABRICKS_VALUE_FLAGS | {"--warehouse", "--warehouse-id"}
API_WRITE = {"post", "put", "patch", "delete"}
DBT_RUNNERS = {"uv", "uvx", "poetry", "pipenv", "pdm", "hatch", "python", "python3"}
# A `dbt` token after one of these runner flags is a directory or package name, not the dbt command.
RUNNER_VALUE_FLAGS = {"--directory", "--project", "--with", "--python", "-p", "--package",
                      "--env-file", "--group", "--extra", "-C", "-e", "--env", "--from"}
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
HELP_FLAGS = {"-h", "--help"}
DBT_SAFE = {"deps", "clean", "parse", "ls", "list", "init"}
DBT_SESSION = {"show", "compile", "test"}
DBT_VALUE_FLAGS = {"--profiles-dir", "--project-dir", "--target", "-t", "--log-path",
                   "--target-path", "--log-level", "--profile", "--vars"}
TRIGGER = re.compile(r"\b(databricks|dbt)\b")
# A text match, not a parsed check, so that it also covers python, curl, export, wrappers, and unparseable text.
# Bare `-p prod` is not matched, because `mkdir -p prod` would match it.
PROD_TEXT = re.compile(
    r"hginsights-prod"
    r"|--profile(?:=|\s+)[\"']?prod\b"
    r"|DATABRICKS_CONFIG_PROFILE[\"'\]]*\s*=\s*[\"']?prod\b"
    r"|profile\s*=\s*[\"']prod[\"']",
    re.I)

# One left-to-right pass, so that `'--'` is a literal and `-- '` is a comment. Backtick identifiers can hold quotes.
SQL_NOISE = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|`(?:[^`]|``)*`|--[^\r\n]*|/\*.*?\*/", re.S)
READ_ONLY_START = re.compile(r"(?:\(\s*)*(select|with|values|describe|desc|show|explain)\b", re.I)
# `replace`, `set`, `use`, and `comment` are not here: they are common in read-only SQL.
WRITE_WORD = re.compile(r"\b(insert|update|delete|merge|drop|create|alter|truncate|grant|revoke|copy|optimize"
                        r"|vacuum|refresh|call|http_request)\b", re.I)

CLI_MESSAGE = (
    "This Databricks CLI command runs a job, pipeline, or deploy, or starts "
    "billable compute against a live workspace. It needs user confirmation "
    "each time (CLAUDE.md rule 9: Databricks Command Confirmation)."
)
DBT_MESSAGE = (
    "This dbt command connects to a live Databricks target. It needs user "
    "confirmation each time (CLAUDE.md rule 9: Databricks Command Confirmation)."
)
SQL_MESSAGE = (
    "This SQL can change data or has a side effect. It needs user confirmation "
    "each time (CLAUDE.md rule 9: Databricks Command Confirmation)."
)
SQL_UNREAD_MESSAGE = (
    "databricks-guard cannot read the SQL of this query. It needs user confirmation "
    "each time (CLAUDE.md rule 9: Databricks Command Confirmation)."
)
SESSION_REASON = "The user approved this dbt command kind and target earlier in this session."
READ_ONLY_REASON = "This Databricks command only reads. It does not change data or start billable compute."


def prod_message(matched):
    return ("[BLOCKED] Databricks prod is off limits to Claude (CLAUDE.md rule 9). "
            f"The command targets the PROD profile or the prod host (match: {matched}). "
            "Run it yourself with `!` if you need it.")


PARSE_MESSAGE = ("[BLOCKED] databricks-guard could not parse this command, and it contains databricks or dbt. "
                 "Fix the quoting.")


def decide(decision, reason):
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision,
            "permissionDecisionReason": reason,
        }
    }))
    sys.exit(0)


def deny(reason: str) -> None:
    decide("deny", reason)


def flag_value(args, names):
    """Return the value of the first flag in names (`-p X`, `-pX`, `-p=X`, `--profile X`, `--profile=X`), else None."""
    for i, arg in enumerate(args):
        if arg in names and i + 1 < len(args):
            return args[i + 1]
        for name in names:
            if name.startswith("--") and arg.startswith(name + "="):
                return arg[len(name) + 1:]
            # The CLI parsers (cobra/pflag, click) also accept a short flag value as `-pX` and `-p=X`.
            if not name.startswith("--") and arg.startswith(name) and len(arg) > len(name):
                return arg[len(name):].removeprefix("=")
    return None


def dbt_args(argv):
    """Return the args after `dbt` for a direct or runner call (`uv run dbt ...`), else None."""
    if argv[0] == "dbt":
        return argv[1:]
    if argv[0] not in DBT_RUNNERS:
        return None
    for i in range(1, len(argv)):
        if argv[i] != "dbt":
            continue
        if argv[0].startswith("python"):
            found = argv[i - 1] == "-m"
        else:
            found = argv[i - 1] not in RUNNER_VALUE_FLAGS and (
                argv[0] == "uvx" or {"run", "exec"} & set(argv[1:i]))
        if found:
            return argv[i + 1:]
    return None


def runner_args(argv):
    """Return the args that a runner can execute. For `find`, only the args after `-exec` and similar."""
    if argv[0] != "find":
        return argv[1:]
    start = next((i for i, arg in enumerate(argv) if arg in FIND_EXEC), len(argv))
    return argv[start + 1:]


def query_sql(args, cwd):
    """Return the SQL of an aitools query, or None when it cannot be read."""
    for i, arg in enumerate(args):
        path = arg[len("--file="):] if arg.startswith("--file=") else (
            args[i + 1] if arg in ("--file", "-f") and i + 1 < len(args) else None)
        if path is not None:
            try:
                with open(os.path.join(cwd, os.path.expanduser(path))) as handle:
                    return handle.read()
            except (OSError, UnicodeDecodeError):
                return None
    rest = cmdparse.positionals(args, AITOOLS_VALUE_FLAGS)[4:]
    return rest[0] if rest else None


def is_read_only(sql):
    """True when each statement starts with a read keyword, and no SELECT, WITH, or VALUES statement has a write word."""
    # A backslash escape in a literal changes where the literal stops, and that depends on a Spark setting.
    if "\\" in sql:
        return False
    statements = [part.strip() for part in SQL_NOISE.sub(" ", sql).split(";") if part.strip()]
    for statement in statements:
        start = READ_ONLY_START.match(statement)
        if not start or (start.group(1).lower() in ("select", "with", "values") and WRITE_WORD.search(statement)):
            return False
    return bool(statements)


def first_use_message(key):
    return (f"First dbt show, compile, or test on target {key.removeprefix('dbt:')} in this session "
            "needs user confirmation (CLAUDE.md rule 9).")


def classify(env, argv, cwd):
    """Return ("deny", reason), ("ask", reason), ("allow", reason) or ("session", key) for one simple command, else None."""
    if argv[0] in cmdparse.RUNNERS and any(
            os.path.basename(arg) in ("databricks", "dbt") for arg in runner_args(argv)):
        args = runner_args(argv)
        names = [os.path.basename(arg) for arg in args]
        if "databricks" in names:
            # Read the profile only after `databricks`: a runner flag such as `watch -p` is not a profile flag.
            runner_profile = flag_value(args[names.index("databricks") + 1:], ("-p", "--profile")) or ""
            prod = (f"profile {runner_profile}" if runner_profile.lower() == "prod" else
                    "DATABRICKS_CONFIG_PROFILE=prod" if "databricks_config_profile=prod" in map(str.lower, args)
                    else None)
            if prod:
                return "deny", prod_message(prod)
        return "ask", CLI_MESSAGE
    profile = flag_value(argv[1:], ("-p", "--profile")) or env.get("DATABRICKS_CONFIG_PROFILE") or ""
    if argv[0] == "databricks" and profile.lower() == "prod":
        return "deny", prod_message(f"profile {profile}")
    if argv[0] == "databricks" and not HELP_FLAGS & set(argv[1:]):
        pos = cmdparse.positionals(argv[1:], DATABRICKS_VALUE_FLAGS)
        if tuple(pos[:2]) in BLOCKED_CLI or (pos[:1] == ["api"] and pos[1:2] and pos[1].lower() in API_WRITE):
            return "ask", CLI_MESSAGE
        if pos[:4] == ["experimental", "aitools", "tools", "query"]:
            sql = query_sql(argv[1:], cwd)
            if sql is None:
                return "ask", SQL_UNREAD_MESSAGE
            return ("allow", READ_ONLY_REASON) if is_read_only(sql) else ("ask", SQL_MESSAGE)
        if (pos[:4] == ["experimental", "aitools", "tools", "discover-schema"] or pos[:2] == ["genie", "ask"]
                or (pos[1:2] in (["list"], ["get"]) and pos[0] != "api")):
            return "allow", READ_ONLY_REASON
    args = dbt_args(argv)
    if args is not None and not HELP_FLAGS & set(args):
        sub = cmdparse.positionals(args, DBT_VALUE_FLAGS)[:1]
        if sub and sub[0] in DBT_SESSION:
            return "session", f"dbt:{flag_value(args, ('-t', '--target')) or '<none>'}"
        if sub and sub[0] not in DBT_SAFE:
            return "ask", DBT_MESSAGE
    return None


def record(data):
    cwd = data.get("cwd") or os.getcwd()
    results = [classify(env, argv, cwd) for env, argv, _ in cmdparse.simple_commands(data["tool_input"]["command"])]
    approvals.add(data, {value for kind, value in filter(None, results) if kind == "session"})


def main() -> None:
    if "--record" in sys.argv[1:]:
        try:
            record(json.load(sys.stdin))
        except Exception:
            pass
        return
    try:
        data = json.load(sys.stdin)
        if data.get("tool_name") != "Bash":
            return
        command = data.get("tool_input", {}).get("command", "")
        if not isinstance(command, str):
            raise TypeError("tool_input.command is not a string")
        cwd = data.get("cwd") or os.getcwd()
    except Exception as exc:
        # Fail closed: a hook that can't parse its own input is not a check
        # that the model can route around by sending it something odd.
        deny(f"[BLOCKED] databricks-guard could not parse hook input ({exc}); "
             "denying by default. Investigate the malformed tool call.")
        return

    if not command:
        return

    prod = PROD_TEXT.search(command)
    if prod:
        deny(prod_message(prod.group(0)))

    try:
        commands = cmdparse.simple_commands(command)
    except ValueError:
        if TRIGGER.search(command):
            deny(PARSE_MESSAGE)
        return

    approved = approvals.approved(data)
    ask_reason, allow_reason, all_direct = None, None, True
    for env, argv, _ in commands:
        all_direct = all_direct and not env and (argv[0] == "databricks" or dbt_args(argv) is not None)
        result = classify(env, argv, cwd)
        if result is None:
            continue
        kind, value = result
        if kind == "deny":
            deny(value)
        if kind == "session":
            allow_reason = SESSION_REASON
            if value not in approved:
                ask_reason = ask_reason or first_use_message(value)
        elif kind == "allow":
            allow_reason = allow_reason or value
        else:
            ask_reason = ask_reason or value
    if ask_reason:
        decide("ask", ask_reason)
    # An allow also skips the prompt for each other command in the line, so allow only direct calls.
    if allow_reason and all_direct:
        decide("allow", allow_reason)


if __name__ == "__main__":
    main()
