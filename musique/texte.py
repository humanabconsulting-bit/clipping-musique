"""Textes incrustés (fichier ASS lu par ffmpeg) : paroles karaoké mot par mot, accroche, crédit.

Style repris du stream : gros, blanc, MAJUSCULES, contour noir épais + ombre, mot chanté en JAUNE.
Tout est placé dans la ZONE SÛRE TikTok :
- jamais dans les 320 px du bas (légende, musique, barre) ;
- jamais dans la colonne de droite (boutons j'aime / commentaires / partage, ~150 px) ;
- pas tout en haut (onglets « Abonnements / Pour toi », ~180 px).
Polices : Noto Sans (latin) ; les lettres arabes passent automatiquement par Noto Sans Arabic (fontconfig).
"""
from __future__ import annotations

import re
from pathlib import Path

POLICE = "Noto Sans"
# Zone sûre (en pixels, image 1080 × 1920)
MARGE_BAS = 320
MARGE_DROITE = 150
MARGE_HAUT = 180
CENTRE_X = (1080 - MARGE_DROITE) // 2 + 20     # centre décalé vers la gauche, loin des boutons
Y_PAROLES = 1920 - MARGE_BAS - 180            # bas des paroles (ancrage en bas) : 1420
Y_ACCROCHE = MARGE_HAUT + 40                  # haut de l'accroche : 220
Y_MILIEU = 960                                # paroles « au milieu » (style deux couleurs)
Y_NEON = 880                                  # style néon : un peu au-dessus du milieu, comme l'exemple

JAUNE = "&H0000FFFF&"
BLANC = "&HFFFFFF&"

EMOJIS = re.compile(r"[\U0001F000-\U0001FAFF☀-➿️‍]")


def _t(s: float) -> str:
    h, rest = divmod(max(s, 0), 3600)
    m, sec = divmod(rest, 60)
    return f"{int(h)}:{int(m):02d}:{sec:05.2f}"


def nettoyer(t: str) -> str:
    """Sans émojis (la police vidéo ne les a pas) ni caractères spéciaux ASS."""
    t = EMOJIS.sub("", t or "")
    return re.sub(r"\s+", " ", t.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")).strip()


def majuscules(t: str) -> str:
    return t.upper()  # sans effet sur l'arabe, qui n'a pas de majuscules


def decouper(texte: str, largeur: int = 24, lignes_max: int = 3) -> str:
    mots, lignes, cour = texte.split(), [], ""
    for m in mots:
        if len(cour) + len(m) + 1 > largeur and cour:
            lignes.append(cour)
            cour = m
        else:
            cour = f"{cour} {m}".strip()
    lignes.append(cour)
    return "\\N".join(lignes[:lignes_max])


def couleur_ass(hexa: str) -> str:
    """« #33B5FF » → « &H00FFB533& » (ASS écrit les couleurs en bleu-vert-rouge)."""
    h = hexa.lstrip("#")
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}&".upper()


def _groupes(mots: list[dict], duree: float, par_groupe: int) -> list[list[dict]]:
    ms = [w for w in mots if w["fin"] > 0 and w["debut"] < duree and nettoyer(w["mot"])]
    groupes, cour = [], []
    for w in ms:
        if cour and (len(cour) >= par_groupe or (w.get("phrase") and len(cour) >= 2)
                     or w["debut"] - cour[-1]["fin"] > 1.2):
            groupes.append(cour)
            cour = []
        cour.append(w)
    if cour:
        groupes.append(cour)
    return groupes


