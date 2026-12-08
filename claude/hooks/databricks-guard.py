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
or `find -exec`. The hook also denies `databricks bundle` with target `prod`
and a dbt call with target `prod` (any case). The target comes from `-t` or
`--target`, else from `DATABRICKS_BUNDLE_TARGET` or `DBT_TARGET`. If a profile
or target flag occurs more than once, the hook denies when any value is prod.
The hook reads only the command text. It does not see a script file that
selects PROD.

Denies each command that deletes data or resources, with no session approval.
The user runs it with `!`:
  - SQL in `databricks experimental aitools tools query` or in
    `api post .../sql/statements` that contains DROP, TRUNCATE, DELETE, or
    VACUUM. The hook does not search literals, quoted identifiers, and
    comments. If the SQL contains a backslash, the hook searches all the text.
    The hook searches each SQL source: each positional, each `--file`, and
    each `statement` in each `--json` value.
  - A CLI word `delete`, `permanent-delete`, `destroy`, `rm`, `trash`, or
    `delete-*` in the first three positional words, for example
    `clusters delete`, `fs rm`, `bundle destroy`, and
    `settings default-namespace delete`. The hook reads the words two ways:
    with each unknown flag as a flag only, and with each unknown flag that
    has no `=` followed by its value, as cobra finds the command. A delete
    word in either reading denies. In the second reading, only root flags
    such as `--debug` take no value. A force flag such as `--overwrite` takes
    no value only after the group and the verb, because cobra finds a command
    one level at a time.
  - dbt `show --inline` with SQL that contains a delete word.
  - `databricks psql` with a `-c` or `--command` SQL that contains a delete
    word, also after `--`.
  - `api delete`, and `api post|put|patch` with `delete` or `destroy` in
    the path. The hook removes a `?query`, a `#fragment`, and a trailing `/`
    from the path before it compares the path.

Allows these read-only commands with no prompt, also with global flags such
as `--profile X`:
  - `databricks experimental aitools tools discover-schema`.
  - `databricks experimental aitools tools query` with read-only SQL. The hook
    removes literals, quoted identifiers, and comments in one pass. Then each
    statement must start with SELECT, WITH, VALUES, DESCRIBE, DESC, SHOW, or
    EXPLAIN. A SELECT, WITH, or VALUES statement must not contain a write word,
    for example INSERT, MERGE, OPTIMIZE, or `http_request`. SQL that contains
    a backslash is not read-only.
  - `api post .../sql/statements` with read-only SQL in `statement` of the
    `--json` value. The value is inline JSON or `@file`.
  - `databricks genie ask`.
  - A CLI verb `list`, `get`, `list-*`, or `get-*`, for example
    `catalogs list` and `jobs list-runs`. `secrets get-secret` and `api get`
    are not read-only commands for the hook, because they can return a secret.
    `sync`, `configure`, and `psql` take arguments in the verb position, so
    the hook does not read a verb for them.
  - `current-user me`, `fs ls`, `fs cat`, `workspace list`,
    `workspace export`, `auth profiles`, `version`, `--version`, and a
    `databricks` command with no subcommand. `auth token` is not a read-only
    command for the hook.
  - A `databricks` command with `-h` or `--help`. If the help flag follows a
    flag, it can be the value of that flag, so the hook checks the command.
A read-only command with `--log-file`, `--output-file`, or `--file` writes a
local file, so it gets a key and an ask. For a query, `--file` is the SQL input.

