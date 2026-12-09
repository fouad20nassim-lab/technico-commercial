#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ELECTRON MEDICAL ALGÉRIE — S.A.R.L
PROCÉDURE SÉCURISÉE DE RÉCUPÉRATION DU COMPTE ADMINISTRATEUR PRINCIPAL
Usage : python RECUPERER_ACCES_ADMIN.py
"""

import os
import sys
import sqlite3
import hashlib
import secrets
import json
import getpass
from datetime import datetime

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_FILE = os.path.join(BASE_DIR, "technico_commercial.db")

print("==================================================================")
print("=== S.A.R.L ELECTRON MEDICAL ALGÉRIE — RÉCUPÉRATION ADMIN ===")
print("==================================================================")
print(f"Base de données active : {DB_FILE}\n")

if not os.path.exists(DB_FILE):
    print("ERREUR : Base de données introuvable !")
    sys.exit(1)


def hash_secret(value, salt=None):
    if not salt:
        salt = secrets.token_hex(16)
    val_hash = hashlib.pbkdf2_hmac('sha256', str(value).strip().encode('utf-8'), salt.encode('utf-8'), 100000).hex()
    return val_hash, salt


conn = sqlite3.connect(DB_FILE)
conn.execute("PRAGMA foreign_keys = ON;")
cursor = conn.cursor()

cursor.execute("SELECT id, username, nom_complet, role, statut, login_attempts, locked_until FROM users;")
users = cursor.fetchall()

print(f"Utilisateurs détectés ({len(users)}) :")
for u in users:
    lock_info = f" [VERROUILLÉ jusqu'à {u[6]}]" if u[6] else ""
    print(f"  - ID #{u[0]} : {u[1]:<15} | {u[2]:<30} | Rôle: {u[3]:<20} | Statut: {u[4]}{lock_info}")

print("\n--- RÉINITIALISATION DU COMPTE ADMINISTRATEUR PRINCIPAL ---")
target_user = "admin"

if len(sys.argv) >= 3:
    new_pwd = sys.argv[1]
    new_pin = sys.argv[2]
elif sys.stdin.isatty():
    new_pwd = getpass.getpass("Nouveau mot de passe Admin (laisser vide pour générer aléatoirement) : ").strip()
    if not new_pwd:
        new_pwd = secrets.token_urlsafe(12)
        print(f"  -> Mot de passe généré : {new_pwd}")
    new_pin = getpass.getpass("Nouveau code PIN (4-8 chiffres, laisser vide pour générer aléatoirement) : ").strip()
    if not new_pin:
        new_pin = f"{secrets.randbelow(9000) + 1000}"
        print(f"  -> Code PIN généré : {new_pin}")
else:
    new_pwd = secrets.token_urlsafe(12)
    new_pin = f"{secrets.randbelow(9000) + 1000}"
    print("Attribution d'identifiants aléatoires uniques pour 'admin' :")
    print(f"  -> Nouveau Mot de Passe : {new_pwd}")
    print(f"  -> Nouveau Code PIN     : {new_pin}")

pwd_hash, pwd_salt = hash_secret(new_pwd)
pin_hash, pin_salt = hash_secret(new_pin)
now_iso = datetime.now().isoformat()

cursor.execute("SELECT id FROM users WHERE username = ?;", (target_user,))
row = cursor.fetchone()

admin_perms = json.dumps(["all", "read", "create", "update", "delete", "export", "print", "validate", "admin", "settings", "sqlite", "users"])

if row:
    cursor.execute("""
    UPDATE users SET
        password_hash = ?,
        salt = ?,
        pin_hash = ?,
        pin_salt = ?,
        pin_code = NULL,
        statut = 'actif',
        role = 'admin_principal',
        permissions = ?,
        login_attempts = 0,
        locked_until = NULL,
        updated_at = ?
    WHERE username = ?;
    """, (pwd_hash, pwd_salt, pin_hash, pin_salt, admin_perms, now_iso, target_user))
    action_type = "REINITIALISATION_ADMIN_CONSOLE"
    print(f"\n[OK] Le compte '{target_user}' a été réinitialisé et déverrouillé avec succès !")
else:
    cursor.execute("""
    INSERT INTO users (
        username, password_hash, salt, nom_complet, role, email,
        pin_hash, pin_salt, pin_code, statut, permissions, login_attempts, locked_until, created_at, updated_at
    ) VALUES (?, ?, ?, 'Administrateur Principal', 'admin_principal', 'admin@electron-medical.dz',
              ?, ?, NULL, 'actif', ?, 0, NULL, ?, ?);
    """, (target_user, pwd_hash, pwd_salt, pin_hash, pin_salt, admin_perms, now_iso, now_iso))
    action_type = "CREATION_ADMIN_CONSOLE"
    print(f"\n[OK] Compte '{target_user}' créé avec succès !")

cursor.execute("""
INSERT INTO audit_log (timestamp, action, document_id, details)
VALUES (?, ?, 'USER-ADMIN', 'Récupération de sécurité du compte Administrateur Principal depuis la console');
""", (now_iso, action_type))

conn.commit()
conn.close()

print(f"\nAudit enregistré avec succès à {now_iso}.")
print("Conservez ces identifiants dans un gestionnaire de mots de passe sécurisé.")
