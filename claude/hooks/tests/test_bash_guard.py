import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HOOK = Path(__file__).resolve().parent.parent / "bash-guard.py"
REPO = str(Path(__file__).resolve().parents[3])
ENV = dict(os.environ, TMPDIR=tempfile.gettempdir())


def run_hook(command, cwd=REPO, raw=None):
    """Return (decision, reason), or (None, None) when the hook prints nothing."""
    payload = {"tool_name": "Bash", "tool_input": {"command": command}}
    if cwd is not None:
        payload["cwd"] = cwd
    stdin = raw if raw is not None else json.dumps(payload)
    out = subprocess.run([sys.executable, str(HOOK)], input=stdin, capture_output=True, text=True, check=True,
                         env=ENV).stdout
    if not out.strip():
        return None, None
    result = json.loads(out)["hookSpecificOutput"]
    return result["permissionDecision"], result["permissionDecisionReason"]


DENY = [
    "rm -rf build", "rm -f setup.sh", "rm -rf ~/x", "rm -rf /", 'rm -rf "$UNSET"',
    "cd /tmp && cd / && rm -rf x", 'S=/Users/x; rm -rf "$S"', "echo x | xargs rm -rf",
    "find . -name '*.pyc' -delete", "sudo ls", "bash -c 'sudo ls'", "echo $(sudo id)",
    "diskutil eraseDisk x", "dd if=a of=/dev/disk2", "/bin/rm -rf /", "X=rm/; ${X%/} -rf ~/x", "ls rm/ && $CMD -rf ~/x","X=dd; $X of=/dev/disk2", "mkfs.ext4 /dev/x", "chmod -R 777 .", "chown -Rv u .",
    "rm -rf /tmp", "rm -rf /tmp/", "rm --recursive build", "rm -Rf build", "rm -fr /tmp/x build",
    "rm -rf /tmp/../Users/x", "rm -rf `pwd`", "find . -exec rm -rf {} \\;", "echo x | xargs sudo rm",
    "find . -name x -exec true {} \\; -delete", "find . -name x -exec true {} ';' -delete",
    "doas ls", "sudo -v", "env sudo ls", "newfs_apfs /dev/x", "mkfs /dev/x", "chgrp -R g .",
    "chmod --recursive 755 .", 'S=/tmp/x; S=/Users/y; rm -rf "$S"', 'S=/tmp/x rm -rf "$S"',
    "rm -rf 'unclosed", "find . -exec chmod -R 777 {} +", "S='/tmp/q'; rm -rf ${S}/sub",
    # A variable that the line can set in a different way is unknown.
    'S=/tmp/x; declare S=/Users/x; rm -rf "$S"', 'S=/tmp/x; typeset S; rm -rf "$S"', 'S=/tmp/x; read S; rm -rf "$S"',
    'S=/tmp/x; printf -v S /Users/x; rm -rf "$S"', 'S=/tmp/x; unset S; rm -rf "$S"/',
    'S=/tmp/x; for S in /Users/x; do rm -rf "$S"; done', 'S=/tmp/x; S+=/../../Users/x; rm -rf "$S"',
    "S='/tmp/a /Users/x'; rm -rf $S", 'TMPDIR=/Users/x; rm -rf "$TMPDIR"/y',
    'S=/private/tmp/x; print -v S /Users/a; rm -rf "$S"', 'S=/private/tmp/x; S[0]=/Users/a; rm -rf "$S"',
    'S=/private/tmp/x; S[1,-1]=/Users/a; rm -rf "$S"', 'S=/private/tmp/x; mapfile S < f; rm -rf "$S"',
    'S=/private/tmp/x; getopts a S; rm -rf "$S"', 'S=/private/tmp/x; S=(/Users/a); rm -rf "$S"',
    'S=/private/tmp/x; rm -rf "${S:-/Users/a}/y"',
    # Only a plain `$(mktemp)` or `$(mktemp -d)` value is a temp path.
    'T=$(mktemp -d) && rm -rf "$T"/../..', 'T=$(mktemp -d); T=/Users/a; rm -rf "$T"',
    'TMPDIR=/Users/a; T=$(mktemp -d); rm -rf "$T"', 'T=$(mktemp -d /Users/a/x.XXXX); rm -rf "$T"',
    # Brace expansion, a glob directly below a temp root, a glob before `..`, a temp root itself.
    "rm -rf /private/tmp/{a,../../Users/x/foo}", "rm -rf /private/tmp/*", "rm -rf /private/var/folders/*",
    "rm -rf /tmp/x/l*/../y", 'rm -rf "$TMPDIR"',
    # Shell syntax that hides the command name.
    "R=rm; $R -rf ~/x", "$(echo rm) -rf ~/x", "$'rm' -rf ~/x", "rm${IFS}-rf${IFS}/Users/x", "cat <(rm -rf ~/x)",
    "cat <<'X' | bash\nrm -rf ~/x\nX",
    # A shell runs its heredoc body. An unquoted body can run `$(...)`. An empty body ends at the first delimiter.
    "bash <<'EOF'\n$'rm' -rf ~/x\nEOF", "nice bash <<'EOF'\nr\\\nm -rf ~/x\nEOF", "cat > f <<EOF\nrm -rf x\nEOF",
    "cat <<'EOF'\nEOF\nrm -rf ~/x\nEOF", "r\\\nm -rf ~/x", 'echo "$(r\\\nm -rf ~/x)"',
    # A quoted heredoc body stays in the check unless its command is a known data sink.
    "source /dev/stdin <<'EOF'\nrm -rf ~/x\nEOF", ". /dev/stdin <<'EOF'\nrm -rf ~/x\nEOF",
    "dash <<'EOF'\nrm -rf ~/x\nEOF", "ksh -s <<'EOF'\nrm -rf ~/x\nEOF",
    "osascript <<'EOF'\ndo shell script \"rm -rf ~/x\"\nEOF",
    "find . -maxdepth 0 -exec sh \\; <<'EOF'\nrm -rf ~/x\nEOF",
    # A shell script that a runner runs.
    "find . -exec sh -c 'rm -rf \"$1\"' _ {} \\;", 'xargs -I% bash -c "rm -rf %"',
    "xargs bash -c 'sudo ls'", "R=rm; find . -exec sh -c '$R -rf \"$1\"' _ {} \\;",
    # macOS file names ignore case.
    "RM -rf /Users/x", "arch -arm64 rm -rf ~/x", "SUDO ls",
]
# A `cd` that the hook cannot trust makes the folder unknown. Run these in a temp folder.
CD_DENY = [
    "cd /private/tmp/does-not-exist; rm -rf src", "(cd /private/tmp/x); rm -rf src",
    "bash -c 'cd /private/tmp/x'; rm -rf src", "cd ~; false && cd /private/tmp/x; rm -rf src",
    "cd /private/tmp/x && pushd ~ && rm -rf src", "popd && rm -rf src", "cd {tmp} || rm -rf src",
]
NOT_DENY = [
    "rm -rf /tmp/x", "rm -rf /private/tmp/claude-503/a/scratchpad/y",
    'S=/private/tmp/claude-503/s; rm -rf "$S"/sub', 'export S=/tmp/q; rm -rf "$S"', "cd /tmp && rm -rf x", "rm file.txt",
    'echo "sudo x"', 'git commit -m "rm -rf build"', "diskutil list", "diskutil info disk0",
    "dd if=a", "S=/tmp/x; cat > $S/dd/qc.sql <<'EOF'\nselect 1\nEOF",
    "S=/tmp/x; cat > $S/dd/qc.sql <<EOF\nselect 1\nEOF","chmod +x f", "chmod -x f", "rm -rf /tmp/x 2>/dev/null", "echo 'x",
    'S=/private/tmp/claude-503/a/scratchpad; rm -rf "$S"/x', "rm -f /tmp/x", "rm -rf /private/tmp/x/*",
    'rm -rf "$TMPDIR"/x', "git commit -m \"$(cat <<'EOF'\nfix: stop rm -rf and sudo\nEOF\n)\"",
    "find . -exec sh -c 'chmod +x \"$1\"' _ {} \\;",
    # A quoted heredoc body that goes to a command other than a shell is data.
    "cat > f <<'EOF'\nrm -rf x\nchmod -R 777 y\nEOF", "cat <<'EOF' > /tmp/s.sh\nsudo x\nEOF",
    "tee f <<'EOF'\nsudo x\nEOF", "git commit -F - <<'EOF'\nfix: drop rm -rf\nEOF",
    # Quoted text and comments do not count for the syntax check. A plain `${S}` resolves like `$S`.
    'S=/private/tmp/claude-503/x; rm -rf "${S}/y"', 'grep -n "chmod" setup.sh  # find chmod calls',
    'T=$(mktemp -d) && rm -rf "$T"', 'T=$(mktemp) && rm -f "$T"', 'T=$(mktemp -d -t x) && rm -rf "$T"/sub',
]
ALLOW = ["grep -n x f | head", "git status && git diff", 'echo "sudo x"']
PASS = ["npm test", "sed -i '' s/a/b/ f", "rm file.txt", "rm -rf /tmp/x", "diskutil list", "echo 'x"]