def _deux_couleurs(mots: list[dict], duree: float, couleurs: tuple, y: int, par_groupe: int = 3) -> list[str]:
    """Paroles qui défilent au MILIEU de l'écran : les mots apparaissent au moment où ils sont chantés,
    un mot sur deux en couleur 1 (blanc) / couleur 2 (bleu brillant, avec un halo lumineux)."""
    c1, c2 = couleur_ass(couleurs[0]), couleur_ass(couleurs[1])
    halo = couleur_ass(couleurs[2]) if len(couleurs) > 2 else "&H00913D0B&"  # contour bleu foncé flouté = halo lisible
    ev = []
    groupes = _groupes(mots, duree, par_groupe)
    rang = 0
    for g_i, groupe in enumerate(groupes):
        suivant_g = groupes[g_i + 1][0]["debut"] if g_i + 1 < len(groupes) else duree
        rangs = list(range(rang, rang + len(groupe)))
        rang += len(groupe)
        for j, w in enumerate(groupe):
            fin_w = groupe[j + 1]["debut"] if j + 1 < len(groupe) else min(suivant_g, w["fin"] + 0.8)
            morceaux = []
            for k, x in enumerate(groupe):
                t = majuscules(nettoyer(x["mot"]))
                bleu = rangs[k] % 2 == 1
                style = ("{\\c" + c2 + "\\3c" + halo + "\\blur3}") if bleu else ("{\\c" + c1 + "\\3c&H000000&\\blur0}")
                if k > j:  # pas encore chanté : invisible mais garde sa place (le texte ne saute pas)
                    style = style[:-1] + "\\alpha&HFF&}"
                elif k == j:  # mot chanté : petit « pop »
                    style = style[:-1] + "\\fscx108\\fscy108}"
                morceaux.append(style + t)
            ev.append(f"Dialogue: 2,{_t(max(w['debut'], 0))},{_t(min(max(fin_w, w['debut'] + 0.1), duree))},Paroles,,0,0,0,,"
                      f"{{\\an5\\pos({CENTRE_X},{y})}}" + " ".join(morceaux))
    return ev


POLICE_NEON = "Montserrat Black"
# « normal » = style validé le 30/11 ; « forte » = demandé le 08/12 : mots plus gros, halo plus intense, plus visibles
INTENSITE = "normal"
IDENTITE: dict = {}      # réglages du profil graphique du compte (orange_kinetic)
ENERGIE = None           # fonction t -> 0..1 (accent de la voix), fournie par run.py si disponible
# « padres » (09/12, d'après les photos du propriétaire ; rendu BRUT : pas de grand halo ni de reflet) : police Kanit SemiBold (plus fine, un peu serrée),
# TOUS les mots en bleu Tiffany, taille plus petite, halo néon large de la même couleur
# « calligraphie » (16/12, validé par le propriétaire sur M0050) : même modèle que « padres » (un mot à la fois au
# milieu, montage sombre), mais police calligraphie Monsieur La Doulaise (proche de Bickham Script), mots en rose
# pastel lumineux #FFB6D5 avec halo serré rose poudré #DA76A2, majuscule ornée au début de chaque mot (pas tout en
# majuscules), petits mots sur la MÊME ligne, lettres un peu épaissies.
INTENSITE_STYLES = ("normal", "forte", "padres", "calligraphie")
POLICE_CALLI = "Monsieur La Doulaise"
FICHIER_CALLI = Path(__file__).resolve().parent.parent / "polices" / "MonsieurLaDoulaise-Regular.ttf"
# 30/12 — Profil CALLIGRAPHIE_ROSE_M0176_MASTER : la couleur d'entrée #FFB6D5 sortait trop PÂLE après
# la chaîne réelle (étalonnage sombre saturation 0.85 + encodage CRF 17 yuv420p) : mesurée RGB(255,187,212),
# comme M0105 (rejetée). M0176 (référence) mesure RGB(252,111,178) #FC70AF (rose intense). Expérience contrôlée
# (même fond, même mot, même chaîne) : l'entrée #FF5CB6 ressort en RGB(255,111,182), identique à M0176 sur le
# vert (111). On garde la police, la taille, les proportions, les majuscules, les animations et le halo poudré ;
# seule la couleur d'entrée du CŒUR passe au rose saturé master. (Branche rose-m0176, à valider visuellement.)
# 30/12 (soir) — Profil officiel validé artistiquement par le propriétaire : CALLIGRAPHIE_ROSE_BPLUS_MASTER.
# Couleur d'entrée #FF80BF = RGB(255,128,191). Police Monsieur La Doulaise, calligraphie fine, majuscules
# élégantes, effet néon (3 couches de lumière rose = les 3 couches de flou ombre/grand/serre), netteté renforcée,
# animations conservées, suréchantillonnage HQ, export 1080×1920. S'applique UNIQUEMENT aux FUTURES productions
# @clipgamebybon4 — aucune ancienne vidéo refaite pour un motif typographique. Ne touche pas l'orange A6.
CALLI_ROSE_MASTER = "#FF80BF"           # B+ validé (RGB 255,128,191)
CALLI_HALO = "#DA76A2"                   # halo rose poudré (inchangé)
CALLI_GLOW_BOOST = 1.0                    # B+30 : >1.0 = +X% d'opacité sur les couches de lueur rose (défaut 1.0 = inchangé)
CALLI_MASQUE_SEUL = False                 # 30/12 : True = ASS du MASQUE NET seul (lettres blanches, aucun halo) pour le glow numpy

