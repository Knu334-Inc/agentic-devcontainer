#!/bin/bash
set -euo pipefail

CLAUDE_SKILLS_DIR="$HOME/.claude/skills/playwright-cli"
AGENTS_SKILLS_DIR="$HOME/.agents/skills/playwright-cli"
export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--dns-result-order=ipv4first"
# --global installs only skills; Chromium is installed separately under its
# own architecture-specific cache lock.
cd "$HOME"
for kind in claude agents; do
    if [[ "$kind" == claude ]]; then
        target="$CLAUDE_SKILLS_DIR/SKILL.md"
    else
        target="$AGENTS_SKILLS_DIR/SKILL.md"
    fi
    if [[ ! -f "$target" ]]; then
        echo "Installing Playwright CLI skill ($kind)..."
        playwright-cli install --global --skills "$kind"
    fi
    [[ -f "$target" ]] || { echo "Playwright CLI skill missing ($kind)." >&2; exit 1; }
done
# The global skill-only install does not create the config that the old
# install command created. Keep explicit user settings; default to the
# same bundled Chromium channel as the isolated cache initializer.
config_dir="${PWTEST_CLI_GLOBAL_CONFIG:-$HOME}/.playwright"
mkdir -p "$config_dir"
config="$config_dir/cli.config.json"
if [[ ! -e "$config" && ! -L "$config" ]]; then
    (umask 077; set -o noclobber
     printf '%s\n' '{"browser":{"browserName":"chromium","launchOptions":{"channel":"chromium"}}}' > "$config")
fi
echo "Playwright CLI skills ready."
