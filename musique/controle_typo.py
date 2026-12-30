"""Contrôle hors ligne. La preuve doit venir du moteur de rendu de confiance."""
from hashlib import sha256
from pathlib import Path
import math

REFERENCES = {"clipgamebybon4":"M0176", "clipsgamebybon1":"A6"}

def diagnostic(compte, preuve, fichier):
    ref = REFERENCES.get(str(compte).lower().lstrip("@"))
    if not ref:
        return "COMPTE_A_VERIFIER"
    if not isinstance(preuve, dict) or not preuve or not fichier:
        return "A_VERIFIER"
    try:
        h = sha256()
        with Path(fichier).open("rb") as f:
            for bloc in iter(lambda: f.read(1024*1024), b""):
                h.update(bloc)
        if h.hexdigest()!=preuve.get("sha256") or h.hexdigest()==sha256().hexdigest():
            return "MASTER_A_VERIFIER"
    except OSError:
        return "MASTER_A_VERIFIER"
    attendu = dict(reference=ref, largeur=1080, hauteur=1920, x=540, facteur=2, bord=1.6)
    if ref=="M0176":
        attendu.update(police="Monsieur La Doulaise",couleur="#FFB6D5",halo="#DA76A2",mots=1)
    else:
        attendu.update(couleur="#FF4D00",halos=2,animation=[107,100,80])
    if not attendu.keys() <= preuve.keys() or "largeur_texte" not in preuve:
        return "A_VERIFIER"
    largeur = preuve["largeur_texte"]
    if type(largeur) not in (int,float) or not math.isfinite(largeur) or largeur<=0:
        return "A_VERIFIER"
    if any(preuve[k]!=v for k,v in attendu.items()) or largeur>(660 if ref=="M0176" else 820):
        return "A_REFAIRE"
    if preuve.get("test_reference") is not True or preuve.get("rendu_verifie") is not True:
        return "A_VERIFIER"
    return "CONTROLES_OK"


# ------------------------------------------------------------------ catégories propriétaire + preuve de rendu
# Les 8 catégories demandées par le propriétaire, déduites du diagnostic + du statut de la vidéo.
CATEGORIES = {
    "CONTROLES_OK": "TYPO_CONFORME",
    "A_VERIFIER": "TYPO_A_VERIFIER",
    "A_REFAIRE": "TYPO_A_REFAIRE",
    "MASTER_A_VERIFIER": "MASTER_INDISPONIBLE",
    "COMPTE_A_VERIFIER": "TYPO_A_VERIFIER",
}

# Clés de preuve attendues par compte (contrat à remplir par le moteur de rendu, jamais par défaut).
CHAMPS_COMMUNS = ("reference", "largeur", "hauteur", "x", "facteur", "bord",
                  "largeur_texte", "test_reference", "rendu_verifie", "sha256")
CHAMPS_PAR_REF = {"M0176": ("police", "couleur", "halo", "mots"),
                  "A6": ("couleur", "halos", "animation")}


def preuve_depuis_reglage(reglage_neon, fichier, largeur_texte, *, test_reference, rendu_verifie):
    """Construit la preuve de contrôle à partir du réglage néon RÉELLEMENT exécuté et du master.
    À appeler par le moteur de rendu après export ; ne jamais inventer les indicateurs.
    `reglage_neon` = le dict de la variante utilisée (ex. neon.VARIANTES['A6'] ou le réglage calligraphie).
    Renvoie None si le master est illisible (le contrôle le classera MASTER_INDISPONIBLE)."""
    from hashlib import sha256 as _s
    from pathlib import Path as _P
    try:
        h = _s()
        with _P(fichier).open("rb") as f:
            for bloc in iter(lambda: f.read(1024 * 1024), b""):
                h.update(bloc)
        empreinte = h.hexdigest()
    except OSError:
        return None
    r = reglage_neon or {}
    ref = str(r.get("reference") or "")
    preuve = dict(reference=ref, largeur=1080, hauteur=1920,
                  x=540 if r.get("centre") else r.get("x", 540),
                  facteur=2, bord=r.get("lettre_bord", r.get("bord", 1.6)),
                  largeur_texte=largeur_texte, sha256=empreinte,
                  test_reference=bool(test_reference), rendu_verifie=bool(rendu_verifie))
    if ref == "M0176":
        preuve.update(police=r.get("police"), couleur=r.get("couleur"),
                      halo=r.get("halo"), mots=r.get("mots", 1))
    else:
        preuve.update(couleur=r.get("coeur") or r.get("couleur"),
                      halos=r.get("halos", 2), animation=r.get("animation", [107, 100, 80]))
    return preuve


