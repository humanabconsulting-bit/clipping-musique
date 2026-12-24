# Projection locale des clips de campagne

Dans le centre de contrôle, le lien « Bibliothèque proposée » conduit à la campagne officielle.
L'accès personnel se fait sur le site de la campagne. Aucun code n'est demandé par le programme.
Le transfert depuis le portail reste manuel. Un dossier local déjà synchronisé peut recevoir les fichiers.

Le dossier par défaut est `~/ClippingMusique/bibliotheque-2424/<id-campagne>/`, à côté de
`a-importer`. En mode réel il est préparé à la synchronisation pour les invitations repérées.
Une campagne doit être rejointe, active, non suspendue et avoir au moins 100 € restants connus.
Utiliser uniquement des fichiers autorisés et disponibles sur disque. Un dossier peut être créé manuellement
pour une campagne déjà rejointe. Ne pas déposer de code, d'archive ou de formulaire dans le dossier.

Déposer une vidéo verticale MP4, MOV ou M4V, avec son, de 1 à 180 secondes et de 512 Mio maximum.
Les aperçus non adaptés sont encodés en 720 × 1280. Une piste audio présente ne prouve pas l'identité
du morceau. Le contrôle porte sur les dimensions, le décodage, les pistes et la durée.
Le dossier privé .apercus contient les rendus locaux. Les originaux et anciens rendus ne sont jamais effacés.
Le registre local SQLite ne contient ni le texte OCR, ni les mots fournis, ni le code d'accès.
Un doublon exact ne figure qu’une fois par campagne. Si la même source apparaît dans plusieurs campagnes, chaque brief reste visible avec un avertissement. L'agent limite le nombre de nouveaux rendus à cinq par passage.

## Adaptation facultative

Pour une source sans texte en 1080 × 1920 ou plus, joindre par exemple à `prise.mp4` le fichier
`prise.json` ci-dessous. Utiliser uniquement des indications confirmées pour cette version précise.
Les temps sont exprimés en secondes depuis le début du montage. Un fichier par nom de base.

```json
{
  "adaptation_autorisee": true,
  "sans_texte": true,
  "paroles_verifiees": true,
  "mots": [{"mot":"Exemple","debut":0.2,"fin":0.9}]
}
```

FFmpeg et FFprobe sont nécessaires. La version rose utilise le filtre ass de FFmpeg et la police du projet.
Tesseract avec les données eng est facultatif. En son absence ou en cas de doute, seule la projection
sans ajout de texte est disponible. L'OCR échantillonne cinq images centrales et peut manquer des inscriptions.
Après installation de Tesseract, redémarrer l'agent avec son chemin accessible dans le PATH.
La lecture des aperçus est disponible dans la section Bibliothèque du centre de contrôle local.
La salle cloud de Claude, les envois à Buffer et les soumissions 2424 restent indépendants.
Le service doit être redémarré après sa mise à jour pour charger le nouveau code.

## Vérification hors ligne

Depuis la racine du dépôt, exécuter `python3 -m unittest discover -s tests -p test_clips_2424.py`.
Les tests utilisent des fichiers fictifs et une interface limitée à 127.0.0.1.
En cas d’arrêt entre deux rendus, SQLite conserve les aperçus terminés. La reprise vérifie à nouveau les campagnes et les fichiers avant de mettre à jour la salle locale.
Si Tesseract est installé mais ne répond pas, une source Full HD avec annexe validée bénéficie de trois nouvelles tentatives aux synchronisations suivantes. L’aperçu sans texte ajouté reste disponible. Après trois échecs, vérifier l’installation OCR.

## Variantes locales du portail

Dans chaque dossier de campagne, conserver séparément les MP4 des deux onglets dans
« Sans sous-titres » et « Avec sous-titres ». Garder les noms du portail. Pour deux noms
identiques (casse ignorée), la version sans sous-titres est prioritaire au passage suivant.
Une copie vide ou trop volumineuse ne masque pas l'autre. Si la copie prioritaire est
corrompue au décodage, elle est signalée en erreur. Les originaux restent intacts.
Les fichiers directement à la racine restent indépendants, sauf doublon exact.
Chaque annexe JSON reste propre à sa version. Le nom du dossier ne valide ni les paroles
ni l'autorisation de modifier la vidéo. Aucun accès automatique au portail.

## Synchronisation interrompue

En mode réel, si la mise à jour des données privées échoue ou si la recherche locale activée
lève une exception, le passage s'interrompt avant de créer des imports. La file applique
son délai et sa limite de tentatives habituels. Une nouvelle synchronisation peut ensuite
reprendre les fichiers restés en place. Les tâches déjà en file ne sont pas annulées.
Une panne limitée à la mise à jour du code laisse la version locale fonctionner.
