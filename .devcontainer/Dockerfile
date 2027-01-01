ARG IMAGEARCH
FROM ${IMAGEARCH:-arm64v8/}node:26-trixie-slim AS playwright-cache-preparer

# The prefetch image has no AI clients, project source or authentication.
# Both build targets share this exact Playwright CLI installation.
ARG PLAYWRIGHT_CLI_VERSION=latest
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates util-linux && \
  apt-get clean && rm -rf /var/lib/apt/lists/* && \
  npm install -g --prefer-online "@playwright/cli@${PLAYWRIGHT_CLI_VERSION}"
COPY init-playwright-browser.sh /usr/local/bin/
RUN chmod 0755 /usr/local/bin/init-playwright-browser.sh && \
  mkdir -p /home/node/.cache && \
  ln -s "/home/node/.cache/agentic-playwright/linux-$(uname -m)" /home/node/.cache/agentic-playwright-current && \
  chown -R node:node /home/node/.cache
ENV PLAYWRIGHT_BROWSERS_PATH="/home/node/.cache/agentic-playwright-current"
ENV PLAYWRIGHT_SKIP_BROWSER_GC=1
USER node

# Only this short-lived image can modify the shared network namespace.
FROM debian:trixie-slim AS firewall-admin
RUN apt-get update && apt-get install -y --no-install-recommends \
  ca-certificates curl iptables ipset iproute2 dnsutils aggregate jq && \
  apt-get clean && rm -rf /var/lib/apt/lists/*
COPY init-firewall.sh firewall-admin-entrypoint.sh /usr/local/bin/
RUN chmod 0755 /usr/local/bin/init-firewall.sh /usr/local/bin/firewall-admin-entrypoint.sh
ENTRYPOINT ["/usr/local/bin/firewall-admin-entrypoint.sh"]

FROM ${IMAGEARCH:-arm64v8/}node:26-trixie-slim AS devcontainer
USER root

# Consume the exact Playwright installation built by Compose's helper
# service. No second npm resolution, even if the latest tag moves.
COPY --from=playwright-cache-image /usr/local/lib/node_modules/@playwright/cli /usr/local/lib/node_modules/@playwright/cli
RUN ln -s ../lib/node_modules/@playwright/cli/playwright-cli.js /usr/local/bin/playwright-cli && \
  mkdir -p /home/node/.cache && \
  ln -s "/home/node/.cache/agentic-playwright/linux-$(uname -m)" /home/node/.cache/agentic-playwright-current && \
  chown -R node:node /home/node/.cache
ENV PLAYWRIGHT_BROWSERS_PATH="/home/node/.cache/agentic-playwright-current"
ENV PLAYWRIGHT_SKIP_BROWSER_GC=1

ARG TZ
ENV TZ="$TZ"

# Install basic development tools and iptables/ipset
RUN apt-get update && apt-get install -y --no-install-recommends \
  locales \
  less \
  git \
  gh \
  procps \
  sudo \
  fzf \
  zsh \
  man-db \
  unzip \
  zip \
  gnupg2 \
  iptables \
  ipset \
  iproute2 \
  dnsutils \
  aggregate \
  jq \
  nano \
  vim \
  tmux \
  wget \
  curl \
  ca-certificates \
  bubblewrap \
  dbus \
  gnome-keyring \
  libglib2.0-bin \
  libsecret-1-0 \
  util-linux \
  && apt-get clean && rm -rf /var/lib/apt/lists/*

# Generate the Japanese UTF-8 locale used by the shell and CLI tools.
RUN sed -i 's/^# *ja_JP.UTF-8 UTF-8/ja_JP.UTF-8 UTF-8/' /etc/locale.gen && \
  locale-gen ja_JP.UTF-8 && \
  update-locale LANG=ja_JP.UTF-8 LC_ALL=ja_JP.UTF-8

ENV LANG=ja_JP.UTF-8
ENV LANGUAGE=ja_JP:ja
ENV LC_ALL=ja_JP.UTF-8

# Ensure default node user has access to /usr/local/share
RUN chown -R node:node /usr/local/share

ARG USERNAME=node

# Persist bash history.
RUN SNIPPET="export PROMPT_COMMAND='history -a' && export HISTFILE=/commandhistory/.bash_history" \
  && mkdir /commandhistory \
  && touch /commandhistory/.bash_history \
  && chown -R $USERNAME /commandhistory

# Set `DEVCONTAINER` environment variable to help with orientation
ENV DEVCONTAINER=true

# Create workspace and config directories and set permissions
RUN mkdir -p /workspaces /home/node/.claude && \
  mkdir -p /workspaces /home/node/.codex && \
  mkdir -p /workspaces /home/node/.agents && \
  chown -R node:node /workspaces /home/node/.claude && \
  chown -R node:node /workspaces /home/node/.codex && \
  chown -R node:node /workspaces /home/node/.agents && \
  mkdir -p /home/node/.gemini /home/node/.local/share/keyrings && \
  chown -R node:node /home/node/.gemini /home/node/.local && \
  chmod 0700 /home/node/.gemini /home/node/.local/share/keyrings && \
  mkdir -p /home/node/.agentic-profile /home/node/.agents/skills && \
  touch /home/node/.agentic-profile/.volume-layout-v1 /home/node/.local/share/keyrings/.volume-layout-v1 /home/node/.agents/skills/.volume-layout-v1 && \
  chown -R node:node /home/node/.agentic-profile /home/node/.local/share/keyrings /home/node/.agents/skills && \
  chmod 0700 /home/node/.agentic-profile /home/node/.agents/skills

WORKDIR /workspaces

ARG GIT_DELTA_VERSION=0.19.2
RUN ARCH=$(dpkg --print-architecture) && \
  wget "https://github.com/dandavison/delta/releases/download/${GIT_DELTA_VERSION}/git-delta_${GIT_DELTA_VERSION}_${ARCH}.deb" && \
  sudo dpkg -i "git-delta_${GIT_DELTA_VERSION}_${ARCH}.deb" && \
  rm "git-delta_${GIT_DELTA_VERSION}_${ARCH}.deb"

# Install Context7
RUN npm install -g ctx7

# Install Playwright system dependencies only (CLI comes from shared build stage).
RUN PW_PACKAGE=$(node -p 'require.resolve("playwright/package.json", {paths:[process.argv[1]]})' "$(npm root -g)/@playwright/cli") && \
  node "$(dirname "$PW_PACKAGE")/cli.js" install-deps

# Install Codex
RUN npm i -g @openai/codex

# Configure tmux for the VS Code integrated terminal.
COPY tmux.conf /etc/tmux.conf

# Only the unprivileged readiness probe is available to development.
COPY agentic-firewall-ready.py /usr/local/lib/agentic-firewall-ready.py
COPY init-context7.sh /usr/local/bin/
COPY init-git.sh /usr/local/bin/
COPY init-playwright-cli.sh /usr/local/bin/
COPY init-statusline.sh /usr/local/bin/
COPY statusline.sh /usr/local/lib/claude-statusline.sh
COPY agentic-role.py /usr/local/bin/agentic-role
COPY agentic-session.sh /usr/local/bin/agentic-session
COPY verify-agentic-keyring.sh /usr/local/bin/verify-agentic-keyring.sh
COPY agentic-neon.sh /usr/local/bin/agentic-orchestrator
COPY agentic-profile.py /usr/local/lib/agentic-profile.py
COPY init-agentic-profile.sh /usr/local/bin/init-agentic-profile.sh
RUN chmod 0755 /usr/local/bin/agentic-role /usr/local/bin/agentic-orchestrator /usr/local/bin/agentic-session /usr/local/bin/verify-agentic-keyring.sh /usr/local/bin/init-agentic-profile.sh /usr/local/lib/agentic-profile.py && \
  ln -s /usr/local/bin/agentic-orchestrator /usr/local/bin/agentic-neon && \
  mkdir -p /opt/agentic/bin && \
  ln -s /usr/local/lib/agentic-profile.py /usr/local/bin/agentic-profile && \
  for cli in claude codex agy; do ln -s /usr/local/lib/agentic-profile.py "/opt/agentic/bin/$cli"; done
RUN chmod +x /usr/local/bin/init-context7.sh /usr/local/bin/init-git.sh /usr/local/bin/init-playwright-cli.sh /usr/local/bin/init-statusline.sh /usr/local/lib/claude-statusline.sh

# Set up non-root user
USER node

# Set the default shell to zsh rather than sh
ENV SHELL=/bin/zsh

# Set the default editor and visual
ENV EDITOR=vim
ENV VISUAL=vim

# Default powerline10k theme
ARG ZSH_IN_DOCKER_VERSION=1.2.0
RUN sh -c "$(wget -O- https://github.com/deluan/zsh-in-docker/releases/download/v${ZSH_IN_DOCKER_VERSION}/zsh-in-docker.sh)" -- \
  -p git \
  -p fzf \
  -a "source <(fzf --zsh)" \
  -a "export PROMPT_COMMAND='history -a' && export HISTFILE=/commandhistory/.bash_history" \
  -x

RUN sed -i \
  -e "s/^export LANG=.*/export LANG='ja_JP.UTF-8'/" \
  -e "s/^export LANGUAGE=.*/export LANGUAGE='ja_JP:ja'/" \
  -e "s/^export LC_ALL=.*/export LC_ALL='ja_JP.UTF-8'/" \
  ~/.zshrc