def categorie(compte, preuve, fichier):
    """Diagnostic → l'une des catégories propriétaire (hors EXCLUE_*/REFERENCE_PROTEGEE,
    décidées par le statut de la vidéo dans audit_typo)."""
    return CATEGORIES.get(diagnostic(compte, preuve, fichier), "TYPO_A_VERIFIER")


def controler_rendu(compte, reglage_neon, fichier, largeur_texte, *,
                    test_reference, rendu_verifie):
    """À appeler par le moteur APRÈS l'export final d'un clip : construit la preuve depuis le
    réglage néon réellement exécuté + le master, puis renvoie (preuve, diagnostic).
    Le moteur écrit preuve dans decision['preuve_typo'] et diagnostic dans decision['typo_diag'].
    `rendu_verifie` ne doit être True que si le rendu a réellement été contrôlé (par ex. image
    extraite après compression) — jamais par défaut."""
    preuve = preuve_depuis_reglage(reglage_neon, fichier, largeur_texte,
                                   test_reference=test_reference, rendu_verifie=rendu_verifie)
    return preuve, diagnostic(compte, preuve, fichier)


# ---- 30/12 : CONTRÔLE COLORIMÉTRIQUE RÉEL APRÈS EXPORT (profil CALLIGRAPHIE_ROSE_M0176_MASTER) ----
# Une vidéo n'est PAS déclarée conforme parce que le code annonce la bonne couleur : on mesure le
# cœur des lettres dans le FICHIER exporté. Référence M0176 = RGB(252,111,178). M0105 = RGB(255,190,213)
# (trop blanchâtre, rejeté). Tolérance sur le vert (canal le plus discriminant : pâle ≈187, intense ≈111).
COULEUR_M0176 = (252, 111, 178)
COULEUR_M0105_REJET = (255, 190, 213)
VERT_MAX_CONFORME = 140          # au-dessus = trop pâle (dominante blanche), comme M0105


def couleur_coeur(image_rgb_pixels, largeur, hauteur, bande=(0.40, 0.60)):
    """Mesure la couleur médiane du CŒUR des lettres roses (pixels les plus saturés, hors fond/halo)
    dans la bande centrale de l'image. `image_rgb_pixels` : accès px[x,y] -> (r,g,b).
    Renvoie (r,g,b) ou None si aucun rose net (→ police remplacée / rendu raté → à bloquer)."""
    import statistics as st
    best = []
    y0, y1 = int(hauteur * bande[0]), int(hauteur * bande[1])
    for y in range(y0, y1):
        for x in range(0, largeur, 2):
            r, g, b = image_rgb_pixels[x, y]
            if r > 170 and r == max(r, g, b) and b >= g and (r - g) > 45:   # rose vif = cœur
                best.append((r - g, r, g, b))
    if len(best) < 30:
        return None
    best.sort(reverse=True)
    top = best[: max(40, len(best) // 10)]
    return (int(st.median(t[1] for t in top)),
            int(st.median(t[2] for t in top)),
            int(st.median(t[3] for t in top)))


def conforme_rose(rgb, *, tol_vert=25):
    """True si le cœur mesuré est le rose intense M0176 (pas le pâle M0105).
    rgb None (police remplacée / pas de rose) → non conforme → le rendu doit être BLOQUÉ."""
    if rgb is None:
        return False, "aucun rose net détecté (police remplacée ou rendu raté) — à bloquer"
    r, g, b = rgb
    if g > VERT_MAX_CONFORME:
        return False, f"rose trop pâle (vert {g} > {VERT_MAX_CONFORME}, dominante blanche comme M0105)"
    if abs(g - COULEUR_M0176[1]) > tol_vert:
        return False, f"vert {g} hors tolérance de M0176 ({COULEUR_M0176[1]}±{tol_vert})"
    return True, f"conforme M0176 (mesuré RGB{rgb})"