Asks the first time in each session for each command kind. Each kind has a
key. A flag that occurs more than once gives its last value to the key,
because the CLI uses the last value. In a key, `<profile>` comes from `-p` or
`--profile`, else from `DATABRICKS_CONFIG_PROFILE`. `<target>` comes from
`-t` or `--target`, else from `DATABRICKS_BUNDLE_TARGET` or `DBT_TARGET`. `<dir>` comes from
`--profiles-dir`, else from `DBT_PROFILES_DIR`. A missing value is `<none>`.
  - `databricks:<profile>:<w1> <w2> <w3>:<target>` for a known command kind:
    `bundle deploy`, `bundle run`, `bundle validate`, `jobs run-now`,
    `jobs submit`, `jobs repair-run`, `pipelines start-update`,
    `warehouses start`, `warehouses create`, `clusters start`,
    `clusters create`, `clusters edit`, `apps create`, `apps deploy`, and
    `apps start`. The words are the first three positional words. Each of
    `--auto-approve`, `--force`, `--force-lock`, `--overwrite`, and
    `--full-refresh*` adds `:<flag name>` to the key, in sorted order. Each
    `--var` value adds `:var:<value>`, in sorted order.
  - `databricks:exact:<profile>:<argv>` for each other `databricks` command,
    for example `jobs reset`, `fs cp`, `secrets put-secret`, `auth token`, and
    `psql` with read-only SQL. `<argv>` is the JSON list of all words after
    `databricks`. Thus an approval allows only the same command again. A
    command with an `@file` value, `--file`, or `-f` gets no exact key and
    asks each time, because the file can change after the approval.
  - `databricks:<profile>:api <method> <path>` for each `api` command that is
    not a delete, for example `api post` and `api get`.
  - `sql:<profile>:<word>` for each SQL statement that writes. The word is the
    first word of the statement. For SELECT, WITH, or VALUES, the word is the
    first write word. CREATE OR REPLACE gives `create-or-replace`,
    INSERT OVERWRITE gives `insert-overwrite`, and INSERT with REPLACE WHERE or
    REPLACE USING gives `insert-replace`.
  - `psql:<profile>:<instance args>:<word>` for each `databricks psql -c` SQL
    statement that writes. `<instance args>` is the JSON list of the words
    after `psql` and before `--`. `<word>` is as for `sql:` keys.
  - `dbt:<target>:<dir>` for dbt `show`, `compile`, and `test`, direct or
    through a runner (`uv run dbt ...`, `poetry run dbt ...`,
    `python -m dbt ...`).
  - `dbt:<subcommand>:<target>:<dir>` for each other dbt subcommand that
    connects to a target. For `run-operation`, the subcommand part is
    `run-operation <macro>`. The hook does not check `deps`, `clean`, `parse`,
    `ls`, `list`, `init`, or a dbt command with `-h` or `--help`.
  - `dbt:show-inline:<target>:<dir>:<word>` for dbt `show --inline`. `<word>`
    is `read-only` for read-only SQL, else the word of each SQL key, for
    example `insert-overwrite`.
  - A dbt key ends with `:full-refresh` when the command has `--full-refresh`
    or `-f`.

With --record, the hook runs as a PostToolUse hook. A PostToolUse hook runs
only after the user approves the command. The hook then records each key of
the command in the session store of `approvals.py`. A later command with only
approved keys gets an allow, which skips the auto-mode prompt. The hook
records nothing when a single-quoted part of the line contains `$(` or a
backtick, when the line has `\\$(` or a backslash and a backtick, or when the
line has a `#` that starts a word. The parser reads these as commands that
possibly do not run.

An allow skips the prompt for the full line. Thus an allow occurs only when
each simple command in the line is one of these:
  - A `databricks` or dbt command that the hook allows or that has only
    approved keys. The command must not have a `DATABRICKS_*`, `DBT_*`,
    `BUNDLE_VAR_*`, `HOME`, or `XDG_CONFIG_HOME` env assignment, because these
    can change the workspace, the target, the variables, or the config file. `DBT_PROFILES_DIR` is an
    exception, because its value is in the key. Each output redirect must go
    to `/dev/null`, because a redirect to a file can overwrite a local file.
  - A read-only shell command, as `readonly.is_read_only` defines it, for
    example `jq`, `grep`, or `head` in a pipeline.
Also, `readonly.line_context_ok` must be True for the line. Thus the line has
no shell syntax that the parser does not model, no unsafe wrapper such as
`timeout`, no dangerous standalone assignment, and no command given by path.

Asks each time, with no key:
  - `xargs`, `watch`, or `parallel` with `databricks` or `dbt` in their
    arguments, and `find` with them after `-exec`, `-execdir`, `-ok`, or
    `-okdir`. The parser does not read into these commands.
  - SQL that the hook cannot read, empty SQL, and SQL with a backslash that
    is not read-only.
  - A `databricks` command where the two readings of the command words do not
    agree. The readings agree when they have the same words up to the fourth
    word, or up to the end of the shorter reading. The hook also asks when an
    unknown flag with no `=` is followed by a flag, because the hook cannot
    know if the first flag takes the second as its value.
  - `databricks psql` with no `-c` or `--command`, or with `-f` or `--file`.
    Then psql reads SQL from stdin or a file.
  - A command with more than one SQL source, for example two `--file` flags,
    two positionals, or two `statement` keys.
  - A relative `--file` or `@file` in a line that has `cd`, `pushd`, `popd`,
    `--chdir`, or a short flag group with `C` or `D` (`env -C`, `sudo -D`).
    The hook cannot know the folder of the file.

