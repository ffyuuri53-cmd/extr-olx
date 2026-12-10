import time
import hmac
import hashlib
import json
import base64
from urllib.parse import unquote
from typing import Optional
from fastapi import Request, Response, HTTPException, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from .config import ADMIN_SECRET_KEY
from .database import is_ip_blocked, block_ip, log_system_event, is_lead_blocked, create_admin_notification

# Sliding window / Token Bucket memory store
RATE_LIMIT_BUCKET = {}
ADMIN_AUTH_ATTEMPTS = {}  # {ip: {"count": int, "first_at": float, "locked_until": float}}

SUSPICIOUS_PATHS = [
    "wp-admin", "wp-login", "wp-content", "wp-includes", ".env", "phpmyadmin", ".git", "cgi-bin",
    "shell", "config.json", "setup.php", "xmlrpc.php", "actuator", "openapi.json",
    "web.config", "database.sql", "dump.sql", "id_rsa", "server-status",
    ".aws", ".kube", "swagger-ui", "console", "solr", ".sqlite", ".db", ".py",
    ".htaccess", ".ds_store", ".vscode", ".idea", "admin.php"
]

SUSPICIOUS_USER_AGENTS = [
    "sqlmap", "nikto", "masscan", "nmap", "zgrab", "gobuster",
    "dirbuster", "wpscan", "acunetix", "nessus", "havij", "shodan",
    "censys", "netsparker", "hydra", "medusa", "fuzz"
]

MALICIOUS_PATTERNS = [
    "../", "..\\", "union+select", "union%20select", "union select", "<script", "javascript:",
    "onload=", "onerror=", "exec(", "eval(", "information_schema", "benchmark(", "sleep(",
    "${jndi:", "base64_decode", "/etc/passwd", "cmd.exe", "powershell",
    "0x5c", "0x27", "waitfor delay", "xp_cmdshell", "drop table", "delete from",
    "insert into", "document.cookie", "window.location", "<?php", "<iframe"
]

