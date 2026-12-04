"""Session store for approvals that the user gave in a Claude Code permission prompt.

A PreToolUse hook cannot see the answer of the user. A PostToolUse hook runs
only after the user approves a command, so it records the approval here. The
store has one file for each session: `<tempdir>/claude-approvals/<session_id>`.
The file has one key on each line, for example `git:push` or `dbt:dev`.

A session_id that is not a safe file name gives an empty set, and add records
nothing.
"""
import os
import re
import tempfile


def _path(data):
    sid = data.get("session_id")
    if isinstance(sid, str) and re.fullmatch(r"[A-Za-z0-9_-]+", sid):
        return os.path.join(tempfile.gettempdir(), "claude-approvals", sid)
    return None


def approved(data):
    """Return the set of keys that the user approved in the session of the hook input."""
    path = _path(data)
    if path is None:
        return set()
    try:
        with open(path) as f:
            return set(f.read().splitlines())
    except OSError:
        return set()


def add(data, keys):
    """Record keys for the session of the hook input."""
    path = _path(data)
    # A newline in a key, for example in a profile name, could write a second key.
    new = {k for k in keys if "\n" not in k} - approved(data)
    if path is None or not new:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write("".join(k + "\n" for k in sorted(new)))
