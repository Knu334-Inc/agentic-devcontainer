#!/bin/sh
# One-time storage preparation (offline migration is explicitly requested).
set -eu
umask 077
case "$#" in 4|6|7) ;; *) exit 2;; esac
root=$1 project=$2 uid=$3 gid=$4
workspace=${5:-$project} migrate=${6:-normal}
identity=${7:-$workspace}
fail() { printf '%s\n' "$*" >&2; exit 1; }
case "$project" in ''|[!a-z0-9]*|*[!a-z0-9_-]*) fail "Invalid project ID (use lowercase letters, digits, _ or -).";; esac
[ "${#project}" -le 128 ] || fail "Project ID too long."
case "$workspace" in ''|[!A-Za-z0-9]*|*[!A-Za-z0-9_-]*) fail "Invalid workspace folder (use letters, digits, _ or -).";; esac
[ "${#workspace}" -le 128 ] || fail "Workspace folder too long."
case "$uid" in ''|*[!0-9]*) fail "Invalid UID.";; esac
case "$gid" in ''|*[!0-9]*) fail "Invalid GID.";; esac
case "$migrate" in normal|migrate) ;; *) fail "Invalid migration mode.";; esac
[ -d "$root" ] && [ ! -L "$root" ] || fail "Storage root is not a directory."
prepare() {
    path=$1 expected=$2
    if [ -L "$path" ]; then
        fail "Unexpected symlink: $path"
    elif [ ! -e "$path" ]; then
        mkdir -m 700 "$path"
        if [ "$(stat -c '%u:%g' "$path")" != "$expected" ]; then
            chown "$expected" "$path"
        fi
    fi
    [ -d "$path" ] && [ ! -L "$path" ] || fail "Not a directory: $path"
    [ "$(stat -c '%u:%g' "$path")" = "$expected" ] || fail "Ownership mismatch: $path"
    [ "$(stat -c '%a' "$path")" = 700 ] || fail "Expected mode 0700: $path"
}
owner="$(id -u):$(id -g)"
prepare "$root/shared" "$owner"
prepare "$root/projects" "$owner"
prepare "$root/projects/$project" "$owner"
for part in profile locks keyrings skills playwright-browsers; do
    prepare "$root/shared/$part" "$uid:$gid"
done

