import errno
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]/".devcontainer"

def gate():
    spec=importlib.util.spec_from_file_location("firewall_ready",ROOT/"agentic-firewall-ready.py")
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

class FirewallIsolationTest(unittest.TestCase):
    def test_compose_namespace_and_privileges(self):
        s=(ROOT/"docker-compose.yml").read_text()
        main,rest=s.split("\n  network-owner:\n")
        owner,rest=rest.split("\n  firewall:\n")
        fw,helper=rest.split("\n  playwright-cache-init:\n")
        self.assertIn("network_mode: service:network-owner",main)
        self.assertIn("network_mode: service:network-owner",fw)
        self.assertIn("condition: service_completed_successfully",main)
        self.assertIn("firewall:\n        condition: service_completed_successfully",main)
        self.assertIn("cap_drop: [NET_ADMIN, NET_RAW]",main)
        self.assertNotIn("cap_add:",main)
        self.assertIn("cap_drop: [ALL]",owner)
        self.assertIn("cap_drop: [ALL]",fw)
        self.assertIn("cap_add: [NET_ADMIN, NET_RAW]",fw)
        self.assertIn("!= 0000000000003000",(ROOT/"firewall-admin-entrypoint.sh").read_text())
        self.assertNotIn("cap_add:",owner)
        self.assertIn('restart: "no"',fw)
        self.assertIn('/run:rw,nosuid,nodev,noexec',fw)
        self.assertIn('export TMPDIR=/run',(ROOT/'firewall-admin-entrypoint.sh').read_text())
        for data in (owner,fw):
            for forbidden in ("volumes:", "GH_TOKEN", "/workspace", "shared/profile", "keyrings"):
                self.assertNotIn(forbidden,data)
        self.assertIn("networks:\n      - playwright-download",helper.split("\nnetworks:")[0])
        self.assertIn("agentic-firewall-ready.py",main)
        d=(ROOT/"Dockerfile").read_text()
        fw_image,main_image=d.split(" AS firewall-admin",1)[1].split(" AS devcontainer",1)
        self.assertIn("COPY init-firewall.sh",fw_image)
        self.assertNotIn("COPY init-firewall.sh",main_image)
        self.assertNotIn("sudoers.d/node-firewall",main_image)
    def test_gate_distinguishes_success_from_missing_or_failed_policy(self):
        m=gate()
        for positive,negative,expected in [(None,errno.EPERM,True),(None,None,False),
                                           (errno.EPERM,errno.EPERM,False),(None,errno.ECONNREFUSED,False)]:
            with self.subTest(positive=positive,negative=negative):
                with patch.object(m,"probe",side_effect=[positive,negative]):
                    self.assertEqual(m.ready(),expected)
    def test_missing_kernel_marker_does_not_allow_unfiltered_loopback(self):
        m=gate()
        # Test only the local loopback, never the user's real interface.
        with patch.object(m,"probe",return_value=None):
            self.assertFalse(m.ready())
    def test_gate_prevents_exec_without_verified_policy(self):
        m=gate()
        with patch.object(m,"unprivileged",return_value=True),patch.object(m,"ready",return_value=False),patch.object(m.os,"execvp") as run:
            self.assertNotEqual(m.main(["--exec","sleep","infinity"]),0)
            run.assert_not_called()
        with patch.object(m,"unprivileged",return_value=True),patch.object(m,"ready",return_value=True),patch.object(m.os,"execvp") as run:
            m.main(["--exec","sleep","infinity"])
            run.assert_called_once_with("sleep",["sleep","infinity"])

    def test_capabilities_cannot_be_ignored_even_if_marker_matches(self):
        m=gate()
        with patch.object(m,"unprivileged",return_value=False),patch.object(m,"ready",return_value=True),patch.object(m.os,"execvp") as run:
            self.assertNotEqual(m.main(["--exec","sleep","infinity"]),0)
            run.assert_not_called()
