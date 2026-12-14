import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "hc-claude-resume.py"


class HcClaudeResume(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "state"

    def run_hook(self, payload, terminal="t62", raw=None, ancestors=()):
        env = {**os.environ, "HC_CLAUDE_RESUME_DIR": str(self.dir),
               "HC_CLAUDE_RESUME_ANCESTORS": json.dumps(list(ancestors))}
        env.pop("HC_TERMINAL_ID", None)
        if terminal is not None:
            env["HC_TERMINAL_ID"] = terminal
        res = subprocess.run([str(HOOK)], input=raw if raw is not None else json.dumps(payload),
                             capture_output=True, text=True, env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "")

    def start(self, sid="abc", cwd=None, **kw):
        payload = {"hook_event_name": "SessionStart", "session_id": sid}
        if cwd:
            payload["cwd"] = cwd
        self.run_hook(payload, **kw)

    def end(self, reason, sid="abc", **kw):
        self.run_hook({"hook_event_name": "SessionEnd", "session_id": sid, "reason": reason}, **kw)

    def test_end_with_different_session_id_keeps(self):
        self.start()
        self.end("prompt_input_exit", sid="def")
        self.assertTrue((self.dir / "t62").exists())

    def test_end_with_matching_session_id_deletes(self):
        self.start("a1")
        self.end("logout", sid="a1")
        self.assertFalse((self.dir / "t62").exists())

    def test_start_writes_file(self):
        self.start()
        self.assertEqual((self.dir / "t62").read_text(), "abc\n\n")

    def test_start_without_terminal_id_writes_nothing(self):
        self.start(terminal=None)
        self.assertFalse(self.dir.exists())

    def test_subagent_ignored(self):
        self.run_hook({"hook_event_name": "SessionStart", "session_id": "abc", "agent_id": "x"})
        self.assertFalse(self.dir.exists())

    def test_end_prompt_input_exit_deletes(self):
        self.start()
        self.end("prompt_input_exit")
        self.assertFalse((self.dir / "t62").exists())

    def test_end_logout_deletes(self):
        self.start()
        self.end("logout")
        self.assertFalse((self.dir / "t62").exists())

    def test_end_other_keeps(self):
        self.start()
        self.end("other")
        self.assertTrue((self.dir / "t62").exists())

    def test_end_missing_file_ok(self):
        self.end("prompt_input_exit")

    def test_invalid_json_exits_zero(self):
        self.run_hook(None, raw="not json")

    def test_bad_terminal_id_ignored(self):
        self.start(terminal="../evil")
        self.assertFalse(self.dir.exists())
        self.assertFalse((Path(self.tmp.name) / "evil").exists())

    def test_second_start_overwrites(self):
        self.start("a1")
        self.start("b2")
        self.assertEqual((self.dir / "t62").read_text(), "b2\n\n")


    def test_start_writes_cwd_line(self):
        self.start(cwd="/some/dir")
        self.assertEqual((self.dir / "t62").read_text(), "abc\n/some/dir\n")

    def test_invalid_session_id_rejected(self):
        self.start("--some-flag")
        self.assertFalse(self.dir.exists())

    def test_print_ancestor_skipped(self):
        self.start(ancestors=["sh -c hook", "claude -p hi", "zsh"])
        self.assertFalse(self.dir.exists())

    def test_nested_claude_ancestor_skipped(self):
        self.start(ancestors=["claude", "bash", "/usr/local/bin/claude", "zsh"])
        self.assertFalse(self.dir.exists())

    def test_normal_ancestor_writes(self):
        self.start(ancestors=["sh -c hook", "/usr/local/bin/claude --resume x", "zsh"])
        self.assertTrue((self.dir / "t62").exists())


ZSHRC = Path(__file__).resolve().parents[3] / "home" / ".zshrc"


class ZshrcSyntax(unittest.TestCase):
    def test_zsh_n(self):
        res = subprocess.run(["zsh", "-n", str(ZSHRC)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)


class ZshrcResumeBlock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.state = self.base / "state"
        self.state.mkdir()
        self.work = self.base / "work"
        self.work.mkdir()
        self.log = self.base / "log"
        self.bin = self.base / "bin"
        self.bin.mkdir()
        text = ZSHRC.read_text()
        start = text.index("# Restore the Claude session")
        self.block = self.base / "block.zsh"
        self.block.write_text(text[start:text.index("#THIS MUST")])

    def fake(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    def state_file(self, content, mtime="200001010000"):
        f = self.state / "t62"
        f.write_text(content)
        subprocess.run(["touch", "-t", mtime, str(f)], check=True)
        return f

    def run_zsh(self, script, **env_extra):
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "HC_TERMINAL_ID": "t62",
               "HC_CLAUDE_RESUME_DIR": str(self.state), **env_extra}
        env.pop("CLAUDECODE", None)
        env.update({k: v for k, v in env_extra.items()})
        res = subprocess.run(["zsh", "-f", "-i", "-c", script + "; true"], capture_output=True, text=True, env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def call_function(self, uptime_ms):
        self.fake("hc", f"echo '{{\"uptime_ms\":{uptime_ms}}}'\n")
        self.fake("claude", f'echo "$PWD $*" > {self.log}\n')
        self.run_zsh(f"autoload -Uz add-zsh-hook; source {self.block}; _hc_claude_resume")

    def test_old_file_resumes_in_cwd_and_is_consumed(self):
        f = self.state_file(f"abc-123\n{self.work}\n")
        self.call_function(1000)
        self.assertEqual(self.log.read_text().strip(), f"{self.work} --resume abc-123")
        self.assertFalse(f.exists())

    def test_one_line_file_resumes(self):
        f = self.state_file("abc-123\n")
        self.call_function(1000)
        self.assertIn("--resume abc-123", self.log.read_text())
        self.assertFalse(f.exists())

    def test_file_newer_than_core_start_is_kept(self):
        f = self.state_file(f"abc-123\n{self.work}\n", mtime="203001010000")
        self.call_function(10_000_000)
        self.assertFalse(self.log.exists())
        self.assertTrue(f.exists())

    def test_bad_id_does_not_resume(self):
        self.state_file(f"--some-flag\n{self.work}\n")
        self.call_function(1000)
        self.assertFalse(self.log.exists())

    def test_hc_failure_keeps_file(self):
        f = self.state_file("abc-123\n")
        self.fake("hc", "exit 1\n")
        self.fake("claude", f'echo "$*" > {self.log}\n')
        self.run_zsh(f"autoload -Uz add-zsh-hook; source {self.block}; _hc_claude_resume")
        self.assertFalse(self.log.exists())
        self.assertTrue(f.exists())

    def test_hanging_hc_is_bounded_and_keeps_file(self):
        f = self.state_file("abc-123\n")
        self.fake("hc", "exec sleep 5\n")
        self.fake("claude", f'echo "$*" > {self.log}\n')
        start = time.monotonic()
        self.run_zsh(f"autoload -Uz add-zsh-hook; source {self.block}; _hc_claude_resume")
        self.assertLess(time.monotonic() - start, 4)
        self.assertFalse(self.log.exists())
        self.assertTrue(f.exists())

    def test_hook_registered_when_interactive(self):
        out = self.run_zsh(f"source {self.block}; print -l $precmd_functions")
        self.assertIn("_hc_claude_resume", out)

    def test_hook_not_registered_when_claudecode_set(self):
        out = self.run_zsh(f"source {self.block}; print -l $precmd_functions", CLAUDECODE="1")
        self.assertNotIn("_hc_claude_resume", out)


if __name__ == "__main__":
    unittest.main()
