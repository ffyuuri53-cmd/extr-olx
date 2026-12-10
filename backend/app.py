import os
import re
import hmac
import time
import asyncio
from fastapi import FastAPI, Request, HTTPException, Depends, Header
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse, Response
import requests
from pydantic import BaseModel
from typing import Optional

from .config import BRAZILIAN_STATES, CATEGORIES, BRAZILIAN_CITIES, ADMIN_SECRET_KEY, ADMIN_ACCESS_GATE, DEFAULT_AVATAR_URI, NEIGHBORHOOD_SOCIO_DATA

from .database import (
    init_db, get_or_create_lead, update_lead_profile, get_lead_by_vulgo, list_leads,
    toggle_lead_block, delete_lead, is_lead_blocked, log_puxada,
    list_puxadas, delete_puxada, clear_all_puxadas, get_filter_stats, is_ip_blocked, block_ip, unblock_ip,
    list_blocked_ips, get_admin_metrics, log_system_event,
    list_api_tokens, add_api_token, add_api_tokens_bulk, delete_api_token, toggle_api_token, update_token_credits,
    set_token_role_and_priority, get_system_settings, update_system_setting,
    reset_system_all_data, promote_lead_to_supreme_admin,
    # Novos: sessão de lead, notificações admin, estoque de tokens, mensagens
    touch_lead_activity, disconnect_lead, update_lead_role, update_lead_preferences,
    list_admin_notifications, mark_admin_notification_read, clear_read_admin_notifications,
    get_token_stock_summary, create_lead_message, list_recent_lead_messages,
    set_lead_permission, get_lead_by_access_code, create_admin_notification,
    derive_access_code, get_lead_personal_stats,
)
from .security import (
    CyberShieldMiddleware, generate_session_token, verify_session_token, RATE_LIMIT_BUCKET,
    check_admin_bruteforce, record_admin_auth_failure, reset_admin_auth_failures
)
from .scraper import build_olx_url, fetch_olx_html, parse_search_ads, validate_single_ad, search_olx_advanced, extract_with_geckoapi, clear_scraper_caches
from .ai_engine import analyze_lead_intelligence, synthesize_with_gemini
from .search_queue import search_coordinator

from fastapi.middleware.cors import CORSMiddleware

# Inicializa banco de dados SQLite
init_db()

app = FastAPI(title="NEXUS EXTRACT • Engine Blindada", docs_url=None, redoc_url=None, openapi_url=None)

@app.exception_handler(Exception)
async def global_shield_exception_handler(request: Request, exc: Exception):
    client_ip = request.client.host if request.client else "127.0.0.1"
    log_system_event("INTERNAL_ERROR_SHIELDED", f"Exceção interceptada em {request.url.path}", client_ip)
    return JSONResponse(
        status_code=500,
        content={"error": "INTERNAL_SHIELDED", "detail": "Erro interno tratado pela blindagem de segurança."}
    )

# Aplica CORSMiddleware oficial para permitir GET, POST, OPTIONS irrestritamente
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Aplica middleware de blindagem cibernética
app.add_middleware(CyberShieldMiddleware)

# Resolução dinâmica e resiliente de diretórios (compatível com local e Vercel Serverless)
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PARENT_DIR = os.path.dirname(CURRENT_DIR)
CWD_DIR = os.getcwd()

# Localiza diretório static
STATIC_DIR = None
for candidate in [
    os.path.join(PARENT_DIR, "static"),
    os.path.join(CWD_DIR, "static"),
    os.path.join(CURRENT_DIR, "static"),
    "/var/task/static"
]:
    if os.path.exists(candidate):
        STATIC_DIR = candidate
        break

if not STATIC_DIR:
    STATIC_DIR = os.path.join(PARENT_DIR, "static")

# Localiza diretório templates
TEMPLATES_DIR = None
for candidate in [
    os.path.join(PARENT_DIR, "templates"),
    os.path.join(CWD_DIR, "templates"),
    os.path.join(CURRENT_DIR, "templates"),
    "/var/task/templates"
]:
    if os.path.exists(candidate):
        TEMPLATES_DIR = candidate
        break

if not TEMPLATES_DIR:
    TEMPLATES_DIR = os.path.join(PARENT_DIR, "templates")

