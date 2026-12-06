import io
import json
import re
import os
import tempfile
import unittest

from librepycalc.agent import cli, config, grok, proposal, session


class FakeSheet(object):
    def __init__(self, cells):
        self.cells = dict(cells)
        self.writes = []

    def read(self, range_name):
        return [[1, 2], [3, None]]

    def read_cell(self, name):
        return self.cells.get(name)

    def write(self, name, value):
        self.writes.append((name, value))
        self.cells[name] = value


class FakeTransport(object):
    def __init__(self, status=200, content=None, raw=None, error=None):
        self.calls = []
        self.status, self.error = status, error
        self.raw = raw if raw is not None else json.dumps({"choices": [{"message": {"content": content}}]}).encode()

    def __call__(self, url, headers, body, timeout):
        self.calls.append((url, headers, json.loads(body.decode()), timeout))
        if self.error:
            raise self.error
        return self.status, self.raw


def reply(**kw):
    base = {"explanation": "Sum of B", "writes": [{"cell": "c1", "value": 5}], "python": "print(1)"}
    base.update(kw)
    return json.dumps(base)


CFG = config.GrokConfig("sk-secret", "grok-4.7", "https://api.x.ai/v1", 30.0)


class ConfigTest(unittest.TestCase):
    def test_no_key_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"LIBREPYCALC_CONFIG": os.path.join(tmp, "none.json")}
            with self.assertRaises(config.ConfigError) as ctx:
                config.load(env)
        self.assertIn("XAI_API_KEY", str(ctx.exception))
        self.assertIn("Nothing was sent", str(ctx.exception))

    def test_env_key_and_defaults(self):
        cfg = config.load({"XAI_API_KEY": " k ", "LIBREPYCALC_CONFIG": "/nonexistent/x.json"})
        self.assertEqual((cfg.api_key, cfg.model, cfg.base_url), ("k", "grok-4.7", "https://api.x.ai/v1"))
        self.assertNotIn("k ", repr(cfg))
        self.assertIn("hidden", repr(cfg))

    def test_file_key_and_env_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "grok.json")
            with open(path, "w") as handle:
                json.dump({"api_key": "filekey", "model": "grok-4.6", "timeout": 5}, handle)
            cfg = config.load({"LIBREPYCALC_CONFIG": path})
            self.assertEqual((cfg.api_key, cfg.model, cfg.timeout), ("filekey", "grok-4.6", 5.0))
            cfg = config.load({"LIBREPYCALC_CONFIG": path, "XAI_API_KEY": "envkey", "XAI_MODEL": "m"})
            self.assertEqual((cfg.api_key, cfg.model), ("envkey", "m"))

    def test_bad_base_url_and_timeout(self):
        with self.assertRaises(config.ConfigError):
            config.load({"XAI_API_KEY": "k", "XAI_BASE_URL": "http://example.com", "LIBREPYCALC_CONFIG": "/x"})
        with self.assertRaises(config.ConfigError):
            config.load({"XAI_API_KEY": "k", "XAI_TIMEOUT": "0", "LIBREPYCALC_CONFIG": "/x"})

    def test_default_config_path_is_outside_a_repo(self):
        path = config.config_path({"XDG_CONFIG_HOME": "/home/u/.config"})
        self.assertEqual(path, "/home/u/.config/librepycalc/grok.json")


class GrokClientTest(unittest.TestCase):
    def test_request_shape(self):
        t = FakeTransport(content="hi")
        self.assertEqual(grok.chat(CFG, [{"role": "user", "content": "x"}], t), "hi")
        url, headers, body, timeout = t.calls[0]
        self.assertEqual(url, "https://api.x.ai/v1/chat/completions")
        self.assertEqual(headers["Authorization"], "Bearer sk-secret")
        self.assertEqual((body["model"], timeout), ("grok-4.7", 30.0))

    def test_http_errors_do_not_leak_the_key(self):
        for status in (401, 429, 500):
            with self.assertRaises(grok.GrokError) as ctx:
                grok.chat(CFG, [], FakeTransport(status=status, raw=b"{}"))
            self.assertNotIn("sk-secret", str(ctx.exception))

    def test_network_failure_and_bad_reply(self):
        with self.assertRaises(grok.GrokError):
            grok.chat(CFG, [], FakeTransport(error=grok.GrokError("could not reach the Grok API: URLError")))
        with self.assertRaises(grok.GrokError):
            grok.chat(CFG, [], FakeTransport(raw=b"not json"))
        with self.assertRaises(grok.GrokError):
            grok.chat(CFG, [], FakeTransport(content="  "))


