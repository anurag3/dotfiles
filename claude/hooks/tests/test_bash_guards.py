import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parent.parent
DISPATCHER = HOOKS / "bash-guards.py"
REPO = str(Path(__file__).resolve().parents[3])
ENV = dict(os.environ, TMPDIR=tempfile.gettempdir())
GUARD_NAMES = ["databricks-guard.py", "git-convention-guard.py", "git-safety-guard.py", "bash-guard.py"]


def payload(command, session_id=None):
    data = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": REPO}
    if session_id:
        data["session_id"] = session_id
    return json.dumps(data)


def run(script, command, *args, env=ENV, session_id=None):
    """Return the completed process of a hook script on the input for command."""
    return subprocess.run([sys.executable, str(script), *args], input=payload(command, session_id),
                          capture_output=True, text=True, env=env)


def decision(proc):
    """Return (decision, reason), or (None, None) when the hook prints nothing."""
    if not proc.stdout.strip():
        return None, None
    result = json.loads(proc.stdout)["hookSpecificOutput"]
    return result["permissionDecision"], result["permissionDecisionReason"]


class RealGuardsTest(unittest.TestCase):
    def check(self, command):
        proc = run(DISPATCHER, command)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return decision(proc)

    def test_git_status_matches_bash_guard(self):
        result = self.check("git status")
        self.assertEqual(result[0], "allow")
        self.assertEqual(result, decision(run(HOOKS / "bash-guard.py", "git status")))

    def test_force_push_denied(self):
        result, reason = self.check("git push --force origin main")
        self.assertEqual(result, "deny")
        self.assertIn("discards work or rewrites history", reason)

    def test_bad_commit_message_denied(self):
        result, reason = self.check('git commit -m "Fixed the thing"')
        self.assertEqual(result, "deny")
        self.assertIn("rule 12", reason)

    def test_rm_rf_root_denied(self):
        result, reason = self.check("rm -rf /")
        self.assertEqual(result, "deny")
        self.assertIn("bash-guard", reason)

    def test_databricks_prod_denied(self):
        profile = "PR" + "OD"
        result, _ = self.check("databricks --" + "profile " + profile + " clusters list")
        self.assertEqual(result, "deny")

    def test_record_writes_approvals_and_prints_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(ENV, TMPDIR=tmp)
            for command in ['git commit -m "feat: x"', "git push origin main"]:
                proc = run(DISPATCHER, command, "--record", env=env, session_id="bash-guards-test")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, "")
            store = Path(tmp, "claude-approvals", "bash-guards-test").read_text().splitlines()
        self.assertEqual(set(store), {"git:commit", "git:push"})

    def test_env_cannot_change_guard_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in GUARD_NAMES:
                Path(folder, name).write_text("")
            proc = run(DISPATCHER, "rm -rf /", env=dict(ENV, BASH_GUARDS_DIR=folder))
        self.assertEqual(decision(proc)[0], "deny")


STUBS = {
    "allow": 'print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", '
             '"permissionDecision": "allow", "permissionDecisionReason": "allow-reason"}}))',
    "ask": 'print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", '
           '"permissionDecision": "ask", "permissionDecisionReason": "ask-reason"}}))',
    "deny": 'print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", '
            '"permissionDecision": "deny", "permissionDecisionReason": "deny-reason"}}))',
    "exit2": 'sys.stderr.write("exit2-reason"); sys.exit(2)',
    "raise": 'raise RuntimeError("boom")',
    "badjson": 'print("not json")',
    "silent": 'json.load(sys.stdin)',
    "interrupt": 'raise KeyboardInterrupt',
}


class StubGuardsTest(unittest.TestCase):
    def dispatch_proc(self, *kinds, args=()):
        """Run a copy of the dispatcher next to stub guards of the given kinds; the rest stay silent."""
        kinds = list(kinds) + ["silent"] * (len(GUARD_NAMES) - len(kinds))
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(DISPATCHER, folder)
            for name, kind in zip(GUARD_NAMES, kinds):
                Path(folder, name).write_text("import json, sys\n" + textwrap.dedent(STUBS[kind]) + "\n")
            proc = run(Path(folder, DISPATCHER.name), "echo hi", *args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc

    def dispatch(self, *kinds):
        return decision(self.dispatch_proc(*kinds))

    def test_raise_before_deny_is_deny(self):
        self.assertEqual(self.dispatch("raise", "deny")[0], "deny")

    def test_base_exception_is_ask_naming_dispatcher(self):
        result, reason = self.dispatch("allow", "interrupt")
        self.assertEqual(result, "ask")
        self.assertIn("bash-guards.py", reason)

    def test_record_base_exception_is_silent(self):
        self.assertEqual(self.dispatch_proc("silent", "silent", "interrupt", args=["--record"]).stdout, "")

    def test_ask_beats_allow(self):
        self.assertEqual(self.dispatch("allow", "ask"), ("ask", "ask-reason"))

    def test_deny_beats_ask(self):
        self.assertEqual(self.dispatch("ask", "deny", "allow"), ("deny", "deny-reason"))

    def test_reasons_of_winning_tier_are_joined(self):
        self.assertEqual(self.dispatch("ask", "allow", "ask"), ("ask", "ask-reason | ask-reason"))

    def test_only_allow(self):
        self.assertEqual(self.dispatch("silent", "allow"), ("allow", "allow-reason"))

    def test_no_vote_prints_nothing(self):
        self.assertEqual(self.dispatch(), (None, None))

    def test_exit_2_is_deny_with_stderr_reason(self):
        self.assertEqual(self.dispatch("ask", "exit2"), ("deny", "exit2-reason"))

    def test_exception_is_ask_naming_guard(self):
        result, reason = self.dispatch("allow", "silent", "raise")
        self.assertEqual(result, "ask")
        self.assertIn("git-safety-guard.py", reason)

    def test_invalid_json_is_ask_naming_guard(self):
        result, reason = self.dispatch("silent", "silent", "silent", "badjson")
        self.assertEqual(result, "ask")
        self.assertIn("bash-guard.py", reason)


if __name__ == "__main__":
    unittest.main()
