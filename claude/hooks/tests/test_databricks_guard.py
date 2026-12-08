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

HOOK = Path(__file__).resolve().parent.parent / "databricks-guard.py"
DEFAULT_TMPDIR = tempfile.mkdtemp()


def tearDownModule():
    shutil.rmtree(DEFAULT_TMPDIR, ignore_errors=True)


def run_hook(stdin, record=False, tmpdir=DEFAULT_TMPDIR):
    args = [sys.executable, str(HOOK)] + (["--record"] if record else [])
    env = dict(os.environ, TMPDIR=tmpdir)
    return subprocess.run(args, input=stdin, capture_output=True, text=True, check=True, env=env)


def decision(command, session_id=None, record=False, tmpdir=DEFAULT_TMPDIR, cwd="/"):
    """Return the printed decision, or None when the hook prints nothing."""
    payload = {"tool_name": "Bash", "cwd": cwd, "tool_input": {"command": command}}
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
    'Databricks bundle deploy "unclosed',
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
    "databricks bundle -t prod deploy",
    "databricks bundle deploy --target=PROD",
    "databricks bundle deploy -tprod",
    "databricks bundle validate -t Prod",
    "dbt run -t prod",
    "uv run dbt show --target PROD",
    "DBT_TARGET=prod dbt run",
    "databricks -p dev -p PROD bundle deploy -t dev",
    "databricks -p dev bundle deploy -t dev -t prod",
    "dbt run -t dev -t prod",
    "dbt run -t dev --target prod",
    "echo x | xargs databricks -p dev -p PROD jobs list",
]

DELETE_DENY = [
    "databricks bundle destroy",
    "databricks -p DEFAULT bundle destroy --auto-approve",
    "databricks clusters delete 123",
    "databricks clusters permanent-delete 123",
    "databricks jobs delete-run 1",
    "databricks secrets delete-scope s",
    "databricks fs rm dbfs:/x",
    "databricks workspace delete /Users/x",
    "databricks account users delete 1",
    "databricks api delete /api/2.0/x",
    "databricks api DELETE /api/2.0/x",
    "databricks api post /api/2.1/jobs/delete --json '{\"job_id\": 1}'",
    "databricks api post /api/2.1/clusters/permanent-delete",
    "databricks api patch /api/2.0/x/destroy",
    "databricks api post /api/2.1/jobs/delete --json --help",
    "echo ok && databricks clusters delete 123",
    'databricks experimental aitools tools query "DROP TABLE t"',
    'databricks experimental aitools tools query "drop table t"',
    'databricks experimental aitools tools query "SELECT 1; DROP TABLE t"',
    'databricks experimental aitools tools query "TRUNCATE TABLE t"',
    'databricks experimental aitools tools query "DELETE FROM t WHERE id = 1"',
    'databricks experimental aitools tools query "VACUUM t"',
    'databricks experimental aitools tools query "ALTER TABLE t DROP COLUMN c"',
    'databricks experimental aitools tools query "MERGE INTO t USING s ON t.id = s.id WHEN MATCHED THEN DELETE"',
    'databricks experimental aitools tools query "WITH x AS (SELECT 1) DELETE FROM t"',
    'databricks experimental aitools tools query "INSERT INTO t VALUES (1); DROP TABLE u"',
    "databricks experimental aitools tools query \"SELECT '--'; DROP TABLE t\"",
    "databricks experimental aitools tools query \"SELECT 1 -- '\n; DROP TABLE t; -- '\"",
    "databricks experimental aitools tools query \"SELECT 1 --\r; DROP TABLE t\"",
    "databricks experimental aitools tools query \"SELECT \\`x'\\` FROM t; DROP TABLE t; SELECT 'y\"",
    "databricks experimental aitools tools query \"SELECT 'a\\\\'; DROP TABLE t; --'\"",
    "databricks experimental aitools tools query \"SELECT 'it\\\\'s'; DROP TABLE t\"",
    "Databricks clusters delete 1",
    "databricks lakeview trash abc",
    "databricks psql list -- -c 'drop table x'",
    "databricks psql inst -- --command='TRUNCATE t'",
    "databricks settings default-namespace delete",
    "databricks jobs --x a --y b delete 1",
    "dbt show -t dev --inline 'drop table x'",
    "dbt show --inline='DELETE FROM t'",
    "databricks api post /api/2.1/jobs/delete/",
    "databricks api post /api/2.1/jobs/delete?x=1",
    "databricks api post '/api/2.0/sql/statements?x=1' --json '{\"statement\":\"DROP TABLE x\"}'",
    "databricks api post /api/2.0/sql/statements/ --json '{\"statement\":\"DROP TABLE x\"}'",
    "databricks api post /api/2.0/sql/statements --json '{\"statement\":\"SELECT 1\"}'"
    " --json '{\"statement\":\"DROP TABLE x\"}'",
    "databricks api post /api/2.0/sql/statements --json '{\"statement\":\"SELECT 1\",\"statement\":\"DROP TABLE x\"}'",
    'databricks experimental aitools tools query "select * from t" "drop table x"',
]

