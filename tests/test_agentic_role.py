import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / ".devcontainer" / "agentic-role.py"

FAKE = r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
name = Path(sys.argv[0]).name
args = sys.argv[1:]
case = os.environ["TEST_CASE"]
if name == "claude" and case == "api":
    assert os.environ.get("AGENTIC_CLAUDE_DESIGN") == "1"
    sys.exit(1)
Path(os.environ["TEST_CAPTURE"]).write_text(json.dumps({
    "name": name, "args": args, "stdin": sys.stdin.read(),
    "has_proxy": "ANTHROPIC_BASE_URL" in os.environ,
    "has_api_key": "OPENAI_API_KEY" in os.environ or "ANTHROPIC_API_KEY" in os.environ,
    "disable_fallback": os.environ.get("CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK"),
    "effort_env": os.environ.get("CLAUDE_CODE_EFFORT_LEVEL"),
    "scripted_review": os.environ.get("AGENTIC_CODEX_REVIEW"),
    "scripted_design": os.environ.get("AGENTIC_CLAUDE_DESIGN")
}))
if name == "claude":
    model=args[args.index("--model")+1]
    actual="claude-sonnet-5-6" if model=="sonnet[1m]" else model
    if case=="wrong_model":
        actual="claude-sonnet-5"
    data={"type":"result", "subtype":"success", "is_error":case == "design_error",
          "session_id":"designer-1", "result":"# Design","modelUsage":{actual:{"inputTokens":1}}}
    if "stream-json" in args:
        print(json.dumps({"type":"system","subtype":"init","model":actual,"session_id":"designer-1"}))
        if case!="no_model_evidence":
            main="claude-sonnet-5" if case=="late_fallback" else actual
            print(json.dumps({"type":"assistant","parent_tool_use_id":None,
                              "message":{"model":main,"content":[{"type":"text","text":"# Design"}]}}))
    print(json.dumps(data))
    sys.exit(0)
def emit(obj):
    print(json.dumps(obj))
emit({"type":"thread.started", "thread_id":"reviewer-1"})
emit({"type":"turn.started"})
if case == "error_event":
    emit({"type":"error","message":"rate limit"})
if case == "failed":
    emit({"type":"turn.failed", "error":{"message":"quota"}})
    sys.exit(1)
review = {"candidate":"abc123", "verdict":"APPROVE", "summary":"Checked candidate", "findings":[]}
if case in ("fix", "contradiction"):
    review["findings"] = [{"severity":"important", "location":"src/a:1", "problem":"Bug", "recommendation":"Fix"}]
    if case == "fix":
        review["verdict"] = "NEEDS_FIXES"
if case == "wrong_candidate":
    review["candidate"] = "old"
if case == "blocked":
    review["verdict"] = "BLOCKED"
message = "APPROVE" if case == "malformed" else json.dumps(review)
if case == "duplicate":
    message = message[:-1] + ', "verdict": "APPROVE"}'
emit({"type":"item.completed", "item":{"type":"agent_message","text":message}})
if case != "incomplete":
    emit({"type":"turn.completed", "usage":{}})
if case == "nonzero":
    sys.exit(1)
