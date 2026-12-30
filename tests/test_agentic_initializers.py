import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]/".devcontainer"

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