class CyberShieldMiddleware(BaseHTTPMiddleware):
    """
    Middleware de blindagem:
    - Bloqueio de IPs banidos
    - Rate limiting por janela de tempo
    - Detecção de padrões de ataque (SQLi, XSS, Path Traversal, RCE)
    - Validação básica de User-Agent suspeito
    """

    @staticmethod
    def _get_client_ip(request: Request) -> str:
        # Usa IP direto da conexão para evitar spoofing por headers encaminhados.
        if request.client and request.client.host:
            return request.client.host
        return "127.0.0.1"

    @staticmethod
    def _is_static_path(path: str) -> bool:
        return path.startswith("/static/") or path.startswith("/api/static/") or path == "/favicon.ico"

    async def dispatch(self, request: Request, call_next):
        client_ip = self._get_client_ip(request)
        req_path = request.url.path.lower()
        method = request.method.upper()

        # Preflight CORS: delega aos handlers/CORSMiddleware sem injetar CORS permissivo.
        if method == "OPTIONS":
            return await call_next(request)

        # Arquivos estáticos: sem rate-limit agressivo, mas com cabeçalhos seguros.
        if self._is_static_path(req_path):
            response = await call_next(request)
            self._apply_security_headers(response, is_static=True)
            return response

        # 1. Checagem de IP bloqueado
        if is_ip_blocked(client_ip):
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"error": "ACESSO_BLOQUEADO", "detail": "IP bloqueado pela política de segurança do sistema."}
            )

        # 2. User-Agents maliciosos / scanners
        user_agent = request.headers.get("user-agent", "").lower()
        for sus_agent in SUSPICIOUS_USER_AGENTS:
            if sus_agent in user_agent:
                block_ip(client_ip, f"Scanner automatizado detectado: {user_agent[:60]}")
                log_system_event("HOSTILE_BOT_BLOCKED", f"Agente malicioso bloqueado: {user_agent[:60]}", client_ip)
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={"error": "SECURITY_BLOCK", "detail": "Acesso negado por política de segurança."}
                )

        # 3. Rotas sensíveis/proibidas
        for sus in SUSPICIOUS_PATHS:
            if sus in req_path:
                block_ip(client_ip, f"Tentativa de acesso a rota proibida: {req_path}")
                log_system_event("PORT_PROBE_BLOCKED", f"Varredura bloqueada em {req_path}", client_ip)
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={"error": "SECURITY_BLOCK", "detail": "Acesso negado por política de segurança."}
                )

        # 4. Padrões de injeção em path/query/user-agent
        raw_query = str(request.query_params).lower()
        if any(pat in req_path or pat in raw_query or pat in user_agent for pat in MALICIOUS_PATTERNS):
            block_ip(client_ip, f"Tentativa de injeção/exploit: {req_path}")
            log_system_event("INJECTION_PROBE_BLOCKED", f"Payload hostil neutralizado: {req_path} ? {raw_query[:80]}", client_ip)
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"error": "INJECTION_BLOCKED", "detail": "Requisição bloqueada por política de segurança."}
            )

        # 5. Rate limiting por IP
        now = time.time()
        ip_data = RATE_LIMIT_BUCKET.get(client_ip, {"requests": [], "violations": 0})
        ip_data["requests"] = [t for t in ip_data["requests"] if now - t < 10.0]

        if len(ip_data["requests"]) >= 60:
            ip_data["violations"] += 1
            RATE_LIMIT_BUCKET[client_ip] = ip_data
            log_system_event("DDOS_BURST_PREVENTED", f"Taxa excedida ({len(ip_data['requests'])} reqs/10s)", client_ip)

            if ip_data["violations"] >= 3:
                block_ip(client_ip, "Flood/DDoS detectado")
                log_system_event("AUTO_IP_BAN", "IP banido automaticamente por flood", client_ip)

            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"error": "RATE_LIMIT_EXCEEDED", "detail": "Muitas requisições. Aguarde alguns instantes."}
            )

        ip_data["requests"].append(now)
        RATE_LIMIT_BUCKET[client_ip] = ip_data

        # 6. Lead bloqueado (decodifica UTF-8 seguro para vulgos com acento)
        raw_enc = request.headers.get("X-Lead-Vulgo-Enc")
        raw_vulgo = request.headers.get("X-Lead-Vulgo")
        lead_vulgo = ""
        if raw_enc:
            try:
                lead_vulgo = unquote(raw_enc).strip()
            except Exception:
                lead_vulgo = ""
        if not lead_vulgo and raw_vulgo:
            try:
                lead_vulgo = unquote(raw_vulgo).strip()
            except Exception:
                lead_vulgo = raw_vulgo.strip()
        if lead_vulgo and is_lead_blocked(lead_vulgo):
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"error": "LEAD_BLOCKED", "detail": "Este vulgo está bloqueado pelo administrador."}
            )

        response = await call_next(request)
        self._apply_security_headers(response, is_static=False)
        return response

    @staticmethod
    def _apply_security_headers(response: Response, is_static: bool = False) -> None:
        response.headers["Server"] = "NexusShield"
        if "x-powered-by" in response.headers:
            del response.headers["x-powered-by"]
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["X-Permitted-Cross-Domain-Policies"] = "none"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
        response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        # CSP compatível com SPA atual (Chart.js/Three.js/fonts/imagens externas e inline styles/scripts existentes)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self' https: data: blob:; "
            "script-src 'self' 'unsafe-inline' https:; "
            "style-src 'self' 'unsafe-inline' https:; "
            "img-src 'self' https: data: blob:; "
            "font-src 'self' https: data:; "
            "connect-src 'self' https: wss:; "
            "frame-ancestors 'self'; "
            "base-uri 'self'; "
            "object-src 'none'"
        )
        if is_static:
            response.headers.setdefault("Cache-Control", "public, max-age=3600")
        else:
            response.headers.setdefault("Cache-Control", "no-store")


def _require_admin_secret() -> str:
    if not ADMIN_SECRET_KEY:
        raise RuntimeError("ADMIN_SECRET_KEY não configurada no ambiente.")
    return ADMIN_SECRET_KEY

