#!/usr/bin/env python3
"""Tests en simulation de musique/soumissions.py — lancer : python3 -I musique/tests/test_soumissions.py
Aucune soumission réelle : le rappel `soumettre_un` est factice."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from musique import soumissions as S

def clips():
    return [{"id": "i78", "code": "M0078"}, {"id": "i82", "code": "M0082"},
            {"id": "i99", "code": "M0099"}, {"id": "iX", "code": "M0100"}]

def decisions():
    # Nouveau contrat (correctif Codex) : il faut statut="publie" et un compte (chaine) cohérent avec le lien.
    base = {"statut": "publie", "chaine": "@c"}
    return {
        "i78": {**base, "campagne": "A", "lien_tiktok": "https://www.tiktok.com/@c/video/111?utm=x"},
        "i82": {**base, "campagne": "A", "lien_tiktok": "https://www.tiktok.com/@c/video/222"},
        "i99": {**base, "campagne": "B", "lien_tiktok": "https://www.tiktok.com/@c/video/333"},   # campagne finie
        "iX":  {**base, "campagne": "A", "lien_tiktok": "https://www.tiktok.com/@c/video/444", "doublon": "x"},
    }

def campagnes():
    return {"A": {"titre": "Camp A", "statut": "REJOINTE", "date_fin": "2027-01-10"},
            "B": {"titre": "Camp B", "statut": "REJOINTE", "date_fin": "2026-12-01"}}  # dépassée

JOUR = "2026-12-29"
NOW = "2026-12-29T12:00:00Z"
ok = 0
def check(cond, msg):
    global ok
    assert cond, "ÉCHEC: " + msg
    ok += 1; print("  ok:", msg)

# 1. Éligibilité : garde M0078 et M0082 ; écarte B (date dépassée) et le doublon.
el = S.eligibles(clips(), decisions(), campagnes(), {}, JOUR)
codes = [x["code"] for x in el]
check(codes == ["M0078", "M0082"], "éligibles = M0078,M0082 (date limite + doublon exclus)")
check(el[0]["lien"].endswith("/111"), "lien nettoyé des paramètres utm")

# 2. Déjà soumis : M0082 exclu si son lien est dans publications_2424.json.
pub = {"publications": {"https://www.tiktok.com/@c/video/222": {"code": "M0082"}}}
check([x["code"] for x in S.eligibles(clips(), decisions(), campagnes(), pub, JOUR)] == ["M0078"],
      "lien déjà soumis exclu")

# 3. Pas de notif si rien d'éligible.
check(S.texte_notification([]) == "", "aucune notification si rien")
check("2 vidéo(s)" in S.texte_notification(el) and "Camp A" in S.texte_notification(el),
      "notification cite le nombre et la campagne")

# 4. preparer : crée la demande du jour + notification une seule fois.
p = S.preparer(clips(), decisions(), campagnes(), {}, {}, JOUR, NOW)
check(p["nb"] == 2 and p["notification"], "preparer crée la demande et notifie")
f = p["fichier"]
check(f["demande"]["statut"] == "EN_ATTENTE", "demande EN_ATTENTE")
# relancer le même jour : pas de nouvelle notification
p2 = S.preparer(clips(), decisions(), campagnes(), {}, f, JOUR, NOW)
check(p2["notification"] == "" and p2["raison"] == "deja_en_attente", "pas de re-notification le même jour")

# 5. appliquer sans commande : ne touche à rien.
r = S.appliquer(f, [], campagnes(), JOUR, NOW, soumettre_un=lambda c, l: {"ok": True})
check(r["soumissions"] == [], "sans commande : aucune soumission")

# 6. refuser : aucune soumission, statut REFUSEE.
r = S.appliquer(f, [{"id": "c1", "action": "refuser_soumission_2424", "demande": JOUR, "le": NOW}],
                campagnes(), JOUR, NOW, soumettre_un=lambda c, l: {"ok": True})
check(r["fichier"]["demande"]["statut"] == "REFUSEE" and not r["soumissions"], "refus = aucune soumission")

# 7. autoriser M0078 seulement : M0082 non soumis (autorisation limitée aux liens présentés).
appels = []
def faux(c, l): appels.append((c, l)); return {"ok": True}
r = S.appliquer(f, [{"id": "c2", "action": "soumettre_2424", "demande": JOUR, "le": NOW, "codes": ["M0078"]}],
                campagnes(), JOUR, NOW, soumettre_un=faux)
check(appels == [("A", "https://www.tiktok.com/@c/video/111")], "seul M0078 soumis (sélection respectée)")
check(r["campagnes"]["A"]["autorisation_soumission"]["par"] == "proprietaire", "autorisation écrite dans campagnes")
check(r["fichier"]["demande"]["statut"] == "SOUMISE_PARTIEL", "statut partiel (M0082 reste)")

# 8. échec réseau : jamais marqué soumis.
f8 = S.preparer(clips(), decisions(), campagnes(), {}, {}, JOUR, NOW)["fichier"]
r = S.appliquer(f8, [{"id": "c3", "action": "soumettre_2424", "demande": JOUR, "le": NOW, "codes": "TOUTES"}],
                campagnes(), JOUR, NOW, soumettre_un=lambda c, l: {"ok": False, "erreur": "403", "incertain": True})
check(all(not x["ok"] for x in r["soumissions"]), "échec : aucun lien marqué ok")
check(r["fichier"]["demande"]["statut"] == "SOUMISE_PARTIEL", "échec : demande reste à refaire")

# 9. pas de double soumission : relancer la même commande (déjà vue) ne refait rien.
r2 = S.appliquer(r["fichier"], [{"id": "c3", "action": "soumettre_2424", "demande": JOUR, "le": NOW, "codes": "TOUTES"}],
                 campagnes(), JOUR, NOW, soumettre_un=lambda c, l: {"ok": True})
check(r2["soumissions"] == [], "commande déjà vue : pas rejouée")

# 10. simulation (dry-run) : le rappel renvoie simulation=True → jamais marqué soumis.
fS = S.preparer(clips(), decisions(), campagnes(), {}, {}, JOUR, NOW)["fichier"]
r = S.appliquer(fS, [{"id": "c4", "action": "soumettre_2424", "demande": JOUR, "le": NOW, "codes": "TOUTES"}],
                campagnes(), JOUR, NOW, soumettre_un=lambda c, l: {"simulation": True})
check(all(not x["ok"] for x in r["soumissions"]), "simulation : rien marqué soumis")

# 11. validité 48 h : une autorisation d'hier reste valable si < 48 h, expire au-delà.
from datetime import datetime, timedelta, timezone
def _iso(dt): return dt.isoformat().replace("+00:00", "Z")
maintenant = datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc)
f11 = S.preparer(clips(), decisions(), campagnes(), {}, {}, "2026-12-31", _iso(maintenant))["fichier"]
cmd_hier = {"id": "v1", "source": "studio", "par": "proprietaire", "action": "soumettre_2424",
            "demande": "2026-12-30", "le": _iso(maintenant - timedelta(hours=46)), "codes": ["M0078"],
            "selection": {"M0078": ["A", "https://www.tiktok.com/@c/video/111"]}}
ap = []
r = S.appliquer(f11, [cmd_hier], campagnes(), "2026-12-31", _iso(maintenant),
                soumettre_un=lambda c, l: (ap.append((c, l)) or {"ok": True}))
check(ap == [("A", "https://www.tiktok.com/@c/video/111")], "autorisation d'hier (46 h) encore valable")
# Au-delà de 48 h : expirée, aucune soumission.
cmd_vieux = {**cmd_hier, "id": "v2", "le": _iso(maintenant - timedelta(hours=49))}
f11b = S.preparer(clips(), decisions(), campagnes(), {}, {}, "2026-12-31", _iso(maintenant))["fichier"]
ap2 = []
S.appliquer(f11b, [cmd_vieux], campagnes(), "2026-12-31", _iso(maintenant),
            soumettre_un=lambda c, l: (ap2.append((c, l)) or {"ok": True}))
check(ap2 == [], "autorisation de 49 h : expirée, aucune soumission")
# Lien modifié : autorisation non reprise (demande une nouvelle autorisation).
cmd_lien = {**cmd_hier, "id": "v3", "selection": {"M0078": ["A", "https://www.tiktok.com/@c/video/999"]}}
f11c = S.preparer(clips(), decisions(), campagnes(), {}, {}, "2026-12-31", _iso(maintenant))["fichier"]
ap3 = []
S.appliquer(f11c, [cmd_lien], campagnes(), "2026-12-31", _iso(maintenant),
            soumettre_un=lambda c, l: (ap3.append((c, l)) or {"ok": True}))
check(ap3 == [], "lien modifie : autorisation non reprise")

# Refus sans horodatage après une autorisation : il annule (jamais de retour à l'autorisation).
ap4 = []
f11d = S.preparer(clips(), decisions(), campagnes(), {}, {}, "2026-12-31", _iso(maintenant))["fichier"]
S.appliquer(f11d, [cmd_hier, {"id": "v4", "action": "refuser_soumission_2424"}], campagnes(), "2026-12-31",
            _iso(maintenant), soumettre_un=lambda c, l: (ap4.append((c, l)) or {"ok": True}))
check(ap4 == [], "refus sans date : autorisation annulée")

print(f"\n{ok} verifications OK (dont fenetre 48 h)")
