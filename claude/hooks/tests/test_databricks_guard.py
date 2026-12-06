import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "databricks-guard.py"
DEFAULT_TMPDIR = tempfile.mkdtemp()


def tearDownModule():
    shutil.rmtree(DEFAULT_TMPDIR, ignore_errors=True)


def run_hook(stdin, record=False, tmpdir=DEFAULT_TMPDIR):
    args = [sys.executable, str(HOOK)] + (["--record"] if record else [])
    env = dict(os.environ, TMPDIR=tmpdir)
    return subprocess.run(args, input=stdin, capture_output=True, text=True, check=True, env=env)


def decision(command, session_id=None, record=False, tmpdir=DEFAULT_TMPDIR):
    """Return the printed decision, or None when the hook prints nothing."""
    payload = {"tool_name": "Bash", "cwd": "/", "tool_input": {"command": command}}
    if session_id is not None:
        payload["session_id"] = session_id
    out = run_hook(json.dumps(payload), record, tmpdir).stdout
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out.strip() else None


COMMIT_HEREDOC = """git commit -m "$(cat <<'EOF'
docs: explain dbt run
EOF
)\""""

DENY = [
    'databricks bundle deploy "unclosed',
]

PROD_DENY = [
    'databricks -p PROD experimental aitools tools query "SELECT 1 LIMIT 1"',
    "databricks --profile PROD bundle deploy",
    'databricks --profile=PROD genie ask "x"',
    "databricks --profile 'PROD' jobs list",
    'DATABRICKS_CONFIG_PROFILE=PROD databricks experimental aitools tools query "SELECT 1 LIMIT 1"',
    "export DATABRICKS_CONFIG_PROFILE=PROD && databricks clusters list",
    "DATABRICKS_HOST=https://hginsights-prod.cloud.databricks.com databricks api get /x",
    "curl -H 'Authorization: Bearer x' https://hginsights-prod.cloud.databricks.com/api/2.0/x",
    "python3 -c 'from databricks.sdk import WorkspaceClient; WorkspaceClient(profile=\"PROD\")'",
    "python3 -c \"from databricks.sdk.core import Config; Config(profile='PROD')\"",
    "python3 -c 'import os; os.environ[\"DATABRICKS_CONFIG_PROFILE\"] = \"PROD\"'",
    "databricks -p prod jobs list",
    "databricks -p PROD jobs run-now 123",
    "databricks experimental aitools tools query --profile PROD 'select a from t'",
    "databricks -p PROD genie ask 'q'",
    "databricks -p PROD bundle deploy --help",
    "env FOO=1 databricks -p PROD jobs list",
    "echo ok && databricks -p PROD jobs list",
    "echo x | xargs databricks -p PROD jobs list",
    "find . -exec databricks -p PROD jobs list \\;",
    "echo x | xargs DATABRICKS_CONFIG_PROFILE=prod databricks jobs list",
    "databricks -p=PROD jobs list",
    "databricks -pPROD jobs list",
    "echo x | xargs databricks -p=prod jobs list",
    "watch -p databricks -p PROD jobs list",
    'curl https://hginsights-prod.cloud.databricks.com "unclosed',
]

