#!/bin/zsh
# Installation de l'agent sur le Mac (gratuit, sans mot de passe administrateur, sans git ni Homebrew).
# NE DÉMARRE RIEN : l'activation se fait ensuite par activer.sh. Prérequis : Python 3 et gh connecté.
set -e
D="$HOME/ClippingMusique"
GH="${GH:-$(command -v gh || echo "$HOME/Documents/studio/outils-mac/gh_2.63.2_macOS_arm64/bin/gh")}"
mkdir -p "$D/bin" "$D/a-importer" "$D/importes"
ln -sf "$GH" "$D/bin/gh"
echo "1/5 Dépôts (archives GitHub, la synchro de l'agent les tient ensuite à jour)"
for depot in clipping-musique clipping-musique-donnees; do
  if [ ! -d "$D/$depot" ]; then
    mkdir -p "$D/$depot"
    "$GH" api "repos/humanabconsulting-bit/$depot/tarball/main" > "$D/$depot.tgz"
    tar -xzf "$D/$depot.tgz" -C "$D/$depot" --strip-components 1 && rm "$D/$depot.tgz"
  fi
done
echo "2/5 Environnement Python (dans $D/venv, rien d'installé ailleurs)"
[ -d "$D/venv" ] || python3 -m venv "$D/venv"
"$D/venv/bin/pip" install -q --upgrade pip
"$D/venv/bin/pip" install -q requests playwright gdown yt-dlp
echo "3/5 Navigateur Chromium de Playwright (~100 Mo)"
"$D/venv/bin/python" -m playwright install chromium
echo "4/5 ffmpeg / ffprobe 9.1 (ffmpeg.martin-riedl.de, signés, empreintes vérifiées)"
if [ ! -x "$D/bin/ffmpeg" ] || [ ! -x "$D/bin/ffprobe" ]; then
  U="https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1"
  T="$(mktemp -d)"
  for f in ffmpeg ffprobe; do
    curl -sfL -o "$T/$f.zip" "$U/$f.zip"
    curl -sfL -o "$T/$f.zip.sha256" "$U/$f.zip.sha256"
    (cd "$T" && shasum -a 256 -c "$f.zip.sha256")
    unzip -oq "$T/$f.zip" -d "$D/bin"
  done
  rm -rf "$T"
fi
echo "5/5 Réglages (mode simulation)"
cd "$D/clipping-musique" && AGENT_DOSSIER="$D" PATH="$D/bin:$PATH" "$D/venv/bin/python" -m agent init
echo "Installé. Essai : cd $D/clipping-musique && PATH=$D/bin:\$PATH $D/venv/bin/python -m agent une-fois"
