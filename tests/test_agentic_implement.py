import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

ROLE=Path(__file__).resolve().parents[1]/".devcontainer"/"agentic-role.py"
spec=importlib.util.spec_from_file_location("implement_role",ROLE)
role=importlib.util.module_from_spec(spec)
spec.loader.exec_module(role)
HEAD="a"*40
OTHER="b"*40
CTX=("/workspaces/sample",HEAD,"refs/heads/feature-test")

def response(provider, *, status="DONE", session="11111111-2222-4333-8444-555555555555", requested=None, actual=None,
             malformed=False, failed=False, rc=0):
    data={"status":status,"summary":"Tested task"}
    message="APPROVE" if malformed else json.dumps(data)
    if provider=="claude":
        model=actual or requested or "claude-opus-5-6"
        events=[{"type":"system","subtype":"init","session_id":session,"model":model},
                {"type":"assistant","parent_tool_use_id":None,"message":{"model":model}},
                {"type":"result","subtype":"success","is_error":False,"session_id":session,"result":message}]
    else:
        events=[{"type":"thread.started","thread_id":session},{"type":"turn.started"},
                {"type":"item.completed","item":{"type":"agent_message","text":message}},
                {"type":"turn.failed" if failed else "turn.completed"}]
    return subprocess.CompletedProcess([],rc,stdout="\n".join(json.dumps(e) for e in events))