def _alpha_plus(a: int, boost: float) -> int:
    """Augmente l'OPACITE d'une couche ASS de `boost` (1.3 = +30 %) sans changer son bord ni son flou.
    En ASS, alpha 0x00 = opaque, 0xFF = transparent : opacité = (255-alpha)/255."""
    op = min(1.0, max(0.0, (255 - a) / 255.0) * boost)
    return max(0, min(255, round(255 * (1 - op))))
COULEURS_CALLI = (CALLI_ROSE_MASTER, CALLI_HALO)  # lettres (cœur master B+), halo

# Profil MASTER centralisé — SOURCE UNIQUE pour le rendu ET le contrôle (évite toute contradiction).
# couleur = la couleur d'ENTRÉE du code ; export_cible_rgb = la couleur MESURÉE attendue dans le fichier exporté
# (B+). Le contrôle colorimétrique compare le cœur mesuré à export_cible_rgb, pas à l'entrée.
PROFIL_CALLI_ROSE_MASTER = {
    "reference": "M0176",
    "police": POLICE_CALLI,
    "couleur": CALLI_ROSE_MASTER,
    "halo": CALLI_HALO,
    "mots": 1,
    "lettre_bord": 1.6,
    "export_cible_rgb": (255, 142, 194),   # B+ #FF80BF mesuré après export (test 12s du 30/12)
}


def _taille_calli(texte_ligne: str) -> int:
    """Taille ASS pour que la ligne tienne en ~660 px (libass dessine cette police ≈ 0,65 × la taille PIL)."""
    try:
        from PIL import ImageDraw, ImageFont, Image
        d = ImageDraw.Draw(Image.new("L", (10, 10)))
        n = 180
        while n > 80 and d.textlength(texte_ligne, font=ImageFont.truetype(str(FICHIER_CALLI), n)) > 660:
            n -= 5
    except Exception:
        n = int(max(80, min(180, 660 / max(len(texte_ligne), 1) / 0.42)))
    return int(n / 0.65)


def _joli(t: str) -> str:
    t = t.lower()
    return t[:1].upper() + t[1:]


def _taille_mot(mot: str, base: int = 190, largeur_max: int = 900, facteur: float = 0.78) -> int:
    """Taille de police pour qu'un mot tienne en largeur (Montserrat Black ≈ 0,78 × taille par lettre)."""
    return int(max(70, min(base, largeur_max / max(len(mot), 1) / facteur)))


