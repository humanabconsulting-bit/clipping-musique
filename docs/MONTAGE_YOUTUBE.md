# Moteur YouTube / émissions — audit du 29/12/2026 (lecture seule)

## Ce qui existe (dépôt clipping-auto)
- `pipeline/decoupe_youtube.py` + workflow `decoupe-youtube.yml` : découpe d'une émission en clips verticaux.
  Deux entrées : un lien YouTube (yt-dlp) ou un fichier déposé dans la Release `sources`.
- `pipeline/youtube.py` : lit la courbe « moments les plus revus » d'un live (yt-dlp sans téléchargement).
- Historique Git compacté le 14/12 : le module existait avant (1er passage le 07/12).

## Ce qui a réellement fonctionné (journaux GitHub)
| Date | Entrée | Résultat |
|---|---|---|
| 07/12 (2 passages) | lien YouTube | ❌ « Sign in to confirm you're not a bot » (YouTube bloque les serveurs) |
| 08/12 → 11/12 (8 passages) | fichiers de la Release `sources` (RnBoi, Planète Rap 2/5, 3/5, 4/5) | ✅ |
- 35 clips d'émission dans `data/clips.json`, tous « vidéo fournie par le propriétaire » ; 0 clip issu d'un
  téléchargement automatique. Aucune chaîne YouTube configurée pour la courbe des moments ; programme Streamer
  arrêté depuis le 25/11.

## D'où vient la restriction
- Propriétaire : « ne pas contourner les protections des plateformes », pas de téléchargement YouTube / Instagram.
- CLAUDE.md (23/12) : « pas de téléchargement automatique depuis YouTube (conditions de YouTube, même avec l'accord
  de l'artiste) ni de service type Loader.to ».
- Technique : YouTube refuse les serveurs GitHub (preuve 07/12) ; passer outre demanderait des cookies de compte
  = contournement d'une protection anti-robot.
- Conditions de YouTube : téléchargement interdit hors bouton prévu ou autorisation de YouTube ET de l'ayant droit.
  L'accord de l'artiste couvre le contenu, pas l'usage du service YouTube : il peut en revanche FOURNIR le fichier.
- Techniquement possible depuis un ordinateur personnel, mais non autorisé par les conditions de YouTube.

## Organisation retenue
Acquisition (sources autorisées) séparée du montage : le moteur découpe tout fichier fourni (Drive, Release
`sources`, bibliothèque 2424, ressources de campagne). Un lien YouTube sert seulement à IDENTIFIER la référence
officielle (titre, chaîne, durée via l'API officielle) et à demander le fichier, puis le montage reprend seul.
Catégories : A émissions (Planète Rap, Skyrock, interviews), B réactions, C vidéos longues (podcasts…).
