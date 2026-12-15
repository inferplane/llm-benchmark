#!/bin/bash
# CLAUDE_CODE_SHELL_PREFIX for Seoul drive agent runs: every Bash tool command runs in a
# fresh network namespace (loopback only), matching Codex's workspace-write sandbox,
# which forbids network for commands. The harness process itself keeps network access.
exec /usr/bin/unshare --user --map-current-user --net -- /bin/bash -c "$*"