# Install Claude
RUN curl -fsSL https://claude.ai/install.sh | zsh && \
  echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc

RUN echo 'alias codex="codex --no-daemon"' >> ~/.zshrc
RUN echo 'alias agentic-rc="agentic-session agentic-orchestrator --remote-control"' >> ~/.zshrc

# Install Antigravity CLI as the non-root user. The installer supports Linux
# arm64 and amd64; the local bin directory is already added to PATH below.
# Do not pass shell-profile flags: the distributed bootstrapper may reject them.
RUN installer=$(mktemp) && \
  curl -fsSL https://antigravity.google/cli/install.sh -o "$installer" && \
  bash "$installer" && \
  rm "$installer" && "$HOME/.local/bin/agy" --version

# Install uv and make its managed Python available to all container shells.
ENV PATH="/home/node/.local/bin:${PATH}"
ARG PYTHON_VERSION=3.13
RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh && \
  uv python install "${PYTHON_VERSION}" --default

# The profile helper has its own Python environment, not the project interpreter.
RUN uv venv --python "${PYTHON_VERSION}" "$HOME/.local/share/agentic-profile-venv" && \
  uv pip install --python "$HOME/.local/share/agentic-profile-venv/bin/python" tomlkit==0.13.3 && \
  echo 'export PATH="/opt/agentic/bin:$HOME/.local/bin:$PATH"' >> ~/.zshrc
ENV PATH="/opt/agentic/bin:${PATH}"