def _neon(mots: list[dict], duree: float, couleurs: tuple, y: int) -> list[str]:
    """Style de l'exemple (« vibe lyrics ») : UN mot à la fois au milieu de l'écran, énorme et très gras,
    un mot sur deux blanc / couleur (rose néon par défaut), avec un halo lumineux et une petite apparition.
    Les mots très courts (de, la, le…) sont collés au mot suivant, plus petits (comme « DE QUATRE »)."""
    c1, c2 = couleur_ass(couleurs[0]), couleur_ass(couleurs[1])
    ms = [w for w in mots if w["fin"] > 0 and w["debut"] < duree and nettoyer(w["mot"])]
    # on regroupe les petits mots avec le suivant
    blocs, att = [], []
    for w in ms:
        # style néon : pas de ponctuation collée au mot (« MISSILES, » → « MISSILES »)
        t = nettoyer(w["mot"]) if INTENSITE == "calligraphie" else majuscules(nettoyer(w["mot"]))
        t = t.strip(",.;:!?…\"«»()-")
        if not t:
            continue
        if len(t) <= 2 and not att:
            att = [dict(w, mot=t)]
            continue
        bloc = {"debut": (att[0]["debut"] if att else w["debut"]), "fin": w["fin"],
                "petit": att[0]["mot"] if att else "", "mot": t}
        blocs.append(bloc)
        att = []
    if att:
        blocs.append({"debut": att[0]["debut"], "fin": att[0]["fin"], "petit": "", "mot": att[0]["mot"]})
    # jamais deux mots en même temps (sinon ils se superposent) : ordre strict, chaque mot s'arrête quand le suivant arrive
    blocs.sort(key=lambda b: b["debut"])
    propres = []
    for b in blocs:
        if propres and b["debut"] < propres[-1]["debut"] + 0.08:
            continue
        propres.append(b)
    blocs = propres
    ev = []
    for i, b in enumerate(blocs):
        fin = blocs[i + 1]["debut"] if i + 1 < len(blocs) and blocs[i + 1]["debut"] - b["fin"] < 0.8 else b["fin"] + 0.35
        fin = min(max(fin, b["debut"] + 0.12), duree)
        couleur = c2 if i % 2 == 1 else c1
        fort = INTENSITE == "forte"
        calli = INTENSITE == "calligraphie"
        padres = INTENSITE == "padres" or calli
        if calli:
            couleur, halo_c = couleur_ass(COULEURS_CALLI[0]), couleur_ass(COULEURS_CALLI[1])
            ligne_c = (_joli(b["petit"]) + " " if b["petit"] else "") + _joli(b["mot"])
            taille = _taille_calli(ligne_c)
        elif padres:
            couleur = c2  # une seule couleur : bleu Tiffany
            taille = _taille_mot(b["mot"], 150, 720, 0.6)
        else:
            taille = _taille_mot(b["mot"], 250, 980, 0.62) if fort else _taille_mot(b["mot"])
        texte_mot = b["mot"]
        if calli:
            texte_mot = ligne_c  # petits mots sur la même ligne
        elif b["petit"]:
            texte_mot = f"{{\\fs{int(taille * 0.42)}}}{b['petit']}\\N{{\\fs{taille}}}{b['mot']}"
        apparition = "\\fscx107\\fscy107\\t(0,80,\\fscx100\\fscy100)"
        debut_t, fin_t = _t(max(b["debut"], 0)), _t(fin)
        # Effet BRILLANT (demandé par le propriétaire) sur des lettres qui restent parfaitement nettes :
        #  1. ombre douce noire (profondeur, lisible sur fond clair)
        #  2. grand halo lumineux de la couleur du mot (lueur néon)
        #  3. halo serré, plus intense, collé aux lettres
        #  4. lettres nettes (sans flou ni contour)
        #  5. reflet de lumière blanc qui balaie le mot quand il apparaît (bande qui glisse de gauche à droite)
        espace = max(1, round(taille * 0.025))
        if calli:
            espace = 1
        pos = f"\\an5\\pos(540,{y})\\fs{taille}\\fsp{espace}" + (
            f"\\fn{POLICE_CALLI}" if calli else "\\fnKanit SemiBold" if padres else "")
        ombre, grand, serre = (("\\bord4\\blur6\\alpha&H60&", "\\bord10\\blur20\\alpha&HC8&",
                                "\\bord3\\blur4\\alpha&H88&") if padres else
                               ("\\bord11\\blur18\\alpha&H48&", "\\bord22\\blur36\\alpha&H58&",
                                "\\bord5\\blur6\\alpha&H18&") if fort else
                               ("\\bord8\\blur16\\alpha&HA0&", "\\bord16\\blur30\\alpha&H90&",
                                "\\bord4\\blur7\\alpha&H50&"))
        if calli:  # traits plus fins que Kanit : ombre et halo serré un peu plus larges, lettres épaissies
            ombre = "\\bord5\\blur6\\alpha&H60&"
            # B+30 (30/12) : CALLI_GLOW_BOOST augmente l'OPACITE des couches de lueur rose (couche 2 « grand » #FF80BF
            # + couche 3 « serré » halo poudré), sans toucher au bord ni au flou → plus brillant, jamais plus large/flou.
            ga, sa = _alpha_plus(0x90, CALLI_GLOW_BOOST), _alpha_plus(0x88, CALLI_GLOW_BOOST)
            grand = f"\\bord16\\blur30\\alpha&H{ga:02X}&"
            serre = f"\\bord4\\blur4\\alpha&H{sa:02X}&"
        if calli and CALLI_MASQUE_SEUL:  # MASQUE NET seul : lettres blanches opaques, aucune couche de halo, pas de reflet
            ev.append(f"Dialogue: 4,{debut_t},{fin_t},Neon,,0,0,0,,{{{pos}\\c&HFFFFFF&\\bord1.6\\3c&HFFFFFF&"
                      f"\\shad0\\blur0{apparition}}}{texte_mot}")
            continue
        ev.append(f"Dialogue: 1,{debut_t},{fin_t},Neon,,0,0,0,,{{{pos}\\c&H000000&\\3c&H000000&{ombre}"
                  f"{apparition}}}{texte_mot}")
        if grand:  # « padres » (09/12) : plus de grand halo, rendu brut
            ev.append(f"Dialogue: 2,{debut_t},{fin_t},Neon,,0,0,0,,{{{pos}\\c{couleur}\\3c{couleur}{grand}"
                      f"{apparition}}}{texte_mot}")
        ev.append(f"Dialogue: 3,{debut_t},{fin_t},Neon,,0,0,0,,{{{pos}\\c{halo_c if calli else couleur}"
                  f"\\3c{halo_c if calli else couleur}{serre}"
                  f"{apparition}}}{texte_mot}")
        lettres = f"\\bord1.6\\3c{couleur}" if calli else "\\bord0"
        ev.append(f"Dialogue: 4,{debut_t},{fin_t},Neon,,0,0,0,,{{{pos}\\c{couleur}{lettres}\\shad0\\blur0"
                  f"{apparition}}}{texte_mot}")
        if padres:
            continue  # pas de reflet qui balaie le mot : rendu brut
        demi = int(min(520, len(b["mot"]) * taille * (0.33 if fort else 0.3 if padres else 0.42) + 40))
        x0, x1 = 540 - demi, 540 + demi
        y0, y1 = int(y - taille * (1.6 if b["petit"] else 0.8)), int(y + taille * 0.8)
        reflet = min(420, int((fin - b["debut"]) * 1000 * 0.6))
        ev.append(f"Dialogue: 5,{debut_t},{fin_t},Neon,,0,0,0,,{{{pos}\\c&HFFFFFF&\\bord0\\blur1.5\\alpha&H30&"
                  f"\\clip({x0 - 70},{y0},{x0 - 20},{y1})\\t(40,{40 + reflet},\\clip({x1 + 20},{y0},{x1 + 70},{y1})){apparition}}}"
                  f"{texte_mot}")
    return ev