class ProposalTest(unittest.TestCase):
    def test_parse_normalizes_and_keeps_code_as_text(self):
        p = proposal.parse("```json\n" + reply() + "\n```")
        self.assertEqual(p["writes"], [{"cell": "C1", "value": 5}])
        self.assertEqual(p["python"], "print(1)")

    def test_parse_finds_json_inside_prose(self):
        self.assertEqual(proposal.parse("Sure! " + reply() + " Hope that helps")["explanation"], "Sum of B")

    def test_rejects_bad_replies(self):
        bad = [
            "no json at all",
            "[1, 2]",
            reply(writes="C1"),
            reply(writes=[{"cell": "Sheet1.A1", "value": 1}]),
            reply(writes=[{"cell": "A1", "value": [1]}]),
            reply(writes=[{"cell": "A1", "value": True}]),
            reply(writes=[{"cell": "A1", "value": 1}, {"cell": "a1", "value": 2}]),
            reply(writes=[{"cell": "A%d" % i, "value": i} for i in range(1, 502)]),
            reply(python=5),
        ]
        for text in bad:
            with self.assertRaises(proposal.ProposalError, msg=text[:40]):
                proposal.parse(text)

    def test_render_says_python_is_not_run(self):
        p = proposal.parse(reply())
        text = proposal.render(p, {"C1": None})
        self.assertIn("C1: None -> 5", text)
        self.assertIn("NOT run", text)


class SessionTest(unittest.TestCase):
    def test_ask_sends_the_range_and_writes_nothing(self):
        sheet, t = FakeSheet({}), FakeTransport(content=reply())
        p = session.ask(sheet, "A1:B2", "sum B", CFG, t)
        self.assertEqual(sheet.writes, [])
        user = t.calls[0][2]["messages"][1]["content"]
        self.assertIn("sum B", user)
        self.assertIn("[[1, 2], [3, null]]", user)
        self.assertEqual(p["writes"][0]["cell"], "C1")

    def test_no_key_means_no_network_call(self):
        t = FakeTransport(content=reply())
        old = os.environ.pop("XAI_API_KEY", None)
        os.environ["LIBREPYCALC_CONFIG"] = "/nonexistent/grok.json"
        try:
            with self.assertRaises(config.ConfigError):
                session.ask(FakeSheet({}), "A1:B2", "x", None, t)
        finally:
            os.environ.pop("LIBREPYCALC_CONFIG")
            if old is not None:
                os.environ["XAI_API_KEY"] = old
        self.assertEqual(t.calls, [])

    def test_empty_prompt_is_rejected_before_any_call(self):
        t = FakeTransport(content=reply())
        with self.assertRaises(ValueError):
            session.ask(FakeSheet({}), "A1", "  ", CFG, t)
        self.assertEqual(t.calls, [])

    def test_declined_proposal_writes_nothing(self):
        sheet = FakeSheet({"C1": 9})
        p = proposal.parse(reply())
        shown = []
        n = session.review_and_apply(sheet, p, lambda text: shown.append(text) or False)
        self.assertEqual((n, sheet.writes), (0, []))
        self.assertIn("C1: 9 -> 5", shown[0])

    def test_approved_proposal_writes_only_listed_cells(self):
        sheet = FakeSheet({})
        p = proposal.parse(reply(writes=[{"cell": "C1", "value": "=PY('x')"}, {"cell": "C2", "value": 2}]))
        self.assertEqual(session.review_and_apply(sheet, p, lambda text: True), 2)
        # A formula-looking string is handed to write() as plain text; the bridge uses setString.
        self.assertEqual(sheet.writes, [("C1", "=PY('x')"), ("C2", 2)])


