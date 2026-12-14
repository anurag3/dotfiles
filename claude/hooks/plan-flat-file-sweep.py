#!/usr/bin/env python3
"""Stop hook: finds flat plan files (~/.claude/plans/<slug>.md) and blocks the stop
so Claude moves each one to the nested path from CLAUDE.md rule 6.
The hook deletes a flat file itself when a nested plan has identical content.
Plan mode writes the flat files, and plan-file-location-guard.py allows them.
"""
import filecmp
import glob
import json
import os
import sys
import time

def main():
    try:
        data = json.load(sys.stdin)
        # Stop once after one nudge. Prevents a loop if Claude cannot move a file.
        if data.get("stop_hook_active"):
            return
        if data.get("permission_mode") == "plan":
            return

        plans = os.path.join(os.path.expanduser("~"), ".claude", "plans")
        # Plan mode writes the flat file during the session, so a recent file can be the live plan.
        flat = sorted(p for p in glob.glob(os.path.join(plans, "*.md"))
                      if time.time() - os.path.getmtime(p) > 1800)
        nested = [n for n in glob.glob(os.path.join(plans, "*", "*", "*_plan.md"))
                  if os.path.isfile(n) and not os.path.islink(n)]
        remaining, deleted = [], []
        for p in flat:
            try:
                if not os.path.islink(p) and any(filecmp.cmp(p, n, shallow=False) for n in nested):
                    os.remove(p)
                    deleted.append(os.path.basename(p))
                    continue
            except OSError:
                pass
            remaining.append(p)
        flat = remaining
        note = f"Deleted duplicate flat plan: {', '.join(deleted)}" if deleted else ""
        if not flat:
            if note:
                print(json.dumps({"systemMessage": note}))
            return

        names = ", ".join(os.path.basename(p) for p in flat)
        reason = (note + ". " if note else "") + (
            f"Flat plan files found in ~/.claude/plans/: {names}. "
            "For each file: 1. Find its repo and a 2-5 word kebab-case description from its content. "
            "2. mkdir -p ~/.claude/plans/<repo>/<YYYY-MM-DD>-<description>/ and mv the file to "
            "<description>_plan.md there. Use the file's modification date for the date."
        )
        print(json.dumps({"decision": "block", "reason": reason}))
    except Exception:
        return

if __name__ == "__main__":
    main()