ASK = [
    "databricks bundle deploy",
    "databricks --profile production bundle deploy",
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
    'databricks experimental aitools tools query "CREATE OR REPLACE TABLE t AS SELECT 1"',
    "databricks experimental aitools tools query \"SELECT http_request(conn => 'c', method => 'POST', path => '/x')\"",
    'databricks experimental aitools tools query "OPTIMIZE t"',
    'databricks experimental aitools tools query "WITH x AS (SELECT 1) INSERT INTO t SELECT * FROM x"',
    'databricks experimental aitools tools query "SET x = 1"',
    'databricks experimental aitools tools query ""',
    "databricks experimental aitools tools query --file /nonexistent/q.sql",
    "databricks experimental aitools tools query",
    "databricks experimental aitools tools query \"SELECT 'a\\\\' FROM t\"",
    "databricks api post /api/2.0/sql/statements --json 'not json'",
    "databricks api post /api/2.0/sql/statements --json @/nonexistent/s.json",
    "databricks api post /api/2.0/sql/statements",
    "databricks api post /api/2.0/sql/statements --json '{\"statement\": \"INSERT INTO t VALUES (1)\"}'",
    "dbt run --target dev",
    "dbt seed",
    "databricks jobs reset --json @j.json",
    "databricks pipelines reset p",
    "databricks fs cp f dbfs:/x --overwrite",
    "databricks workspace import /x --file f --overwrite",
    "databricks sync . /Workspace/x --full",
    "databricks secrets put-secret s k",
    "databricks api get /x",
    "databricks api get /api/2.0/secrets/get",
    "databricks auth token",
    "databricks secrets get-secret scope key",
    "databricks jobs create --json @job.json",
    "databricks catalogs list && databricks auth token",
    "databricks workspace export /x --file ~/.zshrc",
    "databricks workspace export /x --file=out.py",
    "databricks catalogs list --log-file ~/.zshrc",
    "databricks catalogs list --log-file=x.log",
    "databricks jobs list --output-file x",
    "databricks catalogs list --log-file x --help",
    "databricks experimental aitools tools query --log-file x \"SELECT 1\"",
    'databricks experimental aitools tools query "select 1" "select 2"',
    'databricks experimental aitools tools query --file /nonexistent/a.sql "select 1"',
    "databricks api post /api/2.0/sql/statements --json '{\"statement\":\"SELECT 1\"}'"
    " --json '{\"statement\":\"SELECT 2\"}'",
    "echo 1 | xargs Databricks clusters delete",
    "find . -exec DATABRICKS fs rm {} \\;",
    "uv run DBT run -t dev",
    "databricks jobs --idempotency-token list run-now 123",
    "databricks repos --branch list update 123",
    "databricks apps --source-code-path get deploy myapp",
    "databricks jobs --idempotency-token list run-now 123 | jq .",
    "databricks repos --branch list update 123 | jq .",
    "databricks apps --source-code-path get deploy myapp | jq .",
    "databricks experimental aitools tools --x discover-schema query 'SELECT 1'",
    "databricks sync list /Workspace/x",
    "databricks jobs --a --b list run-now 123",
    "databricks jobs --a --b list run-now 123 | jq .",
    "databricks fs --overwrite list cp dbfs:/b",
    "databricks fs --overwrite get cp dbfs:/Volumes/a/b/c/x",
    "databricks bundle --full-refresh-all list run",
    "databricks workspace --overwrite list import /Workspace/x",
    "databricks bundle --auto-approve list deploy",
    "databricks psql list -- -c 'select 1'",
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
    "databricks bundle --help",
    "databricks bundle deploy --help",
    "databricks catalogs list --help",
    "databricks clusters delete -h",
    "databricks jobs list-runs",
    "databricks permissions get-permission-levels jobs 1",
    "databricks account users list",
    "databricks current-user me",
    "databricks fs ls dbfs:/x",
    "databricks fs cat dbfs:/x",
    "databricks workspace list /Users",
    "databricks workspace export /Users/x/nb",
    "databricks workspace get-status /Users/x",
    "databricks auth profiles",
    "databricks version",
    "databricks jobs list --limit 5",
    "databricks -p DEFAULT catalogs list",
    "databricks --debug catalogs list",
    "databricks jobs list --limit 5 | jq .",
    "databricks --version",
    "databricks",
    "databricks tables list main s | jq .",
    "ALLOW_DATABRICKS_RUN=1 databricks experimental aitools tools discover-schema x 2>&1 | grep -i y",
    "databricks catalogs list 2>/dev/null | head -5 && echo done",
    "databricks catalogs list > /dev/null 2>&1",
    "FOO=1 databricks catalogs list",
    "databricks api post /api/2.0/sql/statements --json '{\"statement\": \"SELECT 1\", \"warehouse_id\": \"w\"}'",
]