# Serialize only storage initialization, not CLI sessions.
lock="$root/shared/.direct-homes-init.lock"
mkdir "$lock" 2>/dev/null || fail "Storage initialization already active (or stale lock)."
stage=""
cleanup() {
    [ -z "$stage" ] || rm -rf -- "$stage"
    rmdir "$lock" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

# Register each actual workspace name. Claude's path encoding can collide on
# punctuation/case; reject such aliases conservatively even on Linux.
prepare "$root/shared/workspaces" "$owner"
key=$(printf '%s' "$workspace" | LC_ALL=C tr '[:upper:]_' '[:lower:]-')
record="$root/shared/workspaces/$key"
localrecord="$root/projects/$project/workspace-name"
check_record() {
    file=$1 expected=$2
    [ ! -L "$file" ] || fail "Unexpected symlink: $file"
    if [ -e "$file" ]; then
        [ -f "$file" ] && [ "$(cat "$file")" = "$expected" ] || fail "Workspace name or project ID collision; use a distinct repository folder and ID."
    fi
}
check_record "$record" "$project:$workspace:$identity"
check_record "$localrecord" "$workspace"

homes="$root/shared/homes"
if [ ! -e "$homes" ]; then
    [ ! -L "$homes" ] || fail "Unexpected symlink: $homes"
    old="$root/shared/profile"
    if [ "$migrate" != migrate ]; then
        for provider in claude codex agy; do
            [ ! -e "$old/$provider" ] && [ ! -L "$old/$provider" ] || fail "Legacy shared profiles found. Stop all containers using this volume and rerun init-agentic-storage.sh --migrate."
        done
        for legacy in "$root/projects"/*; do
            [ -d "$legacy" ] || continue
            for provider in claude codex agy agents; do
                [ ! -e "$legacy/$provider" ] && [ ! -L "$legacy/$provider" ] || fail "Legacy project homes found. Stop all containers using this volume and rerun init-agentic-storage.sh --migrate."
            done
        done
    fi
    stage=$(mktemp -d "$root/shared/.homes.XXXXXX")
    for provider in claude codex agy agents; do
        prepare "$stage/$provider" "$uid:$gid"
    done
    if [ "$migrate" = migrate ]; then
        for pair in claude:.claude codex:.codex agy:.gemini; do
            provider=${pair%%:*}; leaf=${pair#*:}
            parent="$old/$provider"
            src="$parent/$leaf"
            [ ! -L "$parent" ] && [ ! -L "$src" ] || fail "Unexpected legacy profile symlink."
            [ -e "$src" ] || continue
            [ -d "$src" ] || fail "Legacy profile is not a directory."
            # Only import the old portable allowlist, never runtime state.
            case "$provider" in
                claude) entries=".credentials.json settings.json CLAUDE.md skills agents commands rules";;
                codex) entries="auth.json config.toml AGENTS.md skills prompts rules";;
                agy) entries="antigravity-cli/settings.json config/skills config/plugins config/agents config/rules config/hooks.json config/mcp_config.json config/GEMINI.md config/AGENTS.md";;
            esac
            for rel in $entries; do
                entry="$src/$rel"
                [ ! -L "$(dirname "$entry")" ] && [ ! -L "$entry" ] || fail "Unexpected legacy profile symlink."
                [ -e "$entry" ] || continue
                if [ "$provider" = claude ] && [ "$rel" = .credentials.json ]; then
                    [ -f "$entry" ] || fail "Claude credential must be a regular file; inspect legacy data before migration."
                fi
                bad=$(find "$entry" ! -type d ! -type f -print -quit) || fail "Could not validate legacy profile."
                [ -z "$bad" ] || fail "Legacy profile contains a symlink or special file; inspect before migration."
                target="$stage/$provider/$rel"
                mkdir -p "$(dirname "$target")"
                cp -a "$entry" "$target"
            done
            # Claude stores account metadata separately from its OAuth tokens.
            # The old sync intentionally omitted the mixed .claude.json, so
            # copying credentials alone can report loggedIn with a null identity.
            # Match both native IDs against the selected old project's metadata;
            # never import its per-project state or any unrelated config.
            if [ "$provider" = claude ] && [ -f "$stage/claude/.credentials.json" ]; then
                node - "$stage/claude" "$root/projects/$project/claude" <<'NODE'
const fs = require("node:fs");
const path = require("node:path");
const [stage, legacy] = process.argv.slice(2);
const credential = path.join(stage, ".credentials.json");
const readObject = file => {
    try {
        const info = fs.lstatSync(file);
        if (!info.isFile()) return null;
        const obj = JSON.parse(fs.readFileSync(file, "utf8"));
        return obj && typeof obj === "object" && !Array.isArray(obj) ? obj : null;
    } catch { return null; }
};
const isObject = o => o && typeof o === "object" && !Array.isArray(o);
const validId = id => typeof id === "string" &&
    /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(id);
const nonempty = s => typeof s === "string" && s.trim().length > 0;
let old = null;
try {
    if (fs.lstatSync(legacy).isDirectory()) old = readObject(path.join(legacy, ".claude.json"));
} catch { /* missing or inaccessible old metadata */ }
const auth = readObject(credential)?.claudeAiOauth;
const account = old?.oauthAccount;
if (isObject(auth) && isObject(account) &&
    validId(auth.accountUuid) && validId(auth.organizationUuid) &&
    auth.accountUuid === account.accountUuid &&
    auth.organizationUuid === account.organizationUuid &&
    nonempty(account.emailAddress)) {
    const oauthAccount = {
        accountUuid: account.accountUuid,
        emailAddress: account.emailAddress,
        organizationUuid: account.organizationUuid
    };
    if (nonempty(account.organizationName)) oauthAccount.organizationName = account.organizationName;
    fs.writeFileSync(path.join(stage, ".claude.json"), JSON.stringify({oauthAccount}) + "\n",
        {mode: 0o600, flag: "wx"});
    console.log("Claude account metadata matched; migrated identity only.");
} else {
    // Only discard the newly staged copy; leave all legacy data untouched.
    fs.unlinkSync(credential);
    console.log("Claude account metadata cannot be matched; run claude auth login once in the new container. Legacy credentials retained.");
}
NODE
            fi
            chown -R "$uid:$gid" "$stage/$provider"
            chmod 700 "$stage/$provider"
        done
    fi
    # Atomic activation under the initializer lock; never overwrite a home.
    mv "$stage" "$homes"
    stage=""
fi
prepare "$homes" "$owner"
for provider in claude codex agy agents; do
    prepare "$homes/$provider" "$uid:$gid"
done
prepare "$root/projects/$project/commandhistory" "$uid:$gid"
# Keep all legacy per-project directories, and never create/sync them anew.
if [ ! -e "$record" ]; then printf '%s\n' "$project:$workspace:$identity" > "$record"; fi
if [ ! -e "$localrecord" ]; then printf '%s\n' "$workspace" > "$localrecord"; fi
printf 'Prepared project %s (shared homes; legacy state retained).\n' "$project"