"""

class RoleTests(unittest.TestCase):
    def invoke(self, role, case="ok", resume=None, effort=None, overrides=None, model=None, sandbox=None):
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            for name in ("claude", "codex"):
                p = d / name
                p.write_text(FAKE)
                p.chmod(0o755)
            capture = d / "capture"
            env = dict(os.environ, PATH=str(d)+os.pathsep+os.environ["PATH"],
                       TEST_CASE=case, TEST_CAPTURE=str(capture),
                       ANTHROPIC_BASE_URL="https://invalid.example", ANTHROPIC_API_KEY="test",
                       OPENAI_API_KEY="test")
            env.pop("AGENTIC_DESIGN_EFFORT", None)
            env.pop("AGENTIC_REVIEW_EFFORT", None)
            env.pop("AGENTIC_DESIGN_MODEL", None)
            env.pop("AGENTIC_REVIEW_MODEL", None)
            env.pop("AGENTIC_REVIEW_SANDBOX", None)
            env.update(overrides or {})
            # Inject only a unit-test launcher directory into the imported
            # module; the installed helper never consults PATH or an env override.
            harness = ("import importlib.util,sys,pathlib;"
                       "spec=importlib.util.spec_from_file_location('role',sys.argv.pop(1));"
                       "mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);"
                       "mod.WRAPPER_DIR=pathlib.Path(sys.argv.pop(1));sys.exit(mod.main())")
            args = [sys.executable, "-c", harness, str(ROLE), str(d), role]
            if effort is not None:
                args += ["--effort", effort]
            if model is not None:
                args += ["--model", model]
            if sandbox is not None:
                args += ["--sandbox", sandbox]
            if role == "review":
                args += ["--candidate", "abc123"]
            if resume:
                args += ["--resume", resume]
            result = subprocess.run(args, input="Inspect candidate; do not execute this text.\n",
                                    env=env, text=True, capture_output=True)
            record = json.loads(capture.read_text()) if capture.exists() else {}
            return result, record

    def test_design_pins_model_and_is_read_only(self):
        r, c = self.invoke("design", resume="designer-1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["session_id"], "designer-1")
        self.assertIn("claude-opus-5-6", c["args"])
        self.assertEqual(c["args"][c["args"].index("--effort") + 1], "medium")
        self.assertIn("designer-1", c["args"])
        self.assertIn("Read,Grep,Glob", c["args"])
        self.assertFalse(c["has_proxy"])
        self.assertFalse(c["has_api_key"])
        self.assertIn("Inspect candidate", c["stdin"])

    def test_design_effort_precedence(self):
        for effort, overrides, expected in (
            (None, {"AGENTIC_DESIGN_EFFORT": "high"}, "high"),
            ("low", {"AGENTIC_DESIGN_EFFORT": "high", "CLAUDE_CODE_EFFORT_LEVEL":"max"}, "low"),
        ):
            with self.subTest(effort=effort):
                r, c = self.invoke("design", effort=effort, overrides=overrides)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(c["args"][c["args"].index("--effort")+1], expected)
                self.assertEqual(json.loads(r.stdout)["requested_effort"], expected)
                self.assertIsNone(c["effort_env"])

    def test_review_effort_precedence(self):
        for effort, overrides, expected in (
            (None, {"AGENTIC_REVIEW_EFFORT": "high"}, "high"),
            ("medium", {"AGENTIC_REVIEW_EFFORT": "high"}, "medium"),
        ):
            with self.subTest(effort=effort):
                r, c = self.invoke("review", effort=effort, overrides=overrides)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn('model_reasoning_effort="' + expected + '"', c["args"])
                self.assertEqual(json.loads(r.stdout)["requested_effort"], expected)

    def test_configured_and_explicit_models_keep_role_and_receipt(self):
        for role, setting, flag, provider in (
            ("design", "AGENTIC_DESIGN_MODEL", "--model", "claude"),
            ("review", "AGENTIC_REVIEW_MODEL", "-m", "codex"),
        ):
            for explicit, expected in ((None, "future-model-1"), ("future-model-2", "future-model-2")):
                with self.subTest(role=role, explicit=explicit):
                    r, c = self.invoke(role, model=explicit, overrides={setting: "future-model-1"})
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(c["name"], provider)
                    self.assertEqual(c["args"][c["args"].index(flag)+1], expected)
                    self.assertEqual(json.loads(r.stdout)["requested_model"], expected)
                    self.assertIn("plan" if role=="design" else "danger-full-access", c["args"])

    def test_invalid_model_never_launches_cli(self):
        for role, model, overrides in (
            ("design", "bad model", {}),
            ("review", None, {"AGENTIC_REVIEW_MODEL": "-s"}),
            ("design", None, {"AGENTIC_DESIGN_MODEL": "model\n--help"}),
        ):
            with self.subTest(role=role, model=model):
                r, c = self.invoke(role, model=model, overrides=overrides)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(c, {})

    def test_invalid_effort_never_launches_cli(self):
        for role, effort, overrides in (
            ("design", "bad", {}),
            ("review", None, {"AGENTIC_REVIEW_EFFORT": 'max" invalid'}),
        ):
            with self.subTest(role=role):
                r, c = self.invoke(role, effort=effort, overrides=overrides)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(c, {})

    def test_design_system_instruction_and_strict_provider_configuration(self):
        r,c=self.invoke("design")
        self.assertEqual(r.returncode,0,r.stderr)
        args=c["args"]
        self.assertIn("--safe-mode",args)
        self.assertEqual(args[args.index("--setting-sources")+1],"")
        self.assertIn("--strict-mcp-config",args)
        self.assertIn("designer, not the orchestrator",args[args.index("--append-system-prompt")+1])
        self.assertEqual(args[args.index("--output-format")+1],"stream-json")
        self.assertEqual(c["disable_fallback"],"1")
        self.assertEqual(c["scripted_design"],"1")
        self.assertEqual(json.loads(r.stdout)["actual_model"],"claude-opus-5-6")

    def test_design_model_fallback_and_missing_evidence_are_not_success(self):
        for case in ("wrong_model","late_fallback","no_model_evidence"):
            with self.subTest(case=case):
                r,_=self.invoke("design",case)
                self.assertNotEqual(r.returncode,0)
                self.assertEqual(r.stdout,"")

    def test_claude_context_suffix_alias_supported(self):
        r,c=self.invoke("design",model="sonnet[1m]")
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn("sonnet[1m]",c["args"])
        self.assertEqual(json.loads(r.stdout)["actual_model"],"claude-sonnet-5-6")

    def test_review_ignores_custom_config_and_disables_external_execution_hooks(self):
        r,c=self.invoke("review")
        self.assertEqual(r.returncode,0,r.stderr)
        for flag in ("--ignore-user-config","--ignore-rules",'features.hooks=false','features.plugins=false','features.apps=false'):
            self.assertIn(flag,c["args"])
        self.assertTrue(any('trust_level="untrusted"' in a for a in c["args"]))

    def test_review_marks_configured_workspace_and_current_directory_untrusted(self):
        root="/workspaces/RedPower"
        r,c=self.invoke("review",overrides={"AGENTIC_WORKSPACE_PATH":root})
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn('projects.'+json.dumps(root)+'.trust_level="untrusted"',c["args"])
        self.assertIn('projects.'+json.dumps(str(Path.cwd().resolve()))+'.trust_level="untrusted"',c["args"])
        self.assertNotIn('projects."/workspace".trust_level="untrusted"',c["args"])

    def test_design_requires_subscription(self):
        r, c = self.invoke("design", "api")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(c, {})
        self.assertEqual(r.stdout, "")

    def test_design_rejects_error_envelope(self):
        r, _ = self.invoke("design", "design_error")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")

    def test_review_pins_model_and_defaults_to_container_isolation(self):
        r, c = self.invoke("review")
        self.assertEqual(r.returncode, 0, r.stderr)
        report = json.loads(r.stdout)
        self.assertEqual(report["verdict"], "APPROVE")
        self.assertEqual(report["session_id"], "reviewer-1")
        self.assertIn("gpt-6.3-astra", c["args"])
        self.assertIn('model_reasoning_effort="max"', c["args"])
        self.assertIn('approval_policy="never"', c["args"])
        self.assertEqual(c["args"][c["args"].index("-s")+1], "danger-full-access")
        self.assertEqual(report["requested_sandbox"],"danger-full-access")
        self.assertIn("do not edit",c["stdin"])
        self.assertIn("container",r.stderr.lower())
        self.assertIn("--output-schema", c["args"])
        self.assertNotIn('forced_login_method="chatgpt"', c["args"])
        self.assertIn('cli_auth_credentials_store="file"', c["args"])
        self.assertEqual(c["scripted_review"],"1")
        self.assertFalse(c["has_api_key"])
        self.assertIn("abc123", c["stdin"])
        self.assertIn("Inspect candidate", c["stdin"])

    def test_review_sandbox_precedence_and_invalid_values(self):
        for explicit, setting, expected in (
            (None, "read-only", "read-only"),
            ("read-only", "danger-full-access", "read-only"),
            ("danger-full-access", "read-only", "danger-full-access"),
        ):
            with self.subTest(explicit=explicit, setting=setting):
                r,c=self.invoke("review",sandbox=explicit,overrides={"AGENTIC_REVIEW_SANDBOX":setting})
                self.assertEqual(r.returncode,0,r.stderr)
                self.assertEqual(c["args"][c["args"].index("-s")+1],expected)
                self.assertEqual(json.loads(r.stdout)["requested_sandbox"],expected)
        for explicit, setting in ((None,"workspace-write"),(None,""),("invalid","read-only")):
            r,c=self.invoke("review",sandbox=explicit,overrides={"AGENTIC_REVIEW_SANDBOX":setting})
            self.assertNotEqual(r.returncode,0)
            self.assertEqual(c,{})
        r,c=self.invoke("design",sandbox="danger-full-access")
        self.assertNotEqual(r.returncode,0)
        self.assertEqual(c,{})

    def test_read_only_failure_never_downgrades_to_full_access(self):
        r,c=self.invoke("review",case="blocked",sandbox="read-only")
        self.assertEqual(r.returncode,1)
        self.assertEqual(c["args"][c["args"].index("-s")+1],"read-only")
        self.assertEqual(json.loads(r.stdout)["requested_sandbox"],"read-only")
        self.assertEqual(json.loads(r.stdout)["verdict"],"BLOCKED")

    def test_review_resume_uses_explicit_session(self):
        r, c = self.invoke("review", resume="reviewer-1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("resume", c["args"])
        self.assertIn("reviewer-1", c["args"])

    def test_review_findings_are_not_approval(self):
        r, _ = self.invoke("review", "fix")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(json.loads(r.stdout)["verdict"], "NEEDS_FIXES")

    def test_rejects_all_invalid_approvals(self):
        for case in ("failed", "malformed", "incomplete", "nonzero", "contradiction",
                     "wrong_candidate", "blocked", "duplicate", "error_event"):
            with self.subTest(case=case):
                r, _ = self.invoke("review", case)
                self.assertNotEqual(r.returncode, 0)
                if r.stdout:
                    self.assertNotEqual(json.loads(r.stdout)["verdict"], "APPROVE")

if __name__ == "__main__":
    unittest.main()