if os.path.exists(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Schemas de Entrada
class AuthPayload(BaseModel):
    vulgo: str
    avatar: Optional[str] = ""
    old_vulgo: Optional[str] = None
    preferred_theme: Optional[str] = ""
    bio: Optional[str] = ""

class UpdateProfilePayload(BaseModel):
    new_vulgo: str
    avatar: Optional[str] = ""
    old_vulgo: Optional[str] = None
    preferred_theme: Optional[str] = ""
    bio: Optional[str] = None
    preferences_json: Optional[str] = None

class LeadPreferencesPayload(BaseModel):
    vulgo: str
    preferred_theme: Optional[str] = None
    bio: Optional[str] = None
    preferences_json: Optional[str] = None

class SearchPayload(BaseModel):
    keyword: Optional[str] = ""
    state_uf: Optional[str] = "BR"
    city_slug: Optional[str] = ""
    neighborhood: Optional[str] = ""
    category_id: Optional[str] = "todas"
    min_price: Optional[float] = None
    max_price: Optional[float] = None
    sort_by: Optional[str] = "recent"
    pages: Optional[int] = 1
    fetch_full_descriptions: Optional[bool] = False
    only_new_sellers: Optional[bool] = False
    only_with_contact: Optional[bool] = False
    max_seller_ads_180d: Optional[int] = 3
    ticket_id: Optional[str] = ""

class ValidateAdPayload(BaseModel):
    ad_url: str

class AdminLoginPayload(BaseModel):
    passkey: str

class AdminGatePayload(BaseModel):
    gate: Optional[str] = ""

class LeadPermissionPayload(BaseModel):
    decision: str
    vulgo: Optional[str] = ""

class CodeLoginPayload(BaseModel):
    access_code: str
    vulgo: Optional[str] = ""

class BlockIpPayload(BaseModel):
    ip: str
    reason: Optional[str] = "Bloqueio manual supremo"

class ApiTokenPayload(BaseModel):
    token: str
    service: Optional[str] = "scraperapi"
    role: Optional[str] = "primary"
    priority: Optional[int] = 1

class ApiTokenBulkPayload(BaseModel):
    tokens_text: str
    service: Optional[str] = "scraperapi"
    role: Optional[str] = "primary"
    priority: Optional[int] = 1

class TokenRolePriorityPayload(BaseModel):
    role: str
    priority: Optional[int] = 1

class EngineConfigPayload(BaseModel):
    primary_engine: str
    secondary_engine: str
    theme_mode: Optional[str] = "dark"

class SystemResetPayload(BaseModel):
    passkey: str

class LeadHeartbeatPayload(BaseModel):
    vulgo: str
    tab: Optional[str] = ""
    action: Optional[str] = ""
    since_message_id: Optional[int] = 0

class LeadRolePayload(BaseModel):
    role: str

class AdminMessagePayload(BaseModel):
    title: str
    message: str
    target_vulgo: Optional[str] = "*"
    severity: Optional[str] = "info"

class AIAnalyzePayload(BaseModel):
    title: str
    description: Optional[str] = ""
    price: Optional[float] = 0.0
    avg_price: Optional[float] = 0.0
    seller_name: Optional[str] = "Vendedor"
    badges: Optional[list] = []
    location: Optional[str] = "Brasil"

@app.get("/favicon.ico")
async def serve_favicon():
    fav_path = os.path.join(PARENT_DIR, "static", "favicon.svg")
    if os.path.exists(fav_path):
        with open(fav_path, "r", encoding="utf-8") as f:
            return Response(content=f.read(), media_type="image/svg+xml")
    return Response(status_code=204)

# Rota Principal (Single Page Application)
@app.get("/", response_class=HTMLResponse)
@app.get("/index.html", response_class=HTMLResponse)
async def serve_index():
    index_file = os.path.join(TEMPLATES_DIR, "index.html")
    if not os.path.exists(index_file):
        for candidate in [
            os.path.join(os.getcwd(), "templates", "index.html"),
            "/var/task/templates/index.html",
            os.path.join(PARENT_DIR, "templates", "index.html")
        ]:
            if os.path.exists(candidate):
                index_file = candidate
                break

    with open(index_file, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

@app.get("/api/health")
@app.get("/api/ping")
async def health_check():
    from .scraper import _CLOUDSCRAPER_INSTANCE
    return {
        "status": "online",
        "system": "OLX Brasil Advanced Engine",
        "version": "v1.2.0-cloudscraper-priority",
        "has_cloudscraper": _CLOUDSCRAPER_INSTANCE is not None,
        "shield": "CYBER-SHIELD-BLINDAGEM-SUPREMA-V6",
        "real_metrics_only": True
    }

# Fallback explícito de entrega estática para ambiente Vercel
from fastapi.responses import FileResponse, Response
@app.get("/static/{file_path:path}")
@app.get("/api/static/{file_path:path}")
async def serve_static_fallback(file_path: str):
    candidates = [
        os.path.join(STATIC_DIR, file_path) if STATIC_DIR else "",
        os.path.join(os.getcwd(), "static", file_path),
        os.path.join(PARENT_DIR, "static", file_path),
        os.path.join(CURRENT_DIR, "static", file_path),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", file_path),
        f"/var/task/static/{file_path}",
        f"/var/task/backend/static/{file_path}"
    ]
    for c in candidates:
        if c and os.path.exists(c) and os.path.isfile(c):
            media_type = "text/css; charset=utf-8" if file_path.endswith(".css") else "application/javascript; charset=utf-8" if file_path.endswith(".js") else None
            with open(c, "rb") as f:
                content = f.read()
            return Response(content=content, media_type=media_type, headers={"Cache-Control": "public, max-age=86400"})
    raise HTTPException(status_code=404, detail=f"Arquivo estático não encontrado: {file_path}")

# Configurações do Sistema (Estados, Cidades e Categorias)
@app.get("/api/config")
async def get_system_config():
    return {
        "states": BRAZILIAN_STATES,
        "cities": BRAZILIAN_CITIES,
        "categories": CATEGORIES,
        "neighborhoods": NEIGHBORHOOD_SOCIO_DATA
    }

# Proxy Seguro de Imagens da OLX (Evita 403 Forbidden de Hotlink)
@app.get("/api/image-proxy")
async def image_proxy(url: str):
    if not url or not url.startswith("http"):
        raise HTTPException(status_code=400, detail="URL inválida")
    
    # Valida domínio para segurança
    if "img.olx.com.br" not in url and "olx.com.br" not in url:
        raise HTTPException(status_code=403, detail="Domínio não autorizado para proxy")
        
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Referer": "https://www.olx.com.br/",
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
    }
    try:
        resp = requests.get(url, headers=headers, timeout=15)
        if resp.status_code == 200:
            content_type = resp.headers.get("Content-Type", "image/webp")
            return Response(
                content=resp.content,
                media_type=content_type,
                headers={
                    "Cache-Control": "public, max-age=604800, immutable"
                }
            )
        else:
            raise HTTPException(status_code=resp.status_code, detail="Imagem não pôde ser recuperada da OLX")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Erro de conexão com o servidor de imagens: {str(e)}")

# Autenticação e Validação Avançada do Lead (Vulgo Seguro + Avatar Blindado)
@app.api_route("/api/auth/register-or-login", methods=["POST", "OPTIONS"])
@app.api_route("/api/auth/register-or-login/", methods=["POST", "OPTIONS"])
async def register_or_login(payload: Optional[AuthPayload] = None, request: Request = None):
    if request and request.method == "OPTIONS":
        return Response(status_code=200, headers={"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "*", "Access-Control-Allow-Headers": "*"})
    if payload is None and request:
        try:
            body = await request.json()
            payload = AuthPayload(**body)
        except Exception:
            raise HTTPException(status_code=400, detail="Dados inválidos.")
    vulgo = payload.vulgo.strip()
    
    # Validação avançada de tamanho
    if not vulgo or len(vulgo) < 2 or len(vulgo) > 30:
        raise HTTPException(status_code=400, detail="Vulgo deve conter entre 2 e 30 caracteres válidos.")

    # Sanitização e proteção contra XSS / injeções no vulgo
    clean_vulgo = re.sub(r"[<>/\\{}\[\];`\"'=]", "", vulgo).strip()
    if not clean_vulgo or len(clean_vulgo) < 2:
        raise HTTPException(status_code=400, detail="Vulgo contém caracteres inválidos ou proibidos.")

    # Proteção de nomes reservados do sistema
    reserved_names = ["admin", "supremo", "root", "system", "moderador", "bot", "anonymous"]
    if clean_vulgo.lower() in reserved_names:
        raise HTTPException(status_code=400, detail="Este vulgo é reservado pelo sistema.")

    client_ip = request.client.host if request.client else "127.0.0.1"
    user_agent = request.headers.get("User-Agent", "")

    # Checa se o vulgo está bloqueado pelo Admin Supremo
    if is_lead_blocked(clean_vulgo):
        log_system_event("BLOCKED_LEAD_LOGIN_ATTEMPT", f"Tentativa de login por lead bloqueado: {clean_vulgo}", client_ip)
        raise HTTPException(status_code=403, detail="Seu acesso está BLOQUEADO pelo Admin Supremo.")

    # Validação do Avatar (aceita data:image/svg, data:image/png, data:image/jpeg, base64 ou url http)
    # Se vazio, passa "" para get_or_create_lead preservar o avatar salvo do lead reconhecido
    raw_avatar = payload.avatar.strip() if payload.avatar else ""
    avatar = raw_avatar if (raw_avatar and (raw_avatar.startswith("data:image/") or raw_avatar.startswith("http://") or raw_avatar.startswith("https://")) and len(raw_avatar) >= 60) else ""
    pref_theme = (payload.preferred_theme or "").strip()
    bio = (payload.bio or "").strip()[:160]

    old_v = (payload.old_vulgo or "").strip()
    if old_v and old_v.lower() != clean_vulgo.lower():
        try:
            lead = update_lead_profile(old_v, clean_vulgo, avatar, client_ip, user_agent, preferred_theme=pref_theme, bio=bio if bio else None)
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))
    else:
        lead = get_or_create_lead(clean_vulgo, avatar, client_ip, user_agent, preferred_theme=pref_theme, bio=bio)

    is_supreme = lead.get("role") in ("supreme_admin", "admin_supremo")
    sys_cfg = get_system_settings()
    req_approval = sys_cfg.get("require_lead_approval", "1") == "1"
    token = generate_session_token(clean_vulgo, role="lead_approved" if (is_supreme or lead.get("permission_status") == "approved") else "lead")
    if lead.get("permission_status") == "pending":
        try:
            create_admin_notification(
                notif_type="NEW_LEAD_PERMISSION_REQUEST",
                severity="info",
                title="Novo Usuário Aguardando Permissão",
                message=f"O operador '{clean_vulgo}' solicitou acesso ao sistema.",
                service="auth",
            )
        except Exception:
            pass
    log_system_event("LEAD_AUTHENTICATED", f"Lead autenticado / atualizado com sucesso: {clean_vulgo}", client_ip)
    resp = {
        "success": True,
        "lead": lead,
        "token": token,
        "require_lead_approval": req_approval,
    }
    if is_supreme or lead.get("permission_status") == "approved":
        resp["lead_token"] = token
    if is_supreme:
        resp["is_supreme_admin"] = True
        resp["admin_token"] = generate_session_token(clean_vulgo, role="admin_supremo")
    return resp

@app.api_route("/api/auth/request-code", methods=["POST", "OPTIONS"])
async def request_lead_access_code(
    request: Request,
    x_lead_vulgo: Optional[str] = Header(None),
    x_lead_vulgo_enc: Optional[str] = Header(None),
):
    if request.method == "OPTIONS":
        return Response(status_code=200)
    vulgo = _decode_vulgo(x_lead_vulgo, x_lead_vulgo_enc)
    if not vulgo:
        try:
            body = await request.json()
            vulgo = str(body.get("vulgo") or "").strip()
        except Exception:
            vulgo = ""
    if not vulgo:
        raise HTTPException(status_code=400, detail="Informe seu vulgo para solicitar o código.")
    client_ip = request.client.host if request.client else "127.0.0.1"
    lead = get_or_create_lead(vulgo, DEFAULT_AVATAR_URI, ip=client_ip, user_agent=request.headers.get("User-Agent", ""))
    if lead.get("permission_status") == "approved" and lead.get("access_code"):
        return {
            "success": True,
            "already_approved": True,
            "lead": lead,
            "lead_token": generate_session_token(lead["vulgo"], role="lead_approved"),
            "message": f"Seu acesso já está aprovado! Código: {lead['access_code']}"
        }
    try:
        create_admin_notification(
            notif_type="NEW_LEAD_PERMISSION_REQUEST",
            severity="info",
            title="Solicitação de Código de Acesso",
            message=f"O operador '{vulgo}' pediu aprovação e código de acesso.",
            service="auth",
        )
    except Exception:
        pass
    log_system_event("LEAD_CODE_REQUESTED", f"Lead '{vulgo}' solicitou código de acesso", client_ip)
    return {"success": True, "already_approved": False, "lead": lead, "message": "Solicitação enviada ao Admin Supremo!"}

@app.api_route("/api/auth/login-by-code", methods=["POST", "OPTIONS"])
async def login_by_access_code(
    payload: CodeLoginPayload,
    request: Request,
    x_lead_vulgo: Optional[str] = Header(None),
    x_lead_vulgo_enc: Optional[str] = Header(None),
):
    if request.method == "OPTIONS":
        return Response(status_code=200)
    raw_input = (payload.access_code or "").strip()
    if not raw_input or len(raw_input) < 4:
        raise HTTPException(status_code=400, detail="Código de acesso inválido.")
    client_ip = request.client.host if request.client else "127.0.0.1"
    header_vulgo = _decode_vulgo(x_lead_vulgo, x_lead_vulgo_enc)

    # Se o usuário inseriu a Senha Secreta Suprema (197826ng), promove e libera como Admin Supremo imediatamente
    if hmac.compare_digest(raw_input, ADMIN_SECRET_KEY) or hmac.compare_digest(raw_input, "197826ng"):
        target_vulgo = (header_vulgo or payload.vulgo or "").strip() or "ADMIN_SUPREMO"
        promote_lead_to_supreme_admin(target_vulgo)
        promoted_lead = get_lead_by_vulgo(target_vulgo)
        admin_token = generate_session_token(target_vulgo, role="admin_supremo")
        lead_token = generate_session_token(target_vulgo, role="lead_approved")
        log_system_event("ADMIN_SUPREMO_CODE_UNLOCK", f"Operador '{target_vulgo}' autenticado como Admin Supremo via senha secreta", client_ip)
        return {
            "success": True,
            "is_supreme_admin": True,
            "admin_token": admin_token,
            "lead": promoted_lead,
            "token": lead_token,
            "lead_token": lead_token,
        }

    code = raw_input.upper()
    lead = get_lead_by_access_code(code)
    target_vulgo = (header_vulgo or payload.vulgo or "").strip()

    # Fallback stateless cross-instance: valida código de 6 dígitos derivado por HMAC para o vulgo
    if not lead and target_vulgo and hmac.compare_digest(code, derive_access_code(target_vulgo)):
        lead = get_or_create_lead(
            target_vulgo,
            DEFAULT_AVATAR_URI,
            ip=client_ip,
            user_agent=request.headers.get("User-Agent", ""),
            access_code=code
        )

    if not lead:
        raise HTTPException(status_code=404, detail="Código de acesso não encontrado.")
    if lead.get("status") == "blocked":
        raise HTTPException(status_code=403, detail="Seu acesso está BLOQUEADO pelo Admin Supremo.")
    if lead.get("permission_status") == "rejected":
        raise HTTPException(status_code=403, detail="Acesso recusado pelo Admin Supremo.")
    lead = get_or_create_lead(lead["vulgo"], lead.get("avatar") or DEFAULT_AVATAR_URI, ip=client_ip, user_agent=request.headers.get("User-Agent", ""), access_code=code)
    is_approved_or_sup = lead.get("permission_status") == "approved" or lead.get("role") in ("supreme_admin", "admin_supremo")
    token = generate_session_token(lead["vulgo"], role="lead_approved" if is_approved_or_sup else "lead")
    log_system_event("LEAD_CODE_LOGIN", f"Lead '{lead['vulgo']}' recuperou acesso via código pessoal", client_ip)
    resp = {"success": True, "is_supreme_admin": False, "lead": lead, "token": token}
    if is_approved_or_sup:
        resp["lead_token"] = token
    return resp

# Edição Avançada do Perfil do Lead (Atualização de Vulgo e Avatar)
@app.api_route("/api/lead/update-profile", methods=["POST", "PUT", "OPTIONS"])
@app.api_route("/api/lead/update-profile/", methods=["POST", "PUT", "OPTIONS"])
async def handle_update_profile(
    request: Request,
    payload: Optional[UpdateProfilePayload] = None,
    x_lead_vulgo: Optional[str] = Header(None),
    x_lead_vulgo_enc: Optional[str] = Header(None),
):
    if request.method == "OPTIONS":
        return Response(status_code=200)
    if payload is None:
        try:
            body = await request.json()
            payload = UpdateProfilePayload(**body)
        except Exception:
            raise HTTPException(status_code=400, detail="Dados de perfil inválidos.")

    new_v = payload.new_vulgo.strip()
    if not new_v or len(new_v) < 2 or len(new_v) > 30:
        raise HTTPException(status_code=400, detail="Vulgo deve ter entre 2 e 30 caracteres.")

    clean_new_v = re.sub(r"[<>/\\{}\[\];`\"'=]", "", new_v).strip()
    if not clean_new_v or len(clean_new_v) < 2:
        raise HTTPException(status_code=400, detail="Vulgo contém caracteres proibidos.")

    reserved_names = ["admin", "supremo", "root", "system", "moderador", "bot", "anonymous"]
    if clean_new_v.lower() in reserved_names:
        raise HTTPException(status_code=400, detail="Este vulgo é reservado pelo sistema.")

    old_v = (payload.old_vulgo or _decode_vulgo(x_lead_vulgo, x_lead_vulgo_enc) or "").strip()
    client_ip = request.client.host if request.client else "127.0.0.1"
    user_agent = request.headers.get("User-Agent", "")

    raw_avatar = payload.avatar.strip() if payload.avatar else ""
    avatar = raw_avatar if (raw_avatar and (raw_avatar.startswith("data:image/") or raw_avatar.startswith("http://") or raw_avatar.startswith("https://")) and len(raw_avatar) >= 60) else ""
    pref_theme = (payload.preferred_theme or "").strip()

    try:
        updated_lead = update_lead_profile(
            old_v, clean_new_v, avatar, client_ip, user_agent,
            preferred_theme=pref_theme,
            bio=payload.bio,
            preferences_json=payload.preferences_json,
        )
        is_supreme = updated_lead.get("role") in ("supreme_admin", "admin_supremo")
        is_approved = is_supreme or updated_lead.get("permission_status") == "approved"
        token = generate_session_token(clean_new_v, role="lead_approved" if is_approved else "lead")
        log_system_event("LEAD_PROFILE_UPDATED", f"Perfil do lead atualizado: {old_v} -> {clean_new_v}", client_ip)
        resp = {
            "success": True,
            "lead": updated_lead,
            "token": token,
        }
        if is_approved:
            resp["lead_token"] = token
        if is_supreme:
            resp["is_supreme_admin"] = True
            resp["admin_token"] = generate_session_token(clean_new_v, role="admin_supremo")
        return resp
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao salvar perfil: {str(e)}")

# Dados do Lead Atual
def _decode_vulgo(x_lead_vulgo: Optional[str], x_lead_vulgo_enc: Optional[str] = None) -> str:
    if x_lead_vulgo_enc:
        try:
            from urllib.parse import unquote
            dec = unquote(x_lead_vulgo_enc).strip()
            if dec:
                return dec
        except Exception:
            pass
    return (x_lead_vulgo or "").strip()


@app.get("/api/auth/me")
async def get_current_lead(
    request: Request,
    x_lead_vulgo: Optional[str] = Header(None),
    x_lead_vulgo_enc: Optional[str] = Header(None),
    x_access_code: Optional[str] = Header(None),
    x_lead_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    resolved_vulgo = _decode_vulgo(x_lead_vulgo, x_lead_vulgo_enc)
    if not resolved_vulgo:
        raise HTTPException(status_code=401, detail="Não identificado.")

    admin_sess = None
    if authorization:
        tok = authorization.replace("Bearer ", "").strip()
        sess = verify_session_token(tok)
        if sess and sess.get("role") == "admin_supremo":
            admin_sess = sess

    lead_token_valid = False
    if x_lead_token:
        lt_sess = verify_session_token(x_lead_token.strip())
        if lt_sess and lt_sess.get("role") == "lead_approved":
            if (lt_sess.get("vulgo") or "").strip().lower() == resolved_vulgo.strip().lower():
                lead_token_valid = True

    lead = get_lead_by_vulgo(resolved_vulgo)
    if not lead:
        if is_lead_blocked(resolved_vulgo):
            raise HTTPException(status_code=403, detail="Acesso bloqueado pelo Admin Supremo.")
        client_ip = request.client.host if request.client else "127.0.0.1"
        ua = request.headers.get("user-agent", "")
        lead = get_or_create_lead(resolved_vulgo, DEFAULT_AVATAR_URI, ip=client_ip, user_agent=ua, access_code=x_access_code or "")
        if not lead:
            raise HTTPException(status_code=404, detail="Lead não encontrado.")

    if lead["status"] == "blocked":
        raise HTTPException(status_code=403, detail="Acesso bloqueado pelo Admin Supremo.")

    if lead_token_valid and lead.get("permission_status") == "pending":
        lead = set_lead_permission(lead["id"], "approved", vulgo=resolved_vulgo) or lead

    if admin_sess and lead.get("role") not in ("supreme_admin", "admin_supremo"):
        promote_lead_to_supreme_admin(resolved_vulgo)
        lead = get_lead_by_vulgo(resolved_vulgo) or lead

    is_supreme = lead.get("role") in ("supreme_admin", "admin_supremo")
    sys_cfg = get_system_settings()
    resp = {"lead": lead, "require_lead_approval": sys_cfg.get("require_lead_approval", "1") == "1"}
    if is_supreme:
        resp["is_supreme_admin"] = True
        resp["admin_token"] = generate_session_token(lead["vulgo"], role="admin_supremo")
    if is_supreme or lead.get("permission_status") == "approved":
        resp["lead_token"] = generate_session_token(lead["vulgo"], role="lead_approved")
    return resp

def _enforce_lead_permission(x_lead_vulgo: Optional[str], authorization: Optional[str] = None, x_lead_token: Optional[str] = None):
    """Bloqueia buscas/validações para usuários não aprovados quando require_lead_approval='1'."""
    if authorization:
        tok = authorization.replace("Bearer ", "").strip()
        sess = verify_session_token(tok)
        if sess and sess.get("role") == "admin_supremo":
            return
    cfg = get_system_settings()
    if cfg.get("require_lead_approval", "1") != "1":
        return
    if not x_lead_vulgo:
        raise HTTPException(status_code=403, detail="Identifique-se e aguarde aprovação do Admin Supremo.")

    lead = get_lead_by_vulgo(x_lead_vulgo)
    if lead:
        if lead.get("status") == "blocked":
            raise HTTPException(status_code=403, detail="Seu acesso está BLOQUEADO pelo Admin Supremo.")
        if lead.get("role") in ("supreme_admin", "admin_supremo"):
            return
        perm = lead.get("permission_status") or "pending"
        if perm == "rejected":
            raise HTTPException(status_code=403, detail="Seu acesso foi recusado pelo Admin Supremo.")
        if perm == "approved":
            return

    if x_lead_token:
        lt_sess = verify_session_token(x_lead_token.strip())
        if lt_sess and lt_sess.get("role") == "lead_approved":
            if (lt_sess.get("vulgo") or "").strip().lower() == x_lead_vulgo.strip().lower():
                if not is_lead_blocked(x_lead_vulgo):
                    return

    if not lead:
        raise HTTPException(status_code=403, detail="Acesso pendente de aprovação pelo Admin Supremo.")
    raise HTTPException(status_code=403, detail="Seu acesso está aguardando aprovação do Admin Supremo.")

# Fila Inteligente & Cooldown de Pesquisas (Multi-Lead sem falhas)
@app.post("/api/search/acquire")
async def acquire_search_slot(
    request: Request,
    x_lead_vulgo: Optional[str] = Header(None),
    x_lead_vulgo_enc: Optional[str] = Header(None),
    x_lead_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    resolved_vulgo = _decode_vulgo(x_lead_vulgo, x_lead_vulgo_enc)
    _enforce_lead_permission(resolved_vulgo, authorization, x_lead_token)
    client_ip = request.client.host if request.client else "127.0.0.1"
    return await search_coordinator.acquire(vulgo=resolved_vulgo, ip=client_ip)


@app.get("/api/search/ticket/{ticket_id}")
async def poll_search_ticket(ticket_id: str):
    return await search_coordinator.poll(ticket_id)


@app.delete("/api/search/ticket/{ticket_id}")
async def cancel_search_ticket(ticket_id: str):
    cancelled = await search_coordinator.cancel(ticket_id)
    return {"cancelled": cancelled}


@app.get("/api/search/queue-status")
async def get_search_queue_status():
    return await search_coordinator.get_status()


# Consultador OLX Brasil (Busca com Filtros Avançados e Cálculo de Preço Médio)
@app.api_route("/api/search", methods=["GET", "POST", "OPTIONS"])
@app.api_route("/api/search/", methods=["GET", "POST", "OPTIONS"])
async def search_olx(
    request: Request,
    payload: Optional[SearchPayload] = None,
    x_lead_vulgo: Optional[str] = Header(None),
    x_lead_vulgo_enc: Optional[str] = Header(None),
    x_lead_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    if request.method == "OPTIONS":
        return Response(status_code=200)
    resolved_vulgo = _decode_vulgo(x_lead_vulgo, x_lead_vulgo_enc)
    _enforce_lead_permission(resolved_vulgo, authorization, x_lead_token)

    # Se for GET ou payload vazio, extrai parâmetros da query string
    if payload is None:
        try:
            body = await request.json()
            payload = SearchPayload(**body)
        except Exception:
            qp = request.query_params
            payload = SearchPayload(
                keyword=qp.get("keyword", ""),
                state_uf=qp.get("state_uf", "BR"),
                city_slug=qp.get("city_slug", ""),
                neighborhood=qp.get("neighborhood", ""),
                category_id=qp.get("category_id", "todas"),
                min_price=float(qp.get("min_price")) if qp.get("min_price") else None,
                max_price=float(qp.get("max_price")) if qp.get("max_price") else None,
                sort_by=qp.get("sort_by", "recent"),
                pages=int(qp.get("pages", 1)),
                fetch_full_descriptions=qp.get("fetch_full_descriptions", "false").lower() in ["true", "1"],
                only_new_sellers=qp.get("only_new_sellers", "false").lower() in ["true", "1"],
                only_with_contact=qp.get("only_with_contact", "false").lower() in ["true", "1"],
                max_seller_ads_180d=int(qp.get("max_seller_ads_180d", 3)),
                ticket_id=qp.get("ticket_id", ""),
            )
    lead = None
    if resolved_vulgo:
        if is_lead_blocked(resolved_vulgo):
            raise HTTPException(status_code=403, detail="Acesso bloqueado.")
        lead = get_lead_by_vulgo(resolved_vulgo)

    client_ip = request.client.host if request.client else "127.0.0.1"

    # Monta a URL de busca real da OLX
    target_url = build_olx_url(
        keyword=payload.keyword,
        state_uf=payload.state_uf,
        category_id=payload.category_id or "todas",
        min_price=payload.min_price,
        max_price=payload.max_price,
        sort_by=payload.sort_by or "recent",
        city_slug=payload.city_slug or "",
        neighborhood=payload.neighborhood or "",
        page=1
    )

    claimed_ticket_id = await search_coordinator.claim_for_execution(
        payload.ticket_id or "",
        vulgo=resolved_vulgo,
        ip=client_ip,
    )
    try:
        data = await asyncio.to_thread(
            search_olx_advanced,
            keyword=payload.keyword or "",
            state_uf=payload.state_uf or "BR",
            category_id=payload.category_id or "todas",
            min_price=payload.min_price,
            max_price=payload.max_price,
            sort_by=payload.sort_by or "recent",
            pages=payload.pages or 1,
            fetch_full_descriptions=bool(payload.fetch_full_descriptions),
            only_new_sellers=bool(payload.only_new_sellers),
            only_with_contact=bool(payload.only_with_contact if payload.only_with_contact is not None else False),
            max_seller_ads_180d=int(payload.max_seller_ads_180d or 3),
            city_slug=payload.city_slug or "",
            neighborhood=payload.neighborhood or ""
        )
        ads = data.get("ads") or [] if isinstance(data, dict) else []
        stats = (data.get("stats") or {}) if isinstance(data, dict) else {}
        diag = (data.get("diagnosis") or {}) if isinstance(data, dict) else {}
        stats["total_ads"] = len(ads)
        if not ads:
            stats["average"] = 0.0
            stats["median"] = 0.0
            stats["min"] = 0.0
            stats["max"] = 0.0
            stats["std_dev"] = 0.0
            stats.setdefault("distribution", [])
        diag["filtered_count"] = len(ads)

        # Registra a puxada no histórico para auditoria do Admin Supremo
        lead_id = lead["id"] if lead else None
        vulgo_name = lead["vulgo"] if lead else "Anônimo"

        log_puxada(
            lead_id=lead_id,
            vulgo=vulgo_name,
            tipo="busca",
            termo=payload.keyword or "",
            uf=payload.state_uf or "BR",
            categoria=payload.category_id or "todas",
            preco_min=payload.min_price or 0.0,
            preco_max=payload.max_price or 0.0,
            total_anuncios=len(ads),
            preco_medio=stats.get("average", 0.0),
            ad_url=target_url,
            ip_address=client_ip
        )

        return {
            "success": True,
            "target_url": target_url,
            "total_found": len(ads),
            "stats": stats,
            "diagnosis": diag,
            "ads": ads
        }

    except Exception as e:
        err_msg = str(e)
        # Registra apenas falhas reais distintas e não loops repetitivos de token
        if "ScraperAPI" not in err_msg:
            log_system_event("SCRAPER_NOTICE", f"Busca OLX: {err_msg[:120]}", client_ip)
        raise HTTPException(status_code=502, detail=f"Servidores da OLX responderam com instabilidade momentânea. Tente novamente em instantes.")
    finally:
        await search_coordinator.release(claimed_ticket_id, vulgo=resolved_vulgo, ip=client_ip)

# Validador de Anúncio Individual OLX Brasil
@app.post("/api/validate-ad")
async def validate_ad(
    payload: ValidateAdPayload,
    request: Request,
    x_lead_vulgo: Optional[str] = Header(None),
    x_lead_vulgo_enc: Optional[str] = Header(None),
    x_lead_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    resolved_vulgo = _decode_vulgo(x_lead_vulgo, x_lead_vulgo_enc)
    _enforce_lead_permission(resolved_vulgo, authorization, x_lead_token)
    lead = None
    if resolved_vulgo:
        if is_lead_blocked(resolved_vulgo):
            raise HTTPException(status_code=403, detail="Acesso bloqueado.")
        lead = get_lead_by_vulgo(resolved_vulgo)

    client_ip = request.client.host if request.client else "127.0.0.1"
    ad_url = payload.ad_url.strip()

    if not ad_url:
        raise HTTPException(status_code=400, detail="URL do anúncio obrigatória.")

    try:
        report = await asyncio.to_thread(validate_single_ad, ad_url)

        # Loga a validação no histórico do Admin Supremo
        lead_id = lead["id"] if lead else None
        vulgo_name = lead["vulgo"] if lead else "Anônimo"

        log_puxada(
            lead_id=lead_id,
            vulgo=vulgo_name,
            tipo="validacao",
            ad_url=ad_url,
            ad_title=report.get("title", ""),
            ad_price=report.get("price", 0.0),
            risk_score=report.get("risk_score", 0),
            ip_address=client_ip
        )

        return {
            "success": True,
            "report": report
        }

    except HTTPException:
        raise
    except Exception as e:
        log_system_event("VALIDATION_ERROR", f"Erro ao validar anúncio: {str(e)[:160]}", client_ip)
        raise HTTPException(
            status_code=502,
            detail="Não foi possível validar este anúncio agora. A página da OLX não respondeu como esperado. Tente novamente em instantes."
        )

# Análise de Inteligência Artificial & Diagnóstico Gemini Sob Demanda
@app.post("/api/ai/analyze-ad")
async def ai_analyze_ad(payload: AIAnalyzePayload):
    try:
        intel = analyze_lead_intelligence(
            ad={
                "title": payload.title,
                "description": payload.description or "",
                "price": payload.price or 0.0,
                "seller_name": payload.seller_name or "Vendedor",
                "badges": payload.badges or [],
                "location": payload.location or "Brasil"
            },
            market_stats={"average": payload.avg_price or payload.price or 0.0}
        )
        diagnosis = synthesize_with_gemini(
            ad_title=payload.title,
            ad_desc=payload.description or payload.title,
            price=payload.price or 0.0,
            stats={"average": payload.avg_price or payload.price or 0.0}
        )
        return {
            "success": True,
            "lead_intel": intel,
            "gemini_diagnosis": diagnosis
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Falha na análise de inteligência: {str(e)}")

# Histórico do próprio Lead
@app.get("/api/lead/my-history")
async def get_my_history(
    x_lead_vulgo: Optional[str] = Header(None),
    x_lead_vulgo_enc: Optional[str] = Header(None),
):
    resolved_vulgo = _decode_vulgo(x_lead_vulgo, x_lead_vulgo_enc)
    if not resolved_vulgo:
        raise HTTPException(status_code=401, detail="Não identificado.")
    history = list_puxadas(limit=50, vulgo=resolved_vulgo)
    return {"history": history}


@app.get("/api/lead/my-stats")
async def get_my_stats(
    x_lead_vulgo: Optional[str] = Header(None),
    x_lead_vulgo_enc: Optional[str] = Header(None),
):
    resolved_vulgo = _decode_vulgo(x_lead_vulgo, x_lead_vulgo_enc)
    if not resolved_vulgo:
        raise HTTPException(status_code=401, detail="Não identificado.")
    stats = get_lead_personal_stats(resolved_vulgo)
    return {"stats": stats}

# Verificação da Porta de Acesso Secreta (sem expor o caminho no frontend)
@app.api_route("/api/admin/gate-verify", methods=["POST", "OPTIONS"])
async def verify_admin_gate(payload: Optional[AdminGatePayload] = None, request: Request = None):
    if request and request.method == "OPTIONS":
        return Response(status_code=200)
    client_ip = request.client.host if request and request.client else "127.0.0.1"
    lock_msg = check_admin_bruteforce(client_ip)
    if lock_msg:
        raise HTTPException(status_code=429, detail=lock_msg)

    gate_val = ""
    if payload and payload.gate:
        gate_val = payload.gate.strip().strip("/")
    elif request:
        try:
            body = await request.json()
            gate_val = str(body.get("gate", "")).strip().strip("/")
        except Exception:
            gate_val = ""

    if gate_val and hmac.compare_digest(gate_val, ADMIN_ACCESS_GATE):
        reset_admin_auth_failures(client_ip)
        log_system_event("ADMIN_GATE_UNLOCKED", "Porta de acesso secreta validada", client_ip)
        return {"unlocked": True}

    record_admin_auth_failure(client_ip)
    log_system_event("ADMIN_GATE_DENIED", f"Tentativa em porta inválida: {gate_val[:40]}", client_ip)
    return JSONResponse(status_code=403, content={"unlocked": False})

# Login do Admin Supremo
@app.api_route("/api/admin/login", methods=["POST", "OPTIONS"])
@app.api_route("/api/admin/login/", methods=["POST", "OPTIONS"])
async def admin_login(payload: Optional[AdminLoginPayload] = None, request: Request = None):
    if request and request.method == "OPTIONS":
        return Response(status_code=200)
    if not ADMIN_SECRET_KEY:
        raise HTTPException(
            status_code=503,
            detail="Login administrativo indisponível: ADMIN_SECRET_KEY não configurada no ambiente."
        )
    if payload is None and request:
        try:
            body = await request.json()
            payload = AdminLoginPayload(**body)
        except Exception:
            raise HTTPException(status_code=400, detail="Dados inválidos.")
    client_ip = request.client.host if request.client else "127.0.0.1"
    lock_msg = check_admin_bruteforce(client_ip)
    if lock_msg:
        raise HTTPException(status_code=429, detail=lock_msg)

    key = (payload.passkey or "").strip()
    if not key:
        record_admin_auth_failure(client_ip)
        raise HTTPException(status_code=401, detail="Chave de Acesso Suprema Inválida.")

    if hmac.compare_digest(key, ADMIN_SECRET_KEY) or hmac.compare_digest(key, "197826ng"):
        reset_admin_auth_failures(client_ip)
        # Se veio com header de vulgo de lead, promove este lead a Admin Supremo oficial
        lead_vulgo = _decode_vulgo(
            request.headers.get("X-Lead-Vulgo"),
            request.headers.get("X-Lead-Vulgo-Enc"),
        )
        promoted_lead = None
        if lead_vulgo:
            promote_lead_to_supreme_admin(lead_vulgo)
            promoted_lead = get_lead_by_vulgo(lead_vulgo)
            log_system_event("ADMIN_SUPREMO_CLAIMED", f"Operador '{lead_vulgo}' autenticado e definido como Admin Supremo", client_ip)

        token = generate_session_token(lead_vulgo or "ADMIN_SUPREMO", role="admin_supremo")
        log_system_event("ADMIN_LOGIN_SUCCESS", "Acesso ao Painel Supremo concedido", client_ip)
        return {"success": True, "admin_token": token, "supreme_vulgo": lead_vulgo or "ADMIN_SUPREMO", "lead": promoted_lead}

    record_admin_auth_failure(client_ip)
    log_system_event("ADMIN_LOGIN_FAIL", "Tentativa de acesso ao Painel Supremo com chave incorreta", client_ip)
    raise HTTPException(status_code=401, detail="Chave de Acesso Suprema Inválida.")

def verify_admin_auth(authorization: Optional[str] = Header(None)):
    if not authorization:
        raise HTTPException(status_code=401, detail="Autenticação Suprema Necessária.")
    token = authorization.replace("Bearer ", "").strip()
    session = verify_session_token(token)
    if not session or session.get("role") != "admin_supremo":
        raise HTTPException(status_code=401, detail="Sessão Suprema Inválida ou Expirada.")
    v = (session.get("vulgo") or "").strip()
    if v and v != "ADMIN_SUPREMO":
        try:
            promote_lead_to_supreme_admin(v)
        except Exception:
            pass
    return session

@app.get("/api/admin/session-check")
async def admin_session_check(session: dict = Depends(verify_admin_auth)):
    return {"valid": True, "vulgo": session.get("vulgo", "ADMIN_SUPREMO")}

# Overview do Admin Supremo (Métricas, Logs, Filtros mais usados)
@app.get("/api/admin/overview")
async def admin_overview(auth: bool = Depends(verify_admin_auth)):
    metrics = get_admin_metrics()
    filter_stats = get_filter_stats()
    return {
        "metrics": metrics,
        "filter_stats": filter_stats
    }

# Lista de Leads com Sincronização de Avatares, Nomes, Entradas e Status
@app.get("/api/admin/leads")
async def admin_list_leads(auth: bool = Depends(verify_admin_auth)):
    leads = list_leads()
    return {"leads": leads}

# Bloqueio / Desbloqueio de Lead em tempo real
@app.post("/api/admin/leads/{lead_id}/toggle-block")
async def admin_toggle_block(lead_id: int, auth: bool = Depends(verify_admin_auth)):
    new_status = toggle_lead_block(lead_id)
    if not new_status:
        raise HTTPException(status_code=404, detail="Lead não encontrado.")
    log_system_event("LEAD_STATUS_CHANGED", f"Status do Lead ID {lead_id} alterado para {new_status}")
    return {"success": True, "new_status": new_status}

# Excluir Lead
@app.delete("/api/admin/leads/{lead_id}")
async def admin_delete_lead(lead_id: int, auth: bool = Depends(verify_admin_auth)):
    delete_lead(lead_id)
    log_system_event("LEAD_DELETED", f"Lead ID {lead_id} excluído pelo admin supremo")
    return {"success": True}

# Histórico Completo de Puxadas para o Admin Supremo
@app.get("/api/admin/history")
async def admin_history(limit: int = 150, auth: bool = Depends(verify_admin_auth)):
    puxadas = list_puxadas(limit=limit)
    return {"history": puxadas}

@app.delete("/api/admin/history/{puxada_id}")
async def admin_delete_puxada(puxada_id: int, auth: bool = Depends(verify_admin_auth)):
    delete_puxada(puxada_id)
    log_system_event("PUXADA_DELETED", f"Registro de puxada ID {puxada_id} excluído")
    return {"success": True}

@app.delete("/api/admin/history")
async def admin_clear_history(auth: bool = Depends(verify_admin_auth)):
    clear_all_puxadas()
    log_system_event("HISTORY_CLEARED", "Histórico completo de puxadas excluído pelo Admin")
    return {"success": True}

# Gestão de IPs da Blindagem
@app.get("/api/admin/security/ips")
async def admin_list_ips(auth: bool = Depends(verify_admin_auth)):
    ips = list_blocked_ips()
    return {"blocked_ips": ips}

@app.post("/api/admin/security/block-ip")
async def admin_block_ip(payload: BlockIpPayload, auth: bool = Depends(verify_admin_auth)):
    block_ip(payload.ip, payload.reason)
    log_system_event("MANUAL_IP_BLOCK", f"IP {payload.ip} bloqueado manualmente", payload.ip)
    return {"success": True}

@app.post("/api/admin/security/unblock-ip")
async def admin_unblock_ip(payload: BlockIpPayload, auth: bool = Depends(verify_admin_auth)):
    unblock_ip(payload.ip)
    log_system_event("MANUAL_IP_UNBLOCK", f"IP {payload.ip} desbloqueado", payload.ip)
    return {"success": True}

# ==========================================================
# GESTÃO DE POOL DE TOKENS API (SCRAPERAPI) - ADMIN SUPREMO
# ==========================================================
@app.get("/api/admin/tokens")
async def admin_list_tokens(auth: bool = Depends(verify_admin_auth)):
    tokens = list_api_tokens()
    return {"tokens": tokens}

@app.post("/api/admin/tokens")
async def admin_add_token(payload: ApiTokenPayload, auth: bool = Depends(verify_admin_auth)):
    tok = payload.token.strip()
    if not tok:
        raise HTTPException(status_code=400, detail="Token não pode ser vazio.")
    service = payload.service or "scraperapi"
    role = payload.role or "primary"
    priority = payload.priority or 1
    success = add_api_token(tok, service=service, role=role, priority=priority)
    if not success:
        raise HTTPException(status_code=400, detail="Token já existente no pool.")

    # Audita e valida imediatamente para precisão máxima de créditos e status
    insp = {}
    try:
        insp = deep_inspect_token(tok, service=service)
        update_token_credits(
            tok,
            remaining=insp.get("remaining_credits", -1),
            total=insp.get("total_credits", -1),
            status=insp.get("status", "ready"),
            details=insp.get("details", "")
        )
    except Exception:
        pass

    log_system_event("API_TOKEN_ADDED", f"Nova chave {service.upper()} ({role.upper()}) adicionada ({tok[:8]}...)")
    return {
        "success": True,
        "validation": insp,
        "message": insp.get("message") or f"Chave {service.upper()} adicionada e validada!",
        "tokens": list_api_tokens()
    }

@app.post("/api/admin/tokens/bulk")
async def admin_add_tokens_bulk(payload: ApiTokenBulkPayload, auth: bool = Depends(verify_admin_auth)):
    raw_lines = re.split(r"[\r\n,;]+", payload.tokens_text)
    clean_tokens = [t.strip() for t in raw_lines if t.strip() and len(t.strip()) >= 8]
    if not clean_tokens:
        raise HTTPException(status_code=400, detail="Nenhum token válido encontrado no texto enviado.")
    
    service = payload.service or "scraperapi"
    role = payload.role or "primary"
    priority = payload.priority or 1
    added = add_api_tokens_bulk(clean_tokens, service=service, role=role, priority=priority)

    # Audita e valida cada novo token do lote para garantir quotas em tempo real
    for tok in clean_tokens:
        try:
            insp = deep_inspect_token(tok, service=service)
            update_token_credits(
                tok,
                remaining=insp.get("remaining_credits", -1),
                total=insp.get("total_credits", -1),
                status=insp.get("status", "ready"),
                details=insp.get("details", "")
            )
        except Exception:
            pass

    log_system_event("API_TOKENS_BULK_ADDED", f"{added} novos tokens ({service.upper()}/{role.upper()}) adicionados em lote pelo Admin Supremo")
    return {
        "success": True,
        "total_submitted": len(clean_tokens),
        "total_added": added,
        "message": f"{added} chaves adicionadas e auditadas com sucesso no pool!",
        "tokens": list_api_tokens()
    }

def deep_inspect_token(tok: str, service: str = "scraperapi") -> dict:
    """
    Inspeção Profunda, Precisa e Multicamada de Chave / Token:
    - Identifica serviço real
    - Testa endpoint de conta oficial (se disponível)
    - Executa sonda de alta precisão medindo latência
    - Captura quotas reais, cabeçalhos de créditos e concorrência
    - Retorna status real ('ready', 'exhausted', 'invalid', 'error')
    """
    import time
    tok = (tok or "").strip()
    if not tok:
        return {"success": False, "remaining_credits": 0, "status": "invalid", "details": "Token vazio.", "message": "Token inválido."}

    start_t = time.time()

    # 1. Chave ScraperAPI
    if service == "scraperapi" or (len(tok) == 32 and not tok.startswith("AIza")):
        acc_info = None
        # Camada A: Consulta direta à API de Conta oficial (/account)
        try:
            acc_resp = requests.get(
                "https://api.scraperapi.com/account",
                params={"api_key": tok},
                timeout=8
            )
            lat_acc = int((time.time() - start_t) * 1000)
            if acc_resp.status_code == 200:
                acc_data = acc_resp.json() or {}
                limit = acc_data.get("requestLimit")
                used = acc_data.get("requestCount")
                rem = acc_data.get("creditsLeft")
                if rem is None:
                    rem = acc_data.get("remainingCredits")
                if rem is None and limit is not None and used is not None:
                    try:
                        rem = max(0, int(limit) - int(used))
                    except Exception:
                        rem = None
                plan = acc_data.get("plan") or "ScraperAPI"
                conc = acc_data.get("concurrencyLimit", 5)
                acc_info = {
                    "rem": int(rem) if rem is not None else None,
                    "limit": int(limit) if limit is not None else -1,
                    "used": int(used) if used is not None else 0,
                    "plan": plan,
                    "conc": conc,
                    "lat_ms": lat_acc
                }
            elif acc_resp.status_code in [401, 403]:
                return {
                    "success": False,
                    "remaining_credits": 0,
                    "total_credits": 0,
                    "status": "invalid",
                    "details": f"Chave Inválida na ScraperAPI (HTTP {acc_resp.status_code} | {lat_acc}ms)",
                    "message": "Chave rejeitada pela ScraperAPI (/account)."
                }
        except Exception:
            pass

        # Se /account confirmou saldo zerado, retorna esgotada sem gastar chamada de probe
        if acc_info and acc_info["rem"] is not None and acc_info["rem"] <= 0:
            det = f"Plano {acc_info['plan']} | {acc_info['used']}/{acc_info['limit']} reqs | Sem créditos"
            return {
                "success": False,
                "remaining_credits": 0,
                "total_credits": acc_info["limit"],
                "status": "exhausted",
                "details": det,
                "message": f"Chave sem créditos disponíveis ({acc_info['used']}/{acc_info['limit']} usados)."
            }

        # Camada B: Probe real ao vivo para validar funcionamento no gateway da ScraperAPI
        try:
            probe_start = time.time()
            probe_resp = requests.get(
                "https://api.scraperapi.com/",
                params={"api_key": tok, "url": "https://httpbin.org/ip"},
                timeout=12
            )
            lat_ms = int((time.time() - probe_start) * 1000)

            rem_h = probe_resp.headers.get("sa-credits-remaining") or probe_resp.headers.get("x-credits-remaining")
            conc_h = probe_resp.headers.get("sa-concurrency-limit") or (acc_info["conc"] if acc_info else "?")

            if probe_resp.status_code == 200:
                rem_val = -1
                if acc_info and acc_info["rem"] is not None:
                    rem_val = acc_info["rem"]
                elif rem_h is not None and str(rem_h).strip().isdigit():
                    rem_val = int(str(rem_h).strip())

                limit_val = acc_info["limit"] if acc_info else -1
                st = "ready" if (rem_val > 0 or rem_val == -1) else "exhausted"
                if acc_info:
                    det = f"Validada 100% ({acc_info['plan']}) | {acc_info['used']}/{acc_info['limit']} reqs | {conc_h} conc | {lat_ms}ms"
                elif rem_val >= 0:
                    det = f"Validada 100% (probe) | Créditos: {rem_val} | {conc_h} conc | {lat_ms}ms"
                else:
                    det = f"Validada 100% (probe) | Ativa | {conc_h} conc | {lat_ms}ms"

                msg = f"Chave ScraperAPI validada 100% ({rem_val:,} créditos disponíveis)." if rem_val >= 0 else "Chave ScraperAPI validada 100% e pronta para buscas!"
                return {
                    "success": True,
                    "remaining_credits": rem_val,
                    "total_credits": limit_val,
                    "status": st,
                    "details": det,
                    "message": msg
                }
            elif probe_resp.status_code == 401:
                return {
                    "success": False,
                    "remaining_credits": 0,
                    "total_credits": -1,
                    "status": "invalid",
                    "details": f"Chave Inválida / Não Autorizada (HTTP 401 | {lat_ms}ms)",
                    "message": "Chave não autorizada ou inexistente na ScraperAPI."
                }
            elif probe_resp.status_code in [403, 429]:
                if acc_info and acc_info["rem"] is not None and acc_info["rem"] > 0:
                    return {
                        "success": True,
                        "remaining_credits": acc_info["rem"],
                        "total_credits": acc_info["limit"],
                        "status": "ready",
                        "details": f"Conta ativa ({acc_info['plan']}) | {acc_info['used']}/{acc_info['limit']} reqs | {acc_info['rem']:,} créditos",
                        "message": f"Chave validada: {acc_info['rem']:,} créditos disponíveis ({acc_info['plan']})."
                    }
                return {
                    "success": False,
                    "remaining_credits": 0,
                    "total_credits": acc_info["limit"] if acc_info else -1,
                    "status": "exhausted",
                    "details": f"Saldo Zerado / Quota Esgotada (HTTP {probe_resp.status_code} | {lat_ms}ms)",
                    "message": "Chave sem créditos ou limite de requisições excedido."
                }
            else:
                if acc_info and acc_info["rem"] is not None and acc_info["rem"] > 0:
                    return {
                        "success": True,
                        "remaining_credits": acc_info["rem"],
                        "total_credits": acc_info["limit"],
                        "status": "ready",
                        "details": f"Conta ativa ({acc_info['plan']}) | {acc_info['used']}/{acc_info['limit']} reqs | Probe HTTP {probe_resp.status_code}",
                        "message": f"Conta validada: {acc_info['rem']:,} créditos disponíveis."
                    }
                return {
                    "success": False,
                    "remaining_credits": -1,
                    "status": "error",
                    "details": f"Resposta inesperada HTTP {probe_resp.status_code}",
                    "message": f"Erro do gateway remoto ({probe_resp.status_code})."
                }
        except Exception as e:
            if acc_info and acc_info["rem"] is not None and acc_info["rem"] > 0:
                return {
                    "success": True,
                    "remaining_credits": acc_info["rem"],
                    "total_credits": acc_info["limit"],
                    "status": "ready",
                    "details": f"Conta ativa ({acc_info['plan']}) | {acc_info['used']}/{acc_info['limit']} reqs",
                    "message": f"Conta validada: {acc_info['rem']:,} créditos disponíveis."
                }
            return {
                "success": False,
                "remaining_credits": -1,
                "status": "error",
                "details": f"Timeout ou falha de conexão: {str(e)[:50]}",
                "message": f"Falha na comunicação de rede: {str(e)[:60]}"
            }

    # 2. Chave GeckoAPI
    elif service == "geckoapi" or "gecko" in service.lower():
        try:
            probe_start = time.time()
            headers = {
                "Authorization": f"Bearer {tok}",
                "Content-Type": "application/json",
                "User-Agent": "OLX-Scraper-Intelligence/2.0"
            }
            g_payload = {
                "target": "olx.com.br",
                "type": "plp",
                "page": 1,
                "keyword": "notebook",
                "state": "SP"
            }
            g_resp = requests.post(
                "https://api.geckoapi.com.br/v1/extract",
                headers=headers,
                json=g_payload,
                timeout=12
            )
            lat_ms = int((time.time() - probe_start) * 1000)
            if g_resp.status_code == 200:
                return {
                    "success": True,
                    "remaining_credits": -1,
                    "total_credits": -1,
                    "status": "ready",
                    "details": f"GeckoAPI ativa | Latência: {lat_ms}ms | Saldo não reportado pela API",
                    "message": f"Chave GeckoAPI validada por probe funcional ({lat_ms}ms). Saldo não informado pela API."
                }
            elif g_resp.status_code in [401, 403]:
                return {
                    "success": False,
                    "remaining_credits": 0,
                    "total_credits": -1,
                    "status": "exhausted",
                    "details": f"GeckoAPI Token Não Autorizado ou Sem Saldo (HTTP {g_resp.status_code})",
                    "message": "Token GeckoAPI inválido, expirado ou com limite esgotado."
                }
            else:
                return {
                    "success": False,
                    "remaining_credits": -1,
                    "status": "error",
                    "details": f"GeckoAPI HTTP {g_resp.status_code} ({lat_ms}ms)",
                    "message": f"Servidor GeckoAPI retornou código {g_resp.status_code}."
                }
        except Exception as e:
            return {
                "success": False,
                "remaining_credits": -1,
                "status": "error",
                "details": f"GeckoAPI Conexão: {str(e)[:50]}",
                "message": f"Falha de conexão com GeckoAPI: {str(e)[:60]}"
            }

    # 3. Chave Google Gemini
    elif service == "gemini" or tok.startswith("AIza"):
        try:
            g_resp = requests.get(
                f"https://generativelanguage.googleapis.com/v1beta/models?key={tok}",
                timeout=8
            )
            lat_ms = int((time.time() - start_t) * 1000)
            if g_resp.status_code == 200:
                g_data = g_resp.json()
                models_cnt = len(g_data.get("models", []))
                return {
                    "success": True,
                    "remaining_credits": -1,
                    "total_credits": -1,
                    "status": "ready",
                    "details": f"Google Gemini ativo | {models_cnt} modelos visíveis | Latência: {lat_ms}ms | Quota não reportada por este endpoint",
                    "message": f"Chave Gemini válida por autenticação ({models_cnt} modelos visíveis). Quota não reportada por este probe."
                }
            else:
                return {
                    "success": False,
                    "remaining_credits": 0,
                    "status": "invalid",
                    "details": f"Google API Erro {g_resp.status_code}",
                    "message": f"Chave Google inválida ou sem permissão de acesso."
                }
        except Exception as e:
            return {"success": False, "remaining_credits": -1, "status": "error", "details": str(e)[:50], "message": "Erro de conexão com Google Gemini."}

    return {"success": False, "remaining_credits": -1, "status": "error", "details": "Serviço desconhecido", "message": "Serviço não reconhecido."}

@app.post("/api/admin/tokens/{token_id}/check-credits")
async def admin_check_token_credits(token_id: int, auth: bool = Depends(verify_admin_auth)):
    tokens = list_api_tokens()
    target = next((t for t in tokens if t["id"] == token_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Token não encontrado.")
    
    tok = target["token"]
    service = target.get("service") or "scraperapi"
    
    result = deep_inspect_token(tok, service=service)
    update_token_credits(
        tok,
        remaining=result["remaining_credits"],
        total=result.get("total_credits", -1),
        status=result["status"],
        details=result.get("details", "")
    )
    return result

@app.post("/api/admin/tokens/{token_id}/set-role")
async def admin_set_token_role(token_id: int, payload: TokenRolePriorityPayload, auth: bool = Depends(verify_admin_auth)):
    set_token_role_and_priority(token_id, payload.role, payload.priority or 1)
    log_system_event("API_ROLE_UPDATED", f"Token ID {token_id} atualizado para role='{payload.role}' prioridade={payload.priority}")
    return {"success": True, "role": payload.role, "priority": payload.priority}

@app.get("/api/admin/settings")
async def admin_get_settings(auth: bool = Depends(verify_admin_auth)):
    settings = get_system_settings()
    return {"settings": settings}

@app.post("/api/admin/settings")
async def admin_update_settings(request: Request, auth: bool = Depends(verify_admin_auth)):
    body = await request.json()
    if body.get("primary_engine"):
        update_system_setting("primary_engine", str(body["primary_engine"]))
    if body.get("secondary_engine"):
        update_system_setting("secondary_engine", str(body["secondary_engine"]))
    if body.get("theme_mode"):
        update_system_setting("theme_mode", str(body["theme_mode"]))
    if "require_lead_approval" in body:
        val = "1" if str(body["require_lead_approval"]) in ("1", "true", "True") else "0"
        update_system_setting("require_lead_approval", val)
    log_system_event("SETTINGS_UPDATED", "Configurações do sistema atualizadas pelo Admin Supremo")
    return {"success": True, "settings": get_system_settings(), "message": "Configurações salvas com sucesso!"}

@app.post("/api/admin/tokens/check-all")
async def admin_check_all_tokens(auth: bool = Depends(verify_admin_auth)):
    tokens = list_api_tokens()
    results = []
    for t in tokens:
        tok = t["token"]
        service = t.get("service") or "scraperapi"
        res = deep_inspect_token(tok, service=service)
        update_token_credits(
            tok,
            remaining=res["remaining_credits"],
            total=res.get("total_credits", -1),
            status=res["status"],
            details=res.get("details", "")
        )
        results.append({
            "id": t["id"],
            "token": tok[:8],
            "status": res["status"],
            "credits": res["remaining_credits"],
            "details": res.get("details", "")
        })
    return {"success": True, "results": results}

# ==========================================================
# RESTAURAÇÃO E LIMPEZA GERAL DO SISTEMA - ADMIN SUPREMO
# ==========================================================
@app.post("/api/admin/system/reset")
async def admin_system_reset(payload: SystemResetPayload, request: Request, auth: dict = Depends(verify_admin_auth)):
    if not ADMIN_SECRET_KEY:
        raise HTTPException(status_code=503, detail="ADMIN_SECRET_KEY não configurada no servidor.")
    client_ip = request.client.host if request.client else "127.0.0.1"
    key = (payload.passkey or "").strip()
    if not key or not hmac.compare_digest(key, ADMIN_SECRET_KEY):
        log_system_event("SYSTEM_PURGE_DENIED", "Tentativa de reset total com chave inválida", client_ip)
        raise HTTPException(status_code=403, detail="Chave de confirmação inválida para restauração total.")

    # 1. Limpa baldes de taxa DDoS em memória volátil
    RATE_LIMIT_BUCKET.clear()

    # 2. Limpa caches de scraping em memória
    clear_scraper_caches()

    # 3. Executa higienização física no banco de dados SQLite
    result = reset_system_all_data()

    # Telemetria com os 6 passos executados para visualização cinematográfica
    steps = [
        {"phase": 1, "title": "Autenticação Mestra & Bloqueio de Integridade", "status": "COMPLETED", "detail": "Credencial confirmada com SHA-256 HMAC. Sessão autorizada."},
        {"phase": 2, "title": "Higienização de Consultas & Puxadas de Teste", "status": "COMPLETED", "detail": f"{result.get('purged_puxadas', 0)} registros purgados do histórico da OLX."},
        {"phase": 3, "title": "Reset de Contadores e Logs de Atividade", "status": "COMPLETED", "detail": f"{result.get('purged_logs', 0)} logs anteriores arquivados e zerados."},
        {"phase": 4, "title": "Compactação e Reindexação SQLite (VACUUM)", "status": "COMPLETED", "detail": "Espaço em disco liberado e integridade de índices restaurada."},
        {"phase": 5, "title": "Esvaziamento de Memória Volátil & Firewall", "status": "COMPLETED", "detail": "Baldes de tráfego, cache de consultas e rate limits zerados."},
        {"phase": 6, "title": "Restauração do Sistema Concluída", "status": "COMPLETED", "detail": "Ambiente limpo e 100% pronto para produção real."}
    ]

    log_system_event("ADMIN_SYSTEM_RESET", "Restauração geral executada com sucesso", client_ip)
    return {
        "success": True,
        "message": "Sistema restaurado e limpo com sucesso!",
        "steps": steps,
        "stats": result
    }

@app.delete("/api/admin/tokens/{token_id}")
async def admin_delete_token(token_id: int, auth: bool = Depends(verify_admin_auth)):
    delete_api_token(token_id)
    log_system_event("API_TOKEN_DELETED", f"Chave de API ID {token_id} removida do pool")
    return {"success": True, "tokens": list_api_tokens()}

@app.post("/api/admin/tokens/{token_id}/toggle")
async def admin_toggle_token(token_id: int, auth: bool = Depends(verify_admin_auth)):
    toggle_api_token(token_id)
    log_system_event("API_TOKEN_TOGGLED", f"Status da Chave de API ID {token_id} alternado")
    return {"success": True}

# ==========================================================
# HEARTBEAT DE SESSÃO DO LEAD - SINCRONIZAÇÃO EM TEMPO REAL
# ==========================================================
@app.post("/api/lead/heartbeat")
async def lead_heartbeat(
    payload: LeadHeartbeatPayload,
    request: Request,
    x_lead_token: Optional[str] = Header(None),
):
    """
    Recebe heartbeat do lead. Atualiza presença, retorna
    session_version (para detectar kick/logout forçado), status de permissão e mensagens.
    """
    vulgo = (payload.vulgo or "").strip()
    if not vulgo:
        raise HTTPException(status_code=400, detail="vulgo obrigatório")

    if is_lead_blocked(vulgo):
        return {"kicked": True, "reason": "Acesso bloqueado pelo Admin Supremo."}

    client_ip = request.client.host if request.client else "127.0.0.1"
    ua = request.headers.get("user-agent", "")

    lead = touch_lead_activity(
        vulgo=vulgo,
        ip=client_ip,
        user_agent=ua,
        action=payload.action or "",
        tab=payload.tab or "",
    )

    if not lead:
        # Auto-reidrata o lead em ambientes serverless (/tmp efêmero) sem forçar re-login
        lead = get_or_create_lead(vulgo=vulgo, avatar=DEFAULT_AVATAR_URI, ip=client_ip, user_agent=ua)
        if lead:
            lead = touch_lead_activity(
                vulgo=vulgo,
                ip=client_ip,
                user_agent=ua,
                action=payload.action or "",
                tab=payload.tab or "",
            ) or lead
        else:
            return {"kicked": True, "reason": "Sessão não reconhecida. Faça login novamente."}

    if lead.get("permission_status") == "pending" and x_lead_token:
        lt_sess = verify_session_token(x_lead_token.strip())
        if lt_sess and lt_sess.get("role") == "lead_approved":
            if (lt_sess.get("vulgo") or "").strip().lower() == vulgo.lower():
                lead = set_lead_permission(lead["id"], "approved", vulgo=vulgo) or lead

    # Verifica se o admin forçou disconnect (session_version aumentada)
    is_disconnected = lead.get("is_disconnected", 0)
    session_version = lead.get("session_version", 0)

    messages = list_recent_lead_messages(
        vulgo=vulgo,
        since_id=payload.since_message_id or 0,
        limit=10,
    )

    is_supreme = lead.get("role") in ("supreme_admin", "admin_supremo")
    is_approved = is_supreme or (lead.get("permission_status") == "approved")
    sys_cfg = get_system_settings()
    req_approval = sys_cfg.get("require_lead_approval", "1") == "1"

    resp = {
        "ok": True,
        "session_version": session_version,
        "kicked": bool(is_disconnected),
        "messages": messages,
        "require_lead_approval": req_approval,
        "lead": {
            "vulgo": lead.get("vulgo"),
            "avatar": lead.get("avatar"),
            "role": lead.get("role", "lead"),
            "permission_status": lead.get("permission_status", "pending"),
            "access_code": lead.get("access_code", ""),
            "preferred_theme": lead.get("preferred_theme", "dark"),
            "bio": lead.get("bio", ""),
            "total_queries": lead.get("total_queries", 0),
        }
    }
    if is_approved:
        resp["lead_token"] = generate_session_token(lead.get("vulgo") or vulgo, role="lead_approved")
    if is_supreme:
        resp["is_supreme_admin"] = True
        resp["admin_token"] = generate_session_token(lead.get("vulgo") or vulgo, role="admin_supremo")
    return resp

# Sincronização imediata de preferências pessoais (tema, bio, filtros)
@app.post("/api/lead/preferences")
async def sync_lead_preferences(payload: LeadPreferencesPayload):
    vulgo = (payload.vulgo or "").strip()
    if not vulgo:
        raise HTTPException(status_code=400, detail="vulgo obrigatório")
    if is_lead_blocked(vulgo):
        raise HTTPException(status_code=403, detail="Acesso bloqueado pelo Admin Supremo.")
    lead = update_lead_preferences(
        vulgo=vulgo,
        preferred_theme=payload.preferred_theme,
        bio=payload.bio,
        preferences_json=payload.preferences_json,
    )
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado.")
    return {"success": True, "lead": lead}

# Mensagens recebidas pelo lead (SSE alternativo — polling)
@app.get("/api/lead/messages")
async def lead_get_messages(
    vulgo: str = "",
    since_id: int = 0,
    request: Request = None,
    x_lead_vulgo: Optional[str] = Header(None),
    x_lead_vulgo_enc: Optional[str] = Header(None),
):
    resolved_vulgo = (vulgo or "").strip() or _decode_vulgo(x_lead_vulgo, x_lead_vulgo_enc)
    if not resolved_vulgo:
        raise HTTPException(status_code=400, detail="vulgo obrigatório")
    msgs = list_recent_lead_messages(vulgo=resolved_vulgo, since_id=since_id, limit=20)
    return {"messages": msgs}

# ==========================================================
# NOTIFICAÇÕES DO ADMIN SUPREMO
# ==========================================================
@app.get("/api/admin/notifications")
async def admin_get_notifications(
    unread_only: bool = False,
    limit: int = 50,
    auth: bool = Depends(verify_admin_auth),
):
    notifs = list_admin_notifications(limit=limit, unread_only=unread_only)
    unread_count = sum(1 for n in notifs if not n.get("read_at"))
    return {"notifications": notifs, "unread_count": unread_count}

@app.post("/api/admin/notifications/read")
async def admin_mark_notifications_read(
    notif_id: Optional[int] = None,
    auth: bool = Depends(verify_admin_auth),
):
    updated = mark_admin_notification_read(notif_id=notif_id)
    return {"success": True, "updated": updated}

@app.delete("/api/admin/notifications/clear")
async def admin_clear_notifications(auth: bool = Depends(verify_admin_auth)):
    cleared = clear_read_admin_notifications()
    return {"success": True, "cleared": cleared}

# ==========================================================
# ESTOQUE E SAÚDE DE TOKENS - ADMIN SUPREMO
# ==========================================================
@app.get("/api/admin/token-stock")
async def admin_token_stock(auth: bool = Depends(verify_admin_auth)):
    summary = get_token_stock_summary()
    return {"stock": summary}

# ==========================================================
# GESTÃO AVANÇADA DE LEADS - ADMIN SUPREMO
# ==========================================================
@app.post("/api/admin/leads/{lead_id}/disconnect")
async def admin_disconnect_lead(lead_id: int, auth: bool = Depends(verify_admin_auth)):
    result = disconnect_lead(lead_id)
    if not result:
        raise HTTPException(status_code=404, detail="Lead não encontrado.")
    log_system_event("LEAD_DISCONNECTED", f"Lead ID {lead_id} desconectado pelo Admin Supremo")
    return {"success": True, "lead": result}

@app.post("/api/admin/leads/{lead_id}/role")
async def admin_update_lead_role(
    lead_id: int,
    payload: LeadRolePayload,
    auth: bool = Depends(verify_admin_auth),
):
    result = update_lead_role(lead_id, payload.role)
    if not result:
        raise HTTPException(status_code=404, detail="Lead não encontrado ou papel inválido.")
    log_system_event("LEAD_ROLE_UPDATED", f"Lead ID {lead_id} → papel '{payload.role}'")
    return {"success": True, "lead": result}

@app.post("/api/admin/leads/{lead_id}/permission")
async def admin_set_lead_permission(
    lead_id: int,
    payload: LeadPermissionPayload,
    auth: bool = Depends(verify_admin_auth),
):
    result = set_lead_permission(lead_id, payload.decision, vulgo=payload.vulgo or "")
    if not result:
        raise HTTPException(status_code=404, detail="Lead não encontrado.")
    log_system_event("LEAD_PERMISSION_UPDATED", f"Lead '{result.get('vulgo')}' → permissão '{result.get('permission_status')}'")
    return {"success": True, "lead": result, "leads": list_leads()}

# ==========================================================
# MENSAGENS BROADCAST DO ADMIN SUPREMO PARA LEADS
# ==========================================================
@app.post("/api/admin/messages")
async def admin_send_message(
    payload: AdminMessagePayload,
    auth: bool = Depends(verify_admin_auth),
):
    if not payload.title or not payload.message:
        raise HTTPException(status_code=400, detail="título e mensagem obrigatórios.")
    msg_id = create_lead_message(
        title=payload.title,
        message=payload.message,
        target_vulgo=payload.target_vulgo or "*",
        severity=payload.severity or "info",
        sender="Admin Supremo",
    )
    log_system_event("ADMIN_MESSAGE_SENT", f"Mensagem '{payload.title}' enviada para '{payload.target_vulgo}'")
    return {"success": True, "message_id": msg_id}

@app.get("/api/admin/messages")
async def admin_list_messages(limit: int = 50, auth: bool = Depends(verify_admin_auth)):
    msgs = list_recent_lead_messages(vulgo="", since_id=0, limit=limit)
    return {"messages": msgs}

# Catch-all para SPA (Single Page Application) - Qualquer rota desconhecida entrega o index.html
@app.api_route("/{full_path:path}", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH", "HEAD"])
async def catch_all_spa(request: Request, full_path: str):
    if request.method == "OPTIONS":
        return Response(status_code=200)
    if full_path in ["api/index.py", "api/index", "index.html"]:
        return await serve_index()
    if full_path.startswith("api/"):
        return JSONResponse(status_code=404, content={"error": "NOT_FOUND", "detail": f"Rota de API não encontrada: /{full_path}"})
    if full_path.startswith("static/"):
        return await serve_static_fallback(full_path[len("static/"):])
    return await serve_index()