def _encode_token_vulgo(vulgo: str) -> str:
    raw = str(vulgo or "").strip().encode("utf-8")
    return "b64_" + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_token_vulgo(encoded: str) -> str:
    if encoded.startswith("b64_"):
        b64 = encoded[4:]
        pad = "=" * (-len(b64) % 4)
        return base64.urlsafe_b64decode((b64 + pad).encode("ascii")).decode("utf-8")
    return encoded


def generate_session_token(vulgo: str, role: str = "lead") -> str:
    """Gera token HMAC-SHA256 ASCII-safe com timestamp e role."""
    secret = _require_admin_secret()
    timestamp = str(int(time.time()))
    safe_vulgo = _encode_token_vulgo(str(vulgo or "").strip())
    safe_role = str(role or "lead").strip().lower()
    payload = f"{safe_vulgo}:{safe_role}:{timestamp}"
    signature = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{safe_vulgo}.{safe_role}.{timestamp}.{signature}"

def verify_session_token(token: str, max_age_seconds: int = 14400) -> Optional[dict]:
    """Valida token e retorna {"vulgo": ..., "role": ...} ou None."""
    if not token or not isinstance(token, str) or not ADMIN_SECRET_KEY:
        return None
    try:
        parts = token.rsplit(".", 3)
        if len(parts) == 4:
            enc_vulgo, role, timestamp_str, signature = parts
            payload = f"{enc_vulgo}:{role}:{timestamp_str}"
            expected_sig = hmac.new(ADMIN_SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected_sig):
                return None
            ts = int(timestamp_str)
            if time.time() - ts > max_age_seconds:
                return None
            return {"vulgo": _decode_token_vulgo(enc_vulgo), "role": role}
        # Compatibilidade legada: vulgo.timestamp.signature
        if len(parts) == 3:
            vulgo, timestamp_str, signature = parts
            payload = f"{vulgo}:{timestamp_str}:{ADMIN_SECRET_KEY}"
            expected_sig = hmac.new(ADMIN_SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected_sig):
                return None
            ts = int(timestamp_str)
            if time.time() - ts > max_age_seconds:
                return None
            return {"vulgo": vulgo, "role": "lead"}
    except Exception:
        return None
    return None


def check_admin_bruteforce(ip: str) -> Optional[str]:
    """Retorna mensagem de bloqueio se o IP estiver em cooldown/bloqueado por brute-force."""
    rec = ADMIN_AUTH_ATTEMPTS.get(ip)
    if not rec:
        return None
    now = time.time()
    if rec.get("locked_until", 0) > now:
        wait_sec = int(rec["locked_until"] - now) + 1
        return f"Muitas tentativas inválidas. Aguarde {wait_sec}s para tentar novamente."
    if now - rec.get("first_at", now) > 900:
        ADMIN_AUTH_ATTEMPTS.pop(ip, None)
    return None


def record_admin_auth_failure(ip: str) -> None:
    """Registra falha de autenticação administrativa; após 5 falhas aplica cooldown ou banimento automático."""
    now = time.time()
    rec = ADMIN_AUTH_ATTEMPTS.get(ip)
    if not rec or (now - rec["first_at"] > 900):
        rec = {"count": 0, "first_at": now, "locked_until": 0}
    rec["count"] += 1

    if rec["count"] >= 5:
        rec["locked_until"] = now + 60
        is_local = ip in ("127.0.0.1", "::1", "localhost", "testclient")
        if not is_local:
            block_ip(ip, "Brute-force detectado no Acesso Supremo (5+ tentativas)")
        log_system_event("ADMIN_BRUTEFORCE_BLOCKED", f"Bloqueio automático após {rec['count']} tentativas inválidas no Admin Supremo", ip)
        try:
            create_admin_notification(
                notif_type="SECURITY_BRUTEFORCE",
                title="Tentativa de Brute-Force Bloqueada",
                message=f"IP {ip} excedeu {rec['count']} tentativas de senha no Acesso Supremo e foi bloqueado.",
                severity="critical",
                dedup_minutes=10,
            )
        except Exception:
            pass

    ADMIN_AUTH_ATTEMPTS[ip] = rec


def reset_admin_auth_failures(ip: str) -> None:
    """Limpa contador de falhas após autenticação bem-sucedida."""
    ADMIN_AUTH_ATTEMPTS.pop(ip, None)
