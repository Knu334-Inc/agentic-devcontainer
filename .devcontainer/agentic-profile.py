#!/home/node/.local/share/agentic-profile-venv/bin/python
"""Share portable CLI profiles on one Docker host; keep runtime homes local."""
import argparse
from contextlib import contextmanager, ExitStack
from collections.abc import Mapping
from copy import deepcopy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

import tomlkit

ROOTS = {"claude": ".claude", "codex": ".codex", "agy": ".gemini"}

# This is an allowlist, not an exclusion list. New/unknown runtime files stay
# local. In particular never share projects, transcripts, history, logs,
# SQLite, last-conversation caches, or Claude's mixed .claude.json.
ENTRIES = {
    "claude": (
        ".claude/.credentials.json", ".claude/settings.json", ".claude/CLAUDE.md",
        ".claude/skills", ".claude/agents", ".claude/commands", ".claude/rules",
    ),
    "codex": (
        ".codex/auth.json", ".codex/config.toml", ".codex/AGENTS.md",
        ".codex/skills", ".codex/prompts", ".codex/rules",
    ),
    "agy": (
        ".gemini/antigravity-cli/settings.json", ".gemini/config/skills",
        ".gemini/config/plugins", ".gemini/config/agents", ".gemini/config/rules",
        ".gemini/config/hooks.json", ".gemini/config/mcp_config.json",
        ".gemini/config/GEMINI.md", ".gemini/config/AGENTS.md",
    ),
}
CODEX_CONFIG = ".codex/config.toml"
AGY_CONFIG = ".gemini/antigravity-cli/settings.json"
AGY_LOCAL_KEYS = {"trustedWorkspaces"}
# Codex stores path-scoped trust and runtime locations in the global file.
# Keep these keys in each repo even when the remaining settings are shared.
CODEX_LOCAL_KEYS = {"projects", "sqlite_home", "log_dir", "history"}


class ProfileError(Exception):
    pass


def safe_path(root, relative):
    path = root
    if path.is_symlink():
        raise ProfileError("Profile root must not be a symlink.")
    for part in Path(relative).parts:
        path = path / part
        if path.is_symlink():
            raise ProfileError(f"Symlink not shared: {relative}")
    return path


@contextmanager
def profile_lock(provider, shared):
    shared.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = safe_path(shared, f"{provider}.lock")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ProfileError(f"{provider}: another foreground session is using the shared profile.") from None
        yield lock


