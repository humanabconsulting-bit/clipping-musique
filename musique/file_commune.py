"""Simulation locale d'une file par campagne. Aucun accès aux moteurs ni au réseau."""
import sqlite3

def synchroniser(db: sqlite3.Connection, plan: dict, passage: int):
    """Un passage est un instantané complet horodaté. Les anciennes lectures ne peuvent pas le remplacer."""
    if plan.get("simulation") is not True or type(passage) is not int or passage < 1:
        raise ValueError("Instantané de simulation attendu")
    if db.in_transaction:
        raise ValueError("Connexion dédiée requise")
    lignes = plan["fiches"]
    ids = [r["campagne"] for r in lignes]
    if len(set(ids)) != len(ids) or not all(isinstance(k,str) and k.strip() for k in ids):
        raise ValueError("Identifiants invalides")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS observation (id INTEGER PRIMARY KEY, passage INTEGER NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS file_simulee (
            campagne TEXT PRIMARY KEY, cle TEXT UNIQUE NOT NULL, moteur TEXT NOT NULL,
            activite TEXT NOT NULL, compte TEXT, passage INTEGER NOT NULL, actif INTEGER NOT NULL)""")
        precedent=db.execute("SELECT passage FROM observation WHERE id=1").fetchone()
        if precedent and passage<=precedent[0]:
            return []
        nouveaux=[]
        for r in lignes:
            if r["etat"] != "orientation":
                continue
            if (r["moteur"],r["activite"]) not in {("musique","musique"),("auto","emission"),("auto","streamer")}:
                raise ValueError("Orientation inconnue")
            ancien=db.execute("SELECT cle,actif FROM file_simulee WHERE campagne=?", (r["campagne"],)).fetchone()
            if ancien != (r["cle"],1):
                nouveaux.append(r["campagne"])
            db.execute("""INSERT INTO file_simulee VALUES(?,?,?,?,?,?,1)
                ON CONFLICT(campagne) DO UPDATE SET cle=excluded.cle,moteur=excluded.moteur,
                activite=excluded.activite,compte=excluded.compte,passage=excluded.passage,actif=1""",
                (r["campagne"],r["cle"],r["moteur"],r["activite"],r["compte_suggere"],passage))
        db.execute("UPDATE file_simulee SET actif=0 WHERE passage<? AND actif=1",(passage,))
        db.execute("INSERT OR REPLACE INTO observation VALUES(1,?)",(passage,))
        return nouveaux