def _karaoke(mots: list[dict], duree: float, par_groupe: int = 3, y: int = Y_PAROLES, ancre: int = 2) -> list[str]:
    """Paroles mot par mot : groupes de 2 à 4 mots, mot chanté en jaune."""
    ev = []
    ms = [w for w in mots if w["fin"] > 0 and w["debut"] < duree and nettoyer(w["mot"])]
    # groupes : on coupe aussi en début de vers (phrase) pour ne pas mélanger deux vers
    groupes, cour = [], []
    for w in ms:
        if cour and (len(cour) >= par_groupe or (w.get("phrase") and len(cour) >= 2)
                     or w["debut"] - cour[-1]["fin"] > 1.2):
            groupes.append(cour)
            cour = []
        cour.append(w)
    if cour:
        groupes.append(cour)
    for g_i, groupe in enumerate(groupes):
        suivant_g = groupes[g_i + 1][0]["debut"] if g_i + 1 < len(groupes) else duree
        for j, w in enumerate(groupe):
            fin_w = groupe[j + 1]["debut"] if j + 1 < len(groupe) else min(suivant_g, w["fin"] + 0.6)
            morceaux = []
            for k, x in enumerate(groupe):
                t = majuscules(nettoyer(x["mot"]))
                morceaux.append("{\\c" + JAUNE + "}" + t + "{\\c" + BLANC + "}" if k == j else t)
            ev.append(f"Dialogue: 2,{_t(max(w['debut'], 0))},{_t(min(max(fin_w, w['debut'] + 0.1), duree))},Paroles,,0,0,0,,"
                      f"{{\\an{ancre}\\pos({CENTRE_X},{y})}}" + " ".join(morceaux))
    return ev