ASK = [
    "databricks bundle deploy",
    "databricks bundle -t prod deploy",
    "databricks --profile production bundle deploy",
    "databricks bundle destroy",
    "databricks bundle validate",
    "databricks jobs submit --json @run.json",
    "databricks api post /api/2.1/jobs/run-now",
    "/opt/homebrew/bin/databricks bundle deploy",
    "env FOO=1 databricks bundle run my_job",
    "echo hi && dbt run",
    "dbt --debug run",
    "uv run dbt build",
    "poetry run dbt test -s my_model",
    "dbt show --inline 'select 1'",
    "bash -c 'dbt run'",
    "echo ALLOW_DATABRICKS_RUN=1 && databricks bundle deploy",
    'echo "$(dbt run)"',
    "eval databricks bundle deploy",
    "nice -n 5 dbt run",
    "timeout 60 databricks bundle run job",
    "echo x | xargs dbt run",
    "find . -name '*.sql' -exec databricks bundle deploy \\;",
    "find . -name '*.sql' -execdir dbt run {} \\;",
    "echo x | xargs databricks -p DEFAULT jobs list",
    "find . -exec databricks -p DEFAULT jobs list \\;",
    "uvx dbt run",
    "python -m dbt run",
    "uv run --frozen dbt run",
    "uv run --directory proj dbt run",
    "uv run --project dbt dbt run",
    "databricks warehouses create --name w",
    "databricks apps create my-app",
    "databricks clusters edit 123",
    "databricks api POST /api/2.1/jobs/run-now",
    "ALLOW_DATABRICKS_RUN=1 databricks bundle deploy",
    "dbt compile --target dev",
    "uv run dbt show -s m",
    'databricks experimental aitools tools query "INSERT INTO t SELECT * FROM s LIMIT 5"',
    'databricks experimental aitools tools query "DROP TABLE t"',
    'databricks experimental aitools tools query "SELECT 1; DROP TABLE t"',
    'databricks experimental aitools tools query "CREATE OR REPLACE TABLE t AS SELECT 1"',
    'databricks experimental aitools tools query "MERGE INTO t USING s ON t.id = s.id WHEN MATCHED THEN DELETE"',
    "databricks experimental aitools tools query \"SELECT http_request(conn => 'c', method => 'POST', path => '/x')\"",
    'databricks experimental aitools tools query "OPTIMIZE t"',
    'databricks experimental aitools tools query "WITH x AS (SELECT 1) INSERT INTO t SELECT * FROM x"',
    'databricks experimental aitools tools query "SET x = 1"',
    'databricks experimental aitools tools query ""',
    "databricks experimental aitools tools query \"SELECT '--'; DROP TABLE t\"",
    "databricks experimental aitools tools query \"SELECT 1 -- '\n; DROP TABLE t; -- '\"",
    "databricks experimental aitools tools query \"SELECT 1 --\r; DROP TABLE t\"",
    "databricks experimental aitools tools query \"SELECT \\`x'\\` FROM t; DROP TABLE t; SELECT 'y\"",
    "databricks experimental aitools tools query \"SELECT 'a\\\\'; DROP TABLE t; --'\"",
    "databricks experimental aitools tools query --file /nonexistent/q.sql",
    "databricks experimental aitools tools query",
]

ALLOW = [
    "databricks -p DEFAULT experimental aitools tools discover-schema main.s.t",
    "databricks --profile DEFAULT experimental aitools tools discover-schema main.s.t",
    'databricks -p DEFAULT experimental aitools tools query "SELECT 1 LIMIT 1"',
    'databricks experimental aitools tools query "SELECT * FROM t LIMIT 10"',
    'databricks experimental aitools tools query "SELECT * FROM t LIMIT 10 OFFSET 5"',
    'databricks experimental aitools tools query "DESCRIBE TABLE t"',
    'databricks experimental aitools tools query "SHOW TABLES"',
    'databricks experimental aitools tools query "SELECT count(*) FROM t"',
    'databricks experimental aitools tools query "SELECT * FROM t"',
    'databricks experimental aitools tools query "WITH x AS (SELECT 1) SELECT * FROM x"',
    'databricks experimental aitools tools query "(SELECT 1) UNION (SELECT 2);"',
    'databricks experimental aitools tools query "EXPLAIN SELECT * FROM t"',
    'databricks experimental aitools tools query "VALUES (1), (2)"',
    'databricks experimental aitools tools query "SELECT updated_at, created FROM t"',
    'databricks experimental aitools tools query --warehouse abc "SELECT * FROM t"',
    'databricks experimental aitools tools query --warehouse-id abc "SELECT 1 LIMIT 1"',
    "databricks experimental aitools tools query \"SELECT replace(a,'x','y') FROM t\"",
    "databricks experimental aitools tools query \"SELECT * FROM t WHERE note = 'drop table'\"",
    "databricks experimental aitools tools query \"SELECT * FROM t WHERE note = 'it''s; drop'\"",
    "databricks experimental aitools tools query 'SELECT \"drop; table\" FROM t'",
    "databricks experimental aitools tools query \"SELECT * FROM t WHERE note = 'limit 5'\"",
    'databricks experimental aitools tools query "SELECT a FROM t -- limit 10"',
    'databricks experimental aitools tools query "SELECT a FROM t /* ; DROP TABLE t */"',
    "databricks genie ask 'how many rows'",
    "databricks catalogs list",
    "databricks schemas list main",
    "databricks tables get a.b.c",
    "databricks warehouses list",
    "databricks --profile production jobs list",
    "databricks -p PRODUCTION_X jobs list",
    "databricks --profile=PROD_X jobs list",
    "databricks -pDEFAULT jobs list",
    "databricks -p=DEFAULT jobs list",
]