A quoted mention, for example in a commit message or a grep pattern, is not
a command, and the hook does not check it.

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
import readonly  # noqa: E402

DATABRICKS_VALUE_FLAGS = {"-p", "--profile", "-o", "--output", "-t", "--target", "--log-level", "--log-file",
                          "--log-format", "--var", "--json", "--file", "--output-file"}
# Flag names from the Databricks plugin docs. The CLI help was not read, because rule 9 needs approval for it.
AITOOLS_VALUE_FLAGS = DATABRICKS_VALUE_FLAGS | {"--warehouse", "--warehouse-id", "-f"}
WRITE_FILE_FLAGS = {"--log-file", "--file", "--output-file"}
# These flags change what a command does, so each gets its own part of the key.
FORCE_FLAGS = {"--auto-approve", "--force", "--force-lock", "--overwrite"}
# Root flags that take no value. cobra finds a command one level at a time, so a flag of a command is
# unknown, and takes the next word, until cobra reaches that command.
BOOL_FLAGS = {"--debug", "-h", "--help", "--version"}
COMMAND_BOOL_FLAGS = FORCE_FLAGS | {"--full-refresh-all"}
# These commands take arguments in the verb position, so `sync list x` is not a `list` command.
NO_VERB_GROUPS = {"api", "sync", "configure", "psql"}
# Only these commands get a key for the command kind. Each other command gets a key for the exact command.
KIND_CLI = {
    ("bundle", "deploy"), ("bundle", "run"), ("bundle", "validate"),
    ("jobs", "run-now"), ("jobs", "submit"), ("jobs", "repair-run"),
    ("pipelines", "start-update"), ("warehouses", "start"), ("warehouses", "create"),
    ("clusters", "start"), ("clusters", "create"), ("clusters", "edit"),
    ("apps", "create"), ("apps", "deploy"), ("apps", "start"),
}
API_WRITE = {"post", "put", "patch"}
CONFIG_ENV = {"HOME", "XDG_CONFIG_HOME"}
DELETE_VERBS = {"delete", "permanent-delete", "destroy", "rm", "trash"}
READ_ONLY_CLI = {("current-user", "me"), ("fs", "ls"), ("fs", "cat"), ("workspace", "list"),
                 ("workspace", "export"), ("auth", "profiles")}
DBT_RUNNERS = {"uv", "uvx", "poetry", "pipenv", "pdm", "hatch", "python", "python3"}
# A `dbt` token after one of these runner flags is a directory or package name, not the dbt command.
RUNNER_VALUE_FLAGS = {"--directory", "--project", "--with", "--python", "-p", "--package",
                      "--env-file", "--group", "--extra", "-C", "-e", "--env", "--from"}
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
HELP_FLAGS = {"-h", "--help"}
DBT_SAFE = {"deps", "clean", "parse", "ls", "list", "init"}
DBT_SESSION = {"show", "compile", "test"}
DBT_VALUE_FLAGS = {"--profiles-dir", "--project-dir", "--target", "-t", "--log-path",
                   "--target-path", "--log-level", "--profile", "--vars", "--args"}
DBT_FULL_REFRESH = {"--full-refresh", "-f"}
TRIGGER = re.compile(r"\b(databricks|dbt)\b", re.I)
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
DELETE_WORD = re.compile(r"\b(drop|truncate|delete|vacuum)\b", re.I)
# Forms that overwrite data. Each gets its own key, so that an approval of a plain CREATE or INSERT does not cover it.
DESTRUCTIVE_SQL = (
    ("create-or-replace", re.compile(r"\bcreate\s+or\s+replace\b", re.I)),
    ("insert-overwrite", re.compile(r"\binsert\s+overwrite\b", re.I)),
    ("insert-replace", re.compile(r"\binsert\b.*\breplace\s+(where|using)\b", re.I | re.S)),
)
# The parser also reads `$(...)` and backticks in single quotes, after a backslash, and in a comment.
# Then the line can show a command that does not run.
RECORD_SKIP = re.compile(r"'[^']*(\$\(|`)[^']*'|\\\$\(|\\`|(?<!\S)#")
# `env -C`, `env --chdir`, and `sudo -D` change the folder. A short flag group with C or D can be one of them.
CHDIR = re.compile(r"(?<!\S)(--chdir|-[A-Za-z]*[CD])")

