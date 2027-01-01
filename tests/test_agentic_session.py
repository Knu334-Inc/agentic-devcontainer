import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / ".devcontainer"


@unittest.skipUnless(shutil.which("dbus-run-session") and shutil.which("flock"),
                     "requires Linux dbus-run-session and flock")
class AgenticSessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        (self.home / ".agentic-profile").mkdir(parents=True)
        self.lock = self.home / ".agentic-profile/keyring.lock"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.marker = self.root / "called.json"
        self.unlock_marker = self.root / "unlock-called"
        self.env = dict(os.environ, HOME=str(self.home),
                        PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
                        TEST_VERIFY_SCRIPT=str(ROOT / "verify-agentic-keyring.sh"),
                        TEST_REAL_TIMEOUT=shutil.which("timeout"),
                        TEST_MARKER=str(self.marker), TEST_UNLOCK=str(self.unlock_marker),
                        TEST_LOCK=str(self.lock), TEST_CWD=str(self.root),
                        DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent-test-bus")
        self.fake("gnome-keyring-daemon", """#!/bin/sh
[ "$*" = '--unlock --components=secrets' ] || exit 91
[ -n "$DBUS_SESSION_BUS_ADDRESS" ] || exit 92
[ "$(cat)" = test-password ] || exit 93
: > "$TEST_UNLOCK"
exit "${TEST_UNLOCK_RC:-0}"
""")
        self.fake("timeout", """#!/bin/sh
if [ "$*" = '--kill-after=2s 15s /usr/local/bin/verify-agentic-keyring.sh' ]; then
    exec "$TEST_REAL_TIMEOUT" --kill-after=2s 15s bash "$TEST_VERIFY_SCRIPT"
fi
exec "$TEST_REAL_TIMEOUT" "$@"
""")
        self.fake("gdbus", """#!/bin/sh
[ -n "$DBUS_SESSION_BUS_ADDRESS" ] || exit 90
case "$*" in
    *ReadAlias*) printf "(objectpath '/org/freedesktop/secrets/collection/login',)\\n";;
    *) printf "(<%s>,)\\n" "${TEST_LOCKED:-false}";;
esac
""")
        self.fake("requested-cli", """#!/usr/bin/env python3
import json, os, subprocess, sys
assert os.environ.get("DBUS_SESSION_BUS_ADDRESS") != "unix:path=/nonexistent-test-bus"
assert os.environ.get("DBUS_SESSION_BUS_ADDRESS")
assert os.getcwd() == os.environ["TEST_CWD"]
assert "keyring_password" not in os.environ
# The foreground D-Bus supervisor owns the lock; do not leak its
# descriptor into the requested command.
try:
    os.fstat(9)
except OSError:
    pass
else:
    raise AssertionError("lock descriptor leaked to command")
assert subprocess.run(["flock", "-n", os.environ["TEST_LOCK"], "true"]).returncode == 1
with open(os.environ["TEST_MARKER"], "w") as f:
    json.dump(sys.argv[1:], f)
sys.exit(int(os.environ.get("TEST_COMMAND_RC", "0")))
""")

    def fake(self, name, content):
        path = self.bin / name
        path.write_text(content)
        path.chmod(0o755)

    def run_session(self, *args, password="test-password\n", **extra):
        return subprocess.run(["bash", str(ROOT / "agentic-session.sh"), *args],
                              cwd=self.root, env={**self.env, **extra},
                              input=password, capture_output=True, text=True, timeout=25)

    def assert_lock_released(self):
        self.assertEqual(subprocess.run(["flock", "-n", str(self.lock), "true"]).returncode, 0)

    def test_no_command_prints_usage_without_unlocking(self):
        result = self.run_session()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("Usage:", result.stderr)
        self.assertFalse(self.unlock_marker.exists())
        self.assertFalse(self.lock.exists())

    def test_help_does_not_unlock(self):
        result = self.run_session("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Usage:", result.stdout)
        self.assertFalse(self.unlock_marker.exists())
        self.assertFalse(self.lock.exists())

    def test_runs_exact_argv_with_bus_and_lock_and_releases_lock(self):
        args = ["--remote-control", "space here", "", "$HOME", "a; false"]
        result = self.run_session("requested-cli", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.marker.read_text()), args)
        self.assert_lock_released()

    @unittest.skipUnless(shutil.which("dbus-send"), "requires dbus-send")
    def test_real_bus_is_usable_then_ends_after_command(self):
        self.fake("bus-probe", """#!/bin/sh
set -eu
dbus-send --session --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.ListNames >/dev/null
printf "%s" "$DBUS_SESSION_BUS_ADDRESS" > "$TEST_MARKER"
""")
        result = self.run_session("bus-probe")
        self.assertEqual(result.returncode, 0, result.stderr)
        address = self.marker.read_text()
        after = subprocess.run(["dbus-send", "--bus=" + address, "--print-reply",
                                "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                                "org.freedesktop.DBus.ListNames"],
                               capture_output=True, timeout=5)
        self.assertNotEqual(after.returncode, 0)
        self.assert_lock_released()

    def test_command_exit_status_preserved_without_false_lock_conflict(self):
        for rc in (17, 75):
            with self.subTest(rc=rc):
                result = self.run_session("requested-cli", TEST_COMMAND_RC=str(rc))
                self.assertEqual(result.returncode, rc, result.stderr)
                self.assertTrue(self.marker.exists())
                self.assertNotIn("already active", result.stderr)
                self.marker.unlink()
                self.assert_lock_released()

    def test_empty_password_never_launches_command(self):
        result = self.run_session("requested-cli", password="\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.unlock_marker.exists())
        self.assertFalse(self.marker.exists())
        self.assert_lock_released()

    def test_unlock_failure_never_launches_command(self):
        result = self.run_session("requested-cli", TEST_UNLOCK_RC="19")
        self.assertEqual(result.returncode, 19, result.stderr)
        self.assertFalse(self.marker.exists())
        self.assert_lock_released()

    def test_locked_collection_never_launches_command(self):
        result = self.run_session("requested-cli", TEST_LOCKED="true")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing or locked", result.stderr)
        self.assertFalse(self.marker.exists())
        self.assert_lock_released()

    def test_contended_shared_lock_refuses_before_unlock(self):
        import fcntl
        with self.lock.open("a") as holder:
            fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.run_session("requested-cli")
            self.assertEqual(result.returncode, 75, result.stderr)
            self.assertIn("already active", result.stderr)
            self.assertFalse(self.unlock_marker.exists())
            self.assertFalse(self.marker.exists())
        self.assert_lock_released()


class RemoteControlAliasTests(unittest.TestCase):
    def test_dockerfile_registers_remote_control_alias(self):
        dockerfile = (ROOT / "Dockerfile").read_text()
        expected = 'alias agentic-rc="agentic-session agentic-orchestrator --remote-control"'
        lines = [line for line in dockerfile.splitlines()
                 if line.startswith("RUN echo 'alias agentic-rc=")]
        self.assertEqual(len(lines), 1)
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            subprocess.run(["sh", "-c", lines[0].removeprefix("RUN ")],
                           env={**os.environ, "HOME": d}, check=True)
            self.assertEqual((home / ".zshrc").read_text().splitlines(), [expected])


if __name__ == "__main__":
    unittest.main()