PASS = [
    "ls",
    'gh pr create --title "fix: x" --body "Ran dbt test"',
    'git commit -m "docs: explain dbt run"',
    COMMIT_HEREDOC,
    "grep -r 'databricks bundle deploy' .",
    "dbt deps",
    "dbt --version",
    "dbt ls",
    "echo 'unclosed",
    "uv run --directory dbt pytest",
    "uv run --project dbt dbt deps",
    "poetry -C dbt run pytest",
    "python3 -m pytest dbt tests/",
    "find dbt -name '*.sql'",
    "find . -name dbt",
    "find . -type d -name databricks",
    "dbt run --help",
    'git commit -m "fix: \\`dbt run\\`"',
    "mkdir -p prod/x",
    "DATABRICKS_HOST=x databricks catalogs list",
    "databricks catalogs list | tee out.txt",
    "DBT_TARGET=dev databricks catalogs list",
    "HOME=/tmp/x databricks catalogs list",
    "XDG_CONFIG_HOME=/tmp/x databricks catalogs list | jq .",
    "databricks catalogs list > out.txt",
    "databricks catalogs list 2>&1 >> out.txt",
    "databricks catalogs list &> out.txt",
    "echo $'\\'' ; databricks catalogs list ; #'",
    "databricks catalogs list # x",
    "timeout 60 databricks catalogs list",
    "PATH=.; databricks catalogs list",
    "./evil/databricks catalogs list",
    "/usr/bin/time -o P databricks catalogs list",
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

    def test_delete_deny(self):
        for cmd in DELETE_DENY:
            self.assertEqual(decision(cmd), "deny", cmd)

    def test_delete_deny_message(self):
        out = run_hook(json.dumps({"tool_name": "Bash", "tool_input": {"command": "databricks clusters delete 1"}}))
        reason = json.loads(out.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("clusters delete", reason)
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
        for sql, expected in (("SELECT * FROM t LIMIT 5", "allow"), ("DELETE FROM t", "deny"),
                              ("UPDATE t SET a = 1", "ask")):
            with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False) as handle:
                handle.write(sql)
            self.addCleanup(Path(handle.name).unlink)
            for flag in (f"--file {handle.name}", f"--file={handle.name}", f"-f {handle.name}"):
                self.assertEqual(decision(f"databricks experimental aitools tools query {flag}"), expected, flag)

    def test_relative_sql_file_after_cd(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        Path(tmp, "sub").mkdir()
        Path(tmp, "q.sql").write_text("SELECT 1")
        Path(tmp, "sub", "q.sql").write_text("DROP TABLE x")
        Path(tmp, "j.json").write_text(json.dumps({"statement": "SELECT 1"}))
        Path(tmp, "sub", "j.json").write_text(json.dumps({"statement": "DROP TABLE x"}))
        for command, expected in (
                (Q + "--file q.sql", "allow"),
                ("cd sub && " + Q + "--file q.sql", "ask"),
                ("pushd sub && " + Q + "--file q.sql", "ask"),
                ("env -C sub " + Q + "--file q.sql", "ask"),
                ("env --chdir=sub " + Q + "--file q.sql", "ask"),
                ("sudo -D sub " + Q + "--file q.sql", "ask"),
                ("cd sub && " + Q + f"--file {tmp}/q.sql", "allow"),
                (Q + "--file q.sql --file sub/q.sql", "deny"),
                (Q + "--file q.sql -f q.sql", "ask"),
                (Q + '--file q.sql "SELECT 2"', "ask"),
                ("cd sub && databricks api post /api/2.0/sql/statements --json @j.json", "ask"),
                ("databricks api post /api/2.0/sql/statements --json @j.json", "allow"),
        ):
            with self.subTest(command=command):
                self.assertEqual(decision(command, cwd=tmp), expected)

    def test_sql_statements_json_file(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        command = "databricks api post /api/2.0/sql/statements --json @s.json"
        for sql, expected in (("SELECT 1", "allow"), ("DROP TABLE t", "deny"), ("INSERT INTO t VALUES (1)", "ask")):
            Path(tmp, "s.json").write_text(json.dumps({"statement": sql, "warehouse_id": "w"}))
            self.assertEqual(decision(command, cwd=tmp), expected, sql)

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


class InternalError(unittest.TestCase):
    def run_main(self, command):
        """Run main in this process with a classify that raises. Return the printed text."""
        spec = importlib.util.spec_from_file_location("databricks_guard", HOOK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        def boom(env, argv, cwd):
            raise KeyError("x")

        module.classify = boom
        payload = json.dumps({"tool_name": "Bash", "cwd": "/", "tool_input": {"command": command}})
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(payload)), contextlib.redirect_stdout(out):
            try:
                module.main()
            except SystemExit:
                pass
        return out.getvalue()

    def test_error_asks_for_a_trigger_command(self):
        hook = json.loads(self.run_main("databricks catalogs list"))["hookSpecificOutput"]
        self.assertEqual(hook["permissionDecision"], "ask")
        self.assertIn("KeyError", hook["permissionDecisionReason"])

    def test_error_prints_nothing_for_other_commands(self):
        self.assertEqual(self.run_main("ls"), "")


QUERY = 'databricks -p DEFAULT experimental aitools tools query "SELECT 1 LIMIT 1"'
Q = "databricks experimental aitools tools query "
STATEMENTS = "databricks api post /api/2.0/sql/statements --json '{{\"statement\": \"{sql}\"}}'"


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

    def test_first_use_reason_names_the_key(self):
        payload = {"tool_name": "Bash", "session_id": "S", "tool_input": {"command": "databricks jobs submit"}}
        out = json.loads(run_hook(json.dumps(payload), tmpdir=self.tmp).stdout)["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "ask")
        self.assertIn("databricks:<none>:jobs submit:<none>", out["permissionDecisionReason"])
        self.assertNotIn("\u2014", out["permissionDecisionReason"])

    def test_session_kinds(self):
        for approved, same, others in (
                ("databricks -p DEFAULT bundle deploy -t dev",
                 "databricks bundle deploy --target=dev --profile DEFAULT",
                 ["databricks -p STAGING bundle deploy -t dev", "databricks -p DEFAULT bundle deploy -t stg",
                  "databricks -p DEFAULT bundle run -t dev x"]),
                ("databricks jobs submit --json @a.json", "databricks jobs submit --json @b.json",
                 ["databricks jobs run-now 1", "databricks -p X jobs submit --json @a.json"]),
                ("databricks jobs reset --json '{\"job_id\": 1}'", "databricks jobs reset --json '{\"job_id\": 1}'",
                 ["databricks jobs reset --json '{\"job_id\": 2}'", "databricks jobs update --json '{\"job_id\": 1}'"]),
                ("databricks api post /api/2.1/jobs/run-now", "databricks api POST /api/2.1/jobs/run-now",
                 ["databricks api put /api/2.1/jobs/run-now", "databricks -p X api post /api/2.1/jobs/run-now"]),
                (Q + '"INSERT INTO t VALUES (1)"', Q + '"insert into u select * from s"',
                 [Q + '"INSERT INTO t VALUES (1); UPDATE t SET a = 2"', Q + '"INSERT OVERWRITE t SELECT 1"',
                  "databricks -p X experimental aitools tools query \"INSERT INTO t VALUES (1)\""]),
                (Q + '"WITH x AS (SELECT 1) MERGE INTO t USING x ON 1=1 WHEN MATCHED THEN UPDATE SET a = 1"',
                 Q + '"MERGE INTO u USING s ON 1=1 WHEN NOT MATCHED THEN INSERT *"', [Q + '"OPTIMIZE t"']),
                (STATEMENTS.format(sql="CREATE TABLE t (a INT)"), Q + '"CREATE VIEW v AS SELECT 1"',
                 [STATEMENTS.format(sql="GRANT SELECT ON t TO u"), Q + '"CREATE OR REPLACE TABLE t AS SELECT 1"']),
                (Q + '"CREATE OR REPLACE TABLE t AS SELECT 1"', Q + '"create  or  replace view v as select 1"',
                 [Q + '"INSERT OVERWRITE t SELECT 1"',
                  Q + '"INSERT INTO t REPLACE WHERE true SELECT * FROM t WHERE false"']),
                (Q + '"INSERT INTO t REPLACE WHERE a = 1 SELECT 1"', Q + '"INSERT INTO t REPLACE USING (a) SELECT 1"',
                 [Q + '"INSERT OVERWRITE t SELECT 1"']),
                ("databricks bundle deployment bind a b", "databricks bundle deployment bind a b",
                 ["databricks bundle deployment unbind a", "databricks bundle deployment bind c d"]),
                ("databricks bundle deploy -t dev", "databricks bundle deploy --target dev",
                 ["databricks bundle deploy -t dev --auto-approve", "databricks bundle deploy -t dev --force",
                  "databricks bundle deploy -t dev --force-lock",
                  "databricks bundle deploy -t dev --var catalog=prod_catalog",
                  "databricks bundle deploy -t dev --var=catalog=prod_catalog"]),
                ("databricks pipelines start-update p1", "databricks pipelines start-update p1 -o json",
                 ["databricks pipelines start-update p1 --full-refresh",
                  "databricks pipelines start-update p1 --full-refresh=true"]),
                ("databricks bundle run -t dev pipe", "databricks bundle run pipe -t dev",
                 ["databricks bundle run -t dev pipe --full-refresh-all"]),
                ("databricks psql inst -- -c 'select 1'", "databricks psql inst -- -c 'select 1'",
                 ["databricks psql inst -- -c 'select 2'", "databricks psql other -- -c 'select 1'"]),
                ("databricks -p LB psql inst -- -c 'insert into t values (1)'",
                 "databricks -p LB psql inst -- --command='INSERT INTO u SELECT 1'",
                 ["databricks -p LB psql inst -- -c 'update t set a = 1'",
                  "databricks -p LB psql inst2 -- -c 'insert into t values (1)'"]),
                ("dbt run --target dev", "uv run dbt run -t dev",
                 ["dbt build --target dev", "dbt run -t dev --full-refresh", "DBT_PROFILES_DIR=x dbt run -t dev"]),
                ("dbt run-operation grant_all -t dev", "dbt run-operation grant_all --target dev",
                 ["dbt run-operation drop_all -t dev"]),
                ("DBT_PROFILES_DIR=x dbt show -t dev", "DBT_PROFILES_DIR=x dbt compile -t dev",
                 ["dbt show -t dev", "DBT_PROFILES_DIR=y dbt show -t dev"]),
        ):
            with self.subTest(approved=approved):
                self.assertEqual(self.hook(approved), "ask")
                self.assertEqual(self.hook(same), "ask")
                self.record(approved)
                self.assertEqual(self.hook(approved), "allow")
                self.assertEqual(self.hook(same), "allow")
                for other in others:
                    self.assertEqual(self.hook(other), "ask", other)
        self.assertEqual(self.hook("dbt show --target dev"), "ask")

    def test_dbt_show_inline(self):
        self.record("dbt test -t dev")
        self.assertEqual(self.hook("dbt show -t dev"), "allow")
        self.assertEqual(self.hook("dbt show -t dev --inline 'select 1'"), "ask")
        self.assertEqual(self.hook("dbt show -t dev --inline 'drop table x'"), "deny")
        self.record("dbt show -t dev --inline 'select 1'")
        self.assertEqual(self.hook("dbt show -t dev --inline='select 2'"), "allow")
        self.assertEqual(self.hook("dbt show -t stg --inline 'select 1'"), "ask")
        for sql in ("CREATE OR REPLACE TABLE t AS SELECT 1", "INSERT OVERWRITE t SELECT 1", "UPDATE t SET a = 1"):
            self.assertEqual(self.hook(f"dbt show -t dev --inline '{sql}'"), "ask", sql)

    def test_psql(self):
        self.record("databricks psql inst -- -c 'select 1'")
        self.assertEqual(self.hook("databricks psql inst -- -c 'select 1'"), "allow")
        self.assertEqual(self.hook("databricks psql inst -- -c 'DROP TABLE t'"), "deny")
        self.assertEqual(self.hook("databricks psql inst -- -c 'insert into t values (1)'"), "ask")
        self.assertEqual(self.hook("echo 'drop table t' | databricks psql inst"), "ask")
        self.record(Q + '"INSERT INTO t VALUES (1)"')
        self.assertEqual(self.hook("databricks psql inst -- -c 'insert into t values (1)'"), "ask")
        self.record("databricks psql inst -- -c 'insert into t values (1)'")
        self.assertEqual(self.hook("databricks psql inst -- -c 'insert into u values (2)'"), "allow")
        self.assertEqual(self.hook("databricks psql instB -- -c 'insert into t values (1)'"), "ask")
        self.assertEqual(self.hook("databricks -- psql inst -c 'insert into t values (1)'"), "ask")

    def test_bundle_var_env_does_not_allow(self):
        self.record("databricks bundle deploy -t dev")
        self.assertEqual(self.hook("databricks bundle deploy -t dev"), "allow")
        self.assertIsNone(self.hook("BUNDLE_VAR_catalog=prod_catalog databricks bundle deploy -t dev"))

    def test_quoted_substitution_records_nothing(self):
        for cmd in ("echo '$(databricks bundle deploy)'", "echo '`dbt run`'", 'echo "\\$(dbt run)"',
                    "echo \\`dbt run\\`", "echo x # $(dbt run)", "echo x #`dbt run`"):
            self.hook(cmd, record=True)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_approved_dbt_env_and_redirect(self):
        self.record("DBT_PROFILES_DIR=x dbt show --target dev")
        self.assertEqual(self.hook("DBT_PROFILES_DIR=x dbt show --target dev"), "allow")
        self.assertIsNone(self.hook("DBT_TARGET=dev DBT_PROFILES_DIR=x dbt show --target dev"))
        self.record("dbt show --target dev")
        self.assertIsNone(self.hook("HOME=/tmp/x dbt show --target dev"))
        self.assertIsNone(self.hook("dbt show --target dev > out.txt"))
        self.assertEqual(self.hook("dbt show --target dev 2>/dev/null"), "allow")
        self.assertIsNone(self.hook("timeout 60 dbt show --target dev"))
        self.assertIsNone(self.hook("dbt show --target dev # x"))

    def test_repeated_flag_prod_denies_after_dev_approval(self):
        self.record("databricks -p dev bundle deploy -t dev")
        self.record("dbt run -t dev")
        self.assertEqual(self.hook("databricks -p dev bundle deploy -t dev"), "allow")
        for cmd in ("databricks -p dev -p PROD bundle deploy -t dev", "databricks -p dev bundle deploy -t dev -t prod",
                    "dbt run -t dev -t prod", "dbt run -t dev --target prod"):
            self.assertEqual(self.hook(cmd), "deny", cmd)
        self.assertEqual(self.hook("databricks -p x -p dev bundle deploy -t y -t dev"), "allow")

    def test_deletes_deny_after_any_record(self):
        for cmd in ("databricks bundle deploy", Q + '"INSERT INTO t VALUES (1)"', "dbt run",
                    "databricks api post /x", Q + '"DROP TABLE t"', "databricks clusters delete 1"):
            self.record(cmd)
        for cmd in DELETE_DENY:
            self.assertEqual(self.hook(cmd), "deny", cmd)

    def test_ask_each_time_kinds_are_not_recorded(self):
        for cmd in ("echo x | xargs dbt run", "find . -exec databricks bundle deploy \\;",
                    Q + "--file /nonexistent/q.sql", Q + '""', Q + "\"SELECT 'a\\\\' FROM t\"",
                    "databricks api post /api/2.0/sql/statements --json 'not json'", "databricks psql inst",
                    "databricks psql inst -- -f q.sql", "databricks psql inst -- -c '\\! ls'",
                    "databricks jobs --a --b list run-now 123", "databricks jobs reset --json @j.json",
                    "databricks jobs reset --json=@j.json", "databricks workspace import /x --file f",
                    "databricks workspace import /x -f f", "databricks fs cp @x dbfs:/y"):
            self.record(cmd)
            self.assertEqual(self.hook(cmd), "ask", cmd)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_dbt_approval_is_per_target(self):
        self.record("dbt test --target dev")
        self.assertEqual(self.hook("dbt show --target dev"), "allow")
        self.assertEqual(self.hook("uv run dbt compile -t dev"), "allow")
        self.assertEqual(self.hook("dbt run --target dev"), "ask")
        self.assertEqual(self.hook("dbt test --target stg"), "ask")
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
