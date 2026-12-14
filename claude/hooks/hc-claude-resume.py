#!/usr/bin/env python3
"""SessionStart/SessionEnd hook: records the Claude session id per herdr-core terminal.
After a reboot, the shell in a restored terminal reads the file and runs `claude --resume`.
The file holds the session id, then the working folder.
A deliberate quit deletes the file. Any other end keeps it, so a reboot kill does not erase it.
"""
import json
import os
import re
import subprocess
import sys

DELETE_REASONS = ("prompt_input_exit", "logout")
SESSION_ID = re.compile(r"[0-9A-Fa-f-]+")
MAX_STEPS = 30


def ancestor_commands():
    """Return ancestor command lines, nearest first, or None when ps fails."""
    test = os.environ.get("HC_CLAUDE_RESUME_ANCESTORS")
    if test is not None:
        return json.loads(test)
    cmds, pid = [], os.getppid()
    try:
        for _ in range(MAX_STEPS):
            if pid <= 1:
                break
            out = subprocess.run(["ps", "-o", "ppid=,command=", "-p", str(pid)],
                                 capture_output=True, text=True, timeout=3).stdout.split(None, 1)
            cmds.append(out[1].strip())
            pid = int(out[0])
    except Exception:
        return None
    return cmds


def is_interactive_session():
    """False for `claude -p` and for a claude nested inside another claude."""
    cmds = ancestor_commands()
    if cmds is None:
        return True
    claudes = [c.split() for c in cmds if c.split() and os.path.basename(c.split()[0]) == "claude"]
    return len(claudes) <= 1 and not (claudes and {"-p", "--print"} & set(claudes[0]))


def main():
    data = json.load(sys.stdin)
    terminal = os.environ.get("HC_TERMINAL_ID", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", terminal) or data.get("agent_id"):
        return
    state_dir = os.environ.get("HC_CLAUDE_RESUME_DIR") or os.path.expanduser("~/.local/state/hc-claude-resume")
    path = os.path.join(state_dir, terminal)
    event = data.get("hook_event_name")
    session_id = str(data.get("session_id") or "")
    if event == "SessionStart" and SESSION_ID.fullmatch(session_id) and is_interactive_session():
        os.makedirs(state_dir, exist_ok=True)
        tmp = f"{path}.tmp{os.getpid()}"
        with open(tmp, "w") as f:
            f.write(f"{session_id}\n{data.get('cwd') or ''}\n")
        os.replace(tmp, path)
    elif event == "SessionEnd" and data.get("reason") in DELETE_REASONS:
        try:
            with open(path) as f:
                recorded = f.readline().strip()
            if recorded == session_id:
                os.remove(path)
        except FileNotFoundError:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"hc-claude-resume: {exc}", file=sys.stderr)
    sys.exit(0)
