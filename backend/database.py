import sqlite3
import datetime
import os
import json
import secrets
import hmac
import hashlib
import requests
from typing import Optional
from .config import DB_PATH, DEFAULT_AVATAR_URI, ADMIN_SECRET_KEY


def _get_upstash_creds():
    url = (os.environ.get("KV_REST_API_URL") or os.environ.get("UPSTASH_REDIS_REST_URL") or "").strip().rstrip("/")
    tok = (os.environ.get("KV_REST_API_TOKEN") or os.environ.get("UPSTASH_REDIS_REST_TOKEN") or "").strip()
    if url and tok:
        return url, tok
    for suffix_u, suffix_t in (
        ("_KV_REST_API_URL", "_KV_REST_API_TOKEN"),
        ("_UPSTASH_REDIS_REST_URL", "_UPSTASH_REDIS_REST_TOKEN"),
    ):
        for k, v in os.environ.items():
            if k.endswith(suffix_u) and v:
                prefix = k[:-len(suffix_u)]
                t_val = os.environ.get(prefix + suffix_t, "").strip()
                if t_val:
                    return v.strip().rstrip("/"), t_val
    return None, None


def _upstash_cmd(*args):
    url, tok = _get_upstash_creds()
    if not url:
        return None
    try:
        r = requests.post(url, headers={"Authorization": f"Bearer {tok}"}, json=list(args), timeout=2.5)
        if r.status_code == 200:
            return r.json().get("result")
    except Exception:
        pass
    return None


def _kv_push_lead(lead: dict):
    if not lead or not lead.get("vulgo"):
        return
    url, _ = _get_upstash_creds()
    if not url:
        return
    payload = {k: lead.get(k) for k in (
        "vulgo", "avatar", "role", "status", "created_at", "last_login",
        "last_activity", "current_action", "current_tab", "ip_address",
        "total_queries", "preferred_theme", "bio", "permission_status", "access_code"
    )}
    _upstash_cmd("HSET", "nexus:leads", lead["vulgo"].strip().lower(), json.dumps(payload, ensure_ascii=False))


def _kv_delete_lead(vulgo: str):
    if not vulgo:
        return
    url, _ = _get_upstash_creds()
    if not url:
        return
    _upstash_cmd("HDEL", "nexus:leads", vulgo.strip().lower())


def _kv_upsert_into_sqlite(data: dict):
    if not data or not data.get("vulgo"):
        return
    conn = get_connection()
    cursor = conn.cursor()
    v = data["vulgo"].strip()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    cursor.execute("SELECT id, permission_status, access_code FROM leads WHERE vulgo = ? COLLATE NOCASE", (v,))
    row = cursor.fetchone()
    if row:
        existing_perm = (row["permission_status"] if "permission_status" in row.keys() else "pending") or "pending"
        incoming_perm = data.get("permission_status")
        # Nunca rebaixa um lead já aprovado no banco local para 'pending' via pull antigo
        if existing_perm == "approved" and incoming_perm == "pending":
            final_perm = "approved"
        else:
            final_perm = incoming_perm or existing_perm

        existing_code = (row["access_code"] if "access_code" in row.keys() else "") or ""
        incoming_code = data.get("access_code")
        final_code = incoming_code if (incoming_code and final_perm != "rejected") else ("" if final_perm == "rejected" else existing_code)

        cursor.execute("""
            UPDATE leads
            SET avatar = CASE WHEN ? != '' THEN ? ELSE avatar END,
                role = COALESCE(?, role),
                status = COALESCE(?, status),
                last_login = COALESCE(?, last_login),
                last_activity = COALESCE(?, last_activity),
                ip_address = COALESCE(?, ip_address),
                permission_status = ?,
                access_code = ?
            WHERE id = ?
        """, (
            data.get("avatar") or "", data.get("avatar") or "",
            data.get("role"), data.get("status"), data.get("last_login"),
            data.get("last_activity"), data.get("ip_address"),
            final_perm, final_code, row["id"]
        ))
    else:
        cursor.execute("""
            INSERT INTO leads (vulgo, avatar, role, status, created_at, last_login, last_activity, current_action, current_tab, session_version, is_disconnected, ip_address, user_agent, total_queries, preferred_theme, bio, preferences_json, permission_status, access_code)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?, '', ?, ?, ?, '{}', ?, ?)
        """, (
            v, data.get("avatar") or DEFAULT_AVATAR_URI, data.get("role") or "lead",
            data.get("status") or "active", data.get("created_at") or now_str,
            data.get("last_login") or now_str, data.get("last_activity") or now_str,
            data.get("current_action") or "Conectado", data.get("current_tab") or "consultador",
            data.get("ip_address") or "127.0.0.1", int(data.get("total_queries") or 0),
            data.get("preferred_theme") or "dark", data.get("bio") or "",
            data.get("permission_status") or "pending", data.get("access_code") or ""
        ))
    conn.commit()
    conn.close()


def _kv_pull_lead(vulgo: str):
    if not vulgo:
        return
    raw = _upstash_cmd("HGET", "nexus:leads", vulgo.strip().lower())
    if raw:
        try:
            _kv_upsert_into_sqlite(json.loads(raw))
        except Exception:
            pass


def _kv_pull_all_leads():
    res = _upstash_cmd("HGETALL", "nexus:leads")
    if not isinstance(res, list):
        return
    for i in range(0, len(res) - 1, 2):
        try:
            _kv_upsert_into_sqlite(json.loads(res[i + 1]))
        except Exception:
            pass


