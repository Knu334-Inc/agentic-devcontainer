import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / ".devcontainer"
PREPARE = ROOT / "prepare-agentic-storage.sh"
NEON = ROOT / "agentic-neon.sh"
INIT = ROOT / "init-agentic-storage.sh"
PROJECT_DIRS = ("claude", "codex", "agy", "agents", "commandhistory")
SHARED_DIRS = ("profile", "keyrings", "skills", "playwright-browsers")


class StorageTests(unittest.TestCase):
    def prepare(self, root, project):
        return subprocess.run(["sh", str(PREPARE), str(root), project,
                               str(os.getuid()), str(os.getgid())],
                              capture_output=True, text=True)

    def test_single_volume_layout_preserves_and_separates(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for project in ("redpower", "another"):
                r = self.prepare(root, project)
                self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual({p.name for p in (root/"shared").iterdir()}, set(SHARED_DIRS))
            for project in ("redpower", "another"):
                self.assertEqual({p.name for p in (root/"projects"/project).iterdir()}, set(PROJECT_DIRS))
            history = root/"projects/redpower/codex/session.json"
            history.write_text("private")
            common = root/"shared/profile/auth.json"
            common.write_text("test")
            self.assertEqual(self.prepare(root, "redpower").returncode, 0)
            self.assertEqual(history.read_text(), "private")
            self.assertEqual(common.read_text(), "test")
            self.assertFalse((root/"projects/another/codex/session.json").exists())

    def test_invalid_id_and_symlink_are_rejected(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as other:
            root = Path(d)
            for name in ("", "../escape", "a/b", "A B", ".", ".."):
                self.assertNotEqual(self.prepare(root, name).returncode, 0, name)
            self.assertEqual(self.prepare(root, "first").returncode, 0)
            (root/"projects/second").symlink_to(other, target_is_directory=True)
            self.assertNotEqual(self.prepare(root, "second").returncode, 0)
            self.assertEqual(list(Path(other).iterdir()), [])

    def test_existing_data_is_not_reowned_or_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertEqual(self.prepare(root, "first").returncode, 0)
            p = root/"shared/profile"
            (p/"keep").write_text("keep")
            p.chmod(0o755)
            self.assertNotEqual(self.prepare(root, "first").returncode, 0)
            self.assertEqual((p/"keep").read_text(), "keep")
            self.assertEqual(p.stat().st_mode & 0o777, 0o755)

    def test_host_bootstrap_uses_fixed_volume_and_checks_invalid_id(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            fake = base/"docker"
            fake.write_text(r"""#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path
a = sys.argv[1:]
with open(os.environ["DOCKER_FAKE_LOG"], "a") as f:
    f.write(json.dumps(a)+"\n")
if a[0] == "run":
    root = Path(os.environ["DOCKER_FAKE_ROOT"])
    args = a[a.index("sh"):]
    args[3] = str(root)
    sys.exit(subprocess.run(args, input=sys.stdin.read(), text=True).returncode)
""")
            fake.chmod(0o755)
            volume = base/"state"
            volume.mkdir()
            log = base/"log"
            env = dict(os.environ, PATH=d+os.pathsep+os.environ["PATH"],
                       DOCKER_FAKE_LOG=str(log), DOCKER_FAKE_ROOT=str(volume),
                       AGENTIC_STORAGE_UID=str(os.getuid()), AGENTIC_STORAGE_GID=str(os.getgid()),
                       AGENTIC_STORAGE_VOLUME="fixed-state")
            for project in ("first", "second"):
                r = subprocess.run(["sh", str(INIT), project], env=env, text=True, capture_output=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("AGENTIC_PROJECT_ID="+project, r.stdout)
            calls = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertEqual([x for x in calls if x[0]=="volume"],
                             [["volume","create","fixed-state"]]*2)
            self.assertTrue(all("type=volume,src=fixed-state,dst=/state,volume-nocopy" in x
                                for x in calls if x[0]=="run"))
            self.assertEqual({x.name for x in (volume/"projects").iterdir()}, {"first","second"})
            result = subprocess.run(["sh", str(INIT), "../escape"], env=env, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(len(log.read_text().splitlines()), len(calls))

    def test_compose_mounts_only_one_external_volume_with_subpaths(self):
        s = (ROOT/"docker-compose.yml").read_text().split("\n  playwright-cache-init:\n")[0]
        self.assertEqual(s.count("source: agentic-storage\n"), 9)
        self.assertEqual(s.count("subpath: shared/"), 4)
        self.assertEqual(s.count("subpath: projects/"), 5)
        self.assertIn("external: true", (ROOT/"docker-compose.yml").read_text())
        self.assertEqual(s.count("nocopy: true"), 9)
        for old in ("claude-code-config:", "codex-config:", "antigravity-config:", "codex-agents:", "claude-code-bashhistory:"):
            self.assertNotIn(old, s)


class NeonTests(unittest.TestCase):
    def launch(self, effort=None, args=(), model=None):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d)/"agy"
            fake.write_text('#!/usr/bin/env python3\nimport sys,json,os\nif "GEMINI_API_KEY" in os.environ: sys.exit(19)\nprint(json.dumps(sys.argv[1:]))\n')
            fake.chmod(0o755)
            env = dict(os.environ, PATH=d+os.pathsep+os.environ["PATH"], GEMINI_API_KEY="synthetic-key")
            env.pop("AGENTIC_GEMINI_EFFORT", None)
            env.pop("AGENTIC_GEMINI_MODEL", None)
            if model is not None:
                env["AGENTIC_GEMINI_MODEL"] = model
            if effort is not None:
                env["AGENTIC_GEMINI_EFFORT"] = effort
            r = subprocess.run(["bash", str(NEON), *args], env=env,
                               text=True, capture_output=True)
            return r

    def test_default_environment_and_explicit_effort(self):
        for effort, args, expected in ((None, (), "high"), ("low", (), "low"),
                                        ("low", ("--effort", "xhigh"), "xhigh")):
            with self.subTest(effort=effort,args=args):
                r = self.launch(effort,args)
                self.assertEqual(r.returncode, 0, r.stderr)
                a = json.loads(r.stdout)
                self.assertEqual(a.count("--effort"), 1)
                self.assertEqual(a[a.index("--effort")+1], expected)
                self.assertEqual(a[a.index("--model")+1], "gemini-4-neon")

    def test_configured_model_and_override(self):
        for model,args,expected in (
            ("future-gemini", (), "future-gemini"),
            ("future-gemini", ("--model","next-gemini"), "next-gemini"),
            ("future-gemini", ("--model=next-gemini","--remote-control"), "next-gemini"),
        ):
            with self.subTest(args=args):
                r=self.launch(args=args,model=model)
                self.assertEqual(r.returncode,0,r.stderr)
                a=json.loads(r.stdout)
                self.assertEqual(a.count("--model"),1)
                self.assertEqual(a[a.index("--model")+1],expected)
                if "--remote-control" in args:
                    self.assertIn("--remote-control",a)

    def test_bad_model_blocked(self):
        for model,args in (("bad model",()),("future",("--model=" ,)),("-p",())):
            with self.subTest(model=model,args=args):
                r=self.launch(args=args,model=model)
                self.assertNotEqual(r.returncode,0)
                self.assertEqual(r.stdout,"")

    def test_future_effort_is_passed_to_cli_for_validation(self):
        r=self.launch(effort="max",model="future-gemini")
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn("max",json.loads(r.stdout))

    def test_orchestrator_uses_account_route_and_disallows_settings_override(self):
        r=self.launch()
        self.assertEqual(r.returncode,0,r.stderr)
        args=json.loads(r.stdout)
        self.assertEqual(json.loads(args[args.index("--settings")+1])["modelProvider"],"")
        r=self.launch(args=("--settings",'{"modelProvider":"gemini"}'))
        self.assertNotEqual(r.returncode,0)
        self.assertEqual(r.stdout,"")

    def test_invalid_effort_blocks(self):
        r = self.launch("invalid")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")


if __name__ == "__main__":
    unittest.main()
