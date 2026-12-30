import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import shutil
import sys
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / ".devcontainer"

class DirectHomesTests(unittest.TestCase):
    def prepare(self, root, project, basename, *, migrate=False, identity=None):
        return subprocess.run(["sh", str(ROOT/"prepare-agentic-storage.sh"), str(root),
            project, str(os.getuid()), str(os.getgid()), basename,
            "migrate" if migrate else "normal", identity or basename], capture_output=True, text=True)

    def test_new_layout_uses_same_provider_homes_and_unique_workspace_names(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            a=self.prepare(root,"redpower","RedPower");self.assertEqual(a.returncode,0,a.stderr)
            b=self.prepare(root,"agentic","agentic-devcontainer");self.assertEqual(b.returncode,0,b.stderr)
            for name in ("claude","codex","agy","agents"):
                self.assertTrue((root/"shared"/"homes"/name).is_dir())
            compose=(ROOT/"docker-compose.yml").read_text()
            self.assertIn("subpath: shared/homes/claude",compose)
            self.assertIn("subpath: shared/homes/codex",compose)
            self.assertIn("subpath: shared/homes/agy",compose)
            self.assertIn("subpath: shared/homes/agents",compose)
            self.assertNotIn("}/claude",compose)
            self.assertIn("/workspaces/${AGENTIC_WORKSPACE_BASENAME:",compose)
            self.assertEqual(json.loads((ROOT/"devcontainer.json").read_text())["workspaceFolder"],
                             "/workspaces/${localWorkspaceFolderBasename}")
            self.assertNotEqual(self.prepare(root,"different","RedPower").returncode,0)
            self.assertNotEqual(self.prepare(root,"different","redpower").returncode,0)

    def test_migration_explicit_and_never_overwrites_new_home_or_old_history(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            old=root/"shared"/"profile"/"codex"/".codex"
            old.mkdir(parents=True)
            for p in (root/"shared",root/"shared"/"profile",old.parent,old):
                p.chmod(0o700)
            (old/"auth.json").write_text('{"synthetic":true}')
            (old/"config.toml").write_text('model="test"\n')
            (old/"state.sqlite").write_text("old sqlite")
            history=root/"projects"/"redpower"/"codex"/"old-session.jsonl"
            history.parent.mkdir(parents=True)
            for p in (root/"projects",history.parent.parent,history.parent):p.chmod(0o700)
            history.write_text("legacy")
            r=self.prepare(root,"redpower","RedPower");self.assertNotEqual(r.returncode,0)
            self.assertFalse((root/"shared"/"homes").exists())
            r=self.prepare(root,"redpower","RedPower",migrate=True);self.assertEqual(r.returncode,0,r.stderr)
            new=root/"shared"/"homes"/"codex"/"auth.json"
            self.assertEqual(new.read_bytes(),(old/"auth.json").read_bytes())
            self.assertEqual(history.read_text(),"legacy")
            self.assertFalse((new.parent/"old-session.jsonl").exists())
            self.assertFalse((new.parent/"state.sqlite").exists())
            new.write_text('{"updated":true}')
            r=self.prepare(root,"other","Other",migrate=True);self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(new.read_text(),'{"updated":true}')
            self.assertEqual((old/"auth.json").read_text(),'{"synthetic":true}')

    def test_claude_migration_copies_only_matching_account_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            shared=root/"shared"/"profile"/"claude"/".claude"
            local=root/"projects"/"redpower"/"claude"
            shared.mkdir(parents=True);local.mkdir(parents=True)
            for p in (root/"shared",root/"shared"/"profile",shared.parent,shared,
                      root/"projects",local.parent,local):p.chmod(0o700)
            account="11111111-1111-4111-8111-111111111111"
            org="22222222-2222-4222-8222-222222222222"
            cred={"claudeAiOauth":{"accountUuid":account,"organizationUuid":org,"accessToken":"synthetic-token"}}
            metadata={"oauthAccount":{"accountUuid":account,"organizationUuid":org,"emailAddress":"synthetic@example.invalid","organizationName":"Synthetic"},"projects":{"/workspace":{"hasTrustDialogAccepted":True}},"mcpServers":{"private":{"secret":"not-to-copy"}}}
            (shared/".credentials.json").write_text(json.dumps(cred))
            (local/".claude.json").write_text(json.dumps(metadata))
            (local/".credentials.json").write_text(json.dumps(cred))
            result=self.prepare(root,"redpower","RedPower",migrate=True)
            self.assertEqual(result.returncode,0,result.stderr)
            new=root/"shared"/"homes"/"claude"
            self.assertEqual(json.loads((new/".credentials.json").read_text()),cred)
            self.assertTrue((new/".claude.json").is_file(), "matching account metadata must accompany credentials")
            actual=json.loads((new/".claude.json").read_text())
            self.assertEqual(actual,{"oauthAccount":metadata["oauthAccount"]})
            self.assertEqual(json.loads((local/".claude.json").read_text()),metadata)
            self.assertEqual((new/".claude.json").stat().st_mode & 0o777,0o600)
            self.assertNotIn("synthetic-token",result.stdout+result.stderr)
            self.assertNotIn("synthetic@example.invalid",result.stdout+result.stderr)

    def test_claude_migration_refuses_incomplete_or_mismatched_identity(self):
        for mode in ("missing","wrong-account","wrong-org","no-email","invalid-json","symlink","credential-missing-id","credential-invalid"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                root=Path(d)
                shared=root/"shared"/"profile"/"claude"/".claude"
                local=root/"projects"/"redpower"/"claude"
                shared.mkdir(parents=True);local.mkdir(parents=True)
                for p in (root/"shared",root/"shared"/"profile",shared.parent,shared,
                          root/"projects",local.parent,local):p.chmod(0o700)
                account="11111111-1111-4111-8111-111111111111"
                org="22222222-2222-4222-8222-222222222222"
                cred={"claudeAiOauth":{"accountUuid":account,"organizationUuid":org,"accessToken":"synthetic-token"}}
                old=shared/".credentials.json"
                if mode=="credential-missing-id":del cred["claudeAiOauth"]["accountUuid"]
                old.write_text("{" if mode=="credential-invalid" else json.dumps(cred))
                metadata={"oauthAccount":{"accountUuid":account,"organizationUuid":org,"emailAddress":"synthetic@example.invalid"}}
                if mode=="wrong-account":metadata["oauthAccount"]["accountUuid"]="33333333-3333-4333-8333-333333333333"
                if mode=="wrong-org":metadata["oauthAccount"]["organizationUuid"]="33333333-3333-4333-8333-333333333333"
                if mode=="no-email":metadata["oauthAccount"]["emailAddress"]=None
                if mode=="invalid-json":(local/".claude.json").write_text("{")
                elif mode=="symlink":
                    outside=root/"outside";outside.write_text(json.dumps(metadata))
                    (local/".claude.json").symlink_to(outside)
                elif mode!="missing":(local/".claude.json").write_text(json.dumps(metadata))
                before=old.read_bytes()
                result=self.prepare(root,"redpower","RedPower",migrate=True)
                self.assertEqual(result.returncode,0,result.stderr)
                new=root/"shared"/"homes"/"claude"
                self.assertFalse((new/".credentials.json").exists())
                self.assertFalse((new/".claude.json").exists())
                self.assertIn("claude auth login",result.stdout+result.stderr)
                self.assertEqual(old.read_bytes(),before)
                self.assertNotIn("synthetic-token",result.stdout+result.stderr)
                self.assertNotIn("synthetic@example.invalid",result.stdout+result.stderr)
                # A later migration cannot wipe a successfully reauthenticated home.
                (new/".credentials.json").write_text("new-auth")
                second=self.prepare(root,"redpower","RedPower",migrate=True)
                self.assertEqual(second.returncode,0,second.stderr)
                self.assertEqual((new/".credentials.json").read_text(),"new-auth")

    def test_legacy_claude_credential_directory_refuses_activation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            old=root/"shared"/"profile"/"claude"/".claude"
            old.mkdir(parents=True)
            for p in (root/"shared",root/"shared"/"profile",old.parent,old):p.chmod(0o700)
            credential=old/".credentials.json"
            credential.mkdir()
            (credential/"legacy").write_text("retained")
            result=self.prepare(root,"redpower","RedPower",migrate=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn("Claude credential must be a regular file",result.stderr)
            self.assertEqual((credential/"legacy").read_text(),"retained")
            self.assertFalse((root/"shared"/"homes").exists())
            self.assertFalse(list((root/"shared").glob(".homes.*")))

    def test_existing_project_only_layout_requires_explicit_migration(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            old=root/"projects"/"old"/"claude";old.mkdir(parents=True)
            for p in (root/"projects",old.parent,old):p.chmod(0o700)
            (old/"old-session").write_text("retained")
            r=self.prepare(root,"new","New")
            self.assertNotEqual(r.returncode,0)
            self.assertFalse((root/"shared"/"homes").exists())
            r=self.prepare(root,"new","New",migrate=True)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual((old/"old-session").read_text(),"retained")

    def test_same_name_and_id_from_another_checkout_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.assertEqual(self.prepare(root,"redpower","RedPower",identity="/first/RedPower").returncode,0)
            self.assertEqual(self.prepare(root,"redpower","RedPower",identity="/first/RedPower").returncode,0)
            self.assertNotEqual(self.prepare(root,"redpower","RedPower",identity="/second/RedPower").returncode,0)

    def test_legacy_symlink_refuses_partial_activation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); old=root/"shared"/"profile"/"codex"/".codex"
            old.mkdir(parents=True)
            for p in (root/"shared",root/"shared"/"profile",old.parent,old):p.chmod(0o700)
            other=root/"outside";other.write_text("do not copy")
            (old/"auth.json").symlink_to(other)
            r=self.prepare(root,"first","First",migrate=True)
            self.assertNotEqual(r.returncode,0)
            self.assertFalse((root/"shared"/"homes").exists())
            self.assertTrue((old/"auth.json").is_symlink())
            self.assertEqual(other.read_text(),"do not copy")

    def test_host_migration_blocks_if_volume_in_use(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/"RedPower"/".devcontainer";p.mkdir(parents=True)
            for name in ("init-agentic-storage.sh","prepare-agentic-storage.sh","agentic-storage-env.awk",".env.sample"):
                shutil.copy2(ROOT/name,p/name)
            fake=root/"docker"
            fake.write_text('#!/bin/sh\nprintf "%s\n" "$*" >> "$CALLS"\nif [ "$1" = ps ] && [ "${ACTIVE:-}" = 1 ]; then echo synthetic-container; fi\n')
            fake.chmod(0o700)
            env={**os.environ,"PATH":str(root)+os.pathsep+os.environ["PATH"],"CALLS":str(root/"calls"),"ACTIVE":"1"}
            for k in ("AGENTIC_PROJECT_ID","AGENTIC_WORKSPACE_BASENAME","AGENTIC_STORAGE_VOLUME","AGENTIC_STORAGE_UID","AGENTIC_STORAGE_GID"):
                env.pop(k,None)
            r=subprocess.run(["sh",str(p/"init-agentic-storage.sh"),"--migrate"],env=env,capture_output=True,text=True)
            self.assertNotEqual(r.returncode,0)
            self.assertFalse((p/".env").exists())
            self.assertEqual((root/"calls").read_text().splitlines(),["ps --filter volume=agentic-devcontainer-state --format {{.ID}}"])
            r=subprocess.run(["sh",str(p/"init-agentic-storage.sh"),"--migrate"],env={**env,"ACTIVE":"0"},capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertIn("AGENTIC_WORKSPACE_BASENAME=RedPower",(p/".env").read_text())
            self.assertIn("node:26-trixie-slim sh -s", (root/"calls").read_text())

    def test_real_concurrent_foreground_wrapper_invocations(self):
        # Mock the provider binary, not the wrapper or its process lifecycle.
        with tempfile.TemporaryDirectory() as d:
            home=Path(d);binary=home/"fake-cli";marker=home/"ready";release=home/"release"
            binary.write_text("""#!/bin/sh
if [ "$1" = auth ] && [ "$2" = status ]; then
  printf '%s\n' '{"loggedIn":true,"authMethod":"claude.ai","email":"synthetic"}'
elif [ "$1" = --remote-control ]; then
  : > "$HOME/ready"
  while [ ! -f "$HOME/release" ]; do sleep 0.1; done
elif [ "$1" = -p ]; then
  printf '%s\n' "design invoked"
else
  exit 2
fi
""");binary.chmod(0o700)
            code="import importlib.util,sys; from pathlib import Path; s=importlib.util.spec_from_file_location('entry',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);sys.exit(m.run_direct('claude',sys.argv[4:],Path(sys.argv[2]),Path(sys.argv[3])))"
            cmd=[sys.executable,"-c",code,str(ROOT/"agentic-profile.py"),d,str(binary)]
            env={**os.environ,"HOME":d};env.pop("AGENTIC_CLAUDE_DESIGN",None)
            remote=subprocess.Popen(cmd+["--remote-control"],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                for _ in range(100):
                    if marker.exists():break
                    if remote.poll() is not None:break
                    time.sleep(.05)
                self.assertTrue(marker.exists())
                result=subprocess.run(cmd+["-p"],env={**env,"AGENTIC_CLAUDE_DESIGN":"1"},capture_output=True,text=True,timeout=8)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertIn("design invoked",result.stdout)
                self.assertNotIn("synthetic",result.stdout)
                init_code="import importlib.util,sys; from pathlib import Path; s=importlib.util.spec_from_file_location('entry',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);m.initialize_direct(Path(sys.argv[2]),Path(sys.argv[2]) / '.agentic-profile',commands=['/bin/true'])"
                init=subprocess.run([sys.executable,"-c",init_code,str(ROOT/"agentic-profile.py"),d],env=env,capture_output=True,text=True,timeout=8)
                self.assertNotEqual(init.returncode,0)
                self.assertIsNone(remote.poll())
            finally:
                release.touch()
                remote.communicate(timeout=8)
            self.assertEqual(remote.returncode,0)

    def test_devcontainer_revalidates_lexical_workspace_before_docker(self):
        cfg=json.loads((ROOT/"devcontainer.json").read_text())
        command=cfg.get("initializeCommand")
        self.assertIsInstance(command,list)
        self.assertIn("--workspace-name",command)
        self.assertIn("${localWorkspaceFolderBasename}",command)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/"RedPower"/".devcontainer";p.mkdir(parents=True)
            alias=root/"Alias";alias.symlink_to(p.parent,target_is_directory=True)
            for name in ("init-agentic-storage.sh","prepare-agentic-storage.sh","agentic-storage-env.awk",".env.sample"):
                shutil.copy2(ROOT/name,p/name)
            fake=root/"docker";fake.write_text('#!/bin/sh\nprintf "%s\n" "$*" >> "$CALLS"\n');fake.chmod(0o700)
            env={**os.environ,"PATH":str(root)+os.pathsep+os.environ["PATH"],"CALLS":str(root/"calls")}
            for k in ("AGENTIC_PROJECT_ID","AGENTIC_WORKSPACE_BASENAME","AGENTIC_STORAGE_VOLUME","AGENTIC_STORAGE_UID","AGENTIC_STORAGE_GID"):
                env.pop(k,None)
            r=subprocess.run(["sh",str(alias/".devcontainer"/"init-agentic-storage.sh"),"--workspace-name","Alias"],env=env,capture_output=True,text=True)
            self.assertNotEqual(r.returncode,0)
            self.assertFalse((root/"calls").exists())
            self.assertFalse((p/".env").exists())

    def test_explicit_empty_compose_overrides_and_envfile_modifiers_refused(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/"RedPower"/".devcontainer";p.mkdir(parents=True)
            for name in ("init-agentic-storage.sh","prepare-agentic-storage.sh","agentic-storage-env.awk",".env.sample"):
                shutil.copy2(ROOT/name,p/name)
            fake=root/"docker";fake.write_text('#!/bin/sh\nexit 0\n');fake.chmod(0o700)
            original="AGENTIC_PROJECT_ID=redpower\nAGENTIC_STORAGE_VOLUME=custom-state\nAGENTIC_STORAGE_UID=1234\nAGENTIC_STORAGE_GID=1234\nAGENTIC_WORKSPACE_BASENAME=RedPower\n"
            (p/".env").write_text(original)
            env={**os.environ,"PATH":str(root)+os.pathsep+os.environ["PATH"]}
            keys=("AGENTIC_PROJECT_ID","AGENTIC_WORKSPACE_BASENAME","AGENTIC_STORAGE_VOLUME","AGENTIC_STORAGE_UID","AGENTIC_STORAGE_GID","COMPOSE_ENV_FILES","COMPOSE_DISABLE_ENV_FILE")
            for k in keys:env.pop(k,None)
            for key,value in [(k,"") for k in keys[:5]]+[("COMPOSE_ENV_FILES","alternate"),("COMPOSE_DISABLE_ENV_FILE","true")]:
                with self.subTest(key=key):
                    r=subprocess.run(["sh",str(p/"init-agentic-storage.sh")],env={**env,key:value},capture_output=True,text=True)
                    self.assertNotEqual(r.returncode,0,r.stdout)
                    self.assertEqual((p/".env").read_text(),original)

            for key in ("COMPOSE_ENV_FILES","COMPOSE_DISABLE_ENV_FILE"):
                (p/".env").write_text(original+key+"=synthetic\n")
                r=subprocess.run(["sh",str(p/"init-agentic-storage.sh")],env=env,capture_output=True,text=True)
                self.assertNotEqual(r.returncode,0,r.stdout)
            (p/".env").write_text(original)
            r=subprocess.run(["sh",str(p/"init-agentic-storage.sh")],env={**env,"AGENTIC_STORAGE_VOLUME":"custom-state"},capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)

    def test_direct_cli_does_not_take_provider_session_lock(self):
        spec=importlib.util.spec_from_file_location("profile",ROOT/"agentic-profile.py")
        mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as d:
            home=Path(d);shared=home/".agentic-profile";shared.mkdir()
            binary=home/"fake";binary.write_text("#!/bin/sh\nexit 0\n");binary.chmod(0o700)
            with mod.profile_lock("codex",shared):
                self.assertEqual(mod.run_direct("codex",["remote-control","--no-daemon"],home,binary),0)
            self.assertFalse((home/".codex"/".agentic-profile-state.json").exists())

if __name__=="__main__":unittest.main()