class ImplementTests(unittest.TestCase):
    def run_role(self,args=(), env=None, provider="codex", result=None, contexts=(CTX,CTX)):
        stdout,stderr=io.StringIO(),io.StringIO()
        captured=[]
        def invoke(argv, env, prompt=None, quiet=False):
            captured.append((argv,env,prompt))
            return result or response(provider)
        with patch.dict(os.environ,env or {},clear=True), patch.object(sys,"argv",["role","implement",*args]), patch.object(sys,"stdin",io.StringIO("Approved task brief and report path")), patch.object(role,"refuse_local_managed_config") as managed, patch.object(role,"git_context",create=True,side_effect=contexts), patch.object(role,"invoke",side_effect=invoke), redirect_stdout(stdout),redirect_stderr(stderr):
            try:
                rc=role.main()
            except SystemExit as exc:
                rc=exc.code
        return rc,stdout.getvalue(),stderr.getvalue(),captured,managed

    def test_default_codex_optional_args_and_receipt(self):
        rc,out,err,calls,managed=self.run_role()
        self.assertEqual(rc,0,err)
        a,env,p=calls[0]
        self.assertEqual(Path(a[0]).name,"codex")
        self.assertEqual(a[a.index("-m")+1],"gpt-6.3-astra")
        self.assertIn('model_reasoning_effort="max"',a)
        self.assertIn("danger-full-access",a)
        self.assertEqual(env["AGENTIC_CODEX_IMPLEMENT"],"1")
        self.assertIn("Approved task brief",p)
        result=json.loads(out)
        self.assertEqual((result["provider"],result["task"],result["base"],result["status"],result["session_id"]),("codex",None,HEAD,"DONE","11111111-2222-4333-8444-555555555555"))
        self.assertNotIn("verdict",result)
        self.assertNotIn("actual_model",result)
        managed.assert_called_once_with("review")

    def test_provider_specific_config_and_override(self):
        env={"AGENTIC_IMPLEMENT_PROVIDER":"claude","AGENTIC_CLAUDE_IMPLEMENT_MODEL":"claude-sonnet-5-6",
             "AGENTIC_CLAUDE_IMPLEMENT_EFFORT":"low","AGENTIC_CODEX_IMPLEMENT_MODEL":"future-codex","AGENTIC_CODEX_IMPLEMENT_EFFORT":"high",
             "ANTHROPIC_API_KEY":"synthetic","OPENAI_API_KEY":"synthetic","AGENTIC_CODEX_REVIEW":"1"}
        rc,out,err,calls,managed=self.run_role(env=env,provider="claude",result=response("claude",actual="claude-sonnet-5-6"))
        self.assertEqual(rc,0,err)
        a,e,p=calls[0]
        self.assertEqual(a[a.index("--model")+1],"claude-sonnet-5-6")
        self.assertEqual(a[a.index("--effort")+1],"low")
        self.assertIn("Read,Grep,Glob,Edit,Write,Bash",a)
        self.assertIn("bypassPermissions",a)
        self.assertEqual(e["AGENTIC_CLAUDE_IMPLEMENT"],"1")
        self.assertNotIn("AGENTIC_CODEX_REVIEW",e)
        self.assertNotIn("ANTHROPIC_API_KEY",e)
        self.assertNotIn("OPENAI_API_KEY",e)
        self.assertEqual(json.loads(out)["actual_model"],"claude-sonnet-5-6")
        managed.assert_called_once_with("design")
        rc,out,err,calls,_=self.run_role(["--provider","codex","--model","new-codex","--effort","max"],env=env)
        self.assertEqual(rc,0,err)
        a=calls[0][0]
        self.assertEqual(a[a.index("-m")+1],"new-codex")
        self.assertIn('model_reasoning_effort="max"',a)

    def test_task_base_resume_and_explicit_head_guard(self):
        args=["--task","task-1","--base",HEAD[:7],"--resume","11111111-2222-4333-8444-555555555555"]
        rc,out,err,calls,_=self.run_role(args)
        self.assertEqual(rc,0,err)
        self.assertEqual(json.loads(out)["task"],"task-1")
        self.assertEqual(json.loads(out)["base"],HEAD)
        self.assertIn("11111111-2222-4333-8444-555555555555",calls[0][0])
        rc,out,err,calls,_=self.run_role(["--base",OTHER])
        self.assertNotEqual(rc,0)
        self.assertEqual(calls,[])
        for changed in [("/workspaces/sample",OTHER,CTX[2]),("/workspaces/sample",HEAD,"refs/heads/another")]:
            rc,out,err,calls,_=self.run_role(contexts=(CTX,changed))
            self.assertNotEqual(rc,0)
            self.assertEqual(out,"")
            self.assertEqual(len(calls),1)

    def test_invalid_option_routes_blocked_without_native_call(self):
        for args,env in ((["--provider","gemini"],{}), ([],{"AGENTIC_IMPLEMENT_PROVIDER":""}),
                         (["--task",""],{}), (["--task","line\nextra"],{}),(["--base","HEAD"],{}),
                         (["--sandbox","read-only"],{}),([],{"AGENTIC_CODEX_IMPLEMENT_EFFORT":""}),
                         ([],{"AGENTIC_CODEX_IMPLEMENT_MODEL":"bad model"})):
            with self.subTest(args=args,env=env):
                rc,out,err,calls,_=self.run_role(args,env=env)
                self.assertNotEqual(rc,0)
                self.assertEqual(calls,[])

    def test_incomplete_invalid_wrong_model_and_resume_never_succeed(self):
        for provider,resp in (("codex",response("codex",failed=True)),
                              ("codex",response("codex",rc=1)),
                              ("codex",response("codex",malformed=True)),
                              ("claude",response("claude",actual="claude-sonnet-5-6")),
                              ("claude",response("claude",malformed=True))):
            with self.subTest(provider=provider,resp=resp):
                rc,out,err,calls,_=self.run_role(["--provider",provider],provider=provider,result=resp)
                self.assertNotEqual(rc,0)
                self.assertEqual(out,"")
        rc,out,err,calls,_=self.run_role(["--resume","99999999-2222-4333-8444-555555555555"])
        self.assertNotEqual(rc,0)
        self.assertEqual(out,"")

    def test_non_done_status_remains_non_success_receipt(self):
        for status in ("DONE_WITH_CONCERNS","NEEDS_CONTEXT","BLOCKED"):
            rc,out,err,calls,_=self.run_role(result=response("codex",status=status))
            self.assertNotEqual(rc,0)
            self.assertEqual(json.loads(out)["status"],status)

    def test_real_git_context_captures_repo_head_and_branch(self):
        with tempfile.TemporaryDirectory() as d:
            cwd=os.getcwd()
            try:
                os.chdir(d)
                with self.assertRaises(role.Blocked):
                    role.git_context()
                subprocess.run(["git","init","-q","-b","feature-test"],check=True,capture_output=True)
                with self.assertRaises(role.Blocked):
                    role.git_context()
                subprocess.run(["git","-c","user.name=Fixture","-c","user.email=fixture@example.invalid",
                                "commit","--allow-empty","-qm","synthetic unit-test baseline"],check=True)
                expected=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
                self.assertEqual(role.git_context(),(str(Path(d).resolve()),expected,"refs/heads/feature-test"))
                subprocess.run(["git","switch","--detach","-q"],check=True)
                self.assertEqual(role.git_context(),(str(Path(d).resolve()),expected,None))
            finally:
                os.chdir(cwd)

    def test_partial_claude_turn_preserves_valid_session_for_ledger(self):
        for actual,visible in ((None,True),("claude-sonnet-5-6",False)):
            result=response("claude",rc=1,actual=actual)
            rc,out,err,calls,_=self.run_role(["--provider","claude"],provider="claude",result=result)
            self.assertNotEqual(rc,0)
            self.assertEqual(out,"")
            self.assertEqual("Claude implementation session: 11111111-2222-4333-8444-555555555555" in err,visible)

    def test_managed_policy_stops_before_implementation(self):
        for provider in ("claude","codex"):
            with self.subTest(provider=provider):
                with patch.dict(os.environ,{},clear=True),patch.object(sys,"argv",["role","implement","--provider",provider]),patch.object(sys,"stdin",io.StringIO("task")),patch.object(role,"refuse_local_managed_config",side_effect=role.Blocked("managed policy")),patch.object(role,"invoke") as invoke,redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
                    self.assertEqual(role.main(),1)
                    invoke.assert_not_called()

    def test_other_roles_reject_implementation_options(self):
        for name in ("design","review"):
            with self.subTest(name=name):
                with patch.object(sys,"argv",["role",name,"--provider","claude"]),patch.object(role,"invoke") as invoke,redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        role.main()
                    invoke.assert_not_called()

    def test_codex_resume_pins_current_directory_and_repo_root(self):
        rc,out,err,calls,_=self.run_role(["--resume","11111111-2222-4333-8444-555555555555"])
        self.assertEqual(rc,0,err)
        args,_,prompt=calls[0]
        self.assertLess(args.index("-C"),args.index("resume"))
        self.assertEqual(args[args.index("-C")+1],str(Path.cwd().resolve()))
        self.assertIn('projects.'+json.dumps(CTX[0])+'.trust_level="untrusted"',args)
        self.assertIn(CTX[0],prompt)

    def test_implementation_resume_requires_nonempty_uuid_before_native_call(self):
        for provider in ("codex","claude"):
            for value in ("","named-session","/tmp/other.jsonl","11111111-2222-4333-8444-55555555555"):
                with self.subTest(provider=provider,value=value):
                    rc,out,err,calls,_=self.run_role(["--provider",provider,"--resume",value],provider=provider)
                    self.assertNotEqual(rc,0)
                    self.assertEqual(calls,[])

    def test_truncated_native_output_retains_only_verified_single_session_id(self):
        sid="11111111-2222-4333-8444-555555555555"
        other="99999999-2222-4333-8444-555555555555"
        for provider in ("codex","claude"):
            event={"type":"thread.started","thread_id":sid} if provider=="codex" else {"type":"system","subtype":"init","session_id":sid,"model":"claude-opus-5-6"}
            for starts,requested,visible in (([event],sid,True),([event],other,False),([event,event],sid,False)):
                with self.subTest(provider=provider,starts=len(starts),requested=requested):
                    result=subprocess.CompletedProcess([],1,stdout="\n".join(json.dumps(x) for x in starts)+"\n{truncated")
                    rc,out,err,calls,_=self.run_role(["--provider",provider,"--resume",requested],provider=provider,result=result)
                    self.assertNotEqual(rc,0)
                    self.assertEqual(out,"")
                    self.assertEqual(("implementation session: "+sid) in err,visible)

if __name__=="__main__": unittest.main()
