#!/bin/sh
# Installs the Alongside tray agent as a macOS LaunchAgent (starts at login, restarts only on crash).
# Usage: install-launchd.sh [server_url [--insecure]]    Remove: install-launchd.sh --uninstall
# --insecure allows plain http:// to a non-local host (saved as allow_insecure; the session token travels unencrypted).
set -eu
LABEL=io.alongside.agent
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"
if [ "${1:-}" = "--uninstall" ]; then
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"; echo "removed $LABEL"; exit 0
fi
AGENT_DIR=$(cd "$(dirname "$0")/.." && pwd)
UV=$(command -v uv) || { echo "uv not found" >&2; exit 1; }
LOGDIR="$HOME/Library/Logs/alongside"; mkdir -p "$LOGDIR" "$HOME/Library/LaunchAgents"
if [ -n "${1:-}" ]; then
  (cd "$AGENT_DIR" && "$UV" run python -c "
import sys
from alongside_agent.config import Config, check_server_url
c = Config.load(); c.server_url = sys.argv[1]; c.allow_insecure = c.allow_insecure or sys.argv[2:] == ['--insecure']
check_server_url(c.server_url, c.allow_insecure); c.save(); print('server_url =', c.server_url)" "$@")
fi
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>$UV</string><string>run</string><string>--project</string><string>$AGENT_DIR</string>
    <string>python</string><string>-m</string><string>alongside_agent.tray</string>
  </array>
  <key>WorkingDirectory</key><string>$AGENT_DIR</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>$LOGDIR/agent.log</string>
  <key>StandardErrorPath</key><string>$LOGDIR/agent.log</string>
</dict></plist>
PL
launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$PLIST"
echo "installed $LABEL (log: $LOGDIR/agent.log)"
