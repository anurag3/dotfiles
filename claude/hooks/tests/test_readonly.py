import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import readonly  # noqa: E402

READ_ONLY = [
    "grep -n x f | head",
    "cat a 2>/dev/null",
    "git status && git log -1",
    "ls -la",
    "pwd; cd /tmp; echo hi",
    "rg -n foo src | sort | uniq -c | wc -l",
    "jq .x f.json | cut -d, -f1 | tr a b | column -t",
    "diff a b; stat a; file a; which git; basename /a/b; dirname /a/b; realpath .",
    "date; true; printf '%s' x; tree -L 2; egrep x f; fgrep x f; head -5 f; tail -f f",
    "ls >/dev/null 2>&1",
    "ls &>/dev/null",
    "ls >> /dev/null",
    "sort -n -k2 f",
    "sort < f",
    "uniq f",
    "uniq -f 1 f",
    "uniq f 2>/dev/null",
    "find . -name '*.py' -type f",
    "git -C sub status",
    "git diff HEAD~1 -- x",
    "git show HEAD:a.py",
    "git blame f; git grep x; git ls-files; git ls-tree HEAD; git rev-parse HEAD",
    "git describe; git shortlog -s; git merge-base a b; git cat-file -p HEAD",
    "nice -n 5 cat f",
    "command cat f",
    "git status && git diff",
    'S=/private/tmp/x; cat "$S"/f',
    "LC_ALL=C sort f",
    "TZ=UTC date",
    "grep -n '#' f",
    "grep -E '(a|b)' f",
    "cat config.env.example",
]

NOT_READ_ONLY = [
    "sed -n 1p f",
    "ls > out.txt",
    "ls >> out.txt",
    "ls >| out.txt",
    "ls &> out.txt",
    "ls &>> out.txt",
    "ls >&out.txt",
    "cat ~/.databrickscfg",
    "cat ~/.ssh/id_rsa",
    "ls ~/.aws",
    "cat ~/.netrc",
    "cat .env",
    "cat app/.env",
    "cat .env.local",
    "cat credentials.json",
    "cat server.pem",
    "cat tls.key",
    "cat < ~/.ssh/id_rsa",
    "find . -delete",
    "find . -name x -exec rm {} ;",
    "find . -execdir ls ;",
    "find . -ok rm {} ;",
    "find . -okdir rm {} ;",
    "find . -fprint out",
    "find . -fprint0 out",
    "find . -fprintf out %p",
    "find . -fls out",
    "sort -o x y",
    "sort -no x y",
    "sort -ox y",
    "sort --output x y",
    "sort --output=x y",
    "sort --out=x y",
    "sort --compress-program=sh y",
    "uniq a b",
    "uniq -c a b",
    "git push",
    "git commit -m x",
    "git checkout main",
    "git",
    "git -c core.pager=sh log",
    "git --config-env=core.pager=X log",
    "git diff --output=x",
    "git log --ext-diff",
    "git grep -O x",
    "git grep --open-files-in-pager=vim x",
    "rg --pre=sh x",
    "tree -o out.txt",
    "date -s 12:00",
    "file -C -m x",
    "DATABRICKS_HOST=x ls",
    "ls && rm -rf x",
    "echo $(rm x)",
    "grep x f | sh",
    "echo 'oops",
    "",
    "S=/tmp/x",
    "ALLOW_X=1 grep x f",
    # Text that cmdparse does not model.
    "echo $'\\'' ; touch P ; #'",
    "echo hi # '\ntouch P\n# '",
    "cat <<EOF\nEOF\ntouch P\nEOF",
    "X='$''(touch P)'; echo \"${(e)X}\"",
    'echo $"x"',
    "echo a \\\nb",
    # Process substitution.
    "cat <(touch P)",
    "ls >(touch P)",
    "git diff /dev/null <(touch x)",
    # Env names.
    "GIT_EXTERNAL_DIFF='touch P;:' git diff",
    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0='touch P;false' git status",
    "echo --pre=rm | RIPGREP_CONFIG_PATH=/dev/stdin rg x victim",
    "PATH=.:$PATH ls",
    "PATH=.; ls",
    "path=.; ls",
    "GIT_DIR=x; git status",
    "LD_PRELOAD=x; cat f",
    "LESS_PAGER=x; git log",
    "DYLD_INSERT_LIBRARIES=/tmp/x.dylib rg x",
    # Flags that run a program or write a file.
    "rg --hostname-bin=$PWD/hb --hyperlink-format=default a f",
    "tree -R -L 1 -H . .",
    # Wrappers.
    "/usr/bin/time -o P ls",
    "command time -o P ls",
    "sudo cat f",
    "env cat f",
    # Path commands.
    "./evil/cat x",
    "/bin/ls",
    "./evil/bash -c 'ls'",
    # Secrets.
    "cat ~/.config/gh/hosts.yml",
    "ls ~/.kube",
    "cat ~/.docker/config.json",
    "cat ~/.npmrc",
    "cat ~/.pypirc",
    "ls ~/.gnupg",
    "printf -v PATH .; ls",
    "DBT_TARGET=x; ls",
]


class LineIsReadOnly(unittest.TestCase):
    def test_read_only(self):
        for command in READ_ONLY:
            with self.subTest(command=command):
                self.assertTrue(readonly.line_is_read_only(command))

    def test_not_read_only(self):
        for command in NOT_READ_ONLY:
            with self.subTest(command=command):
                self.assertFalse(readonly.line_is_read_only(command))


class LineContextOk(unittest.TestCase):
    def test_line_context_ok(self):
        for command, expected in (
                ("databricks catalogs list | jq .", True),
                ("nice databricks catalogs list", True),
                ("databricks catalogs list # x", False),
                ("echo ${X}", False),
                ("timeout 60 databricks catalogs list", False),
                ("PATH=.; databricks catalogs list", False),
                ("./evil/databricks catalogs list", False),
                ("DBT_TARGET=x; dbt show", False),
                ("DBT_PROFILES_DIR=x; dbt show", True),
                ("echo 'unclosed", False),
        ):
            with self.subTest(command=command):
                self.assertEqual(readonly.line_context_ok(command), expected)


class IsReadOnly(unittest.TestCase):
    def test_env_and_argv(self):
        self.assertFalse(readonly.is_read_only({"FOO": "1"}, ["ls"]))
        self.assertTrue(readonly.is_read_only({"LANG": "C"}, ["ls"]))
        self.assertFalse(readonly.is_read_only({"DATABRICKS_TOKEN": "x"}, ["ls"]))
        self.assertFalse(readonly.is_read_only({}, []))



class Parsable(unittest.TestCase):
    def test_parsable(self):
        for command in ("ls -la", "grep x f | head", "grep -x <<< x", "echo $(date)", "echo 'a#b'"):
            with self.subTest(command=command):
                self.assertTrue(readonly.parsable(command))
        for command in ("echo $'x'", 'echo $"x"', "echo ${X}", "cat <(ls)", "tee >(cat)",
                        "cat <<EOF\nx\nEOF", "echo a \\\nb", "# x", "ls # x", "ls;#x"):
            with self.subTest(command=command):
                self.assertFalse(readonly.parsable(command))


if __name__ == "__main__":
    unittest.main()
