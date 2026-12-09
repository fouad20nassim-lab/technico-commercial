# -*- coding: utf-8 -*-
"""
Migration SQLite non destructive vers le schéma V2 (Production) :
- Enrichissement clients (code_client, type_etablissement, responsable_commercial, notes, updated_at)
- Sécurisation users (PBKDF2 pin_hash/pin_salt, anti-bruteforce login_attempts/locked_until, RBAC 9 rôles)
- Enrichissement equipements + rétro-synchronisation depuis garanties_revisions & rapports
- Paramètres officiels app_settings si absents
"""
import sqlite3
import hashlib
import secrets
import json
from datetime import datetime
import os
import sys

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

ROLES_PERMISSIONS = {
    "admin_principal": ["all", "read", "create", "update", "delete", "export", "print", "validate", "admin", "settings", "sqlite", "users"],
    "admin": ["read", "create", "update", "delete", "export", "print", "validate", "admin", "settings", "users"],
    "responsable_sav": ["read", "create", "update", "delete", "export", "print", "validate", "reports_write", "validate_revisions"],
    "technicien_sav": ["read", "create", "update", "print", "validate", "reports_write", "inspection"],
    "technico_commercial": ["read", "create", "update", "print", "clients_write", "reports_write"],
    "commercial_adv": ["read", "create", "update", "export", "print", "clients_read", "clients_write", "revisions_read"],
    "responsable_qualite": ["read", "export", "print", "reports_read", "quality_approve", "audit_read"],
    "responsable_regional": ["read", "create", "update", "export", "print", "regional_access"],
    "consultation": ["read", "print"]
}


def hash_pin(pin, salt=None):
    if not salt:
        salt = secrets.token_hex(16)
    p_hash = hashlib.pbkdf2_hmac('sha256', str(pin).strip().encode('utf-8'), salt.encode('utf-8'), 100000).hex()
    return p_hash, salt


