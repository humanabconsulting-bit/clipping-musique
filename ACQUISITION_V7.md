# Réception de fichiers fournis par un artiste ou un label
Le correctif complet se base sur la branche codex/acquisition-autonome au commit e270323.
Sur une copie de travail, vérifier avec git apply --check avant application. Aucune activation automatique.
La correction isolée depot-audio-v7.patch porte uniquement sur la conservation de la vidéo après dépôt.

Sur le Mac, dans la configuration privée de l’agent (agent.json), ajouter une entrée par artiste avec le chemin absolu de son dossier synchronisé autorisé. Exemple fictif :
    "bibliotheques_autorisees": {"azur": ["/Users/exemple/Label/Azur"]}
Laisser chercher_sur_mac activé. Utiliser uniquement des dossiers que l’on autorise à importer.
Les fichiers doivent être locaux. Aucun téléchargement depuis les plateformes de streaming.
La comparaison utilise les tags artiste/titre, un ISRC si présent dans la fiche ou la piste, ou un identifiant vidéo unique fourni dans les ressources du single, comparé aux tags URL, comment, purl ou au suffixe [identifiant] du fichier. Une vidéo d’album ne vaut pas pour toutes les pistes.
Seuls les fichiers lisibles avec piste audio de 75 s ou plus sont pris en charge par ce nouveau chemin. Les extraits courts restent gérés par le circuit campagne existant. Un nom ou un identifiant ne garantit pas la version : contrôler les résultats avant publication.
Pas de modification rétroactive des fiches déjà enregistrées. Aucun accès aux secrets nécessaire pour les tests :
python3 -m unittest tests.test_depot_audio tests.test_bibliotheques

## V8 intégrée
La branche contient déjà les correctifs V4 à V8. Ne pas réappliquer les anciens patchs.
Quand un fichier avec ISRC arrive dans un dossier autorisé, l’agent peut rechercher les métadonnées manquantes et conserver une réponse positive sept jours dans SQLite. Une piste absente ou ambiguë reste en attente. Un lien YouTube sert à identifier une vidéo locale, sans récupérer le média distant.
Pour tester une arrivée tardive avec un fichier silencieux et des métadonnées simulées, lancer depuis la racine du dépôt avec FFmpeg et FFprobe disponibles :
    python3 -m unittest discover -s tests -p 'test_arrivee_tardive.py'
Avant déploiement, vérifier les dossiers autorisés dans la configuration privée et tester une synchronisation en simulation. Un fichier présent uniquement en ligne doit d’abord être disponible localement.
