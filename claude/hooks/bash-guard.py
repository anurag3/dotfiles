#!/usr/bin/env python3
"""PreToolUse guard for Bash: denies risky commands and allows read-only lines.

Deny tier. The user runs these commands with `!`:
  - `rm` with a recursive or force flag when a target is not strictly inside a
    temp root (`/private/tmp/`, `/private/var/folders/`, or the Python temp
    folder). A target that the hook cannot resolve is not inside a temp root.
    A target with `{`, or with a glob in the first part below a temp root, is
    not inside a temp root.
  - `find -delete`.
  - A command through `sudo` or `doas`.
  - `diskutil` with a verb other than `list` or `info`.
  - `dd` with an `of=` argument.
  - `mkfs`, `newfs`, `mkfs.*`, and `newfs_*`.
  - `chmod`, `chown`, or `chgrp` with `-R`.
  - A line with a trigger word (`rm`, `sudo`, `dd`, ...) and shell syntax that
    can hide a command name: syntax that `readonly.parsable` rejects, or a
    command name with `$` or a backtick. The syntax check does not read
    quoted text, `#` comments, or the body of a quoted heredoc (`<<'EOF'`)
    that goes to a data sink (`cat`, `tee`, `git`, `gh`, or a read-only
    command). For example, a file that `cat > f <<'EOF'` writes is data.
  A runner (`xargs`, `find -exec`) gives no known `rm` targets, so `rm -r` or
  `rm -f` through a runner is a deny. The hook also checks a `sh -c` script
  that a runner runs.

Allow tier: each simple command in the line is read-only (`readonly.py`).

For other commands, the hook prints nothing and auto mode decides.

Variables: the hook resolves `$VAR` and `${VAR}` from standalone assignments
in the line, for example `S=/tmp/x; rm -rf "$S"`, and `$TMPDIR` from the
environment. A value of `$(mktemp)` or `$(mktemp -d)` is a temp path.
  - A prefix assignment (`S=x rm "$S"`) does not count, because the shell
    expands `$S` before it sets the prefix value.
  - A name is unknown when the line gives it two values, a value with a space,
    `NAME+=`, `NAME[...]=`, `NAME=(...)`, `for NAME`, or `select NAME`.
  - All names are unknown when the line has `declare`, `read`, `unset`,
    `eval`, `mapfile`, `getopts`, `printf -v`, or a similar command.

Folder: the hook resolves a relative target against `cwd`. It trusts a `cd`
or `pushd` only when it is the first command, `&&` follows it, and the folder
exists. After each other `cd`, `pushd`, or `popd`, the folder is unknown.

The hook removes each backslash-newline pair before all checks, as the shell
does.

Fail policy: on bad input, print nothing. On a parse error, deny when the
command contains a trigger word, else print nothing. On an internal error,
ask when the command contains a trigger word, else print nothing.
"""
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import cmdparse  # noqa: E402
import readonly  # noqa: E402

TEMP_ROOTS = {os.path.realpath(p) for p in ("/private/tmp", "/private/var/folders", tempfile.gettempdir())}
FIND_EXEC_FLAGS = {"-exec", "-execdir", "-ok", "-okdir"}
# A trigger word between two `/` is a folder in a path, not a command.
# Known gap: `$(basename /bin/rm/)` has the same shape and is not caught, like `r""m`.
TRIGGER = re.compile(
    r"(?<!/)\b(rm|sudo|doas|diskutil|dd|mkfs|newfs|chmod|chown|chgrp)\b"
    r"|\b(rm|sudo|doas|diskutil|dd|mkfs|newfs|chmod|chown|chgrp)\b(?!/)|-delete\b", re.I)
VARIABLE = re.compile(r"\$(\w+)|\$\{(\w+)\}")
GLOB = re.compile(r"[*?\[]")
# Commands that can set a variable without a `NAME=value` word.
SETS_VARIABLES = re.compile(
    r"\b(declare|typeset|local|readonly|read|unset|eval|source|mapfile|readarray|getopts|vared|zparseopts"
    r"|printf\s.*-v|print\s.*-v)\b|(^|[;&|(\n])\s*\.\s")
# Words that set one variable in a form that the hook does not read: `for S`, `select S`, `S+=`, `S[0]=`, `S=(`.
NAME_WRITERS = re.compile(r"\b(?:for|select)\s+(\w+)|\b(\w+)(?:\[[^\]]*\]\+?=|\+=|=\()")
MKTEMP = re.compile(r"\$\(\s*mktemp(\s+-[dqu]+|\s+-t\s+[\w.-]+)*\s*\)")
# A path that stands for the new item that `$(mktemp)` makes in the temp folder.
MKTEMP_PATH = "/private/tmp/mktemp-result"
DATA_SINKS = (readonly.READ_ONLY_COMMANDS | {"cat", "tee", "git", "gh"}) - cmdparse.RUNNERS
TRUSTED_CD = re.compile(r"\s*(cd|pushd)\s[^;&|\n()`$]*&&")