CLI_MESSAGE = (
    "This Databricks CLI command runs a job, pipeline, or deploy, or starts "
    "billable compute against a live workspace. It needs user confirmation "
    "each time (CLAUDE.md rule 9: Databricks Command Confirmation)."
)
SQL_MESSAGE = (
    "This SQL can change data or has a side effect. It needs user confirmation "
    "each time (CLAUDE.md rule 9: Databricks Command Confirmation)."
)
FILE_MESSAGE = (
    "This Databricks command reads a local file that the user did not see. It needs user confirmation "
    "each time (CLAUDE.md rule 9: Databricks Command Confirmation)."
)
PSQL_MESSAGE = (
    "This psql command reads SQL from a file or from stdin, and databricks-guard cannot read it. "
    "It needs user confirmation each time (CLAUDE.md rule 9: Databricks Command Confirmation)."
)
AMBIGUOUS_MESSAGE = (
    "databricks-guard cannot find the command words, because a flag can take the next word. "
    "It needs user confirmation each time (CLAUDE.md rule 9: Databricks Command Confirmation)."
)
SQL_UNREAD_MESSAGE = (
    "databricks-guard cannot read the SQL of this query. It needs user confirmation "
    "each time (CLAUDE.md rule 9: Databricks Command Confirmation)."
)
SESSION_REASON = "The user approved each command kind in this line earlier in this session."
READ_ONLY_REASON = "This Databricks command only reads. It does not change data or start billable compute."


def prod_message(matched):
    return ("[BLOCKED] Databricks prod is off limits to Claude (CLAUDE.md rule 9). "
            f"The command targets the PROD profile or the prod host (match: {matched}). "
            "Run it yourself with `!` if you need it.")


def delete_message(matched):
    return ("[BLOCKED] This Databricks command deletes data or resources "
            f"(match: {matched}). CLAUDE.md rule 9 lets only the user run it, with `!`.")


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


def flag_values(args, names):
    """Return the value of each flag in names (`-p X`, `-pX`, `-p=X`, `--profile X`, `--profile=X`)."""
    values, i = [], 0
    while i < len(args):
        arg = args[i]
        if arg in names and i + 1 < len(args):
            values.append(args[i + 1])
            i += 2
            continue
        for name in names:
            if name.startswith("--") and arg.startswith(name + "="):
                values.append(arg[len(name) + 1:])
                break
            # The CLI parsers (cobra/pflag, click) also accept a short flag value as `-pX` and `-p=X`.
            if not name.startswith("--") and arg.startswith(name) and len(arg) > len(name):
                values.append(arg[len(name):].removeprefix("="))
                break
        i += 1
    return values


def flag_value(args, names):
    """Return the value of the last flag in names, else None. The CLI parsers use the last value."""
    values = flag_values(args, names)
    return values[-1] if values else None


def cobra_words(args):
    """Return the command words as cobra finds them. An unknown flag with no `=` takes the next word.

    Return None when such a flag is followed by a flag, because then the hook cannot know if the flag takes it.
    """
    out, i = [], 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            out.extend(args[i + 1:])
            break
        if arg.startswith("-") and len(arg) > 1:
            found = len(out) >= (3 if out[:1] == ["account"] else 2)
            boolean = arg in BOOL_FLAGS or (found and arg in COMMAND_BOOL_FLAGS)
            takes_value = "=" not in arg and not boolean and (arg.startswith("--") or len(arg) == 2)
            if takes_value and i + 1 < len(args) and args[i + 1].startswith("-"):
                return None
            i += 2 if takes_value else 1
            continue
        out.append(arg)
        i += 1
    return out


def is_delete_word(word):
    return word.lower() in DELETE_VERBS or word.lower().startswith("delete-")


def dbt_args(argv):
    """Return the args after `dbt` for a direct or runner call (`uv run dbt ...`), else None."""
    if argv[0] == "dbt":
        return argv[1:]
    if argv[0] not in DBT_RUNNERS:
        return None
    for i in range(1, len(argv)):
        if argv[i].lower() != "dbt":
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


