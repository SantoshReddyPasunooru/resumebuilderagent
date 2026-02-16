import base64
import hashlib
import hmac
import os
import struct

import pyodbc
from azure.identity import DefaultAzureCredential, InteractiveBrowserCredential


def _connection_string():
    raw = os.getenv("AZURE_SQL_CONNECTION_STRING", "").strip()
    if raw:
        return raw

    server = os.getenv("AZURE_SQL_SERVER", "resumebuilder.database.windows.net").strip()
    database = os.getenv("AZURE_SQL_DATABASE", "resumebuilder").strip()
    return (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER=tcp:{server},1433;"
        f"DATABASE={database};"
        "Encrypt=yes;"
        "TrustServerCertificate=no;"
        "Connection Timeout=30;"
    )


def _get_sql_access_token():
    scope = "https://database.windows.net/.default"
    try:
        cred = DefaultAzureCredential(exclude_interactive_browser_credential=True)
        return cred.get_token(scope).token
    except Exception:
        cred = InteractiveBrowserCredential()
        return cred.get_token(scope).token


def get_conn():
    token = _get_sql_access_token().encode("utf-16-le")
    token_struct = struct.pack("=i", len(token)) + token
    # 1256 = SQL_COPT_SS_ACCESS_TOKEN
    return pyodbc.connect(_connection_string(), attrs_before={1256: token_struct})


def init_users_table():
    sql = """
    IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='app_users' AND xtype='U')
    BEGIN
        CREATE TABLE app_users (
            id INT IDENTITY(1,1) PRIMARY KEY,
            email NVARCHAR(255) NOT NULL UNIQUE,
            password_hash NVARCHAR(512) NOT NULL,
            first_name NVARCHAR(100) NULL,
            middle_name NVARCHAR(100) NULL,
            last_name NVARCHAR(100) NULL,
            phone NVARCHAR(50) NULL,
            gender NVARCHAR(30) NULL,
            created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
        );
    END
    """
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(sql)
        conn.commit()


def _hash_password(password: str) -> str:
    iterations = 120_000
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    s_salt = base64.b64encode(salt).decode("ascii")
    s_digest = base64.b64encode(digest).decode("ascii")
    return f"pbkdf2_sha256${iterations}${s_salt}${s_digest}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        algo, iter_s, salt_b64, digest_b64 = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_s)
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(digest_b64.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def create_user(email, password, first_name, middle_name, last_name, phone, gender):
    email = (email or "").strip().lower()
    hashed = _hash_password(password)
    sql = """
    INSERT INTO app_users (email, password_hash, first_name, middle_name, last_name, phone, gender)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    """
    try:
        with get_conn() as conn:
            cur = conn.cursor()
            cur.execute(
                sql,
                email,
                hashed,
                first_name or "",
                middle_name or "",
                last_name or "",
                phone or "",
                gender or "",
            )
            conn.commit()
            return True, ""
    except pyodbc.IntegrityError:
        return False, "Email already registered."


def authenticate_user(email, password):
    email = (email or "").strip().lower()
    sql = "SELECT password_hash FROM app_users WHERE email = ?"
    with get_conn() as conn:
        cur = conn.cursor()
        row = cur.execute(sql, email).fetchone()
    if not row:
        return False
    return _verify_password(password, row[0])
