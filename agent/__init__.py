"""Agent local Mac du programme Clipping Musique (23/12, VERSION 1 — EN TEST, non activé).

Il tourne en arrière-plan sur le Mac, garde sa file d'attente dans SQLite (reprise après redémarrage) et
RÉUTILISE les modules du programme : musique.ressources / acquisition / partages / deposer / medias,
outils/produire.py (montage). Il ne publie JAMAIS rien : les vidéos montées vont dans la salle de projection
et attendent la validation du propriétaire.
"""