def get_connection():
    db_dir = os.path.dirname(DB_PATH)
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")

    # Tabela de Leads / Usuários
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS leads (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vulgo TEXT UNIQUE NOT NULL,
        avatar TEXT NOT NULL,
        role TEXT DEFAULT 'lead',
        status TEXT DEFAULT 'active',
        created_at TEXT NOT NULL,
        last_login TEXT NOT NULL,
        ip_address TEXT,
        user_agent TEXT,
        total_queries INTEGER DEFAULT 0
    );
    """)

    # Tabela de Puxadas / Histórico de buscas e validações
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS puxadas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id INTEGER,
        vulgo TEXT NOT NULL,
        tipo TEXT NOT NULL,
        termo TEXT,
        uf TEXT,
        categoria TEXT,
        preco_min REAL,
        preco_max REAL,
        total_anuncios INTEGER,
        preco_medio REAL,
        ad_url TEXT,
        ad_title TEXT,
        ad_price REAL,
        risk_score INTEGER,
        ip_address TEXT,
        timestamp TEXT NOT NULL
    );
    """)

    # Tabela de IPs Bloqueados (Blindagem)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS blocked_ips (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ip TEXT UNIQUE NOT NULL,
        reason TEXT,
        blocked_at TEXT NOT NULL
    );
    """)

    # Tabela de Eventos de Segurança / Logs
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS system_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_type TEXT NOT NULL,
        detail TEXT,
        ip TEXT,
        timestamp TEXT NOT NULL
    );
    """)

    # Tabela de Pool de Chaves / Tokens de API (Auto-Rotação, Prioridade & Quota Fallover)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS api_tokens (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        token TEXT UNIQUE NOT NULL,
        service TEXT DEFAULT 'scraperapi',
        role TEXT DEFAULT 'primary',
        priority INTEGER DEFAULT 1,
        is_active INTEGER DEFAULT 1,
        status TEXT DEFAULT 'ready',
        requests_count INTEGER DEFAULT 0,
        errors_count INTEGER DEFAULT 0,
        remaining_credits INTEGER DEFAULT -1,
        total_credits INTEGER DEFAULT -1,
        last_checked_at TEXT,
        created_at TEXT NOT NULL,
        last_used_at TEXT,
        details TEXT DEFAULT ''
    );
    """)

    # Tabela de Configurações Globais do Sistema (Motor Primário e Secundário de Raspagem)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS system_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """)

    # Tabela de Notificações Inteligentes para o Admin Supremo (Cotas, Auto-Troca de Keys, Alertas)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS admin_notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        notif_type TEXT NOT NULL,
        severity TEXT DEFAULT 'warning',
        title TEXT NOT NULL,
        message TEXT NOT NULL,
        service TEXT DEFAULT '',
        token_id INTEGER,
        is_read INTEGER DEFAULT 0,
        created_at TEXT NOT NULL
    );
    """)

    # Tabela de Mensagens/Avisos em Tempo Real do Admin Supremo para os Leads
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS lead_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        target_vulgo TEXT DEFAULT '*',
        sender TEXT DEFAULT 'ADMIN SUPREMO',
        severity TEXT DEFAULT 'info',
        title TEXT NOT NULL,
        message TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """)

    # Migração automática de colunas para leads (Sincronização e Gerenciamento de Sessão)
    cursor.execute("PRAGMA table_info(leads)")
    lead_cols = [row["name"] for row in cursor.fetchall()]
    for col_name, col_def in [
        ("last_activity", "TEXT DEFAULT ''"),
        ("current_action", "TEXT DEFAULT 'Online no Terminal'"),
        ("current_tab", "TEXT DEFAULT 'consultador'"),
        ("session_version", "INTEGER DEFAULT 1"),
        ("is_disconnected", "INTEGER DEFAULT 0"),
        ("preferred_theme", "TEXT DEFAULT 'dark'"),
        ("bio", "TEXT DEFAULT ''"),
        ("preferences_json", "TEXT DEFAULT '{}'"),
        ("permission_status", "TEXT DEFAULT 'pending'"),
        ("access_code", "TEXT DEFAULT ''")
    ]:
        if col_name not in lead_cols:
            try:
                cursor.execute(f"ALTER TABLE leads ADD COLUMN {col_name} {col_def}")
            except Exception:
                pass

    # Migração automática de colunas caso api_tokens já existisse
    cursor.execute("PRAGMA table_info(api_tokens)")
    existing_cols = [row["name"] for row in cursor.fetchall()]
    if "remaining_credits" not in existing_cols:
        try:
            cursor.execute("ALTER TABLE api_tokens ADD COLUMN remaining_credits INTEGER DEFAULT -1")
            cursor.execute("ALTER TABLE api_tokens ADD COLUMN total_credits INTEGER DEFAULT -1")
            cursor.execute("ALTER TABLE api_tokens ADD COLUMN last_checked_at TEXT")
        except Exception:
            pass
    if "details" not in existing_cols:
        try:
            cursor.execute("ALTER TABLE api_tokens ADD COLUMN details TEXT DEFAULT ''")
        except Exception:
            pass
    if "role" not in existing_cols:
        try:
            cursor.execute("ALTER TABLE api_tokens ADD COLUMN role TEXT DEFAULT 'primary'")
        except Exception:
            pass
    if "priority" not in existing_cols:
        try:
            cursor.execute("ALTER TABLE api_tokens ADD COLUMN priority INTEGER DEFAULT 1")
        except Exception:
            pass
    if "low_quota_notified" not in existing_cols:
        try:
            cursor.execute("ALTER TABLE api_tokens ADD COLUMN low_quota_notified INTEGER DEFAULT 0")
        except Exception:
            pass

    # Configurações padrão: apenas se ausentes (não destrutivo)
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    default_settings = [
        ("primary_engine", "cloudscraper"),
        ("secondary_engine", "scraperapi"),
        ("geckoapi_target", "olx.com.br"),
        ("theme_mode", "dark"),
        ("low_quota_threshold", "150"),
        ("auto_rotate_keys", "1"),
        ("require_lead_approval", "1")
    ]
    for k, v in default_settings:
        cursor.execute(
            "INSERT OR IGNORE INTO system_settings (key, value, updated_at) VALUES (?, ?, ?)",
            (k, v, now_str)
        )

    # Não semear/re-ativar tokens hardcoded na inicialização.
    # Tokens devem ser gerenciados pelo Admin ou variáveis de ambiente.

    # Auto-correção de avatares corrompidos ou mockados na inicialização
    cursor.execute("""
        UPDATE leads 
        SET avatar = ? 
        WHERE avatar IS NULL 
           OR avatar = '' 
           OR avatar = 'avatar1' 
           OR length(avatar) < 60
           OR avatar LIKE '%test%'
           OR avatar LIKE '%<svg></svg>%'
    """, (DEFAULT_AVATAR_URI,))

    conn.commit()
    conn.close()

def derive_access_code(vulgo: str) -> str:
    """Deriva um código determinístico de 6 dígitos (HMAC-SHA256) válido em qualquer instância serverless."""
    v = (vulgo or "").strip().lower().encode("utf-8")
    k = (ADMIN_SECRET_KEY or "197826ng").encode("utf-8")
    digest = hmac.new(k, v, hashlib.sha256).digest()
    num = int.from_bytes(digest[:4], "big") % 900000 + 100000
    return str(num)

def generate_unique_access_code(cursor=None, vulgo: str = "") -> str:
    """Gera um código de acesso pessoal único de até 6 dígitos numéricos."""
    if vulgo and vulgo.strip():
        return derive_access_code(vulgo)
    for _ in range(20):
        code = str(secrets.randbelow(900000) + 100000)
        if cursor is not None:
            cursor.execute("SELECT id FROM leads WHERE access_code = ?", (code,))
            if not cursor.fetchone():
                return code
        else:
            return code
    return str(secrets.randbelow(900000) + 100000)

def get_or_create_lead(vulgo: str, avatar: str, ip: str = "127.0.0.1", user_agent: str = "", preferred_theme: str = "", bio: str = "", access_code: str = ""):
    vulgo = vulgo.strip()
    _kv_pull_lead(vulgo)
    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (vulgo,))
    row = cursor.fetchone()

    if row:
        # Reconhecimento inteligente: preserva avatar e preferências salvas se o novo for vazio ou padrão
        use_avatar = avatar if (avatar and avatar != DEFAULT_AVATAR_URI) else ""
        # Se veio com access_code válido já aprovado anteriormente (ex: reidratação serverless)
        cur_perm = row["permission_status"] if "permission_status" in row.keys() else "pending"
        cur_code = row["access_code"] if "access_code" in row.keys() else ""
        if access_code and not cur_code:
            cur_code = access_code.strip().upper()
            cur_perm = "approved"
        cursor.execute("""
            UPDATE leads 
            SET last_login = ?, last_activity = ?, ip_address = ?, user_agent = ?,
                is_disconnected = 0, current_action = 'Conectado ao Terminal',
                avatar = CASE WHEN ? != '' THEN ? ELSE avatar END,
                preferred_theme = CASE WHEN ? != '' THEN ? ELSE COALESCE(preferred_theme, 'dark') END,
                bio = CASE WHEN ? != '' THEN ? ELSE COALESCE(bio, '') END,
                permission_status = ?,
                access_code = ?
            WHERE id = ?
        """, (now_str, now_str, ip, user_agent, use_avatar, use_avatar, preferred_theme, preferred_theme, bio, bio, cur_perm, cur_code, row["id"]))
        conn.commit()
        cursor.execute("SELECT * FROM leads WHERE id = ?", (row["id"],))
        lead = dict(cursor.fetchone())
        lead["recognized"] = True
    else:
        cursor.execute("SELECT value FROM system_settings WHERE key = 'require_lead_approval'")
        req_row = cursor.fetchone()
        require_approval = (req_row["value"] == "1") if req_row else True

        if access_code and access_code.strip() and len(access_code.strip()) <= 6:
            init_perm = "approved"
            init_code = access_code.strip().upper()
        elif not require_approval:
            init_perm = "approved"
            init_code = generate_unique_access_code(cursor)
        else:
            init_perm = "pending"
            init_code = ""

        cursor.execute("""
            INSERT INTO leads (vulgo, avatar, role, status, created_at, last_login, last_activity, current_action, current_tab, session_version, is_disconnected, ip_address, user_agent, total_queries, preferred_theme, bio, preferences_json, permission_status, access_code)
            VALUES (?, ?, 'lead', 'active', ?, ?, ?, 'Conectado ao Terminal', 'consultador', 1, 0, ?, ?, 0, ?, ?, '{}', ?, ?)
        """, (vulgo, avatar or DEFAULT_AVATAR_URI, now_str, now_str, now_str, ip, user_agent, preferred_theme or "dark", bio or "", init_perm, init_code))

        conn.commit()
        cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (vulgo,))
        lead = dict(cursor.fetchone())
        lead["recognized"] = False

    conn.close()
    _kv_push_lead(lead)
    return lead