def decide(decision, reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason}}))
    sys.exit(0)


def deny(match):
    decide("deny", f"[BLOCKED] bash-guard matched {match}. Ask the user to run it with `!`.")


def has_flag(args, letters, longs):
    """Return True when an option before `--` has one of the short letters or is a (prefix of a) long flag."""
    for arg in args:
        if arg == "--":
            return False
        if arg.startswith("--") and len(arg) > 2 and any(f.startswith(arg) for f in longs):
            return True
        if re.fullmatch(r"-[a-zA-Z]+", arg) and set(arg[1:]) & set(letters):
            return True
    return False


def variables(command):
    """Return the known values of the variables in the line, such as `S=x;`, `export S=x`, and `$TMPDIR`."""
    if SETS_VARIABLES.search(command):
        return {}
    # `mktemp` uses $TMPDIR, so a line that sets TMPDIR gets no temp path.
    if not re.search(r"\bTMPDIR\+?=", command):
        command = MKTEMP.sub(MKTEMP_PATH, command)
    found = {}
    for tokens, _ in cmdparse.segments(command):
        env, argv = cmdparse.strip_prefix(tokens)
        if argv[:1] == ["export"]:
            env = dict(a.split("=", 1) for a in argv[1:] if re.match(r"\w+=", a))
        elif argv:
            continue
        for name, value in env.items():
            # The hook does not know the order of uses and assignments, so a second value makes the name unknown.
            found[name] = value if found.get(name, value) == value and not re.search(r"\s", value) else "$"
    if "TMPDIR" not in found and "TMPDIR" in os.environ:
        found["TMPDIR"] = os.environ["TMPDIR"]
    for loop_name, name in NAME_WRITERS.findall(command):
        found[loop_name or name] = "$"
    return found


def resolve(path, cwd, values):
    """Return the real absolute path, or None when the path has an unknown part."""
    path = os.path.expanduser(VARIABLE.sub(lambda m: values.get(m.group(1) or m.group(2), m.group(0)), path))
    # A glob can match a symlink, and `..` after a symlink can go out of the temp root.
    # The real mktemp folder is not MKTEMP_PATH, so `..` after it goes to an unknown folder.
    if (re.search(r"[$`{]", path) or path.startswith("~")
            or (GLOB.search(path) or MKTEMP_PATH in path) and ".." in path):
        return None
    if not os.path.isabs(path):
        if cwd is None:
            return None
        path = os.path.join(cwd, path)
    return os.path.realpath(path)


def rm_targets(args):
    """Return the rm operands without options and redirects."""
    out, i, ended = [], 0, False
    while i < len(args):
        arg = args[i]
        if arg and set(arg) <= set("<>&|"):
            # `2>/dev/null` parses as `2`, `>`, `/dev/null`. The `2` is not a target.
            if out and out[-1].isdigit():
                out.pop()
            i += 2
            continue
        if arg == "--" and not ended:
            ended = True
        elif ended or not arg.startswith("-") or arg == "-":
            out.append(arg)
        i += 1
    return out


def in_temp(path):
    """Return True when the path is strictly inside each temp root that holds it, with no glob in the first part below it."""
    roots = [root for root in TEMP_ROOTS if path is not None and path.startswith(root + os.sep)]
    return (bool(roots) and path not in TEMP_ROOTS
            and not any(GLOB.search(path[len(root) + 1:].split(os.sep)[0]) for root in roots))


def runner_command(argv):
    """Return the command that a runner runs, when it is a shell or has a deny rule, else None."""
    start = 1
    # A find path can have a trigger name. Only the command after an exec action runs.
    if argv[0] == "find":
        start = next((i + 1 for i, arg in enumerate(argv) if arg in FIND_EXEC_FLAGS), len(argv))
    for i in range(start, len(argv)):
        name = os.path.basename(argv[i]).lower()
        if TRIGGER.fullmatch(name) or name.startswith(("mkfs.", "newfs_")) or name in cmdparse.SHELLS:
            return [name] + argv[i + 1:]
    return None