class CliTest(unittest.TestCase):
    def setUp(self):
        self.env = {k: os.environ.get(k) for k in ("XAI_API_KEY", "LIBREPYCALC_CONFIG")}
        os.environ["LIBREPYCALC_CONFIG"] = "/nonexistent/grok.json"
        os.environ["XAI_API_KEY"] = "sk-secret"

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def run_cli(self, argv, sheet, t, approve=lambda text: False):
        out = io.StringIO()
        code = cli.run(argv, sheet=sheet, transport=t, approve=approve, out=out)
        return code, out.getvalue()

    def test_missing_key_exits_2_without_network(self):
        os.environ.pop("XAI_API_KEY")
        t = FakeTransport(content=reply())
        code, text = self.run_cli(["ask", "--range", "A1:B2", "--prompt", "x"], FakeSheet({}), t)
        self.assertEqual(code, 2)
        self.assertIn("No Grok API key", text)
        self.assertEqual(t.calls, [])

    def test_status_hides_key(self):
        code, text = self.run_cli(["status"], None, None)
        self.assertEqual(code, 0)
        self.assertNotIn("sk-secret", text)

    def test_dry_run_never_writes(self):
        sheet = FakeSheet({})
        code, text = self.run_cli(["ask", "--range", "A1:B2", "--prompt", "x", "--dry-run"], sheet,
                                  FakeTransport(content=reply()))
        self.assertEqual((code, sheet.writes), (0, []))
        self.assertIn("Proposed changes", text)

    def test_default_asks_and_declines(self):
        sheet = FakeSheet({})
        code, text = self.run_cli(["ask", "--range", "A1:B2", "--prompt", "x"], sheet, FakeTransport(content=reply()))
        self.assertEqual((code, sheet.writes), (0, []))
        self.assertIn("Nothing was written", text)

    def test_approve_writes(self):
        sheet = FakeSheet({})
        code, text = self.run_cli(["ask", "--range", "A1:B2", "--prompt", "x"], sheet,
                                  FakeTransport(content=reply()), approve=lambda t: True)
        self.assertEqual((code, sheet.writes), (0, [("C1", 5)]))

    def test_api_error_exits_1_and_hides_key(self):
        code, text = self.run_cli(["ask", "--range", "A1:B2", "--prompt", "x"], FakeSheet({}),
                                  FakeTransport(status=401, raw=b"{}"))
        self.assertEqual(code, 1)
        self.assertIn("rejected the key", text)
        self.assertNotIn("sk-secret", text)

    def test_bad_reply_exits_1_and_writes_nothing(self):
        sheet = FakeSheet({})
        code, text = self.run_cli(["ask", "--range", "A1:B2", "--prompt", "x", "--yes"], sheet,
                                  FakeTransport(content="I cannot do that"))
        self.assertEqual((code, sheet.writes), (1, []))


class IsolationTest(unittest.TestCase):
    def test_agent_never_executes_returned_code_or_sets_formulas(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        base = os.path.join(here, "src", "librepycalc", "agent")
        for name in os.listdir(base):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(base, name)) as handle:
                src = handle.read()
            for banned in ("exec(", "eval(", "subprocess", "os.system", "setFormula", "setDataArray"):
                self.assertNotIn(banned, src, "{0} uses {1}".format(name, banned))

    def test_only_unobridge_imports_uno(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        base = os.path.join(here, "src", "librepycalc", "agent")
        for name in os.listdir(base):
            if name.endswith(".py") and name != "unobridge.py":
                with open(os.path.join(base, name)) as handle:
                    self.assertIsNone(re.search(r"import uno\b", handle.read()), name)


if __name__ == "__main__":
    unittest.main()
