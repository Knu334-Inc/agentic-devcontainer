import importlib.util
import json
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / ".devcontainer" / "agentic-profile.py"
SPEC = importlib.util.spec_from_file_location("agentic_profile", MODULE)
profile = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(profile)


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.shared, self.a, self.b = (self.root / name for name in ("shared", "repo-a", "repo-b"))
        for d in (self.shared, self.a, self.b):
            d.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def put(self, home, rel, text):
        p = home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def test_claude_auth_settings_and_skills_reused_but_not_history(self):
        self.put(self.a, ".claude/.credentials.json", '{"token":"synthetic-A"}')
        self.put(self.a, ".claude/settings.json", '{"model":"opus"}')
        self.put(self.a, ".claude/skills/example/SKILL.md", "shared skill")
        self.put(self.a, ".claude/projects/-workspace/session.jsonl", "A conversation")
        self.put(self.a, ".claude/history.jsonl", "A history")
        self.put(self.a, ".claude/.claude.json", '{"projects":{"A":{}}}')
        profile.sync_profile("claude", self.a, self.shared)
        profile.sync_profile("claude", self.b, self.shared)
        for rel in (".claude/.credentials.json", ".claude/settings.json", ".claude/skills/example/SKILL.md"):
            self.assertEqual((self.a / rel).read_bytes(), (self.b / rel).read_bytes())
        for rel in (".claude/projects", ".claude/history.jsonl", ".claude/.claude.json"):
            self.assertFalse((self.b / rel).exists())
            self.assertFalse((self.shared / "claude" / rel).exists())
        self.put(self.b, ".claude/projects/-workspace/session.jsonl", "B conversation")
        self.assertEqual((self.a / ".claude/projects/-workspace/session.jsonl").read_text(), "A conversation")

    def test_codex_configuration_excludes_trust_and_runtime_paths(self):
        self.put(self.a, ".codex/auth.json", '{"token":"synthetic-A"}')
        self.put(self.a, ".codex/config.toml", 'model = "astra"\nsqlite_home = "/repo-a/db"\n[projects."/workspace"]\ntrust_level = "trusted"\n')
        self.put(self.a, ".codex/sessions/run.jsonl", "A")
        self.put(self.a, ".codex/archived_sessions/old.jsonl", "old A")
        self.put(self.a, ".codex/state_5.sqlite", "A database")
        self.put(self.a, ".codex/session_index.jsonl", "A index")
        self.put(self.b, ".codex/config.toml", 'sqlite_home = "/repo-b/db"\n[projects."/workspace"]\ntrust_level = "untrusted"\n')
        profile.sync_profile("codex", self.a, self.shared)
        profile.sync_profile("codex", self.b, self.shared)
        a = tomllib.loads((self.a / ".codex/config.toml").read_text())
        b = tomllib.loads((self.b / ".codex/config.toml").read_text())
        self.assertEqual(a["model"], b["model"])
        self.assertEqual(a["projects"]["/workspace"]["trust_level"], "trusted")
        self.assertEqual(b["projects"]["/workspace"]["trust_level"], "untrusted")
        self.assertEqual(b["sqlite_home"], "/repo-b/db")
        shared_config = tomllib.loads((self.shared / "codex/.codex/config.toml").read_text())
        self.assertNotIn("projects", shared_config)
        self.assertNotIn("sqlite_home", shared_config)
        for rel in (".codex/sessions", ".codex/archived_sessions", ".codex/state_5.sqlite", ".codex/session_index.jsonl"):
            self.assertFalse((self.b / rel).exists())

    def test_codex_hook_trust_state_is_private_but_hook_options_shared(self):
        rel=".codex/config.toml"
        self.put(self.a,rel, 'model="astra"\n[hooks]\nenabled=true\n[hooks.state."/workspace/.codex/hooks.json"]\ntrusted_hash="A"\n')
        self.put(self.b,rel, '[hooks.state."/workspace/.codex/hooks.json"]\ntrusted_hash="B"\n')
        profile.sync_profile("codex",self.a,self.shared)
        profile.sync_profile("codex",self.b,self.shared)
        a=tomllib.loads((self.a/rel).read_text())
        b=tomllib.loads((self.b/rel).read_text())
        common=tomllib.loads((self.shared/"codex"/rel).read_text())
        self.assertTrue(b["hooks"]["enabled"])
        self.assertEqual(a["hooks"]["state"]["/workspace/.codex/hooks.json"]["trusted_hash"],"A")
        self.assertEqual(b["hooks"]["state"]["/workspace/.codex/hooks.json"]["trusted_hash"],"B")
        self.assertNotIn("state",common["hooks"])

    def test_logged_out_shared_credential_not_revived_by_old_uninitialized_repo(self):
        rel=".claude/.credentials.json"
        self.put(self.a,rel,'{"token":"old-A"}')
        self.put(self.b,rel,'{"token":"old-B"}')
        profile.sync_profile("claude",self.a,self.shared)
        (self.a/rel).unlink()
        profile.sync_profile("claude",self.a,self.shared)
        with self.assertRaises(profile.ProfileError):
            profile.sync_profile("claude",self.b,self.shared)
        self.assertFalse((self.shared/"claude"/rel).exists())
        self.assertTrue((self.b/rel).exists())
        profile.sync_profile("claude",self.b,self.shared,prefer="shared")
        self.assertFalse((self.b/rel).exists())
        self.assertFalse((self.shared/"claude"/rel).exists())

    def test_antigravity_settings_and_global_plugins_only(self):
        self.put(self.a, ".gemini/antigravity-cli/settings.json", '{"sharedServer":"off"}')
        self.put(self.a, ".gemini/config/plugins/superpowers/plugin.json", "{}")
        self.put(self.a, ".gemini/antigravity-cli/brain/id/transcript.jsonl", "A")
        self.put(self.a, ".gemini/antigravity-cli/cache/last_conversations.json", '["A"]')
        self.put(self.a, ".gemini/config/projects/id.json", "{}")
        self.put(self.a, ".gemini/antigravity-cli/conversations/id.db", "A")
        profile.sync_profile("agy", self.a, self.shared)
        profile.sync_profile("agy", self.b, self.shared)
        self.assertTrue((self.b / ".gemini/config/plugins/superpowers/plugin.json").exists())
        self.assertEqual((self.b / ".gemini/antigravity-cli/settings.json").read_text(), '{"sharedServer":"off"}')
        for rel in (".gemini/antigravity-cli/brain", ".gemini/antigravity-cli/cache", ".gemini/config/projects", ".gemini/antigravity-cli/conversations"):
            self.assertFalse((self.b / rel).exists())

    def test_antigravity_empty_initial_mcp_placeholder_is_not_published(self):
        rel=".gemini/config/mcp_config.json"
        common=self.shared/"agy"/rel
        def models(*args,**kwargs):
            self.put(self.a,rel,"")
            return type("Result",(),{"returncode":0})()
        with patch.object(profile.subprocess,"run",side_effect=models):
            self.assertEqual(profile.run_profile("agy",["models"],self.a,self.shared,Path("/fake/agy")),0)
            self.assertFalse(profile.load_state("agy",self.a)["pending"])
        self.assertEqual((self.a/rel).read_bytes(),b"")
        self.assertFalse(common.exists())
        self.assertIsNone(profile.load_state("agy",self.a)["entries"][rel])
        profile.sync_profile("agy",self.a,self.shared)
        valid='{"mcpServers":{"example":{"command":"echo"}}}'
        self.put(self.a,rel,valid)
        profile.sync_profile("agy",self.a,self.shared)
        self.assertEqual(common.read_text(),valid)
        # A fresh project with a zero-byte placeholder imports real settings.
        self.put(self.b,rel,"")
        profile.sync_profile("agy",self.b,self.shared)
        self.assertEqual((self.b/rel).read_text(),valid)
        # A previously valid file being truncated must not become a deletion.
        self.put(self.b,rel,"")
        with self.assertRaisesRegex(profile.ProfileError,"Invalid JSON"):
            profile.sync_profile("agy",self.b,self.shared)
        self.assertEqual(common.read_text(),valid)
        self.assertEqual((self.b/rel).read_bytes(),b"")

    def test_empty_mcp_exception_does_not_accept_other_corrupt_json(self):
        rel=".gemini/config/mcp_config.json"
        for home, key, content in (
            (self.a,rel,"{"),
            (self.a,rel," "),
            (self.a,".gemini/config/hooks.json",""),
            (self.shared/"agy",rel,""),
        ):
            with self.subTest(home=home,key=key,content=content):
                p=self.put(home,key,content)
                with self.assertRaisesRegex(profile.ProfileError,"Invalid JSON"):
                    profile.sync_profile("agy",self.a,self.shared)
                self.assertEqual(p.read_text(),content)
                p.unlink()

    def test_antigravity_trusted_workspaces_are_private(self):
        rel = ".gemini/antigravity-cli/settings.json"
        self.put(self.a, rel, '{"trustedWorkspaces":["/workspace"],"model":"Neon"}')
        self.put(self.b, rel, '{"trustedWorkspaces":[]}')
        profile.sync_profile("agy", self.a, self.shared)
        profile.sync_profile("agy", self.b, self.shared)
        local = json.loads((self.b / rel).read_text())
        shared = json.loads((self.shared / "agy" / rel).read_text())
        self.assertEqual(local["trustedWorkspaces"], [])
        self.assertEqual(local["model"], "Neon")
        self.assertNotIn("trustedWorkspaces", shared)

    def test_refresh_and_logout_propagate(self):
        rel = ".claude/.credentials.json"
        self.put(self.a, rel, '{"token":"old"}')
        profile.sync_profile("claude", self.a, self.shared)
        profile.sync_profile("claude", self.b, self.shared)
        self.put(self.a, rel, '{"token":"rotated"}')
        profile.sync_profile("claude", self.a, self.shared)
        profile.sync_profile("claude", self.b, self.shared)
        self.assertEqual((self.b / rel).read_text(), '{"token":"rotated"}')
        (self.a / rel).unlink()
        profile.sync_profile("claude", self.a, self.shared)
        profile.sync_profile("claude", self.b, self.shared)
        self.assertFalse((self.b / rel).exists())
        self.assertFalse((self.shared / "claude" / rel).exists())

    def test_conflicting_initial_accounts_are_not_overwritten(self):
        rel = ".claude/.credentials.json"
        self.put(self.a, rel, '{"token":"a"}')
        self.put(self.b, rel, '{"token":"b"}')
        profile.sync_profile("claude", self.a, self.shared)
        with self.assertRaises(profile.ProfileError):
            profile.sync_profile("claude", self.b, self.shared)
        self.assertEqual((self.b / rel).read_text(), '{"token":"b"}')
        self.assertEqual((self.shared / "claude" / rel).read_text(), '{"token":"a"}')

    def test_failed_cli_preserves_local_changes_without_publishing(self):
        rel = ".claude/.credentials.json"
        self.put(self.a, rel, '{"token":"good"}')
        profile.sync_profile("claude", self.a, self.shared)
        def failed(*args, **kwargs):
            self.put(self.a, rel, '{"token":"new-but-unverified"}')
            return type("R", (), {"returncode": 1})()
        with patch.object(profile.subprocess, "run", side_effect=failed):
            self.assertEqual(profile.run_profile("claude", [], self.a, self.shared, Path("/fake")), 1)
        self.assertEqual((self.shared / "claude" / rel).read_text(), '{"token":"good"}')
        with self.assertRaises(profile.ProfileError):
            profile.sync_profile("claude", self.a, self.shared)
        self.assertEqual((self.a / rel).read_text(), '{"token":"new-but-unverified"}')

    def test_successful_cli_publishes_atomic_replacement(self):
        rel = ".codex/auth.json"
        self.put(self.a, rel, '{"token":"a"}')
        def success(*args, **kwargs):
            p = self.put(self.a, ".codex/auth.tmp", '{"token":"b"}')
            p.replace(self.a / rel)
            return type("R", (), {"returncode": 0})()
        with patch.object(profile.subprocess, "run", side_effect=success):
            self.assertEqual(profile.run_profile("codex", ["exec"], self.a, self.shared, Path("/fake")), 0)
        profile.sync_profile("codex", self.b, self.shared)
        self.assertEqual((self.b / rel).read_text(), '{"token":"b"}')

    def test_explicit_resolution_keeps_losing_version(self):
        rel = ".claude/.credentials.json"
        self.put(self.a, rel, '{"token":"a"}')
        self.put(self.b, rel, '{"token":"b"}')
        profile.sync_profile("claude", self.a, self.shared)
        profile.sync_profile("claude", self.b, self.shared, prefer="shared")
        self.assertEqual((self.b / rel).read_text(), '{"token":"a"}')
        backups = list((self.b / ".claude/.agentic-profile-conflicts").rglob(".credentials.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), '{"token":"b"}')

    def test_internal_relative_skill_symlink_is_preserved(self):
        skill = self.put(self.a, ".claude/skills/demo/content.md", "text")
        (skill.parent / "SKILL.md").symlink_to("content.md")
        profile.sync_profile("claude", self.a, self.shared)
        profile.sync_profile("claude", self.b, self.shared)
        link = self.b / ".claude/skills/demo/SKILL.md"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.read_text(), "text")

    def test_detached_modes_are_rejected(self):
        for name, args in (("agy", ["--server=true"]), ("agy", ["server", "start"]),
                           ("claude", ["--bg=true"]), ("agy", ["--no-server", "remote-control", "start"]),
                           ("agy", ["--remote-control", "--hub"]), ("agy", ["--model", "gemini-4-neon", "remote-control", "start"]),
                           ("claude", ["--remote-control", "--bg"]), ("claude", ["--background", "work"]),
                           ("codex", ["app-server", "daemon", "start"]), ("codex", ["remote-control", "pair"])):
            with self.subTest(name=name, args=args):
                with self.assertRaises(profile.ProfileError):
                    profile.foreground_args(name, args)
        self.assertIn("--no-server", profile.foreground_args("agy", ["--model", "gemini-4-neon-xhigh"]))
        self.assertIn("--no-daemon", profile.foreground_args("codex", ["exec"]))
        self.assertEqual(profile.foreground_args("agy", ["a normal prompt"]),["--no-server","a normal prompt"])

    def test_foreground_remote_control_is_allowed(self):
        for args in (["--remote-control"], ["--rc"], ["remote-control"], ["rc"]):
            with self.subTest(args=args):
                self.assertEqual(profile.foreground_args("claude", args), args)
        self.assertEqual(profile.foreground_args("agy", ["--remote-control"]),
                         ["--no-server", "--remote-control"])
        self.assertEqual(profile.foreground_args("agy", ["--no-server", "--remote-control"]),
                         ["--no-server", "--remote-control"])

    def test_scripted_codex_auth_is_checked_under_lock_and_non_destructive(self):
        for status_text, rc, allowed in (("Logged in using ChatGPT",0,True),
                ("API key configured - synthetic",0,False),
                ("Not logged in",1,False), ("Logged in using access token",0,False)):
            with self.subTest(status=status_text):
                self.put(self.a,".codex/auth.json",'{"synthetic":"unchanged"}')
                calls=[]
                def child(args, **kwargs):
                    calls.append(args)
                    with self.assertRaises(profile.ProfileError):
                        profile.sync_profile("codex", self.b, self.shared)
                    if "status" in args:
                        self.assertIn('cli_auth_credentials_store="file"',args)
                        self.assertTrue(kwargs["capture_output"])
                        return type("Result",(),{"returncode":rc,"stderr":status_text+"\n"})()
                    return type("Result",(),{"returncode":0})()
                with patch.dict(profile.os.environ,{"AGENTIC_CODEX_REVIEW":"1"}):
                    with patch.object(profile.subprocess,"run",side_effect=child):
                        if allowed:
                            self.assertEqual(profile.run_profile("codex",["exec"],self.a,self.shared,Path("/fake")),0)
                        else:
                            with self.assertRaises(profile.ProfileError):
                                profile.run_profile("codex",["exec"],self.a,self.shared,Path("/fake"))
                self.assertEqual(len(calls),2 if allowed else 1)
                self.assertEqual((self.a/".codex/auth.json").read_text(),'{"synthetic":"unchanged"}')

    def test_scripted_codex_non_file_store_is_blocked(self):
        for store in ("auto","keyring"):
            with self.subTest(store=store):
                self.put(self.a,".codex/config.toml",f'cli_auth_credentials_store = "{store}"\n')
                with patch.dict(profile.os.environ,{"AGENTIC_CODEX_REVIEW":"1"}):
                    with patch.object(profile.subprocess,"run") as run:
                        with self.assertRaises(profile.ProfileError):
                            profile.run_profile("codex",["exec"],self.a,self.shared,Path("/fake"))
                        run.assert_not_called()

    def test_scripted_claude_auth_status_and_design_share_lock(self):
        for auth_method, allowed in (("claude.ai",True),("api_key",False)):
            with self.subTest(auth_method=auth_method):
                self.put(self.a,".claude/.credentials.json",'{"synthetic":"unchanged"}')
                calls=[]
                def child(args, **kwargs):
                    calls.append(args)
                    # A second home's auth switch would acquire this same
                    # lock. It must be blocked during the status and design.
                    with self.assertRaises(profile.ProfileError):
                        profile.run_profile("claude",["auth","login"],self.b,self.shared,Path("/fake"))
                    if "status" in args:
                        return type("Result",(),{"returncode":0,"stdout":json.dumps({"loggedIn":True,"authMethod":auth_method})})()
                    return type("Result",(),{"returncode":0})()
                with patch.dict(profile.os.environ,{"AGENTIC_CLAUDE_DESIGN":"1"}):
                    with patch.object(profile.subprocess,"run",side_effect=child):
                        if allowed:
                            self.assertEqual(profile.run_profile("claude",["-p"],self.a,self.shared,Path("/fake")),0)
                        else:
                            with self.assertRaises(profile.ProfileError):
                                profile.run_profile("claude",["-p"],self.a,self.shared,Path("/fake"))
                self.assertEqual(len(calls),2 if allowed else 1)
                self.assertEqual((self.a/".claude/.credentials.json").read_text(),'{"synthetic":"unchanged"}')

    def test_auth_status_partial_refresh_requires_explicit_resolution(self):
        for provider, rel, marker in (
                ("claude",".claude/.credentials.json","AGENTIC_CLAUDE_DESIGN"),
                ("codex",".codex/auth.json","AGENTIC_CODEX_REVIEW")):
            with self.subTest(provider=provider):
                self.put(self.a,rel,'{"token":"prior"}')
                profile.sync_profile(provider,self.a,self.shared)
                profile.sync_profile(provider,self.b,self.shared)
                def fail_status(args,**kwargs):
                    self.assertIn("status",args)
                    self.put(self.a,rel,'{"token":"partial-refresh"}')
                    return type("Result",(),{"returncode":1,"stdout":"","stderr":""})()
                with patch.dict(profile.os.environ,{marker:"1"}):
                    with patch.object(profile.subprocess,"run",side_effect=fail_status):
                        with self.assertRaises(profile.ProfileError):
                            profile.run_profile(provider,["-p" if provider=="claude" else "exec"],self.a,self.shared,Path("/fake"))
                self.assertTrue(profile.load_state(provider,self.a)["pending"])
                with self.assertRaises(profile.ProfileError):
                    profile.sync_profile(provider,self.a,self.shared)
                profile.sync_profile(provider,self.b,self.shared)
                self.assertEqual((self.shared/provider/rel).read_text(),'{"token":"prior"}')
                self.assertEqual((self.b/rel).read_text(),'{"token":"prior"}')
                self.assertEqual((self.a/rel).read_text(),'{"token":"partial-refresh"}')

    def test_auth_status_successful_refresh_publishes_after_main_success(self):
        for provider, rel, marker in (
                ("claude",".claude/.credentials.json","AGENTIC_CLAUDE_DESIGN"),
                ("codex",".codex/auth.json","AGENTIC_CODEX_REVIEW")):
            with self.subTest(provider=provider):
                self.put(self.a,rel,'{"token":"prior"}')
                profile.sync_profile(provider,self.a,self.shared)
                calls=[]
                def child(args,**kwargs):
                    calls.append(args)
                    self.assertTrue(profile.load_state(provider,self.a)["pending"])
                    self.assertEqual((self.shared/provider/rel).read_text(),'{"token":"prior"}')
                    if "status" in args:
                        self.put(self.a,rel,'{"token":"refreshed"}')
                    return type("Result",(),{"returncode":0,"stdout":'{"loggedIn":true,"authMethod":"claude.ai"}',
                                             "stderr":"Logged in using ChatGPT\n"})()
                with patch.dict(profile.os.environ,{marker:"1"}):
                    with patch.object(profile.subprocess,"run",side_effect=child):
                        self.assertEqual(profile.run_profile(provider,["-p" if provider=="claude" else "exec"],self.a,self.shared,Path("/fake")),0)
                self.assertEqual(len(calls),2)
                profile.sync_profile(provider,self.b,self.shared)
                self.assertEqual((self.b/rel).read_text(),'{"token":"refreshed"}')
                self.assertFalse(profile.load_state(provider,self.a)["pending"])

    def test_orchestrator_blocks_cloud_project_after_sync(self):
        self.put(self.a,profile.AGY_CONFIG,'{"gcp":{"project":"synthetic","location":"global"}}')
        profile.sync_profile("agy",self.a,self.shared)
        with patch.dict(profile.os.environ,{"AGENTIC_ORCHESTRATOR_MODE":"1"}):
            with patch.object(profile.subprocess,"run") as run:
                with self.assertRaises(profile.ProfileError):
                    profile.run_profile("agy",["--remote-control"],self.b,self.shared,Path("/fake/agy"))
                run.assert_not_called()

    def test_prompt_words_do_not_become_daemon_commands(self):
        self.assertEqual(profile.foreground_args("agy", ["-p", "remote-control"]),
                         ["--no-server", "-p", "remote-control"])
        self.assertEqual(profile.foreground_args("claude", ["-p", "agents"]), ["-p", "agents"])
        for flag in ("--prompt", "-i", "--prompt-interactive"):
            self.assertEqual(profile.foreground_args("agy",[flag,"server"]),["--no-server",flag,"server"])

    def test_remote_control_retains_provider_lock_and_sync(self):
        self.put(self.a, ".claude/.credentials.json", '{"token":"old"}')
        def remote_child(args, **kwargs):
            self.assertIn("--remote-control", args)
            with self.assertRaises(profile.ProfileError):
                profile.sync_profile("claude", self.b, self.shared)
            profile.sync_profile("codex", self.b, self.shared)
            self.put(self.a, ".claude/.credentials.json", '{"token":"new"}')
            return type("Result", (), {"returncode": 0})()
        with patch.object(profile.subprocess, "run", side_effect=remote_child):
            self.assertEqual(profile.run_profile("claude", ["--remote-control"], self.a,
                                                self.shared, Path("/fake/claude")), 0)
        profile.sync_profile("claude", self.b, self.shared)
        self.assertEqual((self.b/".claude/.credentials.json").read_text(), '{"token":"new"}')

    def test_initialize_imports_before_local_defaults_and_serializes(self):
        self.put(self.a,".claude/skills/other/SKILL.md","already shared")
        profile.sync_profile("claude",self.a,self.shared)
        calls=[]
        def init_child(args, **kwargs):
            calls.append(args)
            self.assertEqual((self.b/".claude/skills/other/SKILL.md").read_text(),"already shared")
            for provider in ("claude","codex","skills"):
                with self.assertRaises(profile.ProfileError):
                    with profile.profile_lock(provider,self.shared):
                        pass
            self.put(self.b,".claude/skills/playwright-cli/SKILL.md","new")
            return type("Result",(),{"returncode":0})()
        with patch.object(profile.subprocess,"run",side_effect=init_child):
            profile.initialize_profiles(self.b,self.shared,commands=["/fake/init"])
        self.assertEqual(len(calls),1)
        self.assertEqual((self.shared/"claude/.claude/skills/other/SKILL.md").read_text(),"already shared")
        self.assertEqual((self.shared/"claude/.claude/skills/playwright-cli/SKILL.md").read_text(),"new")

    def test_same_provider_lock_only(self):
        with profile.profile_lock("claude", self.shared):
            with self.assertRaises(profile.ProfileError):
                profile.sync_profile("claude", self.a, self.shared)
            profile.sync_profile("codex", self.a, self.shared)

    def test_symlink_and_invalid_json_fail_closed(self):
        (self.a / ".claude").mkdir()
        secret = self.put(self.root, "secret", '{"secret":"do not export"}')
        (self.a / ".claude/.credentials.json").symlink_to(secret)
        with self.assertRaises(profile.ProfileError):
            profile.sync_profile("claude", self.a, self.shared)
        (self.a / ".claude/.credentials.json").unlink()
        self.put(self.a, ".claude/.credentials.json", "not-json")
        with self.assertRaises(profile.ProfileError):
            profile.sync_profile("claude", self.a, self.shared)
        self.assertFalse((self.shared / "claude/.claude/.credentials.json").exists())


if __name__ == "__main__":
    unittest.main()
