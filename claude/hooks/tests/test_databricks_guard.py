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
    'databricks -p DEFAULT experimental aitools tools query "SELECT 1 LIMIT 1"',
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
    'databricks experimental aitools tools query "SELECT * FROM t"',
    "databricks experimental aitools tools query \"SELECT * FROM t WHERE note = 'limit 5'\"",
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
    'databricks experimental aitools tools query "SELECT a FROM t -- limit 10"',
    'databricks experimental aitools tools query "SELECT a FROM t /* limit 10 */"',
    'databricks experimental aitools tools query --warehouse abc "SELECT * FROM t"',
    "ALLOW_DATABRICKS_RUN=1 databricks bundle deploy",
    'databricks experimental aitools tools query "SELECT * FROM t LIMIT 10"',
    'databricks experimental aitools tools query "DESCRIBE TABLE t"',
    'databricks experimental aitools tools query "SELECT count(*) FROM t"',
    'databricks experimental aitools tools query "SELECT * FROM t LIMIT 10 OFFSET 5"',
    'databricks experimental aitools tools query --warehouse-id abc "SELECT 1 LIMIT 1"',
    'databricks experimental aitools tools query --warehouse abc "SELECT 1 LIMIT 1"',
    "databricks genie ask 'how many rows'",
    "dbt compile --target dev",
    "uv run dbt show -s m",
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
    "databricks --profile production jobs list",
    "databricks -p PRODUCTION_X jobs list",
    "databricks --profile=PROD_X jobs list",
    "databricks -pDEFAULT jobs list",
    "databricks -p=DEFAULT jobs list",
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

    def test_pass(self):
        for cmd in PASS:
            self.assertIsNone(decision(cmd), cmd)

    def test_query_file(self):
        with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False) as handle:
            handle.write("SELECT * FROM t LIMIT 5")
        for flag in (f"--file {handle.name}", f"--file={handle.name}"):
            self.assertEqual(decision(f"databricks experimental aitools tools query {flag}"), "ask", flag)
        Path(handle.name).unlink()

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

    def test_first_query_asks_with_key_in_reason(self):
        payload = {"tool_name": "Bash", "session_id": "S", "tool_input": {"command": QUERY.replace("DEFAULT", "STAGING")}}
        out = json.loads(run_hook(json.dumps(payload), tmpdir=self.tmp).stdout)["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "ask")
        self.assertIn("STAGING", out["permissionDecisionReason"])

    def test_query_approval_is_per_profile_and_session(self):
        self.record(QUERY)
        self.assertEqual(self.hook('databricks -p DEFAULT experimental aitools tools query "DESCRIBE t"'), "allow")
        self.assertEqual(self.hook('databricks --profile=DEFAULT experimental aitools tools query "SHOW TABLES"'),
                         "allow")
        self.assertEqual(self.hook('databricks -pDEFAULT experimental aitools tools query "SHOW TABLES"'), "allow")
        self.assertEqual(self.hook('databricks -p=DEFAULT experimental aitools tools query "SHOW TABLES"'), "allow")
        self.assertEqual(self.hook(QUERY.replace("DEFAULT", "STAGING")), "ask")
        self.assertEqual(self.hook(QUERY.replace("-p DEFAULT ", "")), "ask")
        self.assertEqual(self.hook(QUERY, session_id="T"), "ask")
        self.assertEqual(self.hook('databricks -p DEFAULT experimental aitools tools query "SELECT * FROM t"'), "ask")
        self.assertEqual(self.hook("databricks -p DEFAULT bundle deploy"), "ask")

    def test_genie_shares_the_query_key(self):
        self.record("databricks -p DEFAULT genie ask 'how many rows'")
        self.assertEqual(self.hook(QUERY), "allow")
        self.assertEqual(self.hook("databricks -p STAGING genie ask 'q'"), "ask")

    def test_always_ask_kinds_are_not_recorded(self):
        self.record("databricks -p DEFAULT bundle deploy")
        self.record('databricks -p DEFAULT experimental aitools tools query "SELECT * FROM t"')
        self.record("dbt run --target dev")
        self.assertEqual(self.hook("databricks -p DEFAULT bundle deploy"), "ask")
        self.assertEqual(self.hook(QUERY), "ask")
        self.assertEqual(self.hook("dbt show --target dev"), "ask")

    def test_dbt_approval_is_per_target(self):
        self.record("dbt test --target dev")
        self.assertEqual(self.hook("dbt show --target dev"), "allow")
        self.assertEqual(self.hook("uv run dbt compile -t dev"), "allow")
        self.assertEqual(self.hook("dbt run --target dev"), "ask")
        self.assertEqual(self.hook("dbt test --target prod"), "ask")
        self.assertEqual(self.hook("dbt test"), "ask")

    def test_mixed_lines(self):
        self.record(QUERY)
        self.assertIsNone(self.hook(QUERY + " && rm -rf x"))
        self.assertIsNone(self.hook("DATABRICKS_HOST=x " + QUERY))
        self.assertEqual(self.hook(QUERY + " && databricks bundle deploy"), "ask")
        self.assertIsNone(self.hook("ls"))

    def test_env_profile_is_part_of_the_key(self):
        self.record("DATABRICKS_CONFIG_PROFILE=STAGING " + QUERY.replace("-p DEFAULT ", ""))
        self.assertEqual(self.hook(QUERY.replace("-p DEFAULT ", "")), "ask")
        self.assertEqual(self.hook(QUERY.replace("DEFAULT", "STAGING")), "allow")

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
        self.record(QUERY, session_id="../x")
        self.record(QUERY, session_id="")
        self.assertEqual(os.listdir(self.tmp), [])
        self.assertEqual(self.hook(QUERY, session_id="../x"), "ask")
        self.assertEqual(self.hook(QUERY, session_id=None), "ask")

    def test_record_ignores_bad_input(self):
        self.assertEqual(run_hook("not json", record=True, tmpdir=self.tmp).stdout, "")
        self.assertEqual(os.listdir(self.tmp), [])