def update_lead_profile(old_vulgo: str, new_vulgo: str, avatar: str = "", ip: str = "127.0.0.1", user_agent: str = "", preferred_theme: str = "", bio: Optional[str] = None, preferences_json: Optional[str] = None):
    """Atualiza o perfil do lead (vulgo, avatar, tema e bio) garantindo unicidade e preservando histórico."""
    conn = get_connection()
    cursor = conn.cursor()
    old_vulgo = (old_vulgo or "").strip()
    new_vulgo = (new_vulgo or old_vulgo).strip()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    row = None
    if old_vulgo:
        cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (old_vulgo,))
        row = cursor.fetchone()

    if not row and new_vulgo:
        cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (new_vulgo,))
        row = cursor.fetchone()

    if row:
        lead_id = row["id"]
        # Se alterou o vulgo, valida se o novo vulgo já pertence a outro usuário
        if new_vulgo.lower() != row["vulgo"].lower():
            cursor.execute("SELECT id FROM leads WHERE vulgo = ? COLLATE NOCASE AND id != ?", (new_vulgo, lead_id))
            if cursor.fetchone():
                conn.close()
                raise ValueError("Este vulgo já está em uso por outro operador.")

        bio_val = bio if bio is not None else (row["bio"] if "bio" in row.keys() else "")
        prefs_val = preferences_json if preferences_json is not None else (row["preferences_json"] if "preferences_json" in row.keys() else "{}")
        theme_val = preferred_theme or (row["preferred_theme"] if "preferred_theme" in row.keys() else "dark") or "dark"

        cursor.execute("""
            UPDATE leads 
            SET vulgo = ?,
                avatar = CASE WHEN ? != '' THEN ? ELSE avatar END,
                preferred_theme = ?,
                bio = ?,
                preferences_json = ?,
                last_login = ?,
                last_activity = ?,
                current_action = 'Perfil Atualizado',
                ip_address = ?,
                user_agent = ?
            WHERE id = ?
        """, (new_vulgo, avatar, avatar, theme_val, bio_val, prefs_val, now_str, now_str, ip, user_agent, lead_id))

        # Atualiza puxadas do vulgo antigo para o novo
        cursor.execute("UPDATE puxadas SET vulgo = ? WHERE vulgo = ? COLLATE NOCASE", (new_vulgo, row["vulgo"]))
        conn.commit()

        cursor.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
        updated = dict(cursor.fetchone())
        updated["recognized"] = True
        old_row_vulgo = row["vulgo"]
        conn.close()
        if old_row_vulgo and old_row_vulgo.lower() != new_vulgo.lower():
            _kv_delete_lead(old_row_vulgo)
        _kv_push_lead(updated)
        return updated
    else:
        conn.close()
        return get_or_create_lead(new_vulgo, avatar, ip, user_agent, preferred_theme=preferred_theme or "dark", bio=bio or "")

def update_lead_preferences(vulgo: str, preferred_theme: Optional[str] = None, bio: Optional[str] = None, preferences_json: Optional[str] = None):
    """Sincroniza preferências pessoais do lead (tema, bio, filtros favoritos) em tempo real."""
    if not vulgo:
        return None
    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (vulgo.strip(),))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return None

    fields = ["last_activity = ?"]
    params = [now_str]
    if preferred_theme:
        fields.append("preferred_theme = ?")
        params.append(preferred_theme.strip())
    if bio is not None:
        fields.append("bio = ?")
        params.append(bio.strip()[:160])
    if preferences_json is not None:
        fields.append("preferences_json = ?")
        params.append(preferences_json)

    params.append(row["id"])
    cursor.execute(f"UPDATE leads SET {', '.join(fields)} WHERE id = ?", params)
    conn.commit()
    cursor.execute("SELECT * FROM leads WHERE id = ?", (row["id"],))
    lead = dict(cursor.fetchone())
    conn.close()
    _kv_push_lead(lead)
    return lead

def get_lead_by_vulgo(vulgo: str):
    _kv_pull_lead(vulgo)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (vulgo.strip(),))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def _parse_br_dt(dt_str: str) -> Optional[datetime.datetime]:
    if not dt_str:
        return None
    try:
        return datetime.datetime.strptime(dt_str, "%d/%m/%Y %H:%M:%S")
    except Exception:
        return None

def list_leads():
    _kv_pull_all_leads()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM leads ORDER BY id DESC")
    raw_leads = [dict(r) for r in cursor.fetchall()]
    conn.close()

    now = datetime.datetime.now()
    leads = []
    for l in raw_leads:
        is_online = False
        presence = "offline"
        seconds_ago = None
        if l.get("status") == "active" and not l.get("is_disconnected"):
            last_seen_str = l.get("last_activity") or l.get("last_login") or l.get("created_at") or ""
            dt = _parse_br_dt(last_seen_str)
            if dt:
                diff_seconds = (now - dt).total_seconds()
                seconds_ago = max(0, int(diff_seconds))
                if 0 <= diff_seconds <= 120:
                    is_online = True
                    presence = "online"
                elif 120 < diff_seconds <= 600:
                    is_online = True
                    presence = "idle"
        elif l.get("status") == "blocked":
            presence = "blocked"
        l["is_online"] = is_online
        l["presence"] = presence
        l["seconds_ago"] = seconds_ago
        leads.append(l)

    return leads

def touch_lead_activity(vulgo: str, ip: str = "", user_agent: str = "", action: str = "", tab: str = "") -> Optional[dict]:
    if not vulgo:
        return None
    _kv_pull_lead(vulgo)
    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (vulgo.strip(),))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return None
    updates = ["last_activity = ?", "last_login = ?"]
    params = [now_str, now_str]
    if ip:
        updates.append("ip_address = ?")
        params.append(ip)
    if user_agent:
        updates.append("user_agent = ?")
        params.append(user_agent)
    if action:
        updates.append("current_action = ?")
        params.append(action[:120])
    if tab:
        updates.append("current_tab = ?")
        params.append(tab[:40])
    params.append(row["id"])
    cursor.execute(f"UPDATE leads SET {', '.join(updates)} WHERE id = ?", params)
    conn.commit()
    cursor.execute("SELECT * FROM leads WHERE id = ?", (row["id"],))
    updated = dict(cursor.fetchone())
    conn.close()
    _kv_push_lead(updated)
    return updated

