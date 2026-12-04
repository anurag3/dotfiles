import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "git-safety-guard.py"
DEFAULT_TMPDIR = tempfile.mkdtemp()


def tearDownModule():
    shutil.rmtree(DEFAULT_TMPDIR, ignore_errors=True)


def run_hook(command, implementer=False, raw=None, session_id=None, record=False, tmpdir=DEFAULT_TMPDIR):
    """Return the printed decision, or None when the hook prints nothing."""
    args = ([sys.executable, str(HOOK)] + (["--implementer"] if implementer else [])
            + (["--record"] if record else []))
    payload = {"tool_name": "Bash", "tool_input": {"command": command}}
    if session_id is not None:
        payload["session_id"] = session_id
    stdin = raw if raw is not None else json.dumps(payload)
    env = dict(os.environ, TMPDIR=tmpdir)
    out = subprocess.run(args, input=stdin, capture_output=True, text=True, check=True, env=env).stdout
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out.strip() else None


def decision(command, implementer=False, raw=None):
    return run_hook(command, implementer, raw) or "allow"


ALWAYS_DENY = [
    "git push --force", "git push -f origin x", "git push -uf origin x",
    "git push --force-with-lease", "git push origin +main",
    "git reset --hard", "git -C . reset --hard HEAD~1", "env git reset --hard",
    "git clean -fd", "git -c x=y clean -xfd", "git clean --force",
    "git branch -D old", "git branch -d -f old", "git branch --delete --force old",
    "bash -c 'git reset --hard'",
    "git reset --hard 'unclosed",
    'echo "$(git reset --hard)"', "eval git push -f", "nice -n 5 git clean -fd",
    "{ git push --force; }", "echo issue#1; git reset --hard",
    "echo x | xargs git reset --hard",
    "git push --mirror", "git push origin :feat/x", "git push origin --delete x", "git push -d origin x",
    "git branch -Df old", "git branch -df old",
    "git push origin feat/x && git push -f",
]
ASK = [
    "git push", "git push origin feat/x", "git push -u origin feat/x", "git push --follow-tags",
    "git -C . push origin main", "env git push", "bash -c 'git push'", 'echo "$(git push)"',
    "gh pr create --title x", "gh -R o/r pr create", "gh pr new",
    'git commit -m "docs: explain git reset --hard"',
    "git commit -m \"$(cat <<'EOF'\nfix: avoid git reset --hard in docs\nEOF\n)\"",
]
ALWAYS_ALLOW = [
    "git status", "gh pr view 1", "gh pr list",
    "git reset HEAD~1", "git clean -n", "git branch -d merged", "git worktree list",
    "git worktree add ../x", "git -C repo worktree add ../x",
    "echo 'git push --force'",
    "git status # reset --hard", "cd /tmp && git log",
    "find . -exec git add {} \\;",
    "git clean -fdn", "git clean -f --dry-run",
]
IMPLEMENTER_DENY = [
    "git add .", "git commit -m 'feat: x'", "git stash", "git stash push",
    "git checkout .", "git switch main", "git restore x", "git reset HEAD~1",
    "git rebase main", "git merge x", "git cherry-pick abc", "git revert abc",
    "git pull", "git push origin x", "git rm x", "git mv a b", "git apply p.diff",
    "git am p.patch", "git update-ref HEAD abc", "git tag v1", "git branch -f x HEAD",
    "git -c k=v commit -m x", "/usr/bin/git add .", "git --git-dir=.git add .",
    "echo x | xargs git reset --hard", "find . -exec git add {} \\;",
    "git bisect start", "git branch feat/x", "git worktree remove ../x", "git worktree add ../x", "git submodule update",
    "git filter-branch", "git config user.name x", "git sparse-checkout set x", "git notes add",
]
IMPLEMENTER_ALLOW = [
    "git status", "git diff", "git log --oneline", "git stash list", "git stash show",
    "git tag", "git tag -l", "git branch", "echo git add",
    "git tag --contains abc", "git branch -a", "git remote -v", "git config --get user.name",
    "git fetch origin", "git rev-parse HEAD", "find ~/git -name x",
]


class Guard(unittest.TestCase):
    def test_always_deny(self):
        for cmd in ALWAYS_DENY:
            self.assertEqual(decision(cmd), "deny", cmd)

    def test_ask(self):
        for cmd in ASK:
            self.assertEqual(decision(cmd), "ask", cmd)

    def test_always_allow(self):
        for cmd in ALWAYS_ALLOW:
            self.assertEqual(decision(cmd), "allow", cmd)

    def test_implementer_deny(self):
        for cmd in IMPLEMENTER_DENY:
            self.assertEqual(decision(cmd, implementer=True), "deny", cmd)

    def test_implementer_allow(self):
        for cmd in IMPLEMENTER_ALLOW:
            self.assertEqual(decision(cmd, implementer=True), "allow", cmd)

    def test_bad_json(self):
        self.assertEqual(decision(None, raw="not json"), "allow")
        self.assertEqual(decision(None, implementer=True, raw="not json"), "deny")


class SessionApproval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def hook(self, command, session_id="S", **kw):
        return run_hook(command, session_id=session_id, tmpdir=self.tmp, **kw)

    def record(self, command, session_id="S"):
        self.assertIsNone(self.hook(command, session_id, record=True))

    def test_first_use_asks(self):
        self.assertEqual(self.hook("git commit -m x"), "ask")
        self.assertEqual(self.hook("git push"), "ask")

    def test_commit_approval_is_per_kind_and_session(self):
        self.record("git commit -m x")
        self.assertEqual(self.hook("git commit -m y"), "allow")
        self.assertEqual(self.hook("git push"), "ask")
        self.assertEqual(self.hook("git commit -m y", session_id="T"), "ask")

    def test_push_approval_keeps_denies(self):
        self.record("git push origin main")
        self.assertEqual(self.hook("git push origin feat/x"), "allow")
        self.assertEqual(self.hook("git push -f"), "deny")

    def test_mixed_lines(self):
        self.record("git commit -m x && git push")
        self.assertEqual(self.hook("git add . && git commit -m x"), "allow")
        self.assertIsNone(self.hook("git commit -m x && rm -rf y"))
        self.assertIsNone(self.hook("git status"))
        self.assertEqual(self.hook("gh pr create --title x"), "ask")
        self.assertEqual(self.hook("git commit -m x && gh pr create"), "ask")

    def test_record_needs_a_safe_session_id(self):
        self.hook("git commit -m x", session_id="../evil", record=True)
        self.hook("git commit -m x", session_id="", record=True)
        self.assertEqual(os.listdir(self.tmp), [])
        self.assertEqual(self.hook("git commit -m y", session_id="../evil"), "ask")
        self.assertEqual(self.hook("git commit -m y", session_id=None), "ask")

    def test_record_ignores_bad_input(self):
        self.assertIsNone(self.hook(None, raw="not json", record=True))
        self.assertEqual(os.listdir(self.tmp), [])

    def test_implementer_ignores_approvals(self):
        self.record("git commit -m x && git push")
        self.assertEqual(self.hook("git commit -m y", implementer=True), "deny")
        self.assertEqual(self.hook("git push", implementer=True), "deny")