class BashGuard(unittest.TestCase):
    def test_deny(self):
        for command in DENY:
            with self.subTest(command=command):
                decision, reason = run_hook(command)
                self.assertEqual(decision, "deny")
                self.assertIn("Ask the user to run it with `!`", reason)

    def test_not_deny(self):
        for command in NOT_DENY:
            with self.subTest(command=command):
                self.assertNotEqual(run_hook(command)[0], "deny")

    def test_allow_read_only(self):
        for command in ALLOW:
            with self.subTest(command=command):
                self.assertEqual(run_hook(command), ("allow", "Each command in this line only reads."))

    def test_pass(self):
        for command in PASS:
            with self.subTest(command=command):
                self.assertEqual(run_hook(command), (None, None))

    def test_untrusted_cd_denies(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        self.assertIsNone(run_hook("rm -rf src", cwd=tmp)[0])
        self.assertIsNone(run_hook(f"cd {tmp} && rm -rf x")[0])
        for command in CD_DENY:
            with self.subTest(command=command):
                self.assertEqual(run_hook(command.format(tmp=tmp), cwd=tmp)[0], "deny")

    def test_relative_target_without_cwd_denies(self):
        self.assertEqual(run_hook("rm -rf x", cwd=None)[0], "deny")

    def test_bad_input_prints_nothing(self):
        self.assertEqual(run_hook("", raw="not json"), (None, None))
        self.assertEqual(run_hook("", raw=json.dumps({"tool_input": {}})), (None, None))



def load_hook():
    spec = importlib.util.spec_from_file_location("bash_guard", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class InternalError(unittest.TestCase):
    def run_main(self, command):
        """Run main() in this process with `variables` broken. Return the printed text."""
        hook, out = load_hook(), io.StringIO()
        stdin = io.StringIO(json.dumps({"tool_input": {"command": command}, "cwd": REPO}))
        with mock.patch.object(hook, "variables", side_effect=RuntimeError("boom")), \
                mock.patch("sys.stdin", stdin), contextlib.redirect_stdout(out):
            try:
                hook.main()
            except SystemExit:
                pass
        return out.getvalue()

    def test_error_with_trigger_word_asks(self):
        result = json.loads(self.run_main("rm -rf /tmp/x"))["hookSpecificOutput"]
        self.assertEqual(result["permissionDecision"], "ask")
        self.assertEqual(result["permissionDecisionReason"],
                         "bash-guard hit an internal error on this command (RuntimeError). It needs user confirmation.")

    def test_error_without_trigger_word_prints_nothing(self):
        self.assertEqual(self.run_main("npm test"), "")


if __name__ == "__main__":
    unittest.main()