def disconnect_lead(lead_id: int) -> Optional[dict]:
    """Força desconexão remota do usuário logado incrementando session_version."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return None
    cursor.execute("""
        UPDATE leads
        SET session_version = COALESCE(session_version, 1) + 1,
            is_disconnected = 1,
            last_activity = '',
            current_action = 'Desconectado pelo Admin Supremo'
        WHERE id = ?
    """, (lead_id,))
    conn.commit()
    cursor.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
    updated = dict(cursor.fetchone())
    conn.close()
    _kv_push_lead(updated)
    return updated

def update_lead_role(lead_id: int, role: str) -> Optional[dict]:
    raw_role = (role or "").strip().lower()
    role_aliases = {
        "lead": "lead",
        "vip": "vip",
        "moderator": "moderator",
        "moderador": "moderator",
        "supreme_admin": "supreme_admin",
        "admin_supremo": "supreme_admin",
    }
    safe_role = role_aliases.get(raw_role)
    if not safe_role:
        raise ValueError("Função inválida.")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return None
    if safe_role == "supreme_admin":
        code = (row["access_code"] if "access_code" in row.keys() else "") or generate_unique_access_code(cursor, vulgo=row["vulgo"])
        cursor.execute(
            "UPDATE leads SET role = ?, permission_status = 'approved', access_code = ?, status = 'active' WHERE id = ?",
            (safe_role, code, lead_id)
        )
    else:
        cursor.execute("UPDATE leads SET role = ? WHERE id = ?", (safe_role, lead_id))
    conn.commit()
    cursor.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
    updated = dict(cursor.fetchone())
    conn.close()
    _kv_push_lead(updated)
    return updated

def toggle_lead_block(lead_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return None
    new_status = "blocked" if row["status"] == "active" else "active"
    cursor.execute("UPDATE leads SET status = ? WHERE id = ?", (new_status, lead_id))
    conn.commit()
    cursor.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
    updated = dict(cursor.fetchone())
    conn.close()
    _kv_push_lead(updated)
    return new_status

def delete_lead(lead_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT vulgo FROM leads WHERE id = ?", (lead_id,))
    row = cursor.fetchone()
    v = row["vulgo"] if row else ""
    cursor.execute("DELETE FROM leads WHERE id = ?", (lead_id,))
    conn.commit()
    conn.close()
    if v:
        _kv_delete_lead(v)
    return True

def promote_lead_to_supreme_admin(vulgo: str) -> bool:
    """Consolida e define este lead como o Admin Supremo do sistema, com acesso aprovado."""
    if not vulgo:
        return False
    conn = get_connection()
    cursor = conn.cursor()
    v_clean = vulgo.strip()
    cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (v_clean,))
    row = cursor.fetchone()
    if not row:
        now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        code = generate_unique_access_code(cursor)
        cursor.execute("""
            INSERT INTO leads (vulgo, avatar, role, status, created_at, last_login, last_activity, current_action, current_tab, session_version, is_disconnected, ip_address, user_agent, total_queries, preferred_theme, bio, preferences_json, permission_status, access_code)
            VALUES (?, ?, 'supreme_admin', 'active', ?, ?, ?, 'Admin Supremo Conectado', 'admin', 1, 0, '127.0.0.1', '', 0, 'dark', '', '{}', 'approved', ?)
        """, (v_clean, DEFAULT_AVATAR_URI, now_str, now_str, now_str, code))
    else:
        existing_code = (row["access_code"] if "access_code" in row.keys() else "") or generate_unique_access_code(cursor)
        cursor.execute("""
            UPDATE leads
            SET role = 'supreme_admin', permission_status = 'approved', access_code = ?, status = 'active'
            WHERE vulgo = ? COLLATE NOCASE
        """, (existing_code, v_clean))

    # Evita perfil duplicado fantasma 'ADMIN_SUPREMO' quando o Admin Supremo usa seu vulgo real
    if v_clean.upper() != "ADMIN_SUPREMO":
        cursor.execute("DELETE FROM leads WHERE vulgo = 'ADMIN_SUPREMO' COLLATE NOCASE")
    conn.commit()
    cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (v_clean,))
    promoted_row = cursor.fetchone()
    conn.close()
    if v_clean.upper() != "ADMIN_SUPREMO":
        _kv_delete_lead("ADMIN_SUPREMO")
    if promoted_row:
        _kv_push_lead(dict(promoted_row))
    return True

def is_lead_blocked(vulgo: str) -> bool:
    if not vulgo:
        return False
    _kv_pull_lead(vulgo)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT status FROM leads WHERE vulgo = ? COLLATE NOCASE", (vulgo.strip(),))
    row = cursor.fetchone()
    conn.close()
    if row and row["status"] == "blocked":
        return True
    return False

def increment_lead_queries(vulgo: str):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE leads SET total_queries = total_queries + 1 WHERE vulgo = ? COLLATE NOCASE", (vulgo,))
    conn.commit()
    conn.close()

def log_puxada(lead_id: int, vulgo: str, tipo: str, termo: str = "", uf: str = "", categoria: str = "",
                preco_min: float = 0.0, preco_max: float = 0.0, total_anuncios: int = 0,
                preco_medio: float = 0.0, ad_url: str = "", ad_title: str = "",
                ad_price: float = 0.0, risk_score: int = 0, ip_address: str = ""):
    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    cursor.execute("""
    INSERT INTO puxadas (
        lead_id, vulgo, tipo, termo, uf, categoria, preco_min, preco_max,
        total_anuncios, preco_medio, ad_url, ad_title, ad_price, risk_score,
        ip_address, timestamp
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        lead_id, vulgo, tipo, termo, uf, categoria, preco_min, preco_max,
        total_anuncios, preco_medio, ad_url, ad_title, ad_price, risk_score,
        ip_address, now_str
    ))
    conn.commit()

    updated_lead = None
    if vulgo:
        cursor.execute("UPDATE leads SET total_queries = total_queries + 1 WHERE vulgo = ? COLLATE NOCASE", (vulgo,))
        conn.commit()
        cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (vulgo,))
        row = cursor.fetchone()
        if row:
            updated_lead = dict(row)

    conn.close()
    if updated_lead:
        _kv_push_lead(updated_lead)

def list_puxadas(limit: int = 150, vulgo: str = None):
    conn = get_connection()
    cursor = conn.cursor()
    if vulgo:
        cursor.execute("SELECT * FROM puxadas WHERE vulgo = ? COLLATE NOCASE ORDER BY id DESC LIMIT ?", (vulgo, limit))
    else:
        cursor.execute("SELECT * FROM puxadas ORDER BY id DESC LIMIT ?", (limit,))
    puxadas = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return puxadas

def delete_puxada(puxada_id: int):
    """Exclui uma consulta específica do histórico de puxadas."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT vulgo FROM puxadas WHERE id = ?", (puxada_id,))
    p_row = cursor.fetchone()
    v_clean = (p_row["vulgo"] if p_row else "") or ""
    cursor.execute("DELETE FROM puxadas WHERE id = ?", (puxada_id,))
    conn.commit()
    promoted_row = None
    if v_clean:
        cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (v_clean,))
        promoted_row = cursor.fetchone()
    conn.close()
    if promoted_row:
        _kv_push_lead(dict(promoted_row))
    return True

def clear_all_puxadas():
    """Limpa todo o histórico de consultas/puxadas mantendo os cadastros de leads."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM puxadas")
    cursor.execute("UPDATE leads SET total_queries = 0")
    conn.commit()
    conn.close()
    return True


def get_lead_personal_stats(vulgo: str) -> dict:
    """Calcula métricas reais e sincronizadas da conta própria do usuário a partir do banco."""
    v_clean = (vulgo or "").strip()
    if not v_clean:
        return {}
    _kv_pull_lead(v_clean)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (v_clean,))
    lead_row = cursor.fetchone()
    lead = dict(lead_row) if lead_row else {}

    cursor.execute(
        "SELECT tipo, termo, uf, categoria, preco_medio, ad_title, ad_url, timestamp FROM puxadas WHERE vulgo = ? COLLATE NOCASE ORDER BY id DESC",
        (v_clean,)
    )
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()

    now = datetime.datetime.now()
    today_date = now.date()
    week_cutoff = now - datetime.timedelta(days=7)
    month_cutoff = now - datetime.timedelta(days=30)

    searches_today = 0
    searches_week = 0
    searches_month = 0
    cat_counts = {}
    uf_counts = {}

    for r in rows:
        dt = _parse_br_dt(r.get("timestamp") or "")
        if dt:
            if dt.date() == today_date:
                searches_today += 1
            if dt >= week_cutoff:
                searches_week += 1
            if dt >= month_cutoff:
                searches_month += 1
        cat = (r.get("categoria") or "").strip()
        if cat and cat != "todas":
            cat_counts[cat] = cat_counts.get(cat, 0) + 1
        uf = (r.get("uf") or "").strip().upper()
        if uf and uf != "BR":
            uf_counts[uf] = uf_counts.get(uf, 0) + 1

    favorite_category = max(cat_counts.items(), key=lambda x: x[1])[0] if cat_counts else ""
    if not favorite_category and rows:
        all_cats = [((r.get("categoria") or "").strip()) for r in rows if (r.get("categoria") or "").strip()]
        if all_cats:
            favorite_category = max(set(all_cats), key=all_cats.count)

    favorite_uf = max(uf_counts.items(), key=lambda x: x[1])[0] if uf_counts else ""

    recent_row = rows[0] if rows else None
    recent_search = None
    if recent_row:
        label = (recent_row.get("termo") or recent_row.get("ad_title") or recent_row.get("ad_url") or "").strip()
        recent_search = {
            "label": label or "Consulta sem termo",
            "tipo": recent_row.get("tipo") or "busca",
            "uf": recent_row.get("uf") or "BR",
            "categoria": recent_row.get("categoria") or "todas",
            "timestamp": recent_row.get("timestamp") or "",
        }

    return {
        "vulgo": lead.get("vulgo") or v_clean,
        "role": lead.get("role") or "lead",
        "permission_status": lead.get("permission_status") or "pending",
        "created_at": lead.get("created_at") or "",
        "last_access": lead.get("last_activity") or lead.get("last_login") or lead.get("created_at") or "",
        "preferred_theme": lead.get("preferred_theme") or "dark",
        "searches_today": searches_today,
        "searches_week": searches_week,
        "searches_month": searches_month,
        "total_queries": len(rows),
        "favorite_category": favorite_category,
        "favorite_uf": favorite_uf,
        "recent_search": recent_search,
    }

