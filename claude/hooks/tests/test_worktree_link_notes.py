import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "worktree-link-notes.py"
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(cwd), *args],
                   check=True, capture_output=True, env=ENV)


def run_hook(cwd):
    res = subprocess.run([str(HOOK)], input=json.dumps({"cwd": str(cwd), "hook_event_name": "SessionStart"}),
                         capture_output=True, text=True, env=ENV)
    assert res.returncode == 0, res.stderr
    return res.stdout


class WorktreeLinkNotes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.main = base / "main"
        self.main.mkdir()
        git(self.main, "init", "-q")
        git(self.main, "commit", "-q", "--allow-empty", "-m", "init")
        self.wt = base / "wt"
        git(self.main, "worktree", "add", "-q", str(self.wt), "-b", "feat")

    def notes(self, docs=True, local=True):
        if docs:
            (self.main / ".docs").mkdir()
        if local:
            (self.main / "CLAUDE.local.md").write_text("local notes\n")

    def test_linked_worktree_gets_links_and_context(self):
        self.notes()
        out = json.loads(run_hook(self.wt))
        self.assertEqual(os.readlink(self.wt / ".docs"), str(self.main / ".docs"))
        self.assertEqual(os.readlink(self.wt / "CLAUDE.local.md"), str(self.main / "CLAUDE.local.md"))
        spec = out["hookSpecificOutput"]
        self.assertEqual(spec["hookEventName"], "SessionStart")
        self.assertEqual(spec["additionalContext"], "Contents of CLAUDE.local.md:\nlocal notes\n")

    def test_second_run_is_silent(self):
        self.notes()
        run_hook(self.wt)
        target = os.readlink(self.wt / "CLAUDE.local.md")
        self.assertEqual(run_hook(self.wt), "")
        self.assertEqual(os.readlink(self.wt / "CLAUDE.local.md"), target)

    def test_main_checkout_unchanged(self):
        self.notes()
        self.assertEqual(run_hook(self.main), "")
        self.assertFalse(self.main.joinpath(".docs").is_symlink())
        self.assertFalse(self.main.joinpath("CLAUDE.local.md").is_symlink())

    def test_non_git_dir(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_hook(d), "")

    def test_main_without_notes(self):
        self.assertEqual(run_hook(self.wt), "")
        self.assertFalse(os.path.lexists(self.wt / ".docs"))
        self.assertFalse(os.path.lexists(self.wt / "CLAUDE.local.md"))

    def test_existing_local_file_kept(self):
        self.notes()
        (self.wt / "CLAUDE.local.md").write_text("mine\n")
        self.assertEqual(run_hook(self.wt), "")
        self.assertFalse((self.wt / "CLAUDE.local.md").is_symlink())
        self.assertEqual((self.wt / "CLAUDE.local.md").read_text(), "mine\n")

    def test_only_docs_linked_without_output(self):
        self.notes(local=False)
        self.assertEqual(run_hook(self.wt), "")
        self.assertTrue((self.wt / ".docs").is_symlink())
        self.assertFalse(os.path.lexists(self.wt / "CLAUDE.local.md"))


if __name__ == "__main__":
    unittest.main()
