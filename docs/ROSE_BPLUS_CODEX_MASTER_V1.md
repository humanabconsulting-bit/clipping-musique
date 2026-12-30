# ROSE_BPLUS_CODEX_MASTER_V1 — typographie rose néon officielle (@clipgamebybon4)

Validée visuellement par le propriétaire le 30/12/2026. **Chantier esthétique terminé : ne plus modifier l'apparence.**
Code : `musique/rose_codex.py` · masque net : `musique/texte.py` (`CALLI_MASQUE_SEUL=True`) · test de non-régression :
`musique/tests/test_rose_codex.py`.

## Paramètres validés (ne pas changer)
| Paramètre | Valeur |
|---|---|
| Police | Monsieur La Doulaise (`polices/MonsieurLaDoulaise-Regular.ttf`) |
| SHA-256 police | `dd3e04fbe661a7a70ff87b56b446e57a2605de5659c84d35ef58f4606ee68fad` |
| Cœur des lettres | `#FF80BF` = RGB(255,128,191), opaque et net |
| Masque typographique | 4320 × 7680 (8K) |
| Composition du glow | 2160 × 3840 (4K) |
| Assombrissement local | force 0,56 · rayon 13 |
| Halo extérieur | rayon 36 · intensité 0,72 |
| Halo intermédiaire | rayon 12 · intensité 0,74 |
| Halo intérieur | rayon 4 · intensité 0,58 |
| Direction lumineuse | `[1.0, 0.07, 0.42]` (RGB, screen) |
| Réduction | Lanczos |
| Export | 1080 × 1920 |
| Colorimétrie | BT.709 cohérente (compositing en RGB, `out_color_matrix=bt709` + tags bt709) |

## Méthode de composition (NumPy, reproduite d'après Codex)
Entrées : décor déjà étalonné « sombre » (2160×3840, SANS texte) + masque net blanc-sur-noir des lettres (rendu 8K
→ Lanczos 4K). Par image, avec `alpha` = masque net [0,1] :
1. assombrissement local : `b = décor * (1 - 0.56 * min(1, flou(alpha, 13)))` ;
2. 3 couches screen rose, pour (rayon, intensité) dans [(36,0.72),(12,0.74),(4,0.58)] :
   `b = b + (255 - b) * [1.0,0.07,0.42] * min(1, flou(alpha, rayon) * intensité)` ;
3. cœur net peint : `b = b * (1 - alpha) + alpha * [255,128,191]`.
Puis Lanczos → 1080×1920 et encodage RGB→BT.709 cohérent.

## Dépendances (versions testées)
numpy 2.5.3 · scipy 1.18.1 · opencv (cv2) 5.1.0 · Pillow 13.0.0 · ffmpeg 6.1.1 (libx264, libass).

## Optimisation (performance seule, apparence strictement préservée)
`musique/rose_codex.rendre(..., bande=True, cache=True)` :
- **bande** : le glow n'est calculé que dans la bande verticale des lettres + marge de halo (5σ → écart < 1/255) ;
  le reste de l'image recopie le décor (où il n'y a de toute façon aucune lueur).
- **cache** : les flous gaussiens (partie coûteuse) ne dépendent que du masque ; ils sont réutilisés tant que le mot
  et son animation ne changent pas. Recalcul uniquement quand le texte/animation change → réutilisable aussi pour les
  variantes du même passage.
- **jamais de traitement inutile de toute la vidéo en 8K** : seul le masque passe par 8K→4K.

### Mesures (essai 5 s, 175 images, 2160×3840)
| | temps compute | recalculs de flous | pic mémoire |
|---|---|---|---|
| complet | 178 s | 175 | 4,9 Go |
| optimisé | 25 s | 27 | 4,6 Go |
Gain ≈ **×7**. Masque 8K→4K ≈ 13 s. Non-régression complet↔optimisé : écart max < 1/255.

Estimation vidéo 30–45 s : ≈ 4–5 min de rendu. **Dépôt de code PUBLIC → minutes GitHub Actions gratuites et
illimitées** : utilisable quotidiennement sans coût. (Ne jamais dégrader la qualité pour économiser : si un jour le
budget bloquait, conserver la référence et signaler le blocage.)

## Application et retour arrière
- Concerne **uniquement les futures productions de @clipgamebybon4**. Ne touche pas l'orange A6 de @clipsgamebybon1.
- Aucune vidéo existante refaite pour un motif typographique.
- Retour arrière : l'ancien halo libass reste dans `musique/texte.py` (style « calligraphie »), non supprimé ;
  l'intégration passe par un interrupteur de compte, désactivable.

## Références sauvegardées (dépôt de données privé)
`references/ROSE_BPLUS_CODEX_MASTER_V1/` : extrait validé 5 s (`validation_5s.mp4`) + image HD (`reference.png`).