def get_filter_stats():
    conn = get_connection()
    cursor = conn.cursor()

    # Top Estados Reais
    cursor.execute("""
        SELECT uf, COUNT(*) as count 
        FROM puxadas 
        WHERE uf IS NOT NULL AND TRIM(uf) != ''
        GROUP BY uf 
        ORDER BY count DESC 
        LIMIT 8
    """)
    top_ufs = [dict(r) for r in cursor.fetchall()]

    # Top Categorias Reais
    cursor.execute("""
        SELECT categoria, COUNT(*) as count 
        FROM puxadas 
        WHERE categoria IS NOT NULL AND TRIM(categoria) != ''
        GROUP BY categoria 
        ORDER BY count DESC 
        LIMIT 8
    """)
    top_categories = [dict(r) for r in cursor.fetchall()]

    # Top Termos Pesquisados
    cursor.execute("""
        SELECT termo, COUNT(*) as count 
        FROM puxadas 
        WHERE termo IS NOT NULL AND termo != '' 
        GROUP BY termo 
        ORDER BY count DESC 
        LIMIT 10
    """)
    top_terms = [dict(r) for r in cursor.fetchall()]

    # Totais gerais
    cursor.execute("SELECT COUNT(*) as total_searches, AVG(preco_medio) as global_avg_price FROM puxadas WHERE tipo = 'busca'")
    gen_stats = dict(cursor.fetchone() or {"total_searches": 0, "global_avg_price": 0})

    cursor.execute("SELECT COUNT(*) as total_validations, AVG(risk_score) as avg_risk FROM puxadas WHERE tipo = 'validacao'")
    val_stats = dict(cursor.fetchone() or {"total_validations": 0, "avg_risk": 0})

    conn.close()
    return {
        "top_ufs": top_ufs,
        "top_categories": top_categories,
        "top_terms": top_terms,
        "total_searches": gen_stats.get("total_searches", 0) or 0,
        "global_avg_price": round(gen_stats.get("global_avg_price", 0) or 0, 2),
        "total_validations": val_stats.get("total_validations", 0) or 0,
        "avg_risk": round(val_stats.get("avg_risk", 0) or 0, 1)
    }

def is_ip_blocked(ip: str) -> bool:
    if not ip or ip in ["127.0.0.1", "localhost", "::1"]:
        return False
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM blocked_ips WHERE ip = ?", (ip,))
    row = cursor.fetchone()
    conn.close()
    return bool(row)

def block_ip(ip: str, reason: str = "Ataque ou atividade suspeita"):
    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    cursor.execute("INSERT OR REPLACE INTO blocked_ips (ip, reason, blocked_at) VALUES (?, ?, ?)", (ip, reason, now_str))
    conn.commit()
    conn.close()

def unblock_ip(ip: str):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM blocked_ips WHERE ip = ?", (ip,))
    conn.commit()
    conn.close()

def list_blocked_ips():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM blocked_ips ORDER BY id DESC")
    ips = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return ips

def log_system_event(event_type: str, detail: str, ip: str = ""):
    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    cursor.execute("INSERT INTO system_logs (event_type, detail, ip, timestamp) VALUES (?, ?, ?, ?)", (event_type, detail, ip, now_str))
    conn.commit()
    conn.close()

def get_admin_metrics():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) as c FROM leads")
    total_leads = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM leads WHERE status = 'blocked'")
    blocked_leads = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM puxadas")
    total_puxadas = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM blocked_ips")
    total_blocked_ips = cursor.fetchone()["c"]

    cursor.execute("SELECT * FROM system_logs ORDER BY id DESC LIMIT 30")
    recent_logs = [dict(r) for r in cursor.fetchall()]

    cursor.execute("SELECT COUNT(*) as c FROM admin_notifications WHERE is_read = 0")
    unread_notifications = cursor.fetchone()["c"]

    # Contagem de leads online em tempo real (last_activity ou last_login dentro de 10 min, não desconectados)
    now = datetime.datetime.now()
    cursor.execute("SELECT last_activity, last_login, is_disconnected FROM leads WHERE status = 'active'")
    active_leads_rows = cursor.fetchall()
    online_count = 0
    for r in active_leads_rows:
        if r["is_disconnected"]:
            continue
        ll = r["last_activity"] or r["last_login"]
        dt = _parse_br_dt(ll)
        if dt and 0 <= (now - dt).total_seconds() <= 600:
            online_count += 1

    conn.close()
    return {
        "total_leads": total_leads,
        "online_leads": online_count,
        "blocked_leads": blocked_leads,
        "total_puxadas": total_puxadas,
        "total_blocked_ips": total_blocked_ips,
        "unread_notifications": unread_notifications,
        "recent_logs": recent_logs
    }

# ==========================================================
# CONFIGURAÇÕES GLOBAIS DO SISTEMA (MOTORES PRINCIPAL E SECUNDÁRIO)
# ==========================================================
def _kv_hgetall_dict(redis_key: str) -> Optional[dict]:
    if not _get_upstash_creds()[0]:
        return None
    raw = _upstash_cmd("HGETALL", redis_key)
    if not isinstance(raw, list):
        return None
    out = {}
    for i in range(0, len(raw) - 1, 2):
        out[str(raw[i])] = raw[i + 1]
    return out


def _kv_push_setting(key: str, value: str):
    if _get_upstash_creds()[0]:
        _upstash_cmd("HSET", "nexus:settings", str(key), str(value))