def read_file(path, cwd):
    """Return the text of a file, or None. A relative path needs a known cwd."""
    path = os.path.expanduser(path)
    if cwd is None and not os.path.isabs(path):
        return None
    try:
        with open(os.path.join(cwd or "", path)) as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


def query_sources(args, cwd):
    """Return the SQL of each `--file` and each positional of an aitools query. None marks an unreadable file."""
    return ([read_file(path, cwd) for path in flag_values(args, ("--file", "-f"))]
            + cmdparse.positionals(args, AITOOLS_VALUE_FLAGS)[4:])


def statement_sources(args, cwd):
    """Return each `statement` in each `--json` value of `api post .../sql/statements`. None marks an unread value."""
    sources = []
    for body in flag_values(args, ("--json",)):
        if body.startswith("@"):
            body = read_file(body[1:], cwd)
        try:
            # Keep each duplicate key. A different JSON parser can use a different one.
            pairs = json.loads(body, object_pairs_hook=lambda pairs: pairs)
            statements = [value for key, value in pairs if key == "statement"]
        except (TypeError, ValueError):
            statements = []
        sources.extend([sql if isinstance(sql, str) else None for sql in statements] or [None])
    return sources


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


def sql_from(sources, profile):
    """Return the classify result for the SQL sources of one command. Only one source can allow or get keys."""
    for sql in filter(None, sources):
        result = sql_result(sql, profile)
        if result[0] == "deny":
            return result
    return sql_result(sources[0], profile) if len(sources) == 1 else ("ask", SQL_UNREAD_MESSAGE)


def sql_result(sql, profile):
    """Return the classify result for one SQL text. A write gets one `sql:<profile>:<word>` key for each statement."""
    if sql is None:
        return "ask", SQL_UNREAD_MESSAGE
    # A backslash escape can hide a word in a literal, so search the raw SQL.
    text = sql if "\\" in sql else SQL_NOISE.sub(" ", sql)
    deleted = DELETE_WORD.search(text)
    if deleted:
        return "deny", delete_message(deleted.group(0))
    if is_read_only(sql):
        return "allow", READ_ONLY_REASON
    if "\\" in sql:
        return "ask", SQL_MESSAGE
    keys = set()
    for statement in [part.strip() for part in text.split(";") if part.strip()]:
        if is_read_only(statement):
            continue
        word = ((READ_ONLY_START.match(statement) and WRITE_WORD.search(statement))
                or re.match(r"[\s(]*(\w+)", statement))
        if not word:
            return "ask", SQL_MESSAGE
        form = next((name for name, pattern in DESTRUCTIVE_SQL if pattern.search(statement)), None)
        keys.add(f"sql:{profile}:{form or word.group(1).lower()}")
    return ("session", keys) if keys else ("ask", SQL_MESSAGE)


def psql_result(args, profile, exact_key):
    """Return the classify result for `databricks psql`. Read-only SQL gets the exact key.

    A write gets `psql:<profile>:<instance args>:<word>` keys, so that a warehouse SQL key does not cover it.
    """
    results = [sql_result(sql, profile) for sql in flag_values(args, ("-c", "--command"))]
    deny = next((result for result in results if result[0] == "deny"), None)
    if deny:
        return deny
    # Without `-c`, or with `-f`, psql reads SQL that the hook cannot see.
    if not results or flag_values(args, ("-f", "--file")):
        return "ask", PSQL_MESSAGE
    ask = next((result for result in results if result[0] == "ask"), None)
    before = args[:args.index("--")] if "--" in args else args
    instance = json.dumps(before[before.index("psql") + 1:] if "psql" in before else args)
    keys = {f"psql:{profile}:{instance}:{key.split(':', 2)[2]}"
            for kind, value in results if kind == "session" for key in value}
    return ask or ("session", keys or {exact_key})


def first_use_message(key):
    return (f"First {key} command in this session needs user confirmation (CLAUDE.md rule 9). "
            "Later ones run without a prompt.")