def fichier_ass(chemin: Path, duree: float, accroche: str = "", credit: str = "",
                mots: list[dict] | None = None, couleur_cadre: str = "&H00CF4F5A",
                y_paroles: int | None = None, y_credit: int | None = None,
                style_paroles: str = "karaoke", couleurs: tuple = ("#FFFFFF", "#33B5FF", "#0B3D91")) -> Path:
    """y_paroles : centre des paroles (mise en page react : au milieu, sur la jointure haut/bas) ;
    y_credit : position du crédit (sinon sous l'accroche)."""
    """Accroche (cadre coloré, en haut) + crédit @artiste (petit, sous l'accroche) + paroles karaoké."""
    accroche = nettoyer(accroche)
    y_credit_force = y_credit
    lignes = [
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 2",
        "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Accroche,{POLICE},56,&H00FFFFFF,&H00FFFFFF,{couleur_cadre},{couleur_cadre},-1,0,0,0,100,100,0,0,3,14,0,8,70,{MARGE_DROITE},0,1",
        f"Style: Credit,{POLICE},38,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,8,60,{MARGE_DROITE},0,1",
        f"Style: Neon,Montserrat Black,150,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,1,0,1,2,0,5,40,{MARGE_DROITE},0,1",
        f"Style: Paroles,{POLICE},84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,7,3,2,60,{MARGE_DROITE},0,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    y_credit = Y_ACCROCHE
    if accroche:
        lignes.append(f"Dialogue: 1,{_t(0)},{_t(duree)},Accroche,,0,0,0,,{{\\an8\\pos({CENTRE_X},{Y_ACCROCHE})}}"
                      f"{decouper(accroche)}")
        y_credit = Y_ACCROCHE + 56 * min(3, decouper(accroche).count("\\N") + 1) + 70
    if y_credit_force is not None:
        y_credit = y_credit_force
    if credit:
        lignes.append(f"Dialogue: 0,{_t(0)},{_t(duree)},Credit,,0,0,0,,{{\\an8\\pos({CENTRE_X},{y_credit})}}"
                      f"{nettoyer(credit)}")
    if mots and style_paroles == "neon_rouge":
        from . import neon
        i = lignes.index("[Events]") - 1
        lignes[i:i] = neon.styles({**neon.DEFAUT, **(IDENTITE or {})})
        lignes += neon.evenements(mots, duree, IDENTITE, ENERGIE, x=CENTRE_X)
    elif mots and style_paroles == "orange_kinetic":
        from . import kinetique
        i = lignes.index("[Events]") - 1
        lignes[i:i] = kinetique.styles({**kinetique.DEFAUT, **(IDENTITE or {})})
        lignes += kinetique.evenements(mots, duree, IDENTITE, ENERGIE, x=CENTRE_X)
    elif mots and style_paroles == "neon":
        lignes += _neon(mots, duree, couleurs, y_paroles or Y_NEON)
    elif mots and style_paroles == "deux_couleurs":
        lignes += _deux_couleurs(mots, duree, couleurs, y_paroles or Y_MILIEU)
    elif mots:
        lignes += _karaoke(mots, duree, y=y_paroles, ancre=5) if y_paroles else _karaoke(mots, duree)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return chemin


def decaler(mots: list[dict], decalage: float) -> list[dict]:
    """Ramène des mots horodatés sur le morceau entier au début du passage."""
    return [dict(w, debut=w["debut"] - decalage, fin=w["fin"] - decalage) for w in mots]