PASS = [
    "ls",
    "databricks api get /api/2.0/secrets/get",
    'gh pr create --title "fix: x" --body "Ran dbt test"',
    'git commit -m "docs: explain dbt run"',
    COMMIT_HEREDOC,
    "grep -r 'databricks bundle deploy' .",
    "dbt deps",
    "dbt --version",
    "dbt ls",
    "databricks bundle --help",
    "echo 'unclosed",
    "uv run --directory dbt pytest",
    "uv run --project dbt dbt deps",
    "poetry -C dbt run pytest",
    "python3 -m pytest dbt tests/",
    "find dbt -name '*.sql'",
    "find . -name dbt",
    "find . -type d -name databricks",
    "dbt run --help",
    "databricks bundle deploy --help",
    'git commit -m "fix: \\`dbt run\\`"',
    "mkdir -p prod/x",
    "databricks catalogs list --help",
    "databricks secrets get-secret scope key",
    "databricks tables list main s | jq .",
    "DATABRICKS_CONFIG_PROFILE=DEFAULT databricks catalogs list",
    "databricks catalogs list && rm -rf x",
]


class Guard(unittest.TestCase):
    def test_deny(self):
        for cmd in DENY:
            self.assertEqual(decision(cmd), "deny", cmd)

    def test_prod_deny(self):
        for cmd in PROD_DENY:
            self.assertEqual(decision(cmd), "deny", cmd)

    def test_prod_deny_message(self):
        for cmd, matched in (("databricks -p PROD jobs list", "PROD"),
                             ("curl https://hginsights-prod.cloud.databricks.com", "hginsights-prod")):
            out = run_hook(json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})).stdout
            reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
            self.assertIn("prod", reason.lower())
            self.assertIn(matched, reason)
            self.assertIn("`!`", reason)
            self.assertNotIn("\u2014", reason)

    def test_ask(self):
        for cmd in ASK:
            self.assertEqual(decision(cmd), "ask", cmd)

    def test_allow(self):
        for cmd in ALLOW:
            self.assertEqual(decision(cmd), "allow", cmd)

    def test_allow_and_ask_in_one_line_asks(self):
        self.assertEqual(decision("databricks catalogs list && databricks bundle deploy"), "ask")

    def test_pass(self):
        for cmd in PASS:
            self.assertIsNone(decision(cmd), cmd)

    def test_query_file(self):
        for sql, expected in (("SELECT * FROM t LIMIT 5", "allow"), ("DELETE FROM t", "ask")):
            with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False) as handle:
                handle.write(sql)
            self.addCleanup(Path(handle.name).unlink)
            for flag in (f"--file {handle.name}", f"--file={handle.name}", f"-f {handle.name}"):
                self.assertEqual(decision(f"databricks experimental aitools tools query {flag}"), expected, flag)

    def test_non_string_command_denies(self):
        out = run_hook(json.dumps({"tool_name": "Bash", "tool_input": {"command": 5}}))
        self.assertEqual(out.stderr, "")
        self.assertEqual(json.loads(out.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_bad_json_denies(self):
        out = run_hook("not json").stdout
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_no_escape_hatch_text(self):
        out = run_hook(json.dumps({"tool_name": "Bash", "tool_input": {"command": "databricks bundle deploy"}}))
        self.assertNotIn("ALLOW_DATABRICKS_RUN", out.stdout)


QUERY = 'databricks -p DEFAULT experimental aitools tools query "SELECT 1 LIMIT 1"'


class SessionApproval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def hook(self, command, session_id="S", record=False):
        return decision(command, session_id=session_id, record=record, tmpdir=self.tmp)

    def record(self, command, session_id="S"):
        self.assertIsNone(self.hook(command, session_id, record=True))

    def test_read_only_needs_no_record(self):
        self.assertEqual(self.hook(QUERY), "allow")
        self.assertEqual(self.hook("databricks -p STAGING genie ask 'q'"), "allow")
        self.assertEqual(self.hook('databricks experimental aitools tools query "SELECT * FROM t"'), "allow")
        self.record(QUERY)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_first_dbt_asks_with_target_in_reason(self):
        payload = {"tool_name": "Bash", "session_id": "S", "tool_input": {"command": "dbt show --target staging"}}
        out = json.loads(run_hook(json.dumps(payload), tmpdir=self.tmp).stdout)["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "ask")
        self.assertIn("staging", out["permissionDecisionReason"])

    def test_always_ask_kinds_are_not_recorded(self):
        self.record("databricks -p DEFAULT bundle deploy")
        self.record('databricks -p DEFAULT experimental aitools tools query "DROP TABLE t"')
        self.record("dbt run --target dev")
        self.assertEqual(self.hook("databricks -p DEFAULT bundle deploy"), "ask")
        self.assertEqual(self.hook('databricks -p DEFAULT experimental aitools tools query "DROP TABLE t"'), "ask")
        self.assertEqual(self.hook("dbt show --target dev"), "ask")

    def test_dbt_approval_is_per_target(self):
        self.record("dbt test --target dev")
        self.assertEqual(self.hook("dbt show --target dev"), "allow")
        self.assertEqual(self.hook("uv run dbt compile -t dev"), "allow")
        self.assertEqual(self.hook("dbt run --target dev"), "ask")
        self.assertEqual(self.hook("dbt test --target prod"), "ask")
        self.assertEqual(self.hook("dbt test"), "ask")

    def test_mixed_lines(self):
        self.assertIsNone(self.hook(QUERY + " && rm -rf x"))
        self.assertIsNone(self.hook("DATABRICKS_HOST=x " + QUERY))
        self.assertEqual(self.hook(QUERY + " && databricks bundle deploy"), "ask")
        self.assertIsNone(self.hook("ls"))

    def test_read_only_and_approved_dbt_in_one_line(self):
        self.assertEqual(self.hook(QUERY + " && dbt show --target dev"), "ask")
        self.record("dbt show --target dev")
        self.assertEqual(self.hook(QUERY + " && dbt show --target dev"), "allow")

    def test_prod_deny_beats_session_approval(self):
        prod = QUERY.replace("DEFAULT", "PROD")
        store = Path(self.tmp) / "claude-approvals"
        store.mkdir()
        (store / "S").write_text("databricks:query:PROD\n")
        self.assertEqual(self.hook(prod), "deny")
        self.assertEqual(self.hook("DATABRICKS_CONFIG_PROFILE=PROD " + QUERY.replace("-p DEFAULT ", "")), "deny")

    def test_record_of_prod_does_not_allow_prod(self):
        prod = QUERY.replace("DEFAULT", "PROD")
        self.record(prod)
        self.record("DATABRICKS_CONFIG_PROFILE=PROD " + QUERY.replace("-p DEFAULT ", ""))
        self.assertEqual(self.hook(prod), "deny")

    def test_record_needs_a_safe_session_id(self):
        dbt = "dbt show --target dev"
        self.record(dbt, session_id="../x")
        self.record(dbt, session_id="")
        self.assertEqual(os.listdir(self.tmp), [])
        self.assertEqual(self.hook(dbt, session_id="../x"), "ask")
        self.assertEqual(self.hook(dbt, session_id=None), "ask")

    def test_record_ignores_bad_input(self):
        self.assertEqual(run_hook("not json", record=True, tmpdir=self.tmp).stdout, "")
        self.assertEqual(os.listdir(self.tmp), [])
