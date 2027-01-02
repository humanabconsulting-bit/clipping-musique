#!/usr/bin/env bash
# Enregistre dans le dépôt PRIVÉ de données le commit qui vient d'être fait, sans jamais rien forcer ni supprimer.
#
#   bash "$GITHUB_WORKSPACE/outils/pousser_donnees.sh"           (dans le dossier « donnees », après « git commit »)
#   bash "$GITHUB_WORKSPACE/outils/pousser_donnees.sh" --ceder   (contrôle horaire des comptes Buffer)
#
# Pourquoi (02/01) : « Contrôle des comptes Buffer » tourne toutes les heures HORS du groupe « musique-donnees » et écrit
# data/comptes_buffer.json et data/buffer_file.json ; « Publier », « Dépôt Drive » et « Chef d'agence » réécrivent ces
# mêmes relevés. Deux passages simultanés se bloquaient sur « git pull --rebase » : le second échouait et perdait TOUT son
# enregistrement (décisions, posts déjà programmés dans Buffer, registre des médias).
# Règle : ces deux relevés sont recalculés à chaque passage, donc en cas de conflit la version du dépôt est gardée et le
# reste de l'enregistrement est rejoué. Avec --ceder, le passage n'a que ces relevés : il reprend l'état du dépôt.
# data/decisions.json est fusionné vidéo par vidéo (outils/fusion_decisions.py) : deux vidéos différentes ne se bloquent plus.
# Tout autre conflit (la même décision modifiée ailleurs) reste une ERREUR visible : code 1, comme avant.
ICI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
git config merge.decisions.driver "python3 '$ICI/fusion_decisions.py' %O %A %B" || true
ATTRS="$(git rev-parse --git-path info/attributes)"
grep -qs "merge=decisions" "$ATTRS" || { mkdir -p "$(dirname "$ATTRS")" && echo "data/decisions.json merge=decisions" >> "$ATTRS"; } || true
RELEVES="data/comptes_buffer.json data/buffer_file.json"
for i in 1 2 3 4; do
  git pull -q --rebase && git push -q && exit 0
  if git rebase --abort 2>/dev/null; then          # un rebase était en cours : c'était un conflit, pas une panne réseau
    git fetch -q
    if [ "${1:-}" = "--ceder" ]; then
      git reset -q --hard "@{u}"
      echo "Relevé des comptes cédé à un enregistrement plus récent (refait au prochain passage)"
      exit 0
    fi
    for f in $RELEVES; do git checkout -q "@{u}" -- "$f" 2>/dev/null || true; done
    git commit -q --amend --no-edit --allow-empty
  fi
  sleep $((i * 5))
done
if [ "${1:-}" = "--ceder" ]; then
  echo "::warning::Relevé des comptes Buffer non enregistré (dépôt de données injoignable)"
  exit 0
fi
exit 1
