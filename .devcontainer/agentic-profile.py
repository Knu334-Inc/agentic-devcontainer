#!/home/node/.local/share/agentic-profile-venv/bin/python
"""Foreground CLI entrypoints for native shared homes (no credential copies)."""
import argparse
import base64
import binascii
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import tomlkit

CODEX_CONFIG = ".codex/config.toml"
AGY_CONFIG = ".gemini/antigravity-cli/settings.json"
AGY_THEME = ".gemini/antigravity-cli/themes/terminal-readable.json"
AGY_READABLE_THEME = {
    "name": "Terminal readable",
    "base": "terminal",
    "colors": {"dimFg": "#a0a0a0", "mutedFg": "#b0b0b0"},
}


class ProfileError(Exception):
    pass


def safe_path(root, relative):
    path = root
    if path.is_symlink():
        raise ProfileError("Profile root must not be a symlink.")
    for part in Path(relative).parts:
        path = path / part
        if path.is_symlink():
            raise ProfileError(f"Unexpected symlink: {relative}")
    return path


@contextmanager
def profile_lock(provider, shared, *, exclusive=True):
    shared.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = safe_path(shared, f"{provider}.lock")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        try:
            fcntl.flock(lock, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ProfileError(f"{provider}: a CLI session or initializer is using the shared home; retry setup after sessions exit.") from None
        yield lock


def parse_toml(path):
    if not path.exists():
        return tomlkit.document()
    try:
        return tomlkit.parse(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        raise ProfileError("Invalid Codex TOML; no profile changes applied.") from None


def read_json_object(path):
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError()
        return data
    except (ValueError, OSError):
        raise ProfileError("Invalid JSON profile data.") from None


def foreground_args(provider, args):
    # The explicit -- separator ends the CLI options, so a prompt may still
    # contain words such as "server" or "remote-control".
    cli_args = args[:args.index("--")] if "--" in args else args
    flags = {arg.split("=", 1)[0] for arg in cli_args if arg.startswith("-")}
    # Do not confuse explicitly supplied prompt/model/setting values with
    # command names. Check other positional tokens even after global options.
    value_flags = {"-p", "--print", "-m", "--model", "--effort", "--settings",
                   "--name", "--session-id", "--resume", "--config", "-c",
                   "--project", "--mode", "--prompt", "-i", "--prompt-interactive"}
    words = [arg for i, arg in enumerate(cli_args) if not arg.startswith("-")
             and (i == 0 or cli_args[i - 1] not in value_flags)]
    if provider == "agy":
        if (flags.intersection(("--server", "--hub", "--remote-agent"))
                or any(arg in ("server", "agentview", "remote-control", "acp") for arg in words)):
            raise ProfileError("Shared-home mode uses foreground agy; detached servers are not supported.")
        if args not in (["--version"], ["-v"], ["--help"], ["-h"]):
            if any(arg.startswith("--no-server=") for arg in cli_args):
                raise ProfileError("Use --no-server without a value in shared-home mode.")
            return ["--no-server", *args] if "--no-server" not in cli_args else args
    if provider == "claude":
        if (flags.intersection(("--bg", "--background", "--desktop", "--remote", "--cloud"))
                or any(arg in ("agents", "daemon", "respawn") for arg in words)):
            raise ProfileError("Shared-home mode uses foreground Claude sessions only.")
    if provider == "codex":
        # Explicit app-server/daemon management bypasses the global
        # --no-daemon flag. Only foreground remote-control is supported.
        if ("app-server" in words or
                ("remote-control" in words and any(w in words for w in ("start", "stop", "pair", "restart")))):
            raise ProfileError("Shared-home mode does not support Codex daemon management.")
        if "--no-daemon" not in cli_args:
            return ["--no-daemon", *args]
    return args


def codex_identity(tokens):
    # Current native managed_session_id uses the ID token's user identifier,
    # falling back to it for older logins without login_owner_id. This is a
    # local change detector only; the native CLI authenticates the token.
    try:
        jwt = tokens["id_token"]
        header, payload, signature = jwt.split(".")
        if not header or not payload or not signature:
            raise ValueError()
        claims = json.loads(base64.b64decode(payload + "=" * (-len(payload) % 4),
                                            altchars=b"-_", validate=True))
        claim = claims["https://api.openai.com/auth"]
        user = claim.get("chatgpt_user_id") or claim.get("user_id")
        if not isinstance(user, str) or not user.strip():
            raise ValueError()
        owner = tokens.get("login_owner_id") or user
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError()
        workspace = tokens.get("account_id") or claim.get("chatgpt_account_id")
        if not isinstance(workspace,str) or not workspace.strip():
            raise ValueError()
        return (workspace, user, owner)
    except (ValueError, KeyError, TypeError, AttributeError, binascii.Error):
        raise ProfileError("Cannot verify the ChatGPT login identity.") from None


def run_direct(provider, args, home, binary):
    # All foreground CLI sessions can hold the shared lock. Only setup takes
    # it exclusively, so read-modify-write initializers cannot lose updates.
    with profile_lock("initialize", home / ".agentic-profile", exclusive=False) as lock:
        return run_native(provider, args, home, binary, lock)


def run_native(provider, args, home, binary, lock):
    """Run against one native shared home; CLI owns credential updates."""
    args = foreground_args(provider, args)
    env={**os.environ, "HOME": str(home)}
    inherited=(lock.fileno(),)
    if provider == "agy" and env.get("AGENTIC_ORCHESTRATOR_MODE") == "1":
        if read_json_object(safe_path(home, AGY_CONFIG)).get("gcp"):
            raise ProfileError("Orchestrator requires Google account login, not a configured Cloud project.")
    def check_subscription():
        if provider == "claude" and any(env.get(flag) == "1" for flag in ("AGENTIC_CLAUDE_DESIGN", "AGENTIC_CLAUDE_IMPLEMENT")):
            purpose = "implementation" if env.get("AGENTIC_CLAUDE_IMPLEMENT") == "1" else "design"
            auth = subprocess.run([str(binary), "auth", "status"], check=False,
                                  text=True, capture_output=True, stdin=subprocess.DEVNULL, env=env, pass_fds=inherited)
            try:
                status = json.loads(auth.stdout)
            except ValueError:
                status = None
            if (auth.returncode != 0 or not isinstance(status, dict)
                or status.get("loggedIn") is not True or status.get("authMethod") != "claude.ai"):
                raise ProfileError(f"Scripted Claude {purpose} requires subscription login.")
            identity = status.get("email") or status.get("userId") or status.get("accountId")
            if not isinstance(identity,str) or not identity.strip():
                raise ProfileError("Cannot verify the Claude login identity.")
            return (identity, status.get("orgId"), status.get("authMethod"))
        if provider == "codex" and any(env.get(flag) == "1" for flag in ("AGENTIC_CODEX_REVIEW", "AGENTIC_CODEX_IMPLEMENT")):
            purpose = "implementation" if env.get("AGENTIC_CODEX_IMPLEMENT") == "1" else "review"
            config = parse_toml(safe_path(home, CODEX_CONFIG))
            if config.get("cli_auth_credentials_store", "file") != "file":
                raise ProfileError(f"Scripted Codex {purpose} requires file-based ChatGPT login.")
            status = subprocess.run([str(binary), "--no-daemon", "-c", 'cli_auth_credentials_store="file"',
                                     "-c", 'model_provider="openai"', "login", "status"],
                                    check=False, text=True, capture_output=True,
                                    stdin=subprocess.DEVNULL, env=env, pass_fds=inherited)
            if status.returncode != 0 or "Logged in using ChatGPT" not in status.stderr.splitlines():
                raise ProfileError(f"Scripted Codex {purpose} requires ChatGPT login.")
            # Read only account identity, never return or print bearer tokens.
            data = read_json_object(safe_path(home, ".codex/auth.json"))
            tokens = data.get("tokens")
            if not isinstance(tokens, dict):
                raise ProfileError("ChatGPT file credentials are missing.")
            return codex_identity(tokens)
        return None
    before = check_subscription()
    result = subprocess.run([str(binary), *args], check=False, env=env, pass_fds=inherited)
    if result.returncode == 0 and check_subscription() != before:
        raise ProfileError("Authentication identity changed during the role; result not accepted.")
    return result.returncode


def write_json_atomic(path, data, *, create_only=False):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".agentic-theme-", dir=path.parent)
    staging = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as writer:
            json.dump(data, writer, ensure_ascii=False, indent=2)
            writer.write("\n")
        if create_only:
            # Install without replacing any user file, including if it appeared
            # after the initial existence check.
            os.link(staging, path)
        else:
            os.replace(staging, path)
    finally:
        staging.unlink(missing_ok=True)


def initialize_agy_theme(home):
    """Seed an optional native scheme; keep every explicit user selection."""
    config = safe_path(home, AGY_CONFIG)
    theme = safe_path(home, AGY_THEME)
    config_existed = config.exists()
    if config_existed and not config.is_file():
        raise ProfileError("Antigravity settings must be a regular file.")
    settings = read_json_object(config)
    if not theme.exists():
        write_json_atomic(theme, AGY_READABLE_THEME, create_only=True)
    # Never edit a user's existing theme. If it conflicts with ours, do not
    # select it as the default either.
    if "colorScheme" in settings or not theme.is_file():
        return
    try:
        matches = read_json_object(theme) == AGY_READABLE_THEME
    except ProfileError:
        return
    if not matches:
        return
    settings["colorScheme"] = AGY_READABLE_THEME["name"]
    write_json_atomic(config, settings, create_only=not config_existed)


def initialize_direct(home, shared, commands=None):
    if commands is None:
        commands = ["/usr/local/bin/init-playwright-cli.sh",
                    "/usr/local/bin/init-context7.sh",
                    "/usr/local/bin/init-statusline.sh"]
    # Initialization is exclusive against all wrapper-run foreground CLIs.
    # Setup commands are trusted installed scripts: if they invoke a CLI,
    # use the native binary under this exclusive lock, not a nested wrapper.
    env={**os.environ, "HOME": str(home)}
    env["PATH"]=os.pathsep.join(p for p in env.get("PATH",os.defpath).split(os.pathsep)
                                  if Path(p).resolve() != Path("/opt/agentic/bin"))
    with profile_lock("initialize", shared) as lock:
        try:
            initialize_agy_theme(home)
        except (ProfileError, OSError):
            # Appearance is optional; preserve unusual user-owned locations
            # and do not block the unrelated skill/statusline initializers.
            print("Antigravity theme setup skipped; existing settings were preserved.",
                  file=sys.stderr)
        for command in commands:
            result = subprocess.run([command], check=False,
                                    env=env, pass_fds=(lock.fileno(),))
            if result.returncode != 0:
                raise ProfileError(f"Initializer failed: {Path(command).name}.")


def main():
    os.umask(0o077)
    home = Path.home()
    shared = home / ".agentic-profile"
    binaries = {"claude": home / ".local/bin/claude", "codex": Path("/usr/local/bin/codex"),
                "agy": home / ".local/bin/agy"}
    try:
        if not shared.is_dir() or shared.is_symlink() or shared.stat().st_uid != os.getuid():
            raise ProfileError("Shared initialization lock volume missing or not owned by the current user.")
        shared.chmod(0o700)
        invoked = Path(sys.argv[0]).name
        if invoked in binaries:
            if invoked == "claude" and os.environ.get("CLAUDE_CONFIG_DIR", str(home / ".claude")) != str(home / ".claude"):
                raise ProfileError("Nonstandard CLAUDE_CONFIG_DIR is not supported in shared-home mode.")
            if invoked == "codex" and os.environ.get("CODEX_HOME", str(home / ".codex")) != str(home / ".codex"):
                raise ProfileError("Nonstandard CODEX_HOME is not supported in shared-home mode.")
            return run_direct(invoked, sys.argv[1:], home, binaries[invoked])
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("action", choices=("sync", "resolve", "initialize"))
        parser.add_argument("provider", choices=("claude", "codex", "agy"), nargs="?")
        parser.add_argument("--prefer", choices=("local", "shared"))
        args = parser.parse_args()
        if args.action == "initialize":
            if args.provider is not None or args.prefer is not None:
                parser.error("initialize does not take a provider or --prefer")
            initialize_direct(home, shared)
            print("Agentic shared homes initialized.")
            return 0
        if args.provider is None:
            parser.error("sync and resolve require a provider")
        if (args.action == "resolve") != (args.prefer is not None):
            parser.error("resolve requires --prefer; sync does not take --prefer")
        raise ProfileError("Direct shared homes require no sync/resolve. Legacy data remains in the old storage layout.")
    except (ProfileError, OSError, KeyboardInterrupt) as exc:
        print(f"Profile blocked: {exc}" if isinstance(exc, ProfileError)
              else "Profile blocked: interrupted or filesystem operation failed. Inspect the native CLI home.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