def classify(env, argv, cwd):
    """Return ("deny", reason), ("ask", reason), ("allow", reason) or ("session", keys) for one command, else None."""
    names = [os.path.basename(arg).lower() for arg in runner_args(argv)] if argv[0] in cmdparse.RUNNERS else []
    if "databricks" in names or "dbt" in names:
        args = runner_args(argv)
        if "databricks" in names:
            # Read the profile only after `databricks`: a runner flag such as `watch -p` is not a profile flag.
            runner_profiles = flag_values(args[names.index("databricks") + 1:], ("-p", "--profile"))
            prod = (next((f"profile {p}" for p in runner_profiles if p.lower() == "prod"), None)
                    or ("DATABRICKS_CONFIG_PROFILE=prod" if "databricks_config_profile=prod" in map(str.lower, args)
                        else None))
            if prod:
                return "deny", prod_message(prod)
        return "ask", CLI_MESSAGE
    if argv[0] == "databricks":
        profiles = flag_values(argv[1:], ("-p", "--profile")) or [env.get("DATABRICKS_CONFIG_PROFILE") or "<none>"]
        targets = flag_values(argv[1:], ("-t", "--target")) or [env.get("DATABRICKS_BUNDLE_TARGET") or "<none>"]
        pos = cmdparse.positionals(argv[1:], DATABRICKS_VALUE_FLAGS)
        group, verb, path, *_ = (pos[1:] if pos[:1] == ["account"] else pos) + ["", "", ""]
        verb = verb.lower()
        prod = next((f"profile {p}" for p in profiles if p.lower() == "prod"), None) or next(
            (f"target {t}" for t in targets if t.lower() == "prod" and group == "bundle"), None)
        if prod:
            return "deny", prod_message(prod)
        profile, target = profiles[-1], targets[-1]
        query = pos[:4] == ["experimental", "aitools", "tools", "query"]
        # These flags write a local file. For a query, `--file` is the SQL input.
        writes = any(arg.split("=", 1)[0] in WRITE_FILE_FLAGS - ({"--file"} if query else set()) for arg in argv[1:])
        # A help flag after a flag can be the value of that flag, for example `--json --help`. Then the command runs.
        if not writes and any(arg in HELP_FLAGS and not argv[i].startswith("-") for i, arg in enumerate(argv[1:])):
            return "allow", READ_ONLY_REASON
        endpoint = re.split(r"[?#]", path)[0].rstrip("/")
        words = cobra_words(argv[1:])
        if (any(map(is_delete_word, pos[:3] + (words or [])[:3]))
                or (group == "api" and verb in API_WRITE and re.search(r"delete|destroy", endpoint, re.I))):
            return "deny", delete_message(" ".join(pos))
        # The two readings agree when one is a prefix of the other. A shorter cobra reading is a command group.
        shared = min(4, len(pos), len(words or []))
        if words is None or pos[:shared] != words[:shared]:
            return "ask", AMBIGUOUS_MESSAGE
        force = "".join(sorted({f":{flag[2:]}" for flag in (arg.split("=", 1)[0] for arg in argv[1:])
                                if flag in FORCE_FLAGS or flag.startswith("--full-refresh")}))
        bundle_vars = "".join(f":var:{value}" for value in sorted(flag_values(argv[1:], ("--var",))))
        # The profile is in the exact key too, because DATABRICKS_CONFIG_PROFILE is not in argv.
        key = (f"databricks:{profile}:api {verb} {path}" if group == "api"
               else f"databricks:{profile}:{' '.join(pos[:3])}:{target}{force}{bundle_vars}"
               if (group, verb) in KIND_CLI else f"databricks:exact:{profile}:{json.dumps(argv[1:])}")
        if group == "api" and verb == "post" and endpoint.endswith("/sql/statements"):
            result = sql_from(statement_sources(argv[1:], cwd), profile)
        elif group == "psql":
            result = psql_result(argv[1:], profile, key)
        elif query:
            result = sql_from(query_sources(argv[1:], cwd), profile)
        elif (pos[:4] == ["experimental", "aitools", "tools", "discover-schema"] or pos[:2] == ["genie", "ask"]
                or (group, verb) in READ_ONLY_CLI or pos[:1] in ([], ["version"])
                or (group not in NO_VERB_GROUPS and (verb in ("list", "get") or verb.startswith(("list-", "get-")))
                    and (group, verb) != ("secrets", "get-secret"))):
            result = "allow", READ_ONLY_REASON
        else:
            result = "session", {key}
        if writes and result[0] == "allow":
            result = "session", {key}
        # An exact key does not cover a file, because the file can change after the approval.
        reads_file = (any(arg.startswith("@") or "=@" in arg for arg in argv[1:])
                      or flag_values(argv[1:], ("--file", "-f")))
        if result == ("session", {key}) and key.startswith("databricks:exact:") and reads_file:
            return "ask", FILE_MESSAGE
        return result
    args = dbt_args(argv)
    if args is not None:
        targets = flag_values(args, ("-t", "--target")) or [env.get("DBT_TARGET") or "<none>"]
        if any(t.lower() == "prod" for t in targets):
            return "deny", prod_message("dbt target prod")
        target = targets[-1]
        pos = cmdparse.positionals(args, DBT_VALUE_FLAGS)
        if not pos or HELP_FLAGS & set(args) or pos[0] in DBT_SAFE:
            return None
        profiles_dir = flag_value(args, ("--profiles-dir",)) or env.get("DBT_PROFILES_DIR") or "<none>"
        kind = "" if pos[0] in DBT_SESSION else f"{pos[0]}:"
        if pos[0] == "run-operation":
            kind = f"run-operation {(pos[1:2] or ['<none>'])[0]}:"
        refresh = ":full-refresh" if DBT_FULL_REFRESH & set(args) else ""
        inline = [sql_result(sql, "<none>") for sql in flag_values(args, ("--inline",))] if pos[0] == "show" else []
        if inline:
            stop = next((r for r in inline if r[0] == "deny"), None) or next((r for r in inline if r[0] == "ask"), None)
            if stop:
                return stop
            sql_words = set().union(*({key.split(":", 2)[2] for key in value} if result == "session" else {"read-only"}
                                      for result, value in inline))
            return "session", {f"dbt:show-inline:{target}:{profiles_dir}:{word}{refresh}" for word in sql_words}
        return "session", {f"dbt:{kind}{target}:{profiles_dir}{refresh}"}
    return None


