# Automatisations — inventaire du 29/12/2026 (heure de France)

| Nom | Programme | Fréquence | Fonction | Passages/jour | Coût | Doublon ? | Décision proposée |
|---|---|---|---|---|---|---|---|
| agence.yml | Musique (GitHub, public) | toutes les 3 h | chef d'agence : campagnes, production, demandes | 8 | gratuit (public) | relancée aussi par la tâche 2424 | garder, consolider avant (V9) |
| publier.yml | Musique | 6×/jour | planning + envoi Buffer | 6 | gratuit | relancée aussi par la tâche 2424 | garder, consolider avant (V9) |
| consolider-donnees.yml | Musique | toutes les 3 h (irrégulier) | fusion des branches `claude/*` | ~5–8 | gratuit | remplacée par l'action commune | retirer après activation V9 |
| drive.yml | Musique | toutes les 30 min | dossiers Drive des campagnes | 48 | gratuit | non | garder |
| comptes-buffer.yml | Musique | toutes les heures | santé des comptes Buffer | 24 | gratuit | non | garder |
| rapport.yml | Musique | 1×/jour | bilan | 1 | gratuit | non | garder |
| essai-2424.yml | Musique | toutes les 3 h, arrêt seul ~31/12 | essai de lecture 2424 sur GitHub | 8 | gratuit | doublon de la tâche Claude 2424 | comparer après 72 h, puis choisir UN seul |
| Tâche Claude « salle » | Claude | toutes les 3 h | rapatrier les décisions de la salle | 8 | quota Claude | non | garder, consolider localement avant `rapatrier` |
| Tâche Claude « 2424 » | Claude | toutes les 3 h | lecture 2424 + relances | 8 | quota Claude (le plus gros) | avec essai-2424 | migrer vers GitHub si l'essai est fiable |
| Tâche Claude synchro Clipping Auto | Claude | 3×/jour | ancienne synchro stream | 0 (**désactivée le 29/12**) | — | — | à supprimer (accord requis) |
| Ancienne synchro Clipping Auto | Claude | — | — | 0 (déjà désactivée) | — | — | à supprimer (accord requis) |
| « TEST temporaire » | Claude | 1 passage le 01/12/2027 | oubli | 0 | — | — | à supprimer (accord requis) |
| clipping-auto publier.yml | Streamer (privé) | 6×/jour | publication stream | 0 (**désactivé le 29/12**) | minutes privées | — | réactivable avec `/enable` |
| clipping-auto decoupe-youtube.yml | YouTube / émissions (privé) | à la main | découpe d'émissions | ~0,3 | minutes privées | — | ⚠ utilise yt-dlp : n'accepter que des fichiers fournis |
| ai-video-studio production | programme indépendant | 1×/jour | hors clipping | 1 | ~2 min/jour | — | non touché (exclu) |

Minutes privées en décembre : ~364 / 2 000.
