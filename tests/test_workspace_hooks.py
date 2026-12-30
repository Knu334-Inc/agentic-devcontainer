import json
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest

ROOT=Path(__file__).resolve().parents[1]
class WorkspaceHooks(unittest.TestCase):
    def test_hook_commands_do_not_assume_workspace_literal(self):
        text=(ROOT/".claude/settings.json").read_text()
        c=json.loads(text)["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        t=tomllib.loads((ROOT/".codex/config.toml").read_text())
        # Read the actual configured hook command without assuming its binding table.
        def commands(x):
            if isinstance(x,dict):
                for k,v in x.items():
                    if k=="command" and isinstance(v,str):yield v
                    else:yield from commands(v)
            elif isinstance(x,list):
                for v in x:yield from commands(v)
        commands_list=[("claude",c),("codex",next(commands(t)))]
        with tempfile.TemporaryDirectory() as d:
            repo=Path(d)/"Distinct Repo";repo.mkdir()
            subprocess.run(["git","-C",str(repo),"init","-q"],check=True)
            child=repo/"sub";child.mkdir()
            other=Path(d)/"Other";other.mkdir();subprocess.run(["git","-C",str(other),"init","-q"],check=True)
            non_repo=Path(d)/"nonrepo";non_repo.mkdir()
            env={**os.environ,"AGENTIC_WORKSPACE_PATH":str(repo),"CLAUDE_PROJECT_DIR":str(repo)}
            for name,command in commands_list:
                hook=repo/f".{name}/hooks/check-bash-command.sh"
                hook.parent.mkdir(parents=True)
                hook.write_text("#!/bin/sh\ncat\n")
                other_hook=other/f".{name}/hooks/check-bash-command.sh";other_hook.parent.mkdir(parents=True);other_hook.write_text("#!/bin/sh\necho wrong-root\n")
                for cwd in (child,other,non_repo):
                    p=subprocess.run(["sh","-c",command],cwd=cwd,env=env,input="synthetic-hook-input",text=True,capture_output=True)
                    self.assertEqual(p.returncode,0,(name,p.stderr))
                    self.assertEqual(p.stdout,"synthetic-hook-input")
                hook.unlink()
                p=subprocess.run(["sh","-c",command],cwd=child,env=env,input="{}",text=True,capture_output=True)
                self.assertEqual(p.returncode,2,(name,p.stderr))
