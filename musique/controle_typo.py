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