def _kv_pull_settings():
    kv_data = _kv_hgetall_dict("nexus:settings")
    if not kv_data:
        return
    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    for k, v in kv_data.items():
        cursor.execute("""
        INSERT INTO system_settings (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (k, str(v), now_str))
    conn.commit()
    conn.close()


def _kv_push_token_row(row_dict: dict):
    if not _get_upstash_creds()[0] or not row_dict or not row_dict.get("token"):
        return
    payload = {k: row_dict.get(k) for k in (
        "token", "service", "role", "priority", "is_active", "status",
        "requests_count", "errors_count", "remaining_credits", "total_credits",
        "last_checked_at", "last_used_at", "details", "created_at", "low_quota_notified"
    )}
    _upstash_cmd("HSET", "nexus:tokens", str(row_dict["token"]), json.dumps(payload, ensure_ascii=False))


def _kv_push_token_by_str(token_str: str):
    if not _get_upstash_creds()[0] or not token_str:
        return
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM api_tokens WHERE token = ?", (token_str,))
    row = cursor.fetchone()
    conn.close()
    if row:
        _kv_push_token_row(dict(row))


def _kv_delete_token_str(token_str: str):
    if _get_upstash_creds()[0] and token_str:
        _upstash_cmd("HDEL", "nexus:tokens", token_str)


def _kv_pull_all_tokens():
    kv_data = _kv_hgetall_dict("nexus:tokens")
    if not kv_data:
        return
    conn = get_connection()
    cursor = conn.cursor()
    for tok_key, raw_json in kv_data.items():
        try:
            d = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
            if not isinstance(d, dict):
                continue
            tok = (d.get("token") or tok_key or "").strip()
            if not tok:
                continue
            cursor.execute("""
            INSERT INTO api_tokens (
                token, service, role, priority, is_active, status,
                requests_count, errors_count, remaining_credits, total_credits,
                last_checked_at, last_used_at, details, created_at, low_quota_notified
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(token) DO UPDATE SET
                service = excluded.service,
                role = excluded.role,
                priority = excluded.priority,
                is_active = excluded.is_active,
                status = excluded.status,
                requests_count = excluded.requests_count,
                errors_count = excluded.errors_count,
                remaining_credits = excluded.remaining_credits,
                total_credits = excluded.total_credits,
                last_checked_at = excluded.last_checked_at,
                last_used_at = excluded.last_used_at,
                details = excluded.details,
                low_quota_notified = excluded.low_quota_notified
            """, (
                tok,
                d.get("service") or "scraperapi",
                d.get("role") or "primary",
                int(d.get("priority") or 1),
                int(d.get("is_active") if d.get("is_active") is not None else 1),
                d.get("status") or "ready",
                int(d.get("requests_count") or 0),
                int(d.get("errors_count") or 0),
                int(d.get("remaining_credits") if d.get("remaining_credits") is not None else -1),
                int(d.get("total_credits") if d.get("total_credits") is not None else -1),
                d.get("last_checked_at"),
                d.get("last_used_at"),
                d.get("details") or "",
                d.get("created_at") or datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                int(d.get("low_quota_notified") or 0),
            ))
        except Exception:
            continue
    conn.commit()
    conn.close()


def get_system_settings() -> dict:
    _kv_pull_settings()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT key, value FROM system_settings")
    settings = {r["key"]: r["value"] for r in cursor.fetchall()}
    conn.close()
    return settings

def update_system_setting(key: str, value: str):
    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    cursor.execute("""
    INSERT INTO system_settings (key, value, updated_at) 
    VALUES (?, ?, ?)
    ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
    """, (key, value, now_str))
    conn.commit()
    conn.close()
    _kv_push_setting(key, value)

# ==========================================================
# POOL DE TOKENS DE API & AUTO-ROTAÇÃO SUPREMA
# ==========================================================
def list_api_tokens(service: str = None):
    _kv_pull_all_tokens()
    conn = get_connection()
    cursor = conn.cursor()
    if service:
        cursor.execute("SELECT * FROM api_tokens WHERE service = ? ORDER BY priority ASC, id ASC", (service,))
    else:
        cursor.execute("SELECT * FROM api_tokens ORDER BY priority ASC, id ASC")
    tokens = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return tokens

def add_api_token(token_str: str, service: str = "scraperapi", role: str = "primary", priority: int = 1):
    token_str = token_str.strip()
    if not token_str:
        return False
    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    try:
        cursor.execute("""
        INSERT INTO api_tokens (token, service, role, priority, is_active, status, requests_count, created_at)
        VALUES (?, ?, ?, ?, 1, 'ready', 0, ?)
        """, (token_str, service, role, priority, now_str))
        conn.commit()
        success = True
    except sqlite3.IntegrityError:
        success = False
    finally:
        conn.close()
    if success:
        _kv_push_token_by_str(token_str)
    return success

def add_api_tokens_bulk(tokens_list: list, service: str = "scraperapi", role: str = "primary", priority: int = 1):
    """Insere múltiplos tokens validados no pool automático, ignorando duplicados."""
    added_tokens = []
    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    for raw_tok in tokens_list:
        tok = str(raw_tok).strip()
        if not tok or len(tok) < 8:
            continue
        try:
            cursor.execute("""
            INSERT INTO api_tokens (token, service, role, priority, is_active, status, requests_count, created_at)
            VALUES (?, ?, ?, ?, 1, 'ready', 0, ?)
            """, (tok, service, role, priority, now_str))
            conn.commit()
            added_tokens.append(tok)
        except sqlite3.IntegrityError:
            # Token já existe no banco, apenas ignora
            pass

    conn.close()
    for tok in added_tokens:
        _kv_push_token_by_str(tok)
    return len(added_tokens)

def set_token_role_and_priority(token_id: int, role: str, priority: int = 1):
    """Define se uma API/Token é Principal (role='primary') ou Secundária (role='secondary')."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
    UPDATE api_tokens 
    SET role = ?, priority = ?
    WHERE id = ?
    """, (role, priority, token_id))
    cursor.execute("SELECT token FROM api_tokens WHERE id = ?", (token_id,))
    row = cursor.fetchone()
    conn.commit()
    conn.close()
    if row:
        _kv_push_token_by_str(row["token"])

def update_token_credits(token_str: str, remaining: int, total: int = -1, status: str = "ready", details: str = ""):
    """Atualiza saldo de créditos, status, detalhes; remove automaticamente se a cota acabou."""
    if status == "exhausted" or remaining == 0:
        _purge_exhausted_token(token_str, reason=details or "Cota zerada")
        return

    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    cursor.execute("SELECT id, service, low_quota_notified, total_credits FROM api_tokens WHERE token = ?", (token_str,))
    tok_row = cursor.fetchone()
    cursor.execute("""
    UPDATE api_tokens
    SET remaining_credits = ?,
        total_credits = CASE WHEN ? > 0 THEN ? ELSE total_credits END,
        status = ?,
        last_checked_at = ?,
        details = ?,
        low_quota_notified = CASE WHEN ? > 200 THEN 0 ELSE low_quota_notified END
    WHERE token = ?
    """, (remaining, total, total, status, now_str, details, remaining, token_str))
    conn.commit()
    conn.close()
    _kv_push_token_by_str(token_str)

    if tok_row:
        check_and_notify_token_quota(
            token_id=tok_row["id"],
            token_str=token_str,
            service=tok_row["service"] or "scraperapi",
            remaining=remaining,
            total=total if total > 0 else (tok_row["total_credits"] or -1),
            status=status
        )

def delete_api_token(token_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT token FROM api_tokens WHERE id = ?", (token_id,))
    row = cursor.fetchone()
    cursor.execute("DELETE FROM api_tokens WHERE id = ?", (token_id,))
    conn.commit()
    conn.close()
    if row:
        _kv_delete_token_str(row["token"])

def toggle_api_token(token_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT is_active, token FROM api_tokens WHERE id = ?", (token_id,))
    row = cursor.fetchone()
    if row:
        new_val = 0 if row["is_active"] == 1 else 1
        cursor.execute("UPDATE api_tokens SET is_active = ?, status = 'ready' WHERE id = ?", (new_val, token_id))
        conn.commit()
    conn.close()
    if row:
        _kv_push_token_by_str(row["token"])

def get_next_available_token(service: str = "scraperapi", role: str = None, exclude_tokens: list = None) -> Optional[str]:
    """
    Seleção Sequencial Inteligente de Token:
    1. Usa toda a primeira chave ativa (por prioridade e ordem de cadastro) até a cota acabar.
    2. Quando a cota da primeira zera ou retorna esgotada, passa automaticamente para a segunda chave (e depois para o lote 'secondary').
    """
    _kv_pull_all_tokens()
    conn = get_connection()
    cursor = conn.cursor()
    exclude_tokens = exclude_tokens or []
    
    placeholders = ",".join("?" for _ in exclude_tokens) if exclude_tokens else "''"
    
    # 1ª Tentativa: busca respeitando a role ou priorizando 'primary' em ordem sequencial (usa toda a 1ª key antes da 2ª)
    target_role = role or "primary"
    query_primary = f"""
    SELECT token FROM api_tokens 
    WHERE service = ? AND role = ? AND is_active = 1 AND status != 'exhausted' 
      AND (remaining_credits > 0 OR remaining_credits = -1)
      AND token NOT IN ({placeholders})
    ORDER BY 
      priority ASC,
      created_at ASC,
      id ASC
    LIMIT 1
    """
    params = [service, target_role]
    if exclude_tokens:
        params.extend(exclude_tokens)

    cursor.execute(query_primary, params)
    row = cursor.fetchone()
    
    # 2ª Tentativa (Fallover inteligente): Se não especificou role rígida e esgotou primary, busca no secundário em ordem sequencial
    if not row and role is None:
        query_fallback = f"""
        SELECT token FROM api_tokens 
        WHERE service = ? AND role = 'secondary' AND is_active = 1 AND status != 'exhausted' 
          AND (remaining_credits > 0 OR remaining_credits = -1)
          AND token NOT IN ({placeholders})
        ORDER BY 
          priority ASC,
          created_at ASC,
          id ASC
        LIMIT 1
        """
        params_fb = [service]
        if exclude_tokens:
            params_fb.extend(exclude_tokens)
        cursor.execute(query_fallback, params_fb)
        row = cursor.fetchone()

    conn.close()
    
    if row:
        return row["token"]
        
    return None

def _purge_exhausted_token(token_str: str, reason: str = "Cota esgotada"):
    """Remove automaticamente uma chave sem cota do pool (SQLite + Redis) e notifica o Admin se necessário."""
    if not token_str:
        return
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, service, role FROM api_tokens WHERE token = ?", (token_str,))
    tok_row = cursor.fetchone()
    service = (tok_row["service"] if tok_row and tok_row["service"] else "scraperapi")
    token_id = tok_row["id"] if tok_row else None
    cursor.execute("DELETE FROM api_tokens WHERE token = ?", (token_str,))
    conn.commit()
    conn.close()
    _kv_delete_token_str(token_str)

    next_tok = get_next_available_token(service=service)
    if next_tok:
        create_admin_notification(
            notif_type="KEY_AUTO_ROTATED",
            severity="info",
            title=f"Chave {service.upper()} esgotada removida automaticamente",
            message=f"A chave {token_str[:8]}... zerou a cota ({reason}) e foi excluída do pool. O sistema seguiu automaticamente com a chave {next_tok[:8]}... sem interrupções.",
            service=service,
            token_id=token_id,
            dedup_minutes=15
        )
    else:
        create_admin_notification(
            notif_type="STOCK_DEPLETED",
            severity="critical",
            title=f"Sem keys válidas no estoque ({service.upper()})!",
            message=f"A chave {token_str[:8]}... acabou a cota e foi removida. Não há mais keys válidas de {service.upper()} disponíveis — adicione novas keys com cotas válidas para continuar o processo.",
            service=service,
            token_id=token_id,
            dedup_minutes=10
        )


def record_token_request(token_str: str, success: bool = True):
    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    depleted = False
    if success:
        cursor.execute("""
        UPDATE api_tokens 
        SET requests_count = requests_count + 1,
            last_used_at = ?,
            remaining_credits = CASE WHEN remaining_credits > 0 THEN remaining_credits - 1 ELSE remaining_credits END,
            status = CASE WHEN remaining_credits = 1 THEN 'exhausted' ELSE 'ready' END
        WHERE token = ?
        """, (now_str, token_str))
        cursor.execute("SELECT remaining_credits, status FROM api_tokens WHERE token = ?", (token_str,))
        r_after = cursor.fetchone()
        if r_after and (r_after["status"] == "exhausted" or r_after["remaining_credits"] == 0):
            depleted = True
    else:
        cursor.execute("""
        UPDATE api_tokens 
        SET errors_count = errors_count + 1, last_used_at = ?
        WHERE token = ?
        """, (now_str, token_str))
    conn.commit()
    conn.close()
    if depleted:
        _purge_exhausted_token(token_str, reason="Cota zerada após uso")
    else:
        _kv_push_token_by_str(token_str)

def mark_token_exhausted(token_str: str, reason: str = "Cota esgotada"):
    _purge_exhausted_token(token_str, reason=reason)


def create_admin_notification(
    notif_type: str,
    severity: str,
    title: str,
    message: str,
    service: str = "",
    token_id: Optional[int] = None,
    dedup_minutes: int = 20
) -> int:
    """Cria notificação para o Admin Supremo com deduplicação inteligente."""
    conn = get_connection()
    cursor = conn.cursor()
    now = datetime.datetime.now()
    now_str = now.strftime("%d/%m/%Y %H:%M:%S")

    if dedup_minutes > 0:
        cursor.execute("""
            SELECT id, created_at FROM admin_notifications
            WHERE notif_type = ? AND title = ? AND is_read = 0
            ORDER BY id DESC LIMIT 1
        """, (notif_type, title))
        existing = cursor.fetchone()
        if existing:
            dt = _parse_br_dt(existing["created_at"])
            if dt and (now - dt).total_seconds() < dedup_minutes * 60:
                conn.close()
                return existing["id"]

    cursor.execute("""
        INSERT INTO admin_notifications (notif_type, severity, title, message, service, token_id, is_read, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 0, ?)
    """, (notif_type, severity, title, message, service, token_id, now_str))
    notif_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return notif_id


def list_admin_notifications(limit: int = 50, unread_only: bool = False) -> list:
    conn = get_connection()
    cursor = conn.cursor()
    if unread_only:
        cursor.execute("SELECT * FROM admin_notifications WHERE is_read = 0 ORDER BY id DESC LIMIT ?", (limit,))
    else:
        cursor.execute("SELECT * FROM admin_notifications ORDER BY id DESC LIMIT ?", (limit,))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows


def mark_admin_notification_read(notif_id: Optional[int] = None) -> int:
    conn = get_connection()
    cursor = conn.cursor()
    if notif_id is not None:
        cursor.execute("UPDATE admin_notifications SET is_read = 1 WHERE id = ?", (notif_id,))
    else:
        cursor.execute("UPDATE admin_notifications SET is_read = 1 WHERE is_read = 0")
    changed = cursor.rowcount
    conn.commit()
    conn.close()
    return changed


def clear_read_admin_notifications() -> int:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM admin_notifications WHERE is_read = 1")
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted


def get_low_quota_threshold() -> int:
    settings = get_system_settings()
    try:
        return max(10, int(settings.get("low_quota_threshold", "150")))
    except Exception:
        return 150


def check_and_notify_token_quota(token_id: int, token_str: str, service: str, remaining: int, total: int = -1, status: str = "ready"):
    """Verifica se a cota de uma key está acabando e notifica o Admin Supremo."""
    threshold = get_low_quota_threshold()
    # Considera também 15% do total se conhecido
    dynamic_threshold = threshold
    if total and total > 0:
        dynamic_threshold = max(threshold, int(total * 0.15))

    if status == "exhausted" or remaining == 0:
        next_tok = get_next_available_token(service=service, exclude_tokens=[token_str])
        if next_tok:
            create_admin_notification(
                notif_type="KEY_EXHAUSTED",
                severity="warning",
                title=f"Cota zerada em {service.upper()} ({token_str[:8]}...)",
                message=f"Chave {token_str[:8]}... atingiu 0 créditos. Backup {next_tok[:8]}... está pronto/ativo no estoque. Substitua a chave esgotada.",
                service=service,
                token_id=token_id,
                dedup_minutes=30
            )
        else:
            create_admin_notification(
                notif_type="STOCK_DEPLETED",
                severity="critical",
                title=f"Sem estoque reserva para {service.upper()}!",
                message=f"Chave {token_str[:8]}... zerou e não há outra chave ativa de {service.upper()} no estoque.",
                service=service,
                token_id=token_id,
                dedup_minutes=15
            )
        check_service_stock_level(service)
        return

    if remaining > 0 and remaining <= dynamic_threshold:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT low_quota_notified FROM api_tokens WHERE id = ?", (token_id,))
        row = cursor.fetchone()
        already_notified = bool(row and row["low_quota_notified"])
        if not already_notified:
            cursor.execute("UPDATE api_tokens SET low_quota_notified = 1 WHERE id = ?", (token_id,))
            conn.commit()
        conn.close()

        if not already_notified:
            backup_tok = get_next_available_token(service=service, exclude_tokens=[token_str])
            backup_hint = f"Chave reserva {backup_tok[:8]}... pronta para auto-troca." if backup_tok else "ATENÇÃO: Nenhuma chave reserva configurada para auto-troca!"
            create_admin_notification(
                notif_type="LOW_QUOTA_WARNING",
                severity="warning" if backup_tok else "critical",
                title=f"Cota acabando: {service.upper()} ({remaining} créditos)",
                message=f"A chave {token_str[:8]}... está com apenas {remaining} créditos restantes (limite alerta: {dynamic_threshold}). {backup_hint}",
                service=service,
                token_id=token_id,
                dedup_minutes=60
            )
            check_service_stock_level(service)


def check_service_stock_level(service: str):
    """Emite alerta se o estoque de chaves prontas para um serviço estiver baixo (<= 1)."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT COUNT(*) as c FROM api_tokens
        WHERE service = ? AND is_active = 1 AND status != 'exhausted'
          AND (remaining_credits > 0 OR remaining_credits = -1)
    """, (service,))
    ready_count = cursor.fetchone()["c"]
    conn.close()

    if ready_count == 1:
        create_admin_notification(
            notif_type="LOW_KEY_STOCK",
            severity="warning",
            title=f"Estoque baixo de chaves {service.upper()} (apenas 1 restante)",
            message=f"Resta apenas 1 chave ativa para {service.upper()}. Adicione chaves extras em 'Pool de Tokens API' para garantir auto-troca contínua.",
            service=service,
            dedup_minutes=60
        )


def get_token_stock_summary() -> dict:
    """Resumo em tempo real do estoque de chaves e cotas por serviço."""
    tokens = list_api_tokens()
    threshold = get_low_quota_threshold()
    by_service = {}
    total_ready = 0
    total_exhausted = 0
    total_low_quota = 0
    total_credits = 0

    for t in tokens:
        svc = (t.get("service") or "scraperapi").lower()
        if svc not in by_service:
            by_service[svc] = {
                "service": svc,
                "total": 0,
                "ready": 0,
                "exhausted": 0,
                "disabled": 0,
                "low_quota": 0,
                "known_credits": 0
            }
        entry = by_service[svc]
        entry["total"] += 1
        rem = t.get("remaining_credits", -1)
        tot = t.get("total_credits", -1)
        dyn_thresh = max(threshold, int(tot * 0.15)) if tot and tot > 0 else threshold

        if not t.get("is_active"):
            entry["disabled"] += 1
        elif t.get("status") == "exhausted" or rem == 0:
            entry["exhausted"] += 1
            total_exhausted += 1
        else:
            entry["ready"] += 1
            total_ready += 1
            if rem > 0:
                entry["known_credits"] += rem
                total_credits += rem
                if rem <= dyn_thresh:
                    entry["low_quota"] += 1
                    total_low_quota += 1

    health = "healthy"
    if len(tokens) > 0 and total_ready == 0:
        health = "critical"
    elif total_ready <= 1 or total_low_quota > 0:
        health = "warning"

    return {
        "total_tokens": len(tokens),
        "ready_tokens": total_ready,
        "exhausted_tokens": total_exhausted,
        "low_quota_tokens": total_low_quota,
        "total_known_credits": total_credits,
        "low_quota_threshold": threshold,
        "stock_health": health,
        "by_service": list(by_service.values())
    }


def create_lead_message(title: str, message: str, target_vulgo: str = "*", severity: str = "info", sender: str = "ADMIN SUPREMO") -> int:
    conn = get_connection()
    cursor = conn.cursor()
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    cursor.execute("""
        INSERT INTO lead_messages (target_vulgo, sender, severity, title, message, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (target_vulgo.strip() or "*", sender, severity, title.strip(), message.strip(), now_str))
    msg_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return msg_id


def list_recent_lead_messages(vulgo: str = "", since_id: int = 0, limit: int = 10) -> list:
    conn = get_connection()
    cursor = conn.cursor()
    if vulgo:
        cursor.execute("""
            SELECT * FROM lead_messages
            WHERE id > ? AND (target_vulgo = '*' OR LOWER(target_vulgo) = LOWER(?))
            ORDER BY id DESC LIMIT ?
        """, (since_id, vulgo.strip(), limit))
    else:
        cursor.execute("""
            SELECT * FROM lead_messages
            WHERE id > ? AND target_vulgo = '*'
            ORDER BY id DESC LIMIT ?
        """, (since_id, limit))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return list(reversed(rows))

def reset_system_all_data() -> dict:
    """
    Restauração e Higienização Total do Sistema:
    - Purga todo o histórico de puxadas, buscas e filtros de teste
    - Zera contadores de consultas de leads
    - Limpa logs de eventos e atividades anteriores
    - Otimiza e executa VACUUM no banco de dados SQLite
    - Retorna resumo das contagens purgadas
    """
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT COUNT(*) as c FROM puxadas")
        purged_puxadas = cursor.fetchone()["c"]

        cursor.execute("SELECT COUNT(*) as c FROM system_logs")
        purged_logs = cursor.fetchone()["c"]

        # 1. Limpa tabela de puxadas (buscas, validações, métricas acumuladas)
        cursor.execute("DELETE FROM puxadas")

        # 2. Limpa tabela de logs do sistema
        cursor.execute("DELETE FROM system_logs")

        # 3. Zera contadores de consultas dos leads preservados
        cursor.execute("UPDATE leads SET total_queries = 0")

        # 4. Preserva contas administrativas; remove demais leads (reset operacional)
        cursor.execute("DELETE FROM leads WHERE role NOT IN ('admin', 'admin_supremo', 'supreme_admin')")

        conn.commit()

        # 5. Executa VACUUM para liberar espaço e reindexar
        cursor.execute("VACUUM")
        conn.commit()

        # 6. Registra novo log oficial de restauração suprema
        now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        cursor.execute("""
        INSERT INTO system_logs (event_type, detail, ip, timestamp)
        VALUES ('SYSTEM_PURGE_SUCCESS', 'Sistema totalmente restaurado e purgado pelo Admin Supremo. Base limpa para produção.', '127.0.0.1', ?)
        """, (now_str,))
        conn.commit()

        return {
            "success": True,
            "purged_puxadas": purged_puxadas,
            "purged_logs": purged_logs,
            "message": "Sistema totalmente restaurado e higienizado com sucesso!"
        }
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()


def set_lead_permission(lead_id: int, decision: str, vulgo: str = "") -> Optional[dict]:
    """Aprova, recusa ou regenera o código de acesso pessoal de um lead específico."""
    v_clean = (vulgo or "").strip()
    if v_clean:
        _kv_pull_lead(v_clean)
    conn = get_connection()
    cursor = conn.cursor()
    row = None
    if v_clean:
        cursor.execute("SELECT * FROM leads WHERE vulgo = ? COLLATE NOCASE", (v_clean,))
        row = cursor.fetchone()
    if not row:
        cursor.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
        row = cursor.fetchone()
    if not row and v_clean:
        conn.close()
        created = get_or_create_lead(v_clean, DEFAULT_AVATAR_URI)
        return set_lead_permission(created["id"], decision, vulgo=v_clean)
    if not row:
        conn.close()
        return None

    target_id = row["id"]
    dec = (decision or "").strip().lower()
    existing_code = (row["access_code"] if "access_code" in row.keys() else "") or ""

    if dec == "approved":
        code = existing_code or generate_unique_access_code(cursor, vulgo=row["vulgo"])
        cursor.execute("""
            UPDATE leads
            SET permission_status = 'approved', access_code = ?, status = 'active'
            WHERE id = ?
        """, (code, target_id))
    elif dec == "regenerate":
        code = generate_unique_access_code(cursor)
        cursor.execute("""
            UPDATE leads
            SET permission_status = 'approved', access_code = ?, status = 'active'
            WHERE id = ?
        """, (code, target_id))
    elif dec == "rejected":
        cursor.execute("""
            UPDATE leads
            SET permission_status = 'rejected', access_code = ''
            WHERE id = ?
        """, (target_id,))
    else:
        conn.close()
        return dict(row)

    conn.commit()
    cursor.execute("SELECT * FROM leads WHERE id = ?", (target_id,))
    updated = dict(cursor.fetchone())
    conn.close()
    _kv_push_lead(updated)
    return updated


def get_lead_by_access_code(access_code: str) -> Optional[dict]:
    """Busca e valida um lead pelo código de acesso pessoal."""
    code = (access_code or "").strip().upper()
    if not code:
        return None
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM leads WHERE UPPER(access_code) = ?", (code,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        _kv_pull_all_leads()
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM leads WHERE UPPER(access_code) = ?", (code,))
        row = cursor.fetchone()
        conn.close()
    return dict(row) if row else None

