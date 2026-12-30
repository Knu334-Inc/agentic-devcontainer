import os
import json
import shlex
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / ".devcontainer"
SCRIPT = ROOT / "init-playwright-browser.sh"


class PlaywrightCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.root = self.home / ".cache/agentic-playwright"
        self.root.mkdir(parents=True)
        self.arch = subprocess.check_output(["uname", "-m"], text=True).strip()
        self.target = self.root / ("linux-" + self.arch)
        self.path = self.home / ".cache/agentic-playwright-current"
        self.path.symlink_to(self.target, target_is_directory=True)
        self.bindir = self.base / "bin"
        self.bindir.mkdir()
        self.downloads = self.base / "downloads"
        tool = self.bindir / "playwright-cli"
        tool.write_text(r'''#!/usr/bin/env python3
import os,sys,time
from pathlib import Path
assert sys.argv[1:] == ["install-browser","chromium"]
assert os.environ["PLAYWRIGHT_SKIP_BROWSER_GC"] == "1"
p=Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])
assert p.is_dir()
if os.environ.get("FAKE_FAILURE"):
    sys.exit(19)
rev = p / ("chromium-"+os.environ["FAKE_REVISION"])
if not rev.exists():
    time.sleep(float(os.environ.get("FAKE_DELAY","0")))
    rev.mkdir(exist_ok=True)
    with open(os.environ["FAKE_DOWNLOADS"], "a") as f:
        f.write(rev.name+"\n")
''')
        tool.chmod(0o755)

    def tearDown(self):
        self.temp.cleanup()

    def environment(self, revision, extra=None):
        env = dict(os.environ, HOME=str(self.home), PATH=str(self.bindir)+os.pathsep+os.environ["PATH"],
                   PLAYWRIGHT_BROWSERS_PATH=str(self.path), FAKE_REVISION=revision,
                   FAKE_DOWNLOADS=str(self.downloads))
        env.update(extra or {})
        return env

    def install(self, revision, extra=None):
        return subprocess.run(["bash", str(SCRIPT)], env=self.environment(revision, extra), capture_output=True, text=True)

    def test_reuse_and_new_revision_keep_previous(self):
        for rev in ("1","1","2","1"):
            r = self.install(rev)
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.downloads.read_text().splitlines(), ["chromium-1","chromium-2"])
        self.assertTrue((self.target/"chromium-1").is_dir())
        self.assertTrue((self.target/"chromium-2").is_dir())

    def test_concurrent_installations_download_once(self):
        env = self.environment("1", {"FAKE_DELAY": "0.3"})
        workers = [subprocess.Popen(["bash", str(SCRIPT)], env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True) for _ in range(2)]
        for worker in workers:
            out, err = worker.communicate(timeout=10)
            self.assertEqual(worker.returncode, 0, err)
        self.assertEqual(self.downloads.read_text().splitlines(), ["chromium-1"])

    def test_firewall_still_runs_even_when_browser_install_fails(self):
        cmd=json.loads((ROOT/"devcontainer.json").read_text())["postStartCommand"]
        order=self.base/"order"
        for name in ("init-git.sh", "init-playwright-cli.sh", "init-playwright-browser.sh",
                     "init-firewall.sh", "init-agentic-profile.sh"):
            x=self.bindir/name
            x.write_text("#!/bin/sh\nprintf '%s\\n' "+shlex.quote(name)+" >> "+shlex.quote(str(order))+
                         ("\nexit 17\n" if "browser" in name else "\n"))
            x.chmod(0o755)
            cmd=cmd.replace("/usr/local/bin/"+name,shlex.quote(str(x)))
        cmd=cmd.replace("sudo ", "")
        r=subprocess.run(["sh","-c",cmd],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn("browser setup failed",r.stderr)
        self.assertEqual(order.read_text().splitlines(),
                         ["init-git.sh","init-playwright-cli.sh","init-playwright-browser.sh",
                          "init-firewall.sh","init-agentic-profile.sh"])

    def test_failure_is_not_reported_as_success(self):
        r = self.install("1", {"FAKE_FAILURE": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.downloads.exists())
        self.assertNotIn("ready", r.stdout.lower())

    def test_wrong_cache_path_rejected(self):
        r = self.install("1", {"PLAYWRIGHT_BROWSERS_PATH": str(self.base/"outside")})
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.downloads.exists())

    def test_startup_install_precedes_firewall_and_build_download_removed(self):
        import json
        cmd=json.loads((ROOT/"devcontainer.json").read_text())["postStartCommand"]
        self.assertLess(cmd.index("init-playwright-browser.sh"),cmd.index("init-firewall.sh"))
        self.assertNotIn("RUN playwright-cli install-browser chromium", (ROOT/"Dockerfile").read_text())
        compose=(ROOT/"docker-compose.yml").read_text()
        self.assertIn("subpath: shared/playwright-browsers",compose)
        self.assertIn("target: /home/node/.cache/agentic-playwright",compose)

if __name__ == "__main__":
    unittest.main()