def check(argv, cwd, values, runner, trigger):
    """Deny when one simple command matches a deny rule."""
    name, args = argv[0], argv[1:]
    if name in ("sudo", "doas"):
        deny(name)
    if name == "rm" and has_flag(args, "rRf", ("--recursive", "--force")):
        if runner:
            deny("rm -r or rm -f through a runner")
        outside = [t for t in rm_targets(args) if not in_temp(resolve(t, cwd, values))]
        if outside:
            deny(f"rm -r or rm -f outside the temp folders ({outside[0]})")
    if name == "find" and "-delete" in args:
        deny("find -delete")
    if name == "diskutil" and cmdparse.positionals(args, set())[:1] not in ([], ["list"], ["info"]):
        deny("a diskutil write")
    if name == "dd" and any(a.startswith("of=") for a in args):
        deny("dd of=")
    if name in ("mkfs", "newfs") or name.startswith(("mkfs.", "newfs_")):
        deny(name)
    if name in ("chmod", "chown", "chgrp") and has_flag(args, "R", ("--recursive",)):
        deny(f"{name} -R")
    inner = runner_command(argv) if name in cmdparse.RUNNERS else None
    if inner and inner[0] in cmdparse.SHELLS:
        check_line(cmdparse.shell_script(inner) or "", None, {}, True, trigger)
    elif inner:
        check(inner, None, {}, True, trigger)


def without_data_heredocs(command):
    """Remove the body of each quoted heredoc that goes to a data sink, such as `cat > f` or `git commit -F -`."""
    command = cmdparse.CAT_HEREDOC.sub(lambda m: "" if m.group(1) else m.group(0), command)
    sink_bodies, other_bodies = set(), set()
    for tokens, stdin in cmdparse.segments(command):
        if stdin is not None:
            sink = (cmdparse.strip_prefix(tokens)[1] or [""])[0] in DATA_SINKS
            (sink_bodies if sink else other_bodies).add(stdin)
    # Two heredocs can have the same body. A body that segments() does not give for a data sink stays.
    data_bodies = sink_bodies - other_bodies

    def strip(m):
        # A pipe on the marker line can send the body to a shell.
        if not m.group(1) or (m.group(4) or "") not in data_bodies or "|" in m.group(3):
            return m.group(0)
        return m.group(3)
    return cmdparse.HEREDOC.sub(strip, command)


def outside_quotes(text):
    """Return the text without quoted content and `#` comments. Each quoted span keeps its quote marks."""
    out, i, quote = [], 0, None
    while i < len(text):
        char = text[i]
        if quote:
            if char == quote:
                out.append(char)
                quote = None
            elif char == "\\" and quote == '"':
                i += 1
        elif char in "'\"":
            out.append(char)
            quote = char
        elif char == "\\":
            out.append(text[i:i + 2])
            i += 1
        elif char == "#" and (i == 0 or text[i - 1] in " \t\n;&|("):
            end = text.find("\n", i)
            i = len(text) if end == -1 else end
            continue
        else:
            out.append(char)
        i += 1
    return "".join(out)


def check_line(command, cwd, values, runner, trigger):
    """Deny when a simple command in the line matches a deny rule. Raise ValueError on a parse error."""
    wrappers, names = [], []
    parsed = cmdparse.simple_commands(command, wrappers=wrappers, names=names)
    if {"sudo", "doas"} & set(wrappers):
        deny("sudo or doas")
    hidden_name = any(re.search(r"[$`]", name) for name in names)
    if trigger and (hidden_name or not readonly.parsable(outside_quotes(without_data_heredocs(command)))):
        deny("a trigger word with shell syntax that can hide the command name")
    for i, (_, argv, _) in enumerate(parsed):
        if argv[0] in ("cd", "pushd", "popd"):
            target = cmdparse.positionals(argv[1:], set())[:1] or ["~"]
            cwd = resolve(target[0], cwd, values) if i == 0 and TRUSTED_CD.match(command) else None
            if cwd and not os.path.isdir(cwd):
                cwd = None
        check(argv, cwd, values, runner, trigger)


def guard(command, text, cwd, trigger):
    """Print the decision for the command, or print nothing. text is the command without backslash-newline pairs."""
    try:
        check_line(text, cwd, variables(text), False, trigger)
    except ValueError:
        if trigger:
            deny("a trigger word in a command that the hook cannot parse")
        return
    if readonly.line_is_read_only(command):
        decide("allow", "Each command in this line only reads.")


def main():
    try:
        data = json.load(sys.stdin)
        command = data["tool_input"]["command"]
        if not isinstance(command, str):
            raise TypeError("command is not a string")
    except Exception:
        return
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else None
    # The shell removes each backslash-newline pair, also in double quotes, so `r\<newline>m` runs `rm`.
    text = command.replace("\\\n", "")
    trigger = bool(TRIGGER.search(text))
    # decide() exits with SystemExit, which is not an Exception, so a decision is not caught here.
    try:
        guard(command, text, cwd, trigger)
    except Exception as error:
        if trigger:
            decide("ask", f"bash-guard hit an internal error on this command ({type(error).__name__}). "
                          "It needs user confirmation.")


if __name__ == "__main__":
    main()