def line_cwd(command, commands, cwd):
    """Return cwd, or None when the line changes the folder. A relative path is then not known."""
    changes = CHDIR.search(command) or any(argv[0] in ("cd", "pushd", "popd") for _, argv, _ in commands)
    return None if changes else cwd


def record(data):
    command = data["tool_input"]["command"]
    if RECORD_SKIP.search(command):
        return
    commands = cmdparse.simple_commands(command)
    cwd = line_cwd(command, commands, data.get("cwd") or os.getcwd())
    results = [classify(env, argv, cwd) for env, argv, _ in commands]
    approvals.add(data, set().union(*(value for kind, value in filter(None, results) if kind == "session")))


def check(data, command, cwd):
    """Print the decision for a command line, or print nothing."""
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
    cwd = line_cwd(command, commands, cwd)
    ask_reason, allow_reason, all_safe = None, None, True
    for env, argv, _ in commands:
        result = classify(env, argv, cwd)
        # These env names can change the workspace, the target, or the config file. The key has DBT_PROFILES_DIR.
        # A write redirect can overwrite a local file.
        unsafe_env = any(name.startswith(("DATABRICKS_", "DBT_", "BUNDLE_VAR_")) and name != "DBT_PROFILES_DIR"
                         or name in CONFIG_ENV for name in env)
        all_safe = all_safe and (
            (result is not None and not unsafe_env and readonly._without_redirects(argv[1:]) is not None)
            or readonly.is_read_only(env, argv))
        if result is None:
            continue
        kind, value = result
        if kind == "deny":
            deny(value)
        if kind == "session":
            allow_reason = SESSION_REASON
            new = sorted(value - approved)
            if new:
                ask_reason = ask_reason or first_use_message(new[0])
        elif kind == "allow":
            allow_reason = allow_reason or value
        else:
            ask_reason = ask_reason or value
    if ask_reason:
        decide("ask", ask_reason)
    # An allow skips the prompt for the full line, so each other command must only read.
    if allow_reason and all_safe and readonly.line_context_ok(command):
        decide("allow", allow_reason)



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

    try:
        check(data, command, cwd)
    except Exception as exc:
        # `decide` exits with SystemExit, which is not an Exception, so a decision is not caught here.
        if TRIGGER.search(command):
            decide("ask", f"databricks-guard hit an internal error on this command ({type(exc).__name__}). "
                          "It needs user confirmation.")


if __name__ == "__main__":
    main()
