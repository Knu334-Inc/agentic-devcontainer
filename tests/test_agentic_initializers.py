import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]/".devcontainer"

class AntigravityInstallTests(unittest.TestCase):
    def test_download_install_and_absolute_version_fail_closed(self):
        dockerfile=(ROOT/"Dockerfile").read_text()
        command=dockerfile.split("RUN installer=$(mktemp)",1)[1].split("\n\n",1)[0]
        command="installer=$(mktemp)"+command
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            home=root/"home"; home.mkdir()
            tmp=root/"tmp";tmp.mkdir()
            fake=root/"curl"
            fake.write_text(r"""#!/bin/sh
[ "${1:-}" = -fsSL ] && [ "${2:-}" = https://antigravity.google/cli/install.sh ] && [ "${3:-}" = -o ] || exit 14
[ "${FAIL_DOWNLOAD:-0}" = 0 ] || exit 15
cat > "$4" <<'INSTALLER'
#!/bin/bash
[ "$#" -eq 0 ] || exit 1
[ "${FAIL_INSTALL:-0}" = 0 ] || exit 16
mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/agy" <<'VERSION'
#!/bin/sh
[ "$#" -eq 1 ] && [ "$1" = --version ] || exit 17
echo version-called
exit "${FAIL_VERSION:-0}"
VERSION
chmod +x "$HOME/.local/bin/agy"
INSTALLER
""")
            fake.chmod(0o755)
            env=dict(os.environ,HOME=str(home),TMPDIR=str(tmp),PATH=directory+os.pathsep+os.environ["PATH"])
            for extra, code, called in (({},0,True),({"FAIL_DOWNLOAD":"1"},15,False),
                                        ({"FAIL_INSTALL":"1"},16,False),({"FAIL_VERSION":"18"},18,True)):
                with self.subTest(extra=extra):
                    version=home/".local/bin/agy"
                    if version.exists(): version.unlink()
                    r=subprocess.run(["sh","-c",command],env={**env,**extra},capture_output=True,text=True)
                    self.assertEqual(r.returncode,code,r.stderr)
                    self.assertEqual("version-called" in r.stdout,called)

class SkillTests(unittest.TestCase):
    def test_global_skill_setup_checks_both_and_retries_missing(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);home=root/"home";home.mkdir();bin=root/"bin";bin.mkdir();log=root/"log"
            fake=bin/"playwright-cli"
            fake.write_text(r'''#!/usr/bin/env python3
import os,sys
from pathlib import Path
assert sys.argv[1:4]==["install","--global","--skills"]
kind=sys.argv[4]
with open(os.environ["FAKE_LOG"],"a") as f: f.write(kind+"\n")
if kind=="agents" and os.environ.get("FAIL_AGENTS"): sys.exit(1)
p=Path.home()/(".claude" if kind=="claude" else ".agents")/"skills/playwright-cli"
p.mkdir(parents=True,exist_ok=True)
(p/"SKILL.md").write_text("test")
''');fake.chmod(0o755)
            env=dict(os.environ,HOME=str(home),PATH=str(bin)+os.pathsep+os.environ["PATH"],FAKE_LOG=str(log))
            r=subprocess.run(["bash",str(ROOT/"init-playwright-cli.sh")],env={**env,"FAIL_AGENTS":"1"},capture_output=True,text=True)
            self.assertNotEqual(r.returncode,0)
            self.assertFalse((home/".agents/skills/playwright-cli/SKILL.md").exists())
            r=subprocess.run(["bash",str(ROOT/"init-playwright-cli.sh")],env=env,capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(log.read_text().splitlines(),["claude","agents","agents"])
            self.assertTrue((home/".claude/skills/playwright-cli/SKILL.md").is_file())
            self.assertTrue((home/".agents/skills/playwright-cli/SKILL.md").is_file())
            config=home/".playwright/cli.config.json"
            self.assertEqual(json.loads(config.read_text()),
                {"browser":{"browserName":"chromium","launchOptions":{"channel":"chromium"}}})
            custom='{"browser":{"browserName":"firefox"}}'
            config.write_text(custom)
            r=subprocess.run(["bash",str(ROOT/"init-playwright-cli.sh")],env=env,capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(config.read_text(),custom)


class KeyringTests(unittest.TestCase):
    def test_checks_real_unlocked_collection_not_only_daemon_exit(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);fake=root/"gdbus"
            fake.write_text(r'''#!/usr/bin/env python3
import os,sys
args=sys.argv[1:]
case=os.environ["FAKE_KEYRING"]
if args[args.index("--method")+1].endswith("ReadAlias"):
    if case=="absent":
        print("(objectpath '/',)")
    else:
        print("(objectpath '/org/freedesktop/secrets/collection/login',)")
else:
    print("(<false>,)" if case=="unlocked" else "(<true>,)")
''');fake.chmod(0o755)
            for case,ok in (("unlocked",True),("locked",False),("absent",False)):
                env=dict(os.environ,PATH=d+os.pathsep+os.environ["PATH"],FAKE_KEYRING=case)
                r=subprocess.run(["bash",str(ROOT/"verify-agentic-keyring.sh")],env=env,capture_output=True,text=True)
                self.assertEqual(r.returncode==0,ok,(case,r.stderr))
            self.assertIn("verify-agentic-keyring.sh", (ROOT/"agentic-session.sh").read_text())


class StatuslineTests(unittest.TestCase):
    def test_existing_user_statusline_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);home=root/"home";conf=home/".claude";conf.mkdir(parents=True);bin=root/"bin";bin.mkdir()
            settings=conf/"settings.json";original='{"statusLine":{"type":"command","command":"custom"}}'
            settings.write_text(original)
            custom=conf/"statusline.sh";custom.write_text("custom script")
            fake=bin/"jq"
            fake.write_text(r"""#!/usr/bin/env python3
import json,sys
d=json.load(open(sys.argv[-1]))
if sys.argv[1]=="-e":
    sys.exit(0 if "statusLine" in d else 1)
d["statusLine"]={"type":"command","command":"template"}
print(json.dumps(d))
""");fake.chmod(0o755)
            env=dict(os.environ,HOME=str(home),PATH=str(bin)+os.pathsep+os.environ["PATH"])
            r=subprocess.run(["bash",str(ROOT/"init-statusline.sh")],env=env,capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(settings.read_text(),original)
            self.assertEqual(custom.read_text(),"custom script")
