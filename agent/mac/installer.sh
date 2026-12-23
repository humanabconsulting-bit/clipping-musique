#!/bin/zsh
# Installation de l'agent sur le Mac (gratuit). NE DÉMARRE RIEN : l'activation se fait ensuite par activer.sh.
# Prérequis déjà présents : Python 3, git, gh connecté à GitHub. ffmpeg/ffprobe : voir l'étape 4.
set -e
D="$HOME/ClippingMusique"
GH="${GH:-$(command -v gh || echo "$HOME/Documents/studio/outils-mac/gh_2.63.2_macOS_arm64/bin/gh")}"
mkdir -p "$D/bin" "$D/a-importer" "$D/importes"
ln -sf "$GH" "$D/bin/gh"
echo "1/5 Dépôts"
[ -d "$D/clipping-musique" ] || "$GH" repo clone humanabconsulting-bit/clipping-musique "$D/clipping-musique"
[ -d "$D/clipping-musique-donnees" ] || "$GH" repo clone humanabconsulting-bit/clipping-musique-donnees "$D/clipping-musique-donnees"
echo "2/5 Environnement Python (dans $D/venv, rien d'installé ailleurs)"
[ -d "$D/venv" ] || python3 -m venv "$D/venv"
"$D/venv/bin/pip" install -q --upgrade pip
"$D/venv/bin/pip" install -q requests playwright gdown yt-dlp
echo "3/5 Navigateur Chromium de Playwright (~150 Mo)"
"$D/venv/bin/python" -m playwright install chromium
echo "4/5 ffmpeg / ffprobe"
if command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null; then
  ln -sf "$(command -v ffmpeg)" "$D/bin/ffmpeg"; ln -sf "$(command -v ffprobe)" "$D/bin/ffprobe"
else
  echo "   ffmpeg absent : l'installer d'abord (voir le message de Claude), puis relancer ce script."; exit 1
fi
echo "5/5 Réglages (mode simulation)"
cd "$D/clipping-musique" && PATH="$D/bin:$PATH" "$D/venv/bin/python" -m agent init
echo "Installé. Essai : cd $D/clipping-musique && PATH=$D/bin:\$PATH $D/venv/bin/python -m agent une-fois"
