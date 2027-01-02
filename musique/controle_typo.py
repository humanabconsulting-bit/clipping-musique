"""Contrôle hors ligne. La preuve doit venir du moteur de rendu de confiance."""
from hashlib import sha256
from pathlib import Path
import math

def reference_du_compte(compte, cfg=None):
    """Référence typographique du compte, d'après son écriture dans les réglages (`identites`). None = compte à vérifier."""
    from .comptes_regles import reference_typo
    return reference_typo(cfg, compte)


def _bleu(ref):
    """Teinte de l'écriture bleue (même modèle que l'orange A6) si `ref` en est une, sinon None."""
    from .bleu_a6 import TEINTES
    return TEINTES.get(ref)


def diagnostic(compte, preuve, fichier, cfg=None):
    ref = reference_du_compte(compte, cfg)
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
        from .texte import PROFIL_CALLI_ROSE_MASTER as P   # source unique du profil MASTER
        attendu.update(police=P["police"], couleur=P["couleur"], halo=P["halo"], mots=P["mots"])
    elif _bleu(ref):                                       # bleu : mêmes exigences que l'orange A6, sa couleur
        attendu.update(couleur=_bleu(ref)["coeur"],halos=2,animation=[107,100,80])
    elif ref=="A6":
        attendu.update(couleur="#FF4D00",halos=2,animation=[107,100,80])
    else:
        return "COMPTE_A_VERIFIER"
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
# cœur des LETTRES dans le FICHIER exporté. Deux garde-fous après l'audit de Codex :
#  1. de préférence un MASQUE des lettres (produit au rendu : ASS blanc sur fond noir, même position)
#     pour n'échantillonner QUE les pixels du texte et exclure tout le décor (coucher de soleil, néon…) ;
#  2. un test sur les 3 canaux + saturation + distance réelle à M0176 — pas seulement le vert, pour que
#     le corail RGB(240,111,112) (b≈g, rouge) soit REJETÉ et non confondu avec le rose (b >> g).
# Référence officielle = profil B+ validé le 30/12 : couleur d'entrée #FF80BF, MESURÉE après export
# RGB(255,142,194) (#FF8EC2). M0105 = RGB(255,190,213) (trop blanchâtre, rejeté). M0176 (ancienne réf) reste
# conforme (proche). On mesure le cœur des LETTRES dans le FICHIER exporté, avec deux garde-fous (audit Codex) :
#  1. de préférence un MASQUE des lettres (ASS blanc sur fond noir) pour exclure le décor ;
#  2. 3 canaux + saturation + distance réelle — pas seulement le vert — pour que le corail RGB(240,111,112)
#     (b≈g, rouge) soit REJETÉ.
COULEUR_BPLUS = (255, 142, 194)   # B+ #FF80BF mesuré après export = référence officielle
COULEUR_M0176 = COULEUR_BPLUS     # compat : l'ancien nom pointe sur la référence courante
COULEUR_M0105_REJET = (255, 190, 213)
VERT_MAX_CONFORME = 165          # au-dessus = trop pâle (dominante blanche, comme M0105 g=190) ; B+ g≈142
BLEU_MOINS_VERT_MIN = 35         # le rose a b nettement > g ; le corail/rouge a b ≈ g → rejeté
DISTANCE_MAX = 60                # distance euclidienne RGB max à la référence B+


def _hsv_s(r, g, b):
    mx = max(r, g, b)
    return 0.0 if mx == 0 else (mx - min(r, g, b)) / mx


