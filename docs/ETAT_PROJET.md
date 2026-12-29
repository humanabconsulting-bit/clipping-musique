# État du projet — Clipping Studio (mis à jour le 29/12/2026, heure de France)

Légende : ✅ en production et vérifié · 🟢 développé et testé sur copie · 🟠 partiel / simulation · 🔴 bloqué ou absent.

## En production
- ✅ Moteur Musique (montage, salle, publication Buffer 3/jour sur @clipgamebybon4 et @clipsgamebybon1).
- ✅ Lot A (29/12, main `3a5202c`) : consolidation des branches `claude/*` avant le chef d'agence et avant la
  publication, branches déjà traitées non relues (`data/consolidation.json`), décision la plus récente gagnante,
  action « remplacer » du Studio, statuts figés (publie / manuel / remplace) jamais réactivés, annulation plus effacée
  par le passage de publication. Retour arrière : branche `sauvegarde/avant-lot-a-20261229` (= `9493c3d`).
- ✅ Clipping Studio V8 (Cloudflare, clipping-studio main `c296bd1`).

## Prêt mais pas encore déployé (branches V9)
- 🟢 clipping-musique `v9/integration` : Lot A + Musique V8 (budget > 0 €) + refonte artistique (B1/B2, présence de
  l'artiste, M0176 figé, orange A6, football) + transfert vérifié 2424 + État du système + affectations de comptes.
- 🟢 clipping-studio `v9/studio` : interface V9 (statuts, filtres, confirmation, historique, profils, alertes),
  **validation qui n'est plus refusée faute de compte ou d'horaire**, motif clair en cas de refus, file d'envoi
  débloquée, État du système dans Réglages.
- 🟢 clipping-auto `v9/auto-v4` : avis du Studio pour le moteur Streamer (ne débloque jamais rien).

## En simulation / à faire
- 🟠 Streamer : montage vérifié en démo, publication coupée (workflow `publier.yml` désactivé le 29/12 ;
  attention : `publication_auto` vaut encore `true` dans clipping-auto, réactiver le workflow relancerait les posts).
- 🟠 YouTube / émissions : orientation correcte (RNBOI × Planète Rap → émission), découpe à partir des fichiers
  fournis uniquement (voir MONTAGE_YOUTUBE.md).
- 🟠 Orientation des campagnes, file commune, profils : observation seulement.
- 🔴 Essai GitHub 2424 : jamais démarré (secret `SESSION_2424` absent) → comparaison GitHub / Claude impossible.

## Problèmes connus (29/12)
- Drive : état non sauvegardé depuis le 28/12 00:44 (un fichier absent dans `git add`) — corrigé sur `v9/integration`.
- Rapport quotidien : échec chaque jour depuis le 24/12 (pas de destinataire Telegram) — corrigé sur `v9/integration`.
- Studio V8 : la validation était refusée (422/409) sans compte, sans horaire ou si la vidéo était déjà planifiée
  (7 vidéos validables sur ~45) — corrigé dans `v9/studio` (37 validables, 4 illisibles restent refusées).
- MediaPipe : fonctionne (API « tasks », 1.5.0) ; l'erreur de tests venait d'un conflit de noms de fichiers.

## Branches encore utiles
`v9/integration`, `v9/studio`, `v9/auto-v4`, `v9/lot-a`, `sauvegarde/avant-lot-a-20261229`,
`sauvegarde/avant-consolidation-20261229` (données), `refonte-artistique`, `claude/affectionate-carson-a0pilr`
(intégrées dans `v9/integration`, gardées comme archives).

## Autorisations en cours (message du 29/12)
Sauvegarde V9 ; corrections ; tests isolés ; déploiement progressif des lots A → D après contrôles ; documentation.
Interdit : suppression définitive, autres programmes, publication Streamer / YouTube, nouveaux comptes TikTok,
services payants, contournement, musique protégée récupérée sur des sites externes, tests avec publication ou
participation réelle, modification des secrets.

## Décisions restant au propriétaire
Voir le rapport du 29/12 : déploiement des lots B, C, D ; secret `SESSION_2424` pour l'essai GitHub ;
destinataire Telegram ; suppression définitive des 3 anciennes tâches Claude ; réglage `moteurs` (streamer / youtube).
