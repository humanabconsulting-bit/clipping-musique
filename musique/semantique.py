"""Banque intelligente (étape 5, 23/12) : on « regarde » chaque vidéo de la banque avec OpenCLIP (gratuit, sur le
processeur, aucun service payant, aucune donnée envoyée) pour savoir CE QU'ELLE MONTRE (voiture, yacht, restaurant,
nuit, montre…), au lieu de se fier seulement à son nom de fichier.

Les ambiances trouvées sont notées dans l'index de la banque (`tags_auto` + `concepts` avec leur score). Au montage,
visuels.py les utilise comme les tags du nom : une vidéo qui MONTRE une voiture passe devant quand les paroles
parlent de voiture (THEMES), même si son nom ne le dit pas.

Si OpenCLIP n'est pas installé, rien ne change (les tags du nom restent utilisés).
Lancer à la main : python -m musique.semantique [dossier_de_videos]  (sinon : vidéos de l'index déjà téléchargées)
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

MODELE = ("ViT-B-32", "laion2b_s34b_b79k")   # ~600 Mo, licence MIT, téléchargé une fois depuis Hugging Face
NB_IMAGES = 6         # minimum d'images regardées par vidéo
PAS_IMAGES = 2.0      # une image toutes les 2 s (les vidéos de la banque enchaînent souvent plusieurs scènes)
MAX_IMAGES = 40
SEUIL = 0.20          # part minimale (probabilité parmi tous les concepts) pour noter une ambiance
MAX_TAGS = 4
SEUIL_IMAGE = 0.45    # ambiance très nette sur une image

# ambiance (tag utilisé par THEMES dans visuels.py) → descriptions en anglais (CLIP comprend l'anglais)
CONCEPTS = {
    "voiture": ["a luxury sports car", "a car driving on a road", "the interior of a luxury car"],
    "course": ["a fast car racing on a track", "a sports car drifting"],
    "route": ["an empty road", "a highway at night"],
    "yacht": ["a yacht on the sea", "people on a luxury boat deck"],
    "jetski": ["a jet ski on the water"],
    "piscine": ["a swimming pool", "an infinity pool at a villa"],
    "villa": ["a luxury villa", "a modern mansion"],
    "hotel": ["a luxury hotel room", "a hotel lobby"],
    "restaurant": ["a luxury restaurant table", "a fine dining dish", "a chef cooking"],
    "caviar": ["caviar and champagne"],
    "montre": ["a luxury wristwatch close-up", "jewelry and diamonds"],
    "argent": ["a stack of cash money", "counting banknotes"],
    "jet": ["a private jet", "the inside of a private jet", "an airplane in the sky"],
    "helicoptere": ["a helicopter flying"],
    "paysage": ["a beautiful landscape", "the ocean coast from above"],
    "montagne": ["snowy mountains"],
    "plage": ["a sunny beach"],
    "ville": ["a city skyline", "city streets"],
    "noir": ["a city at night with lights", "a dark night scene"],
    "couple": ["a romantic couple"],
    "femme": ["an elegant woman posing"],
    "fete": ["a party in a nightclub", "people dancing at a party"],
    "foule": ["a crowd at a concert"],
    "studio": ["a rapper in a recording studio", "a microphone in a music studio"],
}

_cache: dict = {}


def disponible() -> bool:
    try:
        import open_clip  # noqa: F401
        import torch  # noqa: F401
        return True
    except Exception:
        return False


def _modele():
    if "m" not in _cache:
        import open_clip
        import torch
        torch.set_num_threads(max(1, min(4, torch.get_num_threads())))
        m, _, prep = open_clip.create_model_and_transforms(MODELE[0], pretrained=MODELE[1])
        m.eval()
        tok = open_clip.get_tokenizer(MODELE[0])
        noms, textes = [], []
        for nom, phrases in CONCEPTS.items():
            for ph in phrases:
                noms.append(nom)
                textes.append("a photo of " + ph)
        with torch.no_grad():
            t = m.encode_text(tok(textes))
            t = t / t.norm(dim=-1, keepdim=True)
        _cache.update(m=m, prep=prep, noms=noms, textes=t)
    return _cache


def images(video: Path, n: int | None = None) -> list[tuple[float, object]]:
    """(instant en s, image) réparties sur la vidéo : une toutes les PAS_IMAGES s (au moins NB_IMAGES,
    au plus MAX_IMAGES), début et fin évités (fondus, écrans noirs)."""
    import cv2
    from PIL import Image
    cap = cv2.VideoCapture(str(video))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    ips = cap.get(cv2.CAP_PROP_FPS) or 30.0
    duree = total / ips if total else 0.0
    n = n or int(min(MAX_IMAGES, max(NB_IMAGES, duree // PAS_IMAGES)))
    sortie = []
    for k in range(n):
        pos = int(max(total - 2, 1) * (0.04 + 0.92 * k / max(n - 1, 1)))
        cap.set(cv2.CAP_PROP_POS_FRAMES, pos)
        ok, img = cap.read()
        if ok:
            sortie.append((round(pos / ips, 2), Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))))
    cap.release()
    return sortie


def noter_images(imgs: list) -> np.ndarray:
    """Probabilité de chaque ambiance (colonnes, ordre de CONCEPTS) pour chaque image (lignes)."""
    import torch
    c = _modele()
    if not imgs:
        return np.zeros((0, len(CONCEPTS)))
    with torch.no_grad():
        x = torch.stack([c["prep"](im) for im in imgs])
        v = c["m"].encode_image(x)
        v = v / v.norm(dim=-1, keepdim=True)
        sim = (100.0 * v @ c["textes"].T).numpy()   # images × descriptions
    # chaque ambiance garde sa MEILLEURE description (une ambiance décrite de 3 façons n'est pas avantagée),
    # puis probabilités entre ambiances, image par image, et moyenne sur les images
    uniques = list(CONCEPTS)
    par_concept = np.stack([sim[:, [j for j, n in enumerate(c["noms"]) if n == u]].max(axis=1) for u in uniques],
                           axis=1)
    e = np.exp(par_concept - par_concept.max(axis=1, keepdims=True))
    return e / e.sum(axis=1, keepdims=True)


def analyser(video: Path) -> dict:
    """{"tags_auto": [...], "concepts": {tag: score}, "moments": [[t, [tags]], ...]} — vide sans OpenCLIP.
    - moments : ce que montre la vidéo à chaque instant regardé (ambiances nettes sur l'image) → au montage, on
      prend le MOMENT de la vidéo qui colle aux paroles ;
    - tags_auto : ambiances de toute la vidéo (fortes en moyenne, ou nettes sur au moins 2 images)."""
    if not disponible():
        return {}
    imgs = images(video)
    probs = noter_images([im for _, im in imgs])
    if not len(probs):
        return {"tags_auto": [], "concepts": {}, "moments": []}
    noms = list(CONCEPTS)
    moments = []
    for (t, _), ligne in zip(imgs, probs):
        nets = [noms[k] for k in np.argsort(-ligne)[:2] if ligne[k] >= SEUIL_IMAGE]
        moments.append([t, nets])
    moyenne = probs.mean(axis=0)
    nettes = {u: sum(1 for _, ts in moments if u in ts) for u in noms}
    score = {u: float(moyenne[k]) for k, u in enumerate(noms)}
    tri = sorted(noms, key=lambda u: (-(nettes[u] >= 2 or score[u] >= SEUIL), -nettes[u], -score[u]))
    tags = [u for u in tri if nettes[u] >= 2 or score[u] >= SEUIL][:MAX_TAGS]
    return {"tags_auto": tags, "concepts": {u: round(score[u], 3) for u in sorted(noms, key=lambda u: -score[u])[:6]},
            "moments": moments}


def completer_index(index: dict, dossier: Path | None = None, log=print, refaire: bool = False) -> int:
    """Ajoute les ambiances aux vidéos de l'index qui n'en ont pas encore (vidéo locale nécessaire).
    Retourne le nombre de vidéos complétées."""
    from . import banque as bq
    if not disponible():
        log("OpenCLIP n'est pas installé : banque intelligente ignorée (pip install open_clip_torch)")
        return 0
    n = 0
    for b, fichiers in index.items():
        for nom, f in fichiers.items():
            if f.get("tags_auto") is not None and not refaire:
                continue
            try:
                local = (dossier / nom) if dossier else Path(f["chemin"]) if f.get("chemin") else None
                telecharge = local is None or not local.exists()
                chemin = bq.chemin_local(b, nom) if telecharge else local   # téléchargée si besoin
                f.update(analyser(chemin))
                n += 1
                log(f"✔ {nom} : {', '.join(f['tags_auto']) or '(rien de net)'}")
                if telecharge and chemin.exists():
                    chemin.unlink()   # on libère la place
            except Exception as e:
                log(f"✘ {nom} : {e}")
    return n


if __name__ == "__main__":
    for v in sys.argv[1:]:
        print(v, analyser(Path(v)))