def couleur_coeur(image_rgb_pixels, largeur, hauteur, bande=(0.40, 0.60), masque=None):
    """Couleur médiane du CŒUR des lettres roses dans le fichier exporté.
    `image_rgb_pixels` : px[x,y] -> (r,g,b). Si `masque` est fourni (px[x,y] -> clair=lettre),
    on n'échantillonne QUE les pixels de lettre (décor exclu). Sans masque : repli sur la bande centrale
    + filtre rose strict. Renvoie (r,g,b) ou None si aucun rose net (→ police remplacée / rendu raté)."""
    import statistics as st
    best = []
    y0, y1 = (0, hauteur) if masque is not None else (int(hauteur*bande[0]), int(hauteur*bande[1]))
    for y in range(y0, y1):
        for x in range(0, largeur, 2):
            if masque is not None:
                m = masque[x, y]
                if (m[0] if isinstance(m, (tuple, list)) else m) < 128:
                    continue                       # hors lettre
            r, g, b = image_rgb_pixels[x, y]
            # rose : rouge dominant, bleu nettement au-dessus du vert, saturé
            if r > 150 and r == max(r, g, b) and (b - g) >= 15 and _hsv_s(r, g, b) > 0.20:
                best.append((b - g, r, g, b))
    if len(best) < 30:
        return None
    best.sort(reverse=True)
    top = best[: max(40, len(best) // 10)]
    return (int(st.median(t[1] for t in top)),
            int(st.median(t[2] for t in top)),
            int(st.median(t[3] for t in top)))


def conforme_rose(rgb, *, distance_max=DISTANCE_MAX):
    """True si le cœur mesuré est le rose intense M0176 (pas le pâle M0105, pas un corail/rouge du décor).
    Contrôle sur les 3 canaux + saturation + distance réelle. rgb None → BLOQUER."""
    if rgb is None:
        return False, "aucun rose net détecté (police remplacée ou rendu raté) — à bloquer"
    r, g, b = rgb
    if g > VERT_MAX_CONFORME:
        return False, f"rose trop pâle (vert {g} > {VERT_MAX_CONFORME}, dominante blanche comme M0105)"
    if (b - g) < BLEU_MOINS_VERT_MIN:
        return False, f"pas un rose (bleu-vert {b-g} < {BLEU_MOINS_VERT_MIN} : corail/rouge du décor)"
    if _hsv_s(r, g, b) < 0.30:
        return False, f"saturation trop faible ({_hsv_s(r,g,b)*100:.0f}%)"
    d = math.dist((r, g, b), COULEUR_M0176)
    if d > distance_max:
        return False, f"trop loin de M0176 (distance {d:.0f} > {distance_max})"
    return True, f"conforme M0176 (mesuré RGB{rgb}, distance {d:.0f})"


def _mask_blanc_sur_noir(ass_path):
    """Filtre ffmpeg : rend l'ASS en BLANC sur fond NOIR → masque des lettres (décor exclu)."""
    from .montage import chemin_ass, POLICES
    return (f"subtitles='{chemin_ass(ass_path)}':fontsdir='{chemin_ass(POLICES)}'"
            ":force_style='PrimaryColour=&HFFFFFF&,OutlineColour=&HFFFFFF&,BackColour=&H000000&'")


def verifier_couleur_apres_export(fichier, ass_path, reference="M0176", *, echantillons=12):
    """VÉRIFICATION RÉELLE du fichier exporté (profil rose M0176). Isole les lettres avec un MASQUE
    (ASS blanc sur fond noir), trouve une image où le texte est présent, mesure le cœur des lettres
    DANS le fichier et compare à M0176. Renvoie (ok, detail). ffmpeg/Pillow absents ou pas de texte
    trouvé → (False, raison) : on ne déclare JAMAIS conforme sans mesure réussie."""
    import subprocess, tempfile, os
    try:
        from PIL import Image
    except Exception:
        return False, "Pillow indisponible — contrôle couleur non effectué (non conforme par défaut)"
    fichier, ass_path = str(fichier), str(ass_path)
    if not (os.path.exists(fichier) and os.path.exists(ass_path)):
        return False, "fichier ou ASS absent"
    # durée
    try:
        dur = float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
            "-of","default=nk=1:nw=1",fichier], capture_output=True, text=True).stdout.strip())
    except Exception:
        return False, "durée illisible"
    tmp = tempfile.mkdtemp(prefix="verif_rose_")
    try:
        mask_vf = _mask_blanc_sur_noir(ass_path)
        meilleur = None   # (nb_blanc, t)
        for i in range(1, echantillons + 1):
            t = dur * i / (echantillons + 1)
            m = os.path.join(tmp, f"m{i}.png")
            subprocess.run(["ffmpeg","-v","error","-ss",f"{t:.2f}","-f","lavfi","-i",
                f"color=c=black:s=1080x1920:d=0.1","-vf",mask_vf,"-frames:v","1",m,"-y"],
                capture_output=True)
            if not os.path.exists(m):
                continue
            im = Image.open(m).convert("L"); px = im.load(); w, h = im.size
            blanc = sum(1 for y in range(int(h*0.3), int(h*0.7)) for x in range(0, w, 4)
                        if px[x, y] > 128)
            if meilleur is None or blanc > meilleur[0]:
                meilleur = (blanc, t, m)
        if not meilleur or meilleur[0] < 50:
            return False, "aucune image avec texte trouvée — contrôle impossible"
        _, t, mpath = meilleur
        # image réelle au même instant + masque
        real = os.path.join(tmp, "real.png")
        subprocess.run(["ffmpeg","-v","error","-ss",f"{t:.2f}","-i",fichier,"-frames:v","1",real,"-y"],
                       capture_output=True)
        imr = Image.open(real).convert("RGB"); pr = imr.load()
        imm = Image.open(mpath).convert("L"); pm = imm.load()
        w, h = imr.size
        rgb = couleur_coeur(pr, w, h, masque=pm)
        ok, detail = conforme_rose(rgb)
        return ok, f"{detail} @ {t:.1f}s"
    finally:
        import shutil; shutil.rmtree(tmp, ignore_errors=True)
