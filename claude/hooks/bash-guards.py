#!/usr/bin/env python3
"""Bash hook dispatcher: runs the four Bash guards in one Python process.

A separate hook process for each guard costs 35-50 ms at each start. This
dispatcher reads the hook input one time. It runs each guard script with
runpy, in a fresh globals dict, and collects the decisions.

PreToolUse mode combines the decisions with the precedence that Claude Code
uses across separate hooks: deny, then ask, then allow. A guard that prints
nothing does not vote. An exit code of 2 is a deny, with stderr as the reason.
An exception, a different exit code, or output that is not a decision is an
ask. The reasons of the winning decision are joined with " | ".

With --record, the dispatcher runs the PostToolUse recorders of
git-safety-guard and databricks-guard, and prints nothing.

Each guard script stays unchanged and can run as a separate hook. The
dispatcher loads the guards only from its own folder. An environment variable
cannot change that folder, so a repo setting cannot replace the guards.
"""
import contextlib
import io
import json
import os
import runpy
import sys

GUARDS = ["databricks-guard.py", "git-convention-guard.py", "git-safety-guard.py", "bash-guard.py"]
RECORDERS = ["git-safety-guard.py", "databricks-guard.py"]
PRECEDENCE = ["deny", "ask", "allow"]


def run_guard(path, args, text):
    """Run one guard script. Return (exit code, stdout, stderr, exception or None)."""
    out, err = io.StringIO(), io.StringIO()
    saved_argv, saved_stdin = sys.argv, sys.stdin
    sys.argv, sys.stdin = [path, *args], io.StringIO(text)
    code, error = 0, None
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            runpy.run_path(path, run_name="__main__")
    except SystemExit as exit_:
        code = exit_.code if isinstance(exit_.code, int) else (0 if exit_.code is None else 1)
    except Exception as exc:
        error = exc
    finally:
        sys.argv, sys.stdin = saved_argv, saved_stdin
    return code, out.getvalue(), err.getvalue(), error


def vote(name, code, out, err, error):
    """Return (decision, reason) for one guard result, or None when the guard does not vote."""
    if error is not None:
        return "ask", f"{name} hit an internal error ({type(error).__name__}). It needs user confirmation."
    if code == 2:
        return "deny", err.strip() or f"{name} exited with code 2."
    if code != 0:
        return "ask", f"{name} exited with code {code}. It needs user confirmation."
    if not out.strip():
        return None
    try:
        result = json.loads(out)["hookSpecificOutput"]
        if result["permissionDecision"] in PRECEDENCE:
            return result["permissionDecision"], str(result.get("permissionDecisionReason", ""))
    except (ValueError, TypeError, KeyError):
        pass
    return "ask", f"{name} printed output that is not a permission decision. It needs user confirmation."


def emit(decision, reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason}}))


def main(record):
    text = sys.stdin.read()
    folder = os.path.dirname(os.path.realpath(__file__))
    if record:
        for name in RECORDERS:
            run_guard(os.path.join(folder, name), ["--record"], text)
        return
    votes = [vote(name, *run_guard(os.path.join(folder, name), [], text)) for name in GUARDS]
    votes = [v for v in votes if v]
    if not votes:
        return
    winner = min((decision for decision, _ in votes), key=PRECEDENCE.index)
    emit(winner, " | ".join(reason for decision, reason in votes if decision == winner))


if __name__ == "__main__":
    record = "--record" in sys.argv[1:]
    # run_guard catches only Exception, so an error such as KeyboardInterrupt stops all guards. Ask, not allow.
    try:
        main(record)
    except BaseException as error:
        if not record:
            emit("ask", f"bash-guards.py hit an internal error ({type(error).__name__}). It needs user confirmation.")
