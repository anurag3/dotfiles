"""Shared read-only classifier for the PreToolUse Bash guards.

A simple command is read-only when all of these conditions are true:
  - argv[0] is in READ_ONLY_COMMANDS.
  - The command has no flag that writes a file or runs a program, for example
    `sort -o`, `find -delete`, `rg --pre`, or `git -c`.
  - A `git` subcommand is in GIT_READ_ONLY.
  - A `uniq` command has one input file or less. A second file is an output file.
  - Each output redirect goes to `/dev/null`. `>&` with a digit copies a file
    descriptor, so it is read-only.
  - No argument is a sensitive path, for example `~/.ssh` or `.env`.
  - Each env prefix is in SAFE_ENV.
  - The command name has no `/`. A path can point to a different program.
  - Each wrapper is in SAFE_WRAPPERS.

A line is read-only when `parsable` is True, each simple command is read-only,
and no standalone assignment sets a name that DANGEROUS_ENV matches.

The sensitive path check does not stop all secret reads. A glob, an env
variable, or a recursive `grep` can read a secret file with no match.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import cmdparse  # noqa: E402

READ_ONLY_COMMANDS = {
    "cat", "head", "tail", "grep", "egrep", "fgrep", "rg", "ls", "tree", "pwd", "cd", "echo",
    "printf", "true", "wc", "cut", "tr", "column", "jq", "diff", "stat", "file", "which",
    "basename", "dirname", "realpath", "date", "sort", "uniq", "find", "git",
}
GIT_READ_ONLY = {
    "status", "diff", "log", "show", "blame", "grep", "ls-files", "ls-tree", "rev-parse",
    "describe", "shortlog", "merge-base", "cat-file",
}
# (short flag letters, long flags) that write a file or run a program.
WRITE_FLAGS = {
    "sort": ("o", ("--output", "--compress-program")),
    "rg": ("", ("--pre", "--hostname-bin")),
    "tree": ("oR", ()),
    "date": ("s", ("--set",)),
    "file": ("C", ("--compile",)),
    "git": ("O", ("--output", "--ext-diff", "--open-files-in-pager")),
    "printf": ("v", ()),
}
FIND_WRITES = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"}
UNIQ_VALUE_FLAGS = {"-f", "-s", "-w", "--skip-fields", "--skip-chars", "--check-chars"}
OUTPUT_REDIRECTS = {">", ">>", ">|", "&>", "&>>"}
INPUT_REDIRECTS = {"<", "<<<"}
SENSITIVE = re.compile(
    r"\.ssh|\.aws|\.databrickscfg|\.netrc|credentials|\.config/gh|\.kube|\.docker/config|\.npmrc|\.pypirc"
    r"|\.gnupg|(^|[/=])\.env($|[/.])|\.(pem|key)$"
)
SAFE_ENV = {"LANG", "LC_ALL", "LC_CTYPE", "TZ", "NO_COLOR", "TERM", "COLUMNS"}
# zsh ties lowercase `path` and `cdpath` to PATH and CDPATH, so the match ignores case.
DANGEROUS_ENV = re.compile(
    r"PATH|HOME|IFS|ENV|BASH_ENV|ZDOTDIR|CDPATH|PAGER|EDITOR|VISUAL|PS4|PROMPT_COMMAND|RIPGREP_CONFIG_PATH"
    r"|(LD|DYLD|GIT|DATABRICKS|XDG)_.*|.*_PAGER|DBT_(?!PROFILES_DIR$).*",
    re.I,
)
SAFE_WRAPPERS = {"command", "builtin", "nice"}
# Shell syntax that cmdparse does not model. The parsed argv can then differ from what the shell runs.
UNPARSABLE = re.compile(r"\$'|\$\"|\$\{|<\(|>\(|(?<!<)<<(?!<)|\\\n|(^|[\s;&|(])#")


def _without_redirects(args):
    """Return args without redirect operators and targets, or None for a write redirect."""
    out, i = [], 0
    while i < len(args):
        tok, target = args[i], args[i + 1] if i + 1 < len(args) else ""
        # `<(` and `>(` are process substitution operators. The unknown operator check rejects them.
        if not tok or not set(tok) <= set("<>&|("):
            out.append(tok)
            i += 1
            continue
        if tok in OUTPUT_REDIRECTS and target != "/dev/null" or tok == ">&" and not target.isdigit():
            return None
        if tok not in OUTPUT_REDIRECTS | INPUT_REDIRECTS | {">&"}:
            return None
        # `2>/dev/null` parses as `2`, `>`, `/dev/null`. The `2` is not an argument.
        if out and out[-1].isdigit():
            out.pop()
        i += 2
    return out


def _has_write_flag(name, args):
    short, longs = WRITE_FLAGS.get(name, ("", ()))
    for arg in args:
        flag = arg.split("=", 1)[0]
        # GNU getopt and git accept a long flag abbreviation, for example `--out` for `--output`.
        if flag.startswith("--") and len(flag) > 2 and any(f.startswith(flag) for f in longs):
            return True
        if re.match(r"-[^-]", arg) and any(c in arg[1:] for c in short):
            return True
    return False


def is_read_only(env, argv) -> bool:
    """Return True when one simple command from `cmdparse.simple_commands` only reads."""
    if not argv or argv[0] not in READ_ONLY_COMMANDS:
        return False
    if not set(env) <= SAFE_ENV:
        return False
    if any(SENSITIVE.search(arg) for arg in argv[1:]):
        return False
    args = _without_redirects(argv[1:])
    if args is None:
        return False
    name = argv[0]
    if name == "git":
        _, sub, rest = cmdparse.split_git(args)
        if sub not in GIT_READ_ONLY:
            return False
        global_opts = args[:len(args) - len(rest) - 1]
        if any(opt == "-c" or opt.startswith("--config-env") for opt in global_opts):
            return False
        args = rest
    if name == "find" and FIND_WRITES & set(args):
        return False
    if name == "uniq" and len(cmdparse.positionals(args, UNIQ_VALUE_FLAGS)) > 1:
        return False
    return not _has_write_flag(name, args)


def parsable(command) -> bool:
    """Return False when the command text has shell syntax that cmdparse does not model."""
    return not UNPARSABLE.search(command)


def line_context_ok(command) -> bool:
    """Return True when the line parses and has no unsafe wrapper, dangerous assignment, or command path."""
    if not parsable(command):
        return False
    wrappers, assigns, names = [], {}, []
    try:
        cmdparse.simple_commands(command, wrappers=wrappers, assigns=assigns, names=names)
    except ValueError:
        return False
    return (set(wrappers) <= SAFE_WRAPPERS
            and not any(DANGEROUS_ENV.fullmatch(name) for name in assigns)
            and not any("/" in name for name in names))


def line_is_read_only(command) -> bool:
    """Return True when the line has one or more simple commands and each only reads."""
    if not line_context_ok(command):
        return False
    commands = cmdparse.simple_commands(command)
    return bool(commands) and all(is_read_only(env, argv) for env, argv, _ in commands)
