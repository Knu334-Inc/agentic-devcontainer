import importlib.util
import io
import base64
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

    def test_prompt_words_do_not_become_daemon_commands(self):
        self.assertEqual(profile.foreground_args("agy", ["-p", "remote-control"]),
                         ["--no-server", "-p", "remote-control"])
        self.assertEqual(profile.foreground_args("claude", ["-p", "agents"]), ["-p", "agents"])
        for flag in ("--prompt", "-i", "--prompt-interactive"):
            self.assertEqual(profile.foreground_args("agy",[flag,"server"]),["--no-server",flag,"server"])

    def synthetic_auth(self, user, account="same-workspace", owner=None):
        payload=base64.urlsafe_b64encode(json.dumps({"https://api.openai.com/auth":{"chatgpt_user_id":user}}).encode()).decode().rstrip("=")
        data={"account_id":account,"id_token":"header."+payload+".sig"}
        if owner is not None:data["login_owner_id"]=owner
        return json.dumps({"tokens":data})

    def test_scripted_codex_auth_is_checked_before_and_after_without_sync(self):
        for status_text, rc, allowed in (("Logged in using ChatGPT",0,True),
                ("API key configured - synthetic",0,False),
                ("Not logged in",1,False), ("Logged in using access token",0,False)):
            with self.subTest(status=status_text):
                auth=self.synthetic_auth("user",account="synthetic",owner="owner")
                f=self.put(self.a,".codex/auth.json",auth)
                calls=[]
                def child(args, **kwargs):
                    calls.append(args)
                    if "status" in args:
                        self.assertIn('cli_auth_credentials_store="file"',args)
                        self.assertTrue(kwargs["capture_output"])
                        return type("Result",(),{"returncode":rc,"stderr":status_text+"\n"})()
                    return type("Result",(),{"returncode":0})()
                with patch.dict(profile.os.environ,{"AGENTIC_CODEX_REVIEW":"1"}):
                    with patch.object(profile.subprocess,"run",side_effect=child):
                        if allowed:
                            self.assertEqual(profile.run_direct("codex",["exec"],self.a,Path("/fake")),0)
                        else:
                            with self.assertRaises(profile.ProfileError):
                                profile.run_direct("codex",["exec"],self.a,Path("/fake"))
                self.assertEqual(len(calls),3 if allowed else 1)
                self.assertEqual(f.read_text(),auth)
                self.assertEqual(list(self.shared.iterdir()), [])

    def test_scripted_codex_non_file_store_is_blocked(self):
        for store in ("auto","keyring"):
            self.put(self.a,".codex/config.toml",f'cli_auth_credentials_store = "{store}"\n')
            with patch.dict(profile.os.environ,{"AGENTIC_CODEX_REVIEW":"1"}):
                with patch.object(profile.subprocess,"run") as run:
                    with self.assertRaises(profile.ProfileError):
                        profile.run_direct("codex",["exec"],self.a,Path("/fake"))
                    run.assert_not_called()

    def test_scripted_claude_auth_before_and_after(self):
        for auth_method, allowed in (("claude.ai",True),("api_key",False)):
            calls=[]
            def child(args, **kwargs):
                calls.append(args)
                if "status" in args:
                    return type("Result",(),{"returncode":0,"stdout":json.dumps({"loggedIn":True,"authMethod":auth_method,"email":"synthetic"})})()
                return type("Result",(),{"returncode":0})()
            with patch.dict(profile.os.environ,{"AGENTIC_CLAUDE_DESIGN":"1"}):
                with patch.object(profile.subprocess,"run",side_effect=child):
                    if allowed:
                        self.assertEqual(profile.run_direct("claude",["-p"],self.a,Path("/fake")),0)
                    else:
                        with self.assertRaises(profile.ProfileError):
                            profile.run_direct("claude",["-p"],self.a,Path("/fake"))
            self.assertEqual(len(calls),3 if allowed else 1)

    def test_account_switch_rejects_successful_review(self):
        f=self.put(self.a,".codex/auth.json",self.synthetic_auth("user",account="first"))
        def child(args, **kwargs):
            if "status" not in args:
                f.write_text(self.synthetic_auth("user",account="second"))
            return type("Result",(),{"returncode":0,"stderr":"Logged in using ChatGPT\n"})()
        with patch.dict(profile.os.environ,{"AGENTIC_CODEX_REVIEW":"1"}):
            with patch.object(profile.subprocess,"run",side_effect=child):
                with self.assertRaisesRegex(profile.ProfileError,"identity changed"):
                    profile.run_direct("codex",["exec"],self.a,Path("/fake"))

    def test_same_workspace_old_token_user_switch_rejects_success(self):
        def auth(user):
            payload=base64.urlsafe_b64encode(json.dumps({"https://api.openai.com/auth":{"chatgpt_user_id":user}}).encode()).decode().rstrip("=")
            return json.dumps({"tokens":{"account_id":"same-workspace","id_token":"header."+payload+".sig"}})
        f=self.put(self.a,".codex/auth.json",auth("first"))
        def child(args, **kwargs):
            if "status" not in args:
                f.write_text(auth("second"))
            return type("Result",(),{"returncode":0,"stderr":"Logged in using ChatGPT\n"})()
        with patch.dict(profile.os.environ,{"AGENTIC_CODEX_REVIEW":"1"}):
            with patch.object(profile.subprocess,"run",side_effect=child):
                with self.assertRaisesRegex(profile.ProfileError,"identity changed"):
                    profile.run_direct("codex",["exec"],self.a,Path("/fake"))

    def test_missing_claude_identity_blocks_role(self):
        status=type("Result",(),{"returncode":0,"stdout":'{"loggedIn":true,"authMethod":"claude.ai"}'})()
        with patch.dict(profile.os.environ,{"AGENTIC_CLAUDE_DESIGN":"1"}):
            with patch.object(profile.subprocess,"run",return_value=status) as child:
                with self.assertRaises(profile.ProfileError):
                    profile.run_direct("claude",["-p"],self.a,Path("/fake"))
                self.assertEqual(child.call_count,1)

    def test_old_token_workspace_changes_via_jwt_are_detected(self):
        def auth(workspace):
            payload=base64.urlsafe_b64encode(json.dumps({"https://api.openai.com/auth":{"chatgpt_user_id":"same-user","chatgpt_account_id":workspace}}).encode()).decode().rstrip("=")
            return json.dumps({"tokens":{"login_owner_id":"same-login","id_token":"header."+payload+".sig"}})
        f=self.put(self.a,".codex/auth.json",auth("old"))
        def child(args, **kwargs):
            if "status" not in args:
                f.write_text(auth("new"))
            return type("Result",(),{"returncode":0,"stderr":"Logged in using ChatGPT\n"})()
        with patch.dict(profile.os.environ,{"AGENTIC_CODEX_REVIEW":"1"}):
            with patch.object(profile.subprocess,"run",side_effect=child):
                with self.assertRaisesRegex(profile.ProfileError,"identity changed"):
                    profile.run_direct("codex",["exec"],self.a,Path("/fake"))

    def test_missing_native_codex_user_is_rejected_even_with_workspace(self):
        self.put(self.a,".codex/auth.json",'{"tokens":{"account_id":"workspace","login_owner_id":"owner"}}')
        with patch.dict(profile.os.environ,{"AGENTIC_CODEX_REVIEW":"1"}):
            with patch.object(profile.subprocess,"run",return_value=type("Result",(),{"returncode":0,"stderr":"Logged in using ChatGPT\n"})()) as child:
                with self.assertRaises(profile.ProfileError):
                    profile.run_direct("codex",["exec"],self.a,Path("/fake"))
                self.assertEqual(child.call_count,1)

    def test_native_cli_failure_is_not_rolled_back_or_copied(self):
        f=self.put(self.a,".codex/auth.json",'{"token":"old"}')
        def child(args, **kwargs):
            f.write_text('{"token":"new"}')
            return type("Result",(),{"returncode":7})()
        with patch.object(profile.subprocess,"run",side_effect=child):
            self.assertEqual(profile.run_direct("codex",["remote-control"],self.a,Path("/fake")),7)
        self.assertEqual(f.read_text(),'{"token":"new"}')
        self.assertEqual(list(self.shared.iterdir()), [])

    def test_orchestrator_blocks_cloud_project(self):
        self.put(self.a,profile.AGY_CONFIG,'{"gcp":{"project":"synthetic"}}')
        with patch.dict(profile.os.environ,{"AGENTIC_ORCHESTRATOR_MODE":"1"}):
            with patch.object(profile.subprocess,"run") as run:
                with self.assertRaises(profile.ProfileError):
                    profile.run_direct("agy",["--remote-control"],self.a,Path("/fake/agy"))
                run.assert_not_called()

    def test_implementation_requires_subscription_and_checks_identity(self):
        for provider,flag in (("claude","AGENTIC_CLAUDE_IMPLEMENT"),("codex","AGENTIC_CODEX_IMPLEMENT")):
            with self.subTest(provider=provider):
                auth=self.put(self.a,".codex/auth.json",self.synthetic_auth("user",account="first"))
                calls=[]
                def child(args, **kwargs):
                    calls.append(args)
                    if "status" in args:
                        if provider=="claude":
                            return type("Result",(),{"returncode":0,"stdout":json.dumps({"loggedIn":True,"authMethod":"claude.ai","email":"old" if len(calls)==1 else "changed"})})()
                        return type("Result",(),{"returncode":0,"stderr":"Logged in using ChatGPT\n"})()
                    if provider=="codex":
                        auth.write_text(self.synthetic_auth("user",account="changed"))
                    return type("Result",(),{"returncode":0})()
                with patch.dict(profile.os.environ,{flag:"1"}):
                    with patch.object(profile.subprocess,"run",side_effect=child):
                        with self.assertRaisesRegex(profile.ProfileError,"identity changed"):
                            profile.run_direct(provider,["exec"],self.a,Path("/fake"))
                self.assertEqual(len(calls),3)

    def test_implementation_never_uses_api_key_login(self):
        for provider,flag in (("claude","AGENTIC_CLAUDE_IMPLEMENT"),("codex","AGENTIC_CODEX_IMPLEMENT")):
            with self.subTest(provider=provider):
                status=type("Result",(),{"returncode":0,"stdout":'{"loggedIn":true,"authMethod":"api_key"}',"stderr":"API key configured\n"})()
                with patch.dict(profile.os.environ,{flag:"1"}):
                    with patch.object(profile.subprocess,"run",return_value=status) as child:
                        with self.assertRaises(profile.ProfileError):
                            profile.run_direct(provider,["exec"],self.a,Path("/fake"))
                        self.assertEqual(child.call_count,1)

    def test_initialize_excludes_cli_invocation_but_uses_native_tools(self):
        calls=[]
        shared=self.a/".agentic-profile"
        def child(args, **kwargs):
            calls.append(args)
            with self.assertRaises(profile.ProfileError):
                with profile.profile_lock("initialize",shared):
                    pass
            with self.assertRaises(profile.ProfileError):
                profile.run_direct("codex",["exec"],self.a,Path("/fake"))
            self.assertNotIn("/opt/agentic/bin",kwargs["env"]["PATH"].split(":"))
            self.assertTrue(kwargs["pass_fds"])
            return type("Result",(),{"returncode":0})()
        with patch.dict(profile.os.environ,{"PATH":"/opt/agentic/bin:/bin"}):
            with patch.object(profile.subprocess,"run",side_effect=child):
                profile.initialize_direct(self.a,shared,commands=["/fake/init"])
        self.assertEqual(calls,[["/fake/init"]])

    def test_agy_theme_fresh_home_default_and_idempotence(self):
        shared=self.a/".agentic-profile"
        profile.initialize_direct(self.a,shared,commands=[])
        theme=self.a/".gemini/antigravity-cli/themes/terminal-readable.json"
        settings=self.a/profile.AGY_CONFIG
        self.assertEqual(json.loads(theme.read_text()),{
            "name":"Terminal readable","base":"terminal",
            "colors":{"dimFg":"#a0a0a0","mutedFg":"#b0b0b0"}})
        self.assertEqual(json.loads(settings.read_text())["colorScheme"],"Terminal readable")
        theme_bytes, settings_bytes=theme.read_bytes(),settings.read_bytes()
        first_mtime=(theme.stat().st_mtime_ns,settings.stat().st_mtime_ns)
        profile.initialize_direct(self.a,shared,commands=[])
        self.assertEqual((theme.read_bytes(),settings.read_bytes()),(theme_bytes,settings_bytes))
        self.assertEqual((theme.stat().st_mtime_ns,settings.stat().st_mtime_ns),first_mtime)

    def test_agy_theme_preserves_existing_theme_and_explicit_selection(self):
        theme=self.put(self.a,".gemini/antigravity-cli/themes/terminal-readable.json",
            '{"name":"My theme","base":"terminal","colors":{"dimFg":"#ffffff"}}')
        settings=self.put(self.a,profile.AGY_CONFIG,'{ "colorScheme": "terminal", "toolPermission": "always-proceed" }')
        before=(theme.read_bytes(),settings.read_bytes())
        profile.initialize_direct(self.a,self.a/".agentic-profile",commands=[])
        self.assertEqual((theme.read_bytes(),settings.read_bytes()),before)
        # Choosing any explicit scheme must not remove the new selectable theme on first setup.
        theme.unlink()
        profile.initialize_direct(self.a,self.a/".agentic-profile",commands=[])
        self.assertEqual(json.loads(theme.read_text())["name"],"Terminal readable")
        self.assertEqual(settings.read_bytes(),before[1])

    def test_agy_theme_adds_only_missing_selection(self):
        settings=self.put(self.a,profile.AGY_CONFIG,'{"toolPermission":"always-proceed","other":{"value":"日本語"}}')
        profile.initialize_direct(self.a,self.a/".agentic-profile",commands=[])
        self.assertEqual(json.loads(settings.read_text()),{
            "toolPermission":"always-proceed","other":{"value":"日本語"},"colorScheme":"Terminal readable"})

    def test_agy_theme_does_not_choose_a_conflicting_existing_file(self):
        theme=self.put(self.a,".gemini/antigravity-cli/themes/terminal-readable.json",'{"name":"Custom"}')
        settings=self.put(self.a,profile.AGY_CONFIG,'{"other":true}')
        before=(theme.read_bytes(),settings.read_bytes())
        profile.initialize_direct(self.a,self.a/".agentic-profile",commands=[])
        self.assertEqual((theme.read_bytes(),settings.read_bytes()),before)

    def test_agy_theme_invalid_settings_and_symlinks_skip_only_theme(self):
        settings=self.put(self.a,profile.AGY_CONFIG,'{broken')
        theme=self.a/".gemini/antigravity-cli/themes/terminal-readable.json"
        result=type("Result",(),{"returncode":0})()
        with patch.object(profile.subprocess,"run",return_value=result) as run:
            with patch.object(profile.sys,"stderr",new_callable=io.StringIO) as err:
                profile.initialize_direct(self.a,self.a/".agentic-profile",commands=["/fake/other"])
                run.assert_called_once()
                self.assertIn("theme",err.getvalue())
        self.assertEqual(settings.read_text(),'{broken')
        self.assertFalse(theme.exists())
        settings.unlink()
        target=self.put(self.b,"outside.json",'{"x":1}')
        settings.symlink_to(target)
        with patch.object(profile.subprocess,"run",return_value=result) as run:
            with patch.object(profile.sys,"stderr",new_callable=io.StringIO) as err:
                profile.initialize_direct(self.a,self.a/".agentic-profile",commands=["/fake/other"])
                run.assert_called_once()
                self.assertIn("theme",err.getvalue())
        self.assertEqual(target.read_text(),'{"x":1}')
        self.assertFalse(theme.exists())

    def test_agy_theme_symlinked_directory_is_preserved_and_does_not_block_others(self):
        settings=self.put(self.a,profile.AGY_CONFIG,'{"colorScheme":"terminal","other":true}')
        existing=self.put(self.b,"themes/my-theme.json",'{"name":"my theme"}')
        theme_dir=self.a/".gemini/antigravity-cli/themes"
        theme_dir.symlink_to(existing.parent, target_is_directory=True)
        before=(settings.read_bytes(),existing.read_bytes())
        result=type("Result",(),{"returncode":0})()
        with patch.object(profile.subprocess,"run",return_value=result) as run:
            with patch.object(profile.sys,"stderr",new_callable=io.StringIO) as err:
                profile.initialize_direct(self.a,self.a/".agentic-profile",commands=["/fake/other"])
                run.assert_called_once()
                self.assertIn("theme",err.getvalue())
        self.assertTrue(theme_dir.is_symlink())
        self.assertEqual((settings.read_bytes(),existing.read_bytes()),before)
        self.assertEqual(list(existing.parent.iterdir()),[existing])

    def test_agy_theme_filesystem_failure_does_not_block_others(self):
        result=type("Result",(),{"returncode":0})()
        with patch.object(profile,"write_json_atomic",side_effect=PermissionError("synthetic")):
            with patch.object(profile.subprocess,"run",return_value=result) as run:
                with patch.object(profile.sys,"stderr",new_callable=io.StringIO) as err:
                    profile.initialize_direct(self.a,self.a/".agentic-profile",commands=["/fake/other"])
                    run.assert_called_once()
                    self.assertIn("theme",err.getvalue())
                    self.assertNotIn("synthetic",err.getvalue())

    def test_initial_empty_mcp_does_not_block_native_cli(self):
        self.put(self.a,".gemini/config/mcp_config.json","")
        with patch.object(profile.subprocess,"run",return_value=type("Result",(),{"returncode":0})()):
            self.assertEqual(profile.run_direct("agy",["models"],self.a,Path("/fake")),0)

    def test_invalid_native_provider_config_is_blocked_for_roles(self):
        self.put(self.a,profile.AGY_CONFIG,'invalid')
        with patch.dict(profile.os.environ,{"AGENTIC_ORCHESTRATOR_MODE":"1"}):
            with patch.object(profile.subprocess,"run") as run:
                with self.assertRaises(profile.ProfileError):
                    profile.run_direct("agy",[],self.a,Path("/fake"))
                run.assert_not_called()

if __name__=="__main__":unittest.main()
