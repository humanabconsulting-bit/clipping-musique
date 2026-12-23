#!/bin/zsh
# Active le démarrage automatique (LaunchAgent). Désactiver : launchctl bootout gui/$(id -u)/com.clippingmusique.agent
set -e
D="$HOME/ClippingMusique"
P="$HOME/Library/LaunchAgents/com.clippingmusique.agent.plist"
mkdir -p "$HOME/Library/LaunchAgents"
sed "s#DOSSIER#$D#g" "$D/clipping-musique/agent/mac/com.clippingmusique.agent.plist" > "$P"
plutil -lint "$P"
launchctl bootout "gui/$(id -u)/com.clippingmusique.agent" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$P"
echo "Agent actif. Interface : http://127.0.0.1:8766"
