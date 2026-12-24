"""File d'attente et historique de l'agent (SQLite, sur le Mac). Une tâche « en_cours » au démarrage a été
interrompue (redémarrage, coupure) : elle repasse « attente » et reprend."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

STATUTS = ("attente", "en_cours", "faite", "erreur", "abandon")

SCHEMA = """
CREATE TABLE IF NOT EXISTS taches (
  id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, cle TEXT NOT NULL UNIQUE, params TEXT NOT NULL,
  statut TEXT NOT NULL DEFAULT 'attente', essais INTEGER NOT NULL DEFAULT 0, prochain TEXT,
  cree TEXT NOT NULL, maj TEXT NOT NULL, resultat TEXT, erreur TEXT);
CREATE TABLE IF NOT EXISTS journal (id INTEGER PRIMARY KEY AUTOINCREMENT, quand TEXT NOT NULL,
  niveau TEXT NOT NULL, message TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS etat (cle TEXT PRIMARY KEY, valeur TEXT);
"""


def maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Base:
    def __init__(self, chemin: Path):
        self.verrou = chemin.with_name(chemin.name + ".lock")
        chemin.parent.mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(str(chemin), check_same_thread=False, isolation_level=None)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA journal_mode=WAL")
        self.c.executescript(SCHEMA)

    # --- reprise ---------------------------------------------------------------------------------------
    def reprendre_interrompues(self) -> int:
        n = self.c.execute("UPDATE taches SET statut='attente', maj=? WHERE statut='en_cours'", (maintenant(),)).rowcount
        if n:
            self.noter(f"{n} tâche(s) interrompue(s) reprise(s)")
        return n

    # --- tâches ----------------------------------------------------------------------------------------
    def ajouter(self, type_: str, cle: str, params: dict) -> bool:
        """Ajoute une tâche si sa clé n'existe pas déjà (anti-doublon). Retourne True si ajoutée."""
        try:
            self.c.execute("INSERT INTO taches (type, cle, params, cree, maj) VALUES (?,?,?,?,?)",
                           (type_, cle, json.dumps(params, ensure_ascii=False), maintenant(), maintenant()))
            return True
        except sqlite3.IntegrityError:
            return False

    def actualiser_source(self, cle, params, type_source="local"):
        """Même tâche, même fichier vérifié. Seule une disparition autorise une reprise."""
        motifs = {"local": "SOURCE_MANQUANTE : fichier déplacé ou supprimé",
                  "importer": "SOURCE_MANQUANTE : fichier retiré du dossier d'import"}
        if type_source not in motifs:
            return False
        ligne = self.c.execute("SELECT params, statut, erreur FROM taches WHERE type=? AND cle=?",
                               (type_source, cle)).fetchone()
        if not ligne or not params.get("sha256"):
            return False
        avant = json.loads(ligne["params"])
        if any(avant.get(k) != params.get(k) for k in ("campagne_id", "artiste", "titre", "sha256")):
            return False
        reprise = ligne["statut"] == "abandon" and (ligne["erreur"] or "").startswith(
            motifs[type_source])
        if type_source == "importer" and (not reprise or not params.get("campagne_id")):
            return False
        if not reprise and (ligne["statut"] != "attente" or avant.get("chemin") == params["chemin"]):
            return False
        reset = ", statut='attente', erreur=NULL, prochain=NULL, essais=0" if reprise else ""
        modif = self.c.execute("UPDATE taches SET params=?, maj=?" + reset +
            " WHERE cle=? AND statut=? AND params=? AND erreur IS ?",
            (json.dumps(params, ensure_ascii=False), maintenant(), cle, ligne["statut"], ligne["params"], ligne["erreur"]))
        return reprise and modif.rowcount == 1

    def prochaine(self) -> sqlite3.Row | None:
        # Entre lecture et réservation, une autre connexion peut prendre la tâche.
        while True:
            instant = maintenant()
            r = self.c.execute("SELECT * FROM taches WHERE statut='attente' AND (prochain IS NULL OR prochain<=?) "
                               "ORDER BY id LIMIT 1", (instant,)).fetchone()
            if r is None:
                return None
            obtenu = self.c.execute("UPDATE taches SET statut='en_cours', maj=? WHERE id=? "
                                    "AND statut='attente' AND (prochain IS NULL OR prochain<=?)",
                                    (instant, r["id"], instant))
            if obtenu.rowcount == 1:
                return r

    def finir(self, id_: int, resultat: dict) -> None:
        self.c.execute("UPDATE taches SET statut='faite', resultat=?, erreur=NULL, maj=? WHERE id=?",
                       (json.dumps(resultat, ensure_ascii=False), maintenant(), id_))

    def echouer(self, id_: int, erreur: str, essais_max: int, definitif: bool = False) -> str:
        r = self.c.execute("SELECT essais FROM taches WHERE id=?", (id_,)).fetchone()
        essais = r["essais"] + 1
        statut = "abandon" if definitif or essais >= essais_max else "attente"
        prochain = (datetime.now(timezone.utc) + timedelta(minutes=30 * essais)).isoformat(timespec="seconds")
        self.c.execute("UPDATE taches SET statut=?, essais=?, prochain=?, erreur=?, maj=? WHERE id=?",
                       (statut, essais, prochain, erreur[:300], maintenant(), id_))
        return statut

    def relancer(self, id_: int) -> None:
        self.c.execute("UPDATE taches SET statut='attente', essais=0, prochain=NULL, maj=? WHERE id=?", (maintenant(), id_))

    def liste(self, statut: str | None = None, limite: int = 200) -> list[dict]:
        q, a = "SELECT * FROM taches", []
        if statut:
            q, a = q + " WHERE statut=?", [statut]
        return [dict(x) for x in self.c.execute(q + " ORDER BY maj DESC LIMIT ?", (*a, limite))]

    def compte(self) -> dict:
        return {r[0]: r[1] for r in self.c.execute("SELECT statut, COUNT(*) FROM taches GROUP BY statut")}

    # --- journal et état -------------------------------------------------------------------------------
    def noter(self, message: str, niveau: str = "info") -> None:
        self.c.execute("INSERT INTO journal (quand, niveau, message) VALUES (?,?,?)", (maintenant(), niveau, message[:500]))

    def journal(self, limite: int = 100) -> list[dict]:
        return [dict(x) for x in self.c.execute("SELECT * FROM journal ORDER BY id DESC LIMIT ?", (limite,))]

    def lire_etat(self, cle: str, defaut: str = "") -> str:
        r = self.c.execute("SELECT valeur FROM etat WHERE cle=?", (cle,)).fetchone()
        return r["valeur"] if r else defaut

    def ecrire_etat(self, cle: str, valeur: str) -> None:
        self.c.execute("INSERT INTO etat (cle, valeur) VALUES (?,?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur",
                       (cle, valeur))

    @property
    def en_pause(self) -> bool:
        return self.lire_etat("pause") == "1"
