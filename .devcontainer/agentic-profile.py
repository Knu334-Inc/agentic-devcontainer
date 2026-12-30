#!/home/node/.local/share/agentic-profile-venv/bin/python
"""Share portable CLI profiles on one Docker host; keep runtime homes local."""
import argparse
from contextlib import contextmanager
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
        if key not in CODEX_LOCAL_KEYS:
            result.add(key, doc.item(key))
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
        return hashlib.sha256(content).hexdigest() if content is not None else None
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
            for key in list(local):
                if key not in CODEX_LOCAL_KEYS:
                    del local[key]
            if content is not None:
                portable = tomlkit.parse(content.decode("utf-8"))
                for key in portable:
                    local.add(key, portable.item(key))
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
    for rel in ENTRIES[provider]:
        local = safe_path(home, rel)
        common = safe_path(shared_provider, rel)
        left, right = hash_entry(local, rel), hash_entry(common, rel, shared=True)
        if left == right:
            final[rel] = left
            continue
        if rel not in previous:
            direction = "shared" if left is None else "local" if right is None else None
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


def foreground_args(provider, args):
    # The explicit -- separator ends the CLI options, so a prompt may still
    # contain words such as "server" or "remote-control".
    cli_args = args[:args.index("--")] if "--" in args else args
    flags = {arg.split("=", 1)[0] for arg in cli_args if arg.startswith("-")}
    # Do not confuse explicitly supplied prompt/model/setting values with
    # command names. Check other positional tokens even after global options.
    value_flags = {"-p", "--print", "-m", "--model", "--effort", "--settings",
                   "--name", "--session-id", "--resume", "--config", "-c",
                   "--project", "--mode"}
    words = [arg for i, arg in enumerate(cli_args) if not arg.startswith("-")
             and (i == 0 or cli_args[i - 1] not in value_flags)]
    if provider == "agy":
        if (flags.intersection(("--server", "--hub", "--remote-agent"))
                or any(arg in ("server", "agentview", "remote-control", "acp") for arg in words)):
            raise ProfileError("Shared-profile mode uses foreground agy; detached servers are not supported.")
        if "--remote-control" in flags or not args or args[0].startswith("-") and args[0] not in ("--version", "-v", "--help", "-h"):
            return ["--no-server", *args] if "--no-server" not in args else args
    if provider == "claude":
        if (flags.intersection(("--bg", "--desktop", "--remote", "--cloud"))
                or any(arg in ("agents", "daemon", "respawn") for arg in words)):
            raise ProfileError("Shared-profile mode uses foreground Claude sessions only.")
    if provider == "codex" and "--no-daemon" not in args:
        return ["--no-daemon", *args]
    return args


def run_profile(provider, args, home, shared, binary):
    args = foreground_args(provider, args)
    with profile_lock(provider, shared) as lock:
        entries = reconcile(provider, home, shared)
        save_state(provider, home, entries, pending=True)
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
        parser.add_argument("action", choices=("sync", "resolve"))
        parser.add_argument("provider", choices=ROOTS)
        parser.add_argument("--prefer", choices=("local", "shared"))
        args = parser.parse_args()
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