def parse_toml(path):
    if not path.exists():
        return tomlkit.document()
    try:
        return tomlkit.parse(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        raise ProfileError("Invalid Codex TOML; no profile changes applied.") from None


def global_toml(path, shared=False):
    doc = parse_toml(path)
    if shared and CODEX_LOCAL_KEYS.intersection(doc):
        raise ProfileError("Shared Codex config contains local-only keys.")
    result = tomlkit.document()
    for key in doc:
        if key in CODEX_LOCAL_KEYS:
            continue
        value = deepcopy(doc.item(key))
        if key == "hooks" and isinstance(value, Mapping) and "state" in value:
            if shared:
                raise ProfileError("Shared Codex config contains local-only hook trust; inspect it before syncing.")
            del value["state"]
            if not value:
                continue
        result.add(key, value)
    # Do not manufacture conflicts for an empty local settings document.
    return tomlkit.dumps(result).encode("utf-8") if result else None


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


def global_agy(path, shared=False):
    data = read_json_object(path)
    if shared and AGY_LOCAL_KEYS.intersection(data):
        raise ProfileError("Shared Antigravity settings contain workspace trust.")
    return {key: value for key, value in data.items() if key not in AGY_LOCAL_KEYS}


def json_bytes(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def hash_entry(path, relative, shared=False):
    if relative == AGY_CONFIG:
        data = global_agy(path, shared)
        return hashlib.sha256(json_bytes(data)).hexdigest() if data else None
    if relative == CODEX_CONFIG:
        content = global_toml(path, shared)
        if content is None:
            return None
        # Formatting changes made while combining local trust and shared
        # settings are not a change in portable TOML values.
        def canonical(value):
            if isinstance(value, dict):
                return ("table", tuple((key, canonical(val)) for key, val in sorted(value.items())))
            if isinstance(value, list):
                return ("array", tuple(canonical(val) for val in value))
            return (type(value).__name__, repr(value))
        value = tomlkit.parse(content.decode("utf-8")).unwrap()
        return hashlib.sha256(repr(canonical(value)).encode("utf-8")).hexdigest()
    if not path.exists():
        return None
    digest = hashlib.sha256()

    def visit(p, name):
        mode = p.lstat().st_mode
        if stat.S_ISLNK(mode):
            target = os.readlink(p)
            # Keep only portable, relative symlinks within the allowlisted
            # directory. Never dereference or copy a link's external target.
            try:
                internal = not Path(target).is_absolute() and (p.parent / target).resolve().is_relative_to(path.resolve())
            except (OSError, RuntimeError):
                internal = False
            if not internal:
                raise ProfileError(f"External symlink not shared: {relative}/{name}")
            digest.update(b"L\0" + os.fsencode(name) + b"\0" + os.fsencode(target) + b"\0")
        elif stat.S_ISDIR(mode):
            digest.update(b"D\0" + os.fsencode(name) + b"\0")
            for child in sorted(p.iterdir()):
                visit(child, f"{name}/{child.name}")
        elif stat.S_ISREG(mode):
            digest.update(b"F\0" + os.fsencode(name) + b"\0")
            digest.update(str(mode & 0o111).encode() + b"\0")
            h = hashlib.sha256()
            with p.open("rb") as handle:
                for block in iter(lambda: handle.read(65536), b""):
                    h.update(block)
            digest.update(h.digest())
        else:
            raise ProfileError(f"Special file not shared: {relative}/{name}")

    if path.is_file() and path.suffix == ".json":
        try:
            if not isinstance(json.loads(path.read_text(encoding="utf-8")), dict):
                raise ValueError()
        except (ValueError, OSError):
            raise ProfileError(f"Invalid JSON: {relative}") from None
    visit(path, "")
    return digest.hexdigest()


def atomic_bytes(path, content):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        try:
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def replace_entry(src, dst, relative, to_shared):
    if relative == AGY_CONFIG:
        data = global_agy(src, shared=not to_shared)
        if not to_shared:
            local = read_json_object(dst)
            data.update({key: value for key, value in local.items() if key in AGY_LOCAL_KEYS})
        if data:
            atomic_bytes(dst, json_bytes(data))
        else:
            dst.unlink(missing_ok=True)
        return
    if relative == CODEX_CONFIG:
        content = global_toml(src, shared=not to_shared)
        if to_shared:
            if content is None:
                dst.unlink(missing_ok=True)
            else:
                atomic_bytes(dst, content)
        else:
            # Only replace portable settings; do not import trust, history
            # policy or a different repo's SQLite/log directory.
            local = parse_toml(dst)
            hooks = local.get("hooks")
            local_hook_state = deepcopy(hooks.item("state")) if isinstance(hooks, Mapping) and "state" in hooks else None
            for key in list(local):
                if key not in CODEX_LOCAL_KEYS:
                    del local[key]
            if content is not None:
                portable = tomlkit.parse(content.decode("utf-8"))
                for key in portable:
                    local.add(key, portable.item(key))
            if local_hook_state is not None:
                if "hooks" not in local:
                    local.add("hooks", tomlkit.table())
                if not isinstance(local["hooks"], Mapping):
                    raise ProfileError("Codex hook configuration cannot preserve local trust state.")
                local["hooks"].add("state", local_hook_state)
            if local:
                atomic_bytes(dst, tomlkit.dumps(local).encode("utf-8"))
            else:
                dst.unlink(missing_ok=True)
        return

    dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        staged, previous = Path(tmp) / "new", Path(tmp) / "previous"
        if src.is_dir():
            shutil.copytree(src, staged, symlinks=True)
        elif src.is_file():
            shutil.copy2(src, staged)
            staged.chmod(0o600 | (src.stat().st_mode & 0o111))
            # File updates (especially refresh tokens) must not remove the
            # old inode before the new one is ready.
            os.replace(staged, dst)
            return
        # Both copies have already been checked; a dangling link is an error.
        if dst.exists():
            os.rename(dst, previous)
        try:
            if staged.exists():
                os.rename(staged, dst)
        except BaseException:
            if previous.exists():
                os.rename(previous, dst)
            raise


def state_path(provider, home):
    return safe_path(home, ROOTS[provider] + "/.agentic-profile-v1.json")


def save_state(provider, home, entries, pending):
    atomic_bytes(state_path(provider, home),
                 json.dumps({"version": 1, "entries": entries, "pending": pending}).encode())


def load_state(provider, home):
    path = state_path(provider, home)
    if not path.exists():
        return {"version": 1, "entries": {}, "pending": False}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if (data.get("version") != 1 or not isinstance(data.get("entries"), dict)
                or type(data.get("pending")) is not bool
                or set(data["entries"]) != set(ENTRIES[provider])):
            raise ValueError()
        return data
    except (ValueError, AttributeError, TypeError):
        raise ProfileError("Invalid local profile receipt; keep data and inspect it before continuing.") from None


def reconcile(provider, home, shared, prefer=None, allow_pending=False):
    state = load_state(provider, home)
    previous, pending = state["entries"], state["pending"]
    plan, conflicts, final = [], [], {}
    shared_provider = safe_path(shared, provider)
    shared_provider.mkdir(mode=0o700, exist_ok=True)
    marker = safe_path(shared_provider, ".agentic-initialized-v1.json")
    initialized = set()
    if marker.exists():
        saved = read_json_object(marker)
        entries = saved.get("initialized")
        if (saved.get("version") != 1 or not isinstance(entries, list)
                or not all(isinstance(x, str) and x in ENTRIES[provider] for x in entries)):
            raise ProfileError("Invalid shared profile initialization receipt.")
        initialized = set(entries)
    # A migrated local receipt plus an absent common file must never be
    # interpreted as an invitation to restore stale authentication.
    initialized.update(rel for rel, digest in previous.items() if digest is not None)
    for rel in ENTRIES[provider]:
        local = safe_path(home, rel)
        common = safe_path(shared_provider, rel)
        # A fresh Antigravity CLI can create a zero-byte MCP placeholder
        # even during a successful "models" command. It contains no setting:
        # treat only this initially unset, local file as absent. Never publish
        # it or treat truncation of a previously valid file as deletion.
        if (provider == "agy" and rel == ".gemini/config/mcp_config.json"
                and previous.get(rel) is None
                and local.is_file() and local.stat().st_size == 0):
            left = None
        else:
            left = hash_entry(local, rel)
        right = hash_entry(common, rel, shared=True)
        if right is not None:
            initialized.add(rel)
        if left == right:
            final[rel] = left
            continue
        if rel not in previous:
            direction = "shared" if left is None else "local" if right is None and rel not in initialized else None
        elif left == previous[rel]:
            direction = "shared"
        elif right == previous[rel] and (not pending or allow_pending):
            direction = "local"
        else:
            direction = None
        if direction is None:
            if prefer is None:
                conflicts.append(rel)
                continue
            direction = prefer
            # Explicit conflict resolution keeps the discarded version in
            # this repository's private volume; never print the contents.
            plan.append(("backup", common if direction == "local" else local, None, rel))
        final[rel] = left if direction == "local" else right
        plan.append((direction, local, common, rel))
    if conflicts:
        raise ProfileError("Local/shared profile conflict for " + ", ".join(conflicts)
                           + f". Inspect the files, then run agentic-profile resolve {provider} --prefer local|shared.")
    # Persist the ever-initialized set before mutating entries. A failed
    # publish then requires an explicit choice rather than silently reviving
    # deleted shared data.
    initialized.update(rel for rel, digest in final.items() if digest is not None)
    atomic_bytes(marker, json.dumps({"version": 1, "initialized": sorted(initialized)}).encode())
    for direction, local, common, rel in plan:
        if direction == "backup":
            if local.exists():
                root = safe_path(home, ROOTS[provider] + "/.agentic-profile-conflicts")
                root.mkdir(mode=0o700, parents=True, exist_ok=True)
                dest = Path(tempfile.mkdtemp(dir=root)) / local.name
                if local.is_dir():
                    shutil.copytree(local, dest, symlinks=True)
                else:
                    shutil.copy2(local, dest)
                    dest.chmod(0o600)
            continue
        if direction == "local":
            replace_entry(local, common, rel, to_shared=True)
        else:
            replace_entry(common, local, rel, to_shared=False)
        if hash_entry(local, rel) != final[rel] or hash_entry(common, rel, shared=True) != final[rel]:
            raise ProfileError(f"Profile changed during synchronization: {rel}")
    save_state(provider, home, final, pending=False)
    return final


def sync_profile(provider, home, shared, prefer=None):
    with profile_lock(provider, shared):
        return reconcile(provider, home, shared, prefer=prefer)


def initialize_profiles(home, shared, commands=None):
    if commands is None:
        commands = ["/usr/local/bin/init-playwright-cli.sh",
                    "/usr/local/bin/init-context7.sh",
                    "/usr/local/bin/init-statusline.sh"]
    with ExitStack() as stack:
        locks = [stack.enter_context(profile_lock(provider, shared))
                 for provider in ("claude", "codex", "skills")]
        initial = {provider: reconcile(provider, home, shared)
                   for provider in ("claude", "codex")}
        for provider, entries in initial.items():
            save_state(provider, home, entries, pending=True)
        for command in commands:
            result = subprocess.run([command], check=False,
                                    env={**os.environ, "HOME": str(home)},
                                    pass_fds=tuple(lock.fileno() for lock in locks))
            if result.returncode != 0:
                raise ProfileError(f"Initializer failed: {Path(command).name}. Partial changes remain local.")
        for provider in initial:
            reconcile(provider, home, shared, allow_pending=True)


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
            raise ProfileError("Shared-profile mode uses foreground agy; detached servers are not supported.")
        if args not in (["--version"], ["-v"], ["--help"], ["-h"]):
            if any(arg.startswith("--no-server=") for arg in cli_args):
                raise ProfileError("Use --no-server without a value in shared-profile mode.")
            return ["--no-server", *args] if "--no-server" not in cli_args else args
    if provider == "claude":
        if (flags.intersection(("--bg", "--background", "--desktop", "--remote", "--cloud"))
                or any(arg in ("agents", "daemon", "respawn") for arg in words)):
            raise ProfileError("Shared-profile mode uses foreground Claude sessions only.")
    if provider == "codex":
        # Explicit app-server/daemon management bypasses the global
        # --no-daemon flag. Only foreground remote-control is supported.
        if ("app-server" in words or
                ("remote-control" in words and any(w in words for w in ("start", "stop", "pair", "restart")))):
            raise ProfileError("Shared-profile mode does not support Codex daemon management.")
        if "--no-daemon" not in cli_args:
            return ["--no-daemon", *args]
    return args


def run_profile(provider, args, home, shared, binary):
    args = foreground_args(provider, args)
    with profile_lock(provider, shared) as lock:
        entries = reconcile(provider, home, shared)
        if provider == "agy" and os.environ.get("AGENTIC_ORCHESTRATOR_MODE") == "1":
            config = read_json_object(safe_path(home, AGY_CONFIG))
            if config.get("gcp"):
                raise ProfileError("Orchestrator requires Google account login, not a configured Cloud project. Use agy directly for other providers.")
        # Status commands may themselves refresh and persist credentials.
        # Mark the whole transaction pending before the first subprocess.
        save_state(provider, home, entries, pending=True)
        if provider == "claude" and os.environ.get("AGENTIC_CLAUDE_DESIGN") == "1":
            # Run the status check and actual design call under this same
            # shared lock, after importing the current credential.
            auth = subprocess.run([str(binary), "auth", "status"], check=False,
                                  text=True, capture_output=True, stdin=subprocess.DEVNULL,
                                  env={**os.environ, "HOME": str(home)}, pass_fds=(lock.fileno(),))
            try:
                status = json.loads(auth.stdout)
            except ValueError:
                status = None
            if (auth.returncode != 0 or not isinstance(status, dict)
                    or status.get("loggedIn") is not True or status.get("authMethod") != "claude.ai"):
                raise ProfileError("Scripted Claude design requires subscription login; no changes were published to the shared profile.")
        if provider == "codex" and os.environ.get("AGENTIC_CODEX_REVIEW") == "1":
            # Check the same file credential store the review uses, under the
            # provider lock. Do not force a login restriction that logs out
            # existing API users. Never relay status output (may show a key).
            config = tomlkit.parse(safe_path(home, CODEX_CONFIG).read_text()) if safe_path(home, CODEX_CONFIG).exists() else {}
            if config.get("cli_auth_credentials_store", "file") != "file":
                raise ProfileError("Scripted Codex review requires file-based ChatGPT login; existing credentials are unchanged.")
            status = subprocess.run([str(binary), "--no-daemon", "-c", 'cli_auth_credentials_store="file"',
                                     "-c", 'model_provider="openai"', "login", "status"],
                                    check=False, text=True, capture_output=True, stdin=subprocess.DEVNULL,
                                    env={**os.environ, "HOME": str(home)}, pass_fds=(lock.fileno(),))
            if status.returncode != 0 or "Logged in using ChatGPT" not in status.stderr.splitlines():
                raise ProfileError("Scripted Codex review requires ChatGPT login; no changes were published to the shared profile.")
        result = subprocess.run([str(binary), *args], check=False,
                                env={**os.environ, "HOME": str(home)},
                                pass_fds=(lock.fileno(),))
        if result.returncode != 0:
            print(f"{provider}: CLI failed; shared profile not updated.", file=sys.stderr)
            return result.returncode
        reconcile(provider, home, shared, allow_pending=True)
        return 0


def main():
    os.umask(0o077)
    home = Path.home()
    shared = home / ".agentic-profile"
    binaries = {"claude": home / ".local/bin/claude", "codex": Path("/usr/local/bin/codex"),
                "agy": home / ".local/bin/agy"}
    try:
        if not shared.is_dir() or shared.is_symlink() or shared.stat().st_uid != os.getuid():
            raise ProfileError("Shared profile volume missing or not owned by the current user.")
        shared.chmod(0o700)
        invoked = Path(sys.argv[0]).name
        if invoked in binaries:
            if invoked == "claude" and os.environ.get("CLAUDE_CONFIG_DIR", str(home / ".claude")) != str(home / ".claude"):
                raise ProfileError("Nonstandard CLAUDE_CONFIG_DIR is not supported in shared-profile mode.")
            if invoked == "codex" and os.environ.get("CODEX_HOME", str(home / ".codex")) != str(home / ".codex"):
                raise ProfileError("Nonstandard CODEX_HOME is not supported in shared-profile mode.")
            return run_profile(invoked, sys.argv[1:], home, shared, binaries[invoked])
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("action", choices=("sync", "resolve", "initialize"))
        parser.add_argument("provider", choices=ROOTS, nargs="?")
        parser.add_argument("--prefer", choices=("local", "shared"))
        args = parser.parse_args()
        if args.action == "initialize":
            if args.provider is not None or args.prefer is not None:
                parser.error("initialize does not take a provider or --prefer")
            initialize_profiles(home, shared)
            print("Agentic profiles initialized.")
            return 0
        if args.provider is None:
            parser.error("sync and resolve require a provider")
        if (args.action == "resolve") != (args.prefer is not None):
            parser.error("resolve requires --prefer; sync does not take --prefer")
        sync_profile(args.provider, home, shared, args.prefer)
        print(f"{args.provider} profile synchronized.")
        return 0
    except (ProfileError, OSError, KeyboardInterrupt) as exc:
        print(f"Profile blocked: {exc}" if isinstance(exc, ProfileError)
              else "Profile blocked: interrupted or filesystem operation failed. No automatic conflict resolution.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
