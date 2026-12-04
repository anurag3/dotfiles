#!/usr/bin/env python3
"""SessionStart hook: links the main checkout's .docs and CLAUDE.local.md into a linked worktree.
The git post-checkout hook does not run for worktrees that Claude Code creates.
Claude loads CLAUDE.local.md before this hook runs, so the hook also prints the file as context.
"""
import json
import os
import subprocess
import sys

NOTES = (".docs", "CLAUDE.local.md")


def git(cwd, *args):
    res = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=3)
    return res.stdout if res.returncode == 0 else None


def main():
    cwd = json.load(sys.stdin).get("cwd") or os.getcwd()
    top = (git(cwd, "rev-parse", "--show-toplevel") or "").strip()
    listing = git(cwd, "worktree", "list", "--porcelain") or ""
    main_dir = listing.split("\n", 1)[0].removeprefix("worktree ").strip()
    if not top or not main_dir or os.path.realpath(main_dir) == os.path.realpath(top):
        return
    linked_local = False
    for name in NOTES:
        src, dst = os.path.join(main_dir, name), os.path.join(top, name)
        if os.path.exists(src) and not os.path.lexists(dst):
            os.symlink(src, dst)
            linked_local = linked_local or name == "CLAUDE.local.md"
    if linked_local:
        with open(os.path.join(top, "CLAUDE.local.md")) as f:
            content = f.read()
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "Contents of CLAUDE.local.md:\n" + content}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
