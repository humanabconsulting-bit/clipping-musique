# Sources de paroles : ce qui est interrogé, ce qui ne l'est pas (02/01/2027)

Ordre de la recherche (`musique/recherche_paroles.py`, fonction `rechercher`) :
1. texte ou corrections du propriétaire (Studio, bibliothèque vérifiée) ;
2. fichiers et textes de la campagne, et fichiers `.lrc` / `.txt` déposés dans le dossier `paroles/` des données
   (`<clé artiste>_<titre>.lrc`), après vérification du morceau et de la version (`verifier_fichier_local`) ;
3. ressources déjà autorisées du morceau (bibliothèque `data/morceaux.json`) ;
4. sources en ligne autorisées, avec les variantes d'écriture du nom d'artiste et du titre ;
5. écoute du fichier audio ;
6. rapprochement des sources (`rapprocher`).

Chaque requête en ligne est notée dans `data/recherches_paroles.json` (source, requête normalisée, réponse, date — jamais
les paroles) et n'est pas refaite avant `paroles_recherche.delai_heures` (24 h par défaut ; une panne se retente après 1 h).

| Site | Interrogé | Pourquoi |
|---|---|---|
| LRCLIB | oui | base libre, API publique gratuite sans clé, horaires par ligne |
| lyrics.ovh | oui | API publique gratuite sans clé, texte seul |
| Genius | non | l'API officielle ne rend pas le texte des paroles (titres et liens) et demande une clé ; lire le texte imposerait d'aspirer les pages, ce que ses conditions interdisent |
| Musixmatch | non | API officielle avec clé et offre commerciale ; l'accès gratuit ne rend qu'un extrait et impose ses conditions d'affichage : rien d'utilisable sans accord payant |
| Paroles.net | non | pas d'API officielle ; extraction automatique des pages non autorisée : site non interrogé |
| Paroles2Chansons | non | pas d'API officielle ; extraction automatique des pages non autorisée : site non interrogé |

Aucune nouvelle source en ligne n'a été ajoutée le 02/01/2027 : aucune autre base à API officielle gratuite et à conditions
compatibles n'a été confirmée. Ces décisions reposent sur les conditions connues de ces sites, qui n'ont pas été relues en
ligne ce jour-là : avant d'ajouter ou de retirer une source, relire ses conditions du moment et l'inscrire dans `SITES`.

Statuts rendus : `proprietaire` (seul statut « vérifié »), `reference_concordante` (deux sources écrites concordent, ou
le texte tient contre l'écoute à 35 % au moins), `reference_seule`, `ecoute_seule` (jamais présentée comme vérifiée),
`absentes`. Des sous-titres dans une autre langue ne donnent jamais de texte : seulement un indice de cohérence.