def migrate_database(db_path):
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"Base {db_path} introuvable !")

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = OFF;")
    cursor = conn.cursor()

    def get_columns(table_name):
        cursor.execute(f'PRAGMA table_info("{table_name}");')
        return [col[1] for col in cursor.fetchall()]

    # 1. clients
    client_cols = get_columns("clients")
    for col_name, col_type in [
        ("code_client", "TEXT"),
        ("type_etablissement", "TEXT"),
        ("responsable_commercial", "TEXT"),
        ("notes", "TEXT"),
        ("updated_at", "TEXT")
    ]:
        if col_name not in client_cols:
            cursor.execute(f'ALTER TABLE clients ADD COLUMN {col_name} {col_type};')

    cursor.execute("SELECT id, raison_sociale, code_client FROM clients;")
    for cid, r_soc, ccode in cursor.fetchall():
        if not ccode:
            new_code = f"CLI-{cid:04d}"
            t_etab = "Hôpital Public (CHU/EPH)" if ("chu" in r_soc.lower() or "eph" in r_soc.lower()) else "Clinique Privée"
            cursor.execute(
                "UPDATE clients SET code_client = ?, type_etablissement = ?, updated_at = ? WHERE id = ?;",
                (new_code, t_etab, datetime.now().isoformat(), cid)
            )

    # 2. users
    user_cols = get_columns("users")
    for col_name, col_type in [
        ("pin_hash", "TEXT"),
        ("pin_salt", "TEXT"),
        ("login_attempts", "INTEGER DEFAULT 0"),
        ("locked_until", "TEXT"),
        ("historique_connexions", "TEXT")
    ]:
        if col_name not in user_cols:
            cursor.execute(f'ALTER TABLE users ADD COLUMN {col_name} {col_type};')

    cursor.execute("SELECT id, username, role, pin_code, pin_hash, pin_salt FROM users;")
    for uid, uname, urole, upin, uphash, upsalt in cursor.fetchall():
        updates, params = [], []
        if upin and not uphash:
            p_hash, p_salt = hash_pin(upin)
            updates.extend(["pin_hash = ?", "pin_salt = ?", "pin_code = NULL"])
            params.extend([p_hash, p_salt])

        mapped_role = urole
        if urole == "admin" and uname == "admin":
            mapped_role = "admin_principal"
        elif urole == "technicien":
            mapped_role = "technicien_sav"
        elif urole == "commercial":
            mapped_role = "commercial_adv"
        elif urole == "qualite":
            mapped_role = "responsable_qualite"

        if mapped_role != urole:
            updates.append("role = ?")
            params.append(mapped_role)

        perms = ROLES_PERMISSIONS.get(mapped_role, ["read"])
        updates.append("permissions = ?")
        params.append(json.dumps(perms))

        if updates:
            params.append(uid)
            cursor.execute(f"UPDATE users SET {', '.join(updates)} WHERE id = ?;", tuple(params))

    # 3. equipements
    eq_cols = get_columns("equipements")
    for col_name, col_type in [
        ("client_id", "INTEGER"),
        ("marque", "TEXT DEFAULT 'FUJIFILM'"),
        ("date_mise_en_service", "TEXT"),
        ("date_debut_garantie", "TEXT"),
        ("date_fin_garantie", "TEXT"),
        ("technicien_responsable", "TEXT"),
        ("statut", "TEXT DEFAULT 'EN_SERVICE'"),
        ("notes_techniques", "TEXT"),
        ("photos_json", "TEXT"),
        ("updated_at", "TEXT")
    ]:
        if col_name not in eq_cols:
            cursor.execute(f'ALTER TABLE equipements ADD COLUMN {col_name} {col_type};')

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_equipements_sn ON equipements(numero_serie);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_equipements_client ON equipements(client_nom);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_equipements_statut ON equipements(statut);")

    # 4. Rétro-synchronisation du parc équipements depuis garanties_revisions
    cursor.execute("""
    SELECT client_nom, wilaya, materiel, numero_serie, date_installation, technicien
    FROM garanties_revisions
    WHERE numero_serie IS NOT NULL AND numero_serie != ''
    GROUP BY numero_serie;
    """)
    synced_count = 0
    for client_nom, wilaya, materiel, sn, d_inst, tech in cursor.fetchall():
        cursor.execute(
            "SELECT id FROM clients WHERE raison_sociale LIKE ? OR ? LIKE ('%' || raison_sociale || '%');",
            (f"%{client_nom.split('-')[0].strip()}%", client_nom)
        )
        c_row = cursor.fetchone()
        cid = c_row[0] if c_row else None
        d_debut = d_inst
        try:
            d_obj = datetime.strptime(d_inst[:10], "%Y-%m-%d").date()
            d_fin = str(d_obj.replace(year=d_obj.year + 2))
        except Exception:
            d_fin = ""

        now_iso = datetime.now().isoformat()
        cursor.execute("SELECT id FROM equipements WHERE numero_serie = ?;", (sn,))
        existing_eq = cursor.fetchone()
        if existing_eq:
            cursor.execute("""
            UPDATE equipements SET
                client_nom = ?, client_id = coalesce(?, client_id), modele = ?,
                date_installation = coalesce(date_installation, ?),
                date_mise_en_service = coalesce(date_mise_en_service, ?),
                date_debut_garantie = coalesce(date_debut_garantie, ?),
                date_fin_garantie = coalesce(date_fin_garantie, ?),
                technicien_responsable = coalesce(technicien_responsable, ?),
                statut = coalesce(statut, 'SOUS_GARANTIE'),
                marque = 'FUJIFILM', updated_at = ?
            WHERE id = ?;
            """, (client_nom, cid, materiel, d_inst, d_inst, d_debut, d_fin, tech, now_iso, existing_eq[0]))
        else:
            cursor.execute("""
            INSERT INTO equipements (
                client_nom, client_id, type_equipement, modele, numero_serie,
                date_installation, date_mise_en_service, date_debut_garantie, date_fin_garantie,
                technicien_responsable, statut, marque, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'SOUS_GARANTIE', 'FUJIFILM', ?, ?);
            """, (client_nom, cid, "Système Endoscopie Vidéo", materiel, sn, d_inst, d_inst, d_debut, d_fin, tech, now_iso, now_iso))
        synced_count += 1

    # 5. Initialisation non destructive de app_settings si vide
    cursor.execute("SELECT value_json FROM app_settings WHERE key = 'global';")
    if not cursor.fetchone():
        official_settings = {
            "company": {
                "name": "S.A.R.L ELECTRON MEDICAL ALGERIE",
                "subtitle": "Importation - Vente - Service Après-Vente de Matériel Médical",
                "titlePlatform": "PLATEFORME TECHNICO-COMMERCIAL & SAV FUJIFILM",
                "address": "Villa N°21 Coopérative Immobilière El Baraka (Ex Takharbouchet) Section 01 Lot N°435 Commune De Birkhadem ALGER-ALGERIE",
                "phone": "028 17 94 84 / 06-61.71.51.51",
                "phoneCommercial": "028 17 97 97 / 06-61.71.51.51 / 028 17 92 94",
                "phoneSav": "028 17 94 84 / 06-61.71.51.51",
                "email": "electron.technologie@gmail.com",
                "website": "www.electron-medical-dz.com",
                "distributorOf": "Distributeur Officiel Fujifilm Medical Systems en Algérie",
                "logoEM": "assets/electron-medical-logo.png",
                "logoFuji": "assets/electron-medical-logo.png"
            },
            "technicians": {
                "inspectionTech": ["Mustapha B.", "Karim T.", "Amine K."],
                "repairTech1": ["Ahmed S.", "Yacine M.", "Sofiane R."],
                "qualityTech": ["Dr. Benali", "Ing. Khelifi", "M. Mansouri"]
            },
            "warranty_duration_months": 24,
            "revision_interval_months": 6,
            "reminder_days_before": 10
        }
        now_iso = datetime.now().isoformat()
        cursor.execute(
            "INSERT INTO app_settings (key, value_json, updated_at) VALUES ('global', ?, ?);",
            (json.dumps(official_settings, ensure_ascii=False), now_iso)
        )

    cursor.execute("""
    INSERT INTO audit_log (timestamp, action, document_id, details)
    VALUES (?, 'MIGRATION_V2_PROD', 'DATABASE', ?);
    """, (datetime.now().isoformat(), f'Migration schéma V2 appliquée ({synced_count} équipements synchronisés)'))

    conn.commit()
    conn.close()
    return synced_count


if __name__ == "__main__":
    default_db = os.path.join(os.path.dirname(os.path.abspath(__file__)), "technico_commercial.db")
    count = migrate_database(default_db)
    print(f"[OK] Migration V2 terminée sur {default_db} ({count} équipements synchronisés).")
