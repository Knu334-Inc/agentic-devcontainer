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

    def test_devcontainer_applies_firewall_without_browser_download(self):
        cmd=json.loads((ROOT/"devcontainer.json").read_text())["postStartCommand"]
        self.assertNotIn("init-playwright-browser.sh",cmd)
        order=self.base/"order"
        gate=self.bindir/"gate"
        gate.write_text("#!/bin/sh\nprintf '%s\\n' firewall-ready >> "+shlex.quote(str(order))+"\n")
        gate.chmod(0o755)
        cmd=cmd.replace("/home/node/.local/share/agentic-profile-venv/bin/python -I -B /usr/local/lib/agentic-firewall-ready.py",shlex.quote(str(gate)))
        for name in ("init-git.sh","init-agentic-profile.sh"):
            x=self.bindir/name
            x.write_text("#!/bin/sh\nprintf '%s\\n' "+shlex.quote(name)+" >> "+shlex.quote(str(order))+"\n")
            x.chmod(0o755)
            cmd=cmd.replace("/usr/local/bin/"+name,shlex.quote(str(x)))
        r=subprocess.run(["sh","-c",cmd],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(order.read_text().splitlines(),
                         ["firewall-ready","init-git.sh","init-agentic-profile.sh"])
        order.unlink()
        gate.write_text("#!/bin/sh\nexit 1\n")
        r=subprocess.run(["sh","-c",cmd],capture_output=True,text=True)
        self.assertNotEqual(r.returncode,0)
        self.assertFalse(order.exists())

    def test_failure_is_not_reported_as_success(self):
        r = self.install("1", {"FAKE_FAILURE": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.downloads.exists())
        self.assertNotIn("ready", r.stdout.lower())

    def test_wrong_cache_path_rejected(self):
        r = self.install("1", {"PLAYWRIGHT_BROWSERS_PATH": str(self.base/"outside")})
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.downloads.exists())

    def test_firewall_failure_closes_again_and_bootstrap_is_narrow(self):
        # Fake every network/firewall executable: no real network or rules.
        import os
        fake = self.bindir / "network-tool"
        fake.write_text("""#!/usr/bin/env python3
import os, sys
from pathlib import Path
name=Path(sys.argv[0]).name
args=sys.argv[1:]
with open(os.environ["CALL_LOG"],"a") as f: f.write(name+" "+" ".join(args)+"\\n")
if name=="dig":
    if args[-1]=="api.github.com": print("api.github.com. 60 IN A 192.0.2.1")
    elif args[-1]=="www.gstatic.com": print("www.gstatic.com. 60 IN A 192.0.2.2")
    else: print("example. 60 IN A 192.0.2.3")
elif name=="curl":
    if args[-1].endswith("/meta"):
        if os.environ.get("FAIL_META")=="1": sys.exit(1)
        print('{"web":["192.0.2.0/24"],"api":[],"git":[]}')
    elif args[-1].endswith("goog.json"): print('{"prefixes":[{"ipv4Prefix":"198.51.100.0/24"}]}')
    elif args[-1]=="https://example.com": sys.exit(1)
elif name=="jq":
    if "-er" in args:
        print("198.51.100.0/24" if "prefixes" in args[-1] else "192.0.2.0/24")
elif name=="aggregate": print(sys.stdin.read().strip())
elif name=="ip": print("172.18.0.0/16 dev eth0")
""")
        fake.chmod(0o755)
        for name in ("iptables","iptables-save","ip6tables","ipset","curl","jq","aggregate","dig","ip"):
            (self.bindir/name).symlink_to(fake)
        for fail in (True,False):
            log=self.base/("failure" if fail else "success")
            env=dict(os.environ,PATH=str(self.bindir)+os.pathsep+os.environ["PATH"],CALL_LOG=str(log),FAIL_META="1" if fail else "0")
            r=subprocess.run(["bash",str(ROOT/"init-firewall.sh")],env=env,capture_output=True,text=True)
            self.assertEqual(r.returncode==0,not fail,r.stderr)
            calls=log.read_text().splitlines()
            self.assertLess(calls.index("iptables -P OUTPUT DROP"),calls.index("iptables -F"))
            self.assertLess(calls.index("iptables -A OUTPUT -p tcp --dport 443 -d 192.0.2.1 -j ACCEPT"),next(i for i,x in enumerate(calls) if x.startswith("curl ")))
            if fail:
                self.assertEqual(calls[-4:],["iptables -P INPUT DROP","iptables -P FORWARD DROP","iptables -P OUTPUT DROP","iptables -F"])
                self.assertNotIn("iptables -I OUTPUT 1 -d 127.254.254.253/32 -j DROP",calls)
            else:
                for ip in ("192.0.2.1","192.0.2.2"):
                    self.assertIn("iptables -D OUTPUT -p tcp --dport 443 -d "+ip+" -j ACCEPT",calls)
                self.assertIn("iptables -A OUTPUT -m set --match-set allowed-domains dst -j ACCEPT",calls)
                self.assertGreater(calls.index("iptables -I OUTPUT 1 -d 127.254.254.253/32 -j DROP"),calls.index("iptables -A OUTPUT -m set --match-set allowed-domains dst -j ACCEPT"))
                self.assertFalse(any(" -t nat " in c or " -t mangle " in c for c in calls))
                if Path("/proc/net/if_inet6").exists():
                    self.assertIn("ip6tables -P OUTPUT DROP",calls)
                    self.assertIn("ip6tables -A OUTPUT -o lo -j ACCEPT",calls)
                    self.assertLess(calls.index("ip6tables -P OUTPUT DROP"),
                                    calls.index("iptables -I OUTPUT 1 -d 127.254.254.253/32 -j DROP"))

    def test_latest_cli_has_single_install_and_shared_build_artifact(self):
        compose=(ROOT/"docker-compose.yml").read_text()
        main,helper=compose.split("\n  playwright-cache-init:\n")
        dockerfile=(ROOT/"Dockerfile").read_text()
        self.assertIn("no_cache: true",helper)
        self.assertIn("PLAYWRIGHT_CLI_VERSION: ${PLAYWRIGHT_CLI_VERSION:-latest}",helper)
        self.assertNotIn("PLAYWRIGHT_CLI_VERSION:",main)
        self.assertIn("playwright-cache-image: service:playwright-cache-init",main)
        self.assertIn("ARG PLAYWRIGHT_CLI_VERSION=latest",dockerfile)
        self.assertEqual(dockerfile.count('npm install -g --prefer-online "@playwright/cli@${PLAYWRIGHT_CLI_VERSION}"'),1)
        self.assertIn("COPY --from=playwright-cache-image /usr/local/lib/node_modules/@playwright/cli",dockerfile)
        self.assertIn("PLAYWRIGHT_CLI_VERSION=latest",(ROOT/".env.sample").read_text())

    def test_cache_sidecar_has_no_workspace_or_auth_mounts(self):
        compose=(ROOT/"docker-compose.yml").read_text()
        main,rest=compose.split("\n  playwright-cache-init:\n")
        helper=rest.split("\nvolumes:\n")[0]
        self.assertIn("target: playwright-cache-preparer", helper)
        self.assertIn("command: /usr/local/bin/init-playwright-browser.sh", helper)
        self.assertEqual(helper.count("source: agentic-storage"),1)
        self.assertIn("subpath: shared/playwright-browsers",helper)
        self.assertNotIn("GH_TOKEN",helper)
        self.assertNotIn("/workspace",helper)
        self.assertNotIn("shared/keyrings",helper)
        self.assertNotIn("shared/profile",helper)
        self.assertIn("read_only: true",helper)
        self.assertIn("condition: service_completed_successfully",main)
        self.assertIn("required: false",main)
        dockerfile=(ROOT/"Dockerfile").read_text()
        self.assertIn("AS playwright-cache-preparer",dockerfile)
        self.assertIn("COPY --from=playwright-cache-image",dockerfile)
        self.assertNotIn("RUN playwright-cli install-browser chromium",dockerfile)

if __name__ == "__main__":
    unittest.main()
