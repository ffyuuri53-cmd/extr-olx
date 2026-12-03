import os
import re
import json
import time
import threading
import statistics
import requests
from concurrent.futures import ThreadPoolExecutor
from bs4 import BeautifulSoup
from urllib.parse import urlencode, quote
from .config import SCRAPERAPI_KEY, SCRAPERAPI_URL, BRAZILIAN_STATES, CATEGORIES
from .database import (
    get_next_available_token, record_token_request, mark_token_exhausted,
    update_token_credits, list_api_tokens, get_system_settings,
    create_admin_notification
)
from .ai_engine import extract_phone_and_whatsapp, analyze_lead_intelligence, synthesize_with_gemini

import logging
from datetime import datetime, timedelta

logger = logging.getLogger("scraper")
_CACHE_LOCK = threading.RLock()


def brl(value, decimals: int = 2) -> str:
    """Formata valor em Real no padrão brasileiro (R$ 1.234,56)."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "R$ 0,00"
    txt = f"{num:,.{decimals}f}"
    return "R$ " + txt.replace(",", "X").replace(".", ",").replace("X", ".")

GECKOAPI_ENDPOINT = "https://api.geckoapi.com.br/v1/extract"

def extract_with_geckoapi(keyword: str = "", state_uf: str = "SP", category_path: str = "", page: int = 1, city: str = "", region: str = "") -> list:
    """
    Executa extração profissional e avançada via GeckoAPI (https://api.geckoapi.com.br/v1/extract).
    Possui rotação automática e inteligente entre todos os tokens ativos: se um token acabar ou falhar,
    o sistema passa automaticamente para o próximo token cadastrado e notifica o Admin Supremo.
    """
    tried_tokens = []
    available_count = len([t for t in list_api_tokens("geckoapi") if t.get("is_active") == 1 and t.get("status") != "exhausted"])
    max_token_attempts = max(5, available_count)

    # Tratamento de UF e Categoria
    uf_clean = (state_uf or "SP").upper()
    if uf_clean == "BR":
        uf_clean = "SP"

    cat_clean = category_path or "todas"
    if cat_clean == "todas":
        cat_clean = ""

    # Converte ID da categoria no path real caso necessário
    for c in CATEGORIES:
        if c["id"] == cat_clean and c["path"]:
            cat_clean = c["path"]
            break

    payload = {
        "target": "olx.com.br",
        "type": "plp",
        "keyword": keyword or "",
        "state": uf_clean
    }
    if page and int(page) > 1:
        payload["page"] = int(page)
    if city and city.strip():
        payload["city"] = city.strip()
    if cat_clean and cat_clean.strip():
        payload["categoryPath"] = cat_clean.strip()

    for _ in range(max_token_attempts):
        token = get_next_available_token("geckoapi", exclude_tokens=tried_tokens)
        if not token:
            logger.warning("GeckoAPI: Nenhum token adicional disponível no pool de tokens.")
            break

        tried_tokens.append(token)

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "OLX-Scraper-Intelligence/2.0"
        }

        try:
            resp = requests.post(GECKOAPI_ENDPOINT, headers=headers, json=payload, timeout=16)
            # Atualiza saldo caso a API retorne cabeçalhos de créditos
            rem_h = resp.headers.get("x-credits-remaining") or resp.headers.get("x-ratelimit-remaining")
            if rem_h and str(rem_h).strip().isdigit():
                update_token_credits(token, remaining=int(rem_h), status="ready", details=f"GeckoAPI OK | Restante: {rem_h}")

            if resp.status_code in [401, 402, 403, 429]:
                reason = f"HTTP {resp.status_code} (Cota esgotada ou não autorizada)"
                logger.warning(f"GeckoAPI: Token {token[:10]}... {reason}. Rotacionando...")
                record_token_request(token, success=False)
                mark_token_exhausted(token, reason=reason)
                continue

            if resp.status_code == 200:
                record_token_request(token, success=True)
                json_data = resp.json()

                # Verifica se o payload indica erro de quota no corpo JSON
                if isinstance(json_data, dict) and json_data.get("error") and any(w in str(json_data.get("error")).lower() for w in ["quota", "credit", "limit", "unauthorized"]):
                    mark_token_exhausted(token, reason=str(json_data.get("error"))[:120])
                    continue

                raw_data = json_data.get("data") if isinstance(json_data, dict) else json_data
                raw_items = []
                if isinstance(raw_data, dict):
                    raw_items = raw_data.get("items") or raw_data.get("results") or raw_data.get("ads") or []
                elif isinstance(raw_data, list):
                    raw_items = raw_data

                parsed_ads = []
                for item in raw_items:
                    if not isinstance(item, dict):
                        continue
                    ad_url = item.get("url") or item.get("link") or ""
                    if not ad_url:
                        continue
                    ad_id = str(item.get("id") or item.get("listId") or "")
                    if not ad_id:
                        m = re.search(r"-(\d{6,14})", ad_url)
                        ad_id = m.group(1) if m else str(int(time.time() * 1000))

                    title = item.get("title") or item.get("subject") or item.get("name") or "Anúncio OLX"
                    price_val = float(item.get("price") or item.get("price_raw") or 0.0)

                    loc_val = item.get("location")
                    loc_str = ""
                    if isinstance(loc_val, dict):
                        loc_str = loc_val.get("display") or f"{loc_val.get('city', '')}, {loc_val.get('neighborhood', '')}".strip(", ")
                    elif isinstance(loc_val, str):
                        loc_str = loc_val
                    if not loc_str:
                        loc_str = f"{city or uf_clean}, Brasil"

                    main_img = ""
                    img_entry = item.get("images")
                    if isinstance(img_entry, list) and len(img_entry) > 0:
                        first_img = img_entry[0]
                        if isinstance(first_img, dict):
                            main_img = first_img.get("url") or first_img.get("original") or first_img.get("webpUrl") or ""
                        elif isinstance(first_img, str):
                            main_img = first_img
                    if not main_img:
                        main_img = item.get("image") or item.get("thumbnail") or ""

                    desc = item.get("description") or item.get("desc") or ""
                    contact = extract_phone_and_whatsapp(f"{title}\n{desc}")

                    badges = []
                    if item.get("olxPayEnabled"):
                        badges.append("Garantia da OLX")
                    if item.get("olxDeliveryEnabled"):
                        badges.append("Entrega Fácil")
                    if item.get("condition"):
                        badges.append(item.get("condition"))
                    seller_name = item.get("sellerName") or ("Profissional/Loja" if item.get("professionalAd") else "")

                    listed_epoch = item.get("listedAtEpoch")
                    date_ts = float(listed_epoch) if listed_epoch else None
                    if date_ts:
                        try:
                            date_label = datetime.fromtimestamp(date_ts).strftime("%d/%m/%Y %H:%M")
                        except Exception:
                            date_label = "Data não informada"
                    else:
                        date_label = item.get("date") or "Data não informada"

                    parsed_ads.append({
                        "id": ad_id,
                        "title": title,
                        "url": ad_url,
                        "price_raw": brl(price_val) if price_val > 0 else "Preço não informado",
                        "price": price_val,
                        "installments": item.get("installments") or "",
                        "badges": badges,
                        "seller_name": seller_name,
                        "seller_score": None,
                        "location": loc_str,
                        "date": date_label,
                        "date_timestamp": date_ts,
                        "image": main_img,
                        "has_olx_pay": bool(item.get("olxPayEnabled", False)),
                        "has_delivery": bool(item.get("olxDeliveryEnabled", False)),
                        "contact": contact,
                        "description": desc,
                        "is_pro": bool(item.get("professionalAd", False)),
                        "source_engine": "geckoapi"
                    })
                return parsed_ads
            else:
                logger.warning(f"GeckoAPI retornou status HTTP {resp.status_code}. Rotacionando token...")
                record_token_request(token, success=False)
                continue
        except Exception as e:
            record_token_request(token, success=False)
            logger.warning(f"GeckoAPI exception no token {token[:10]}...: {e}. Tentando próximo token...")
            continue

    return []


def extract_pdp_with_geckoapi(ad_url: str) -> dict:
    """Extrai dados de página individual (PDP) via GeckoAPI com rotação automática de tokens."""
    tried_tokens = []
    available_count = len([t for t in list_api_tokens("geckoapi") if t.get("is_active") == 1 and t.get("status") != "exhausted"])
    for _ in range(max(3, available_count)):
        token = get_next_available_token("geckoapi", exclude_tokens=tried_tokens)
        if not token:
            break
        tried_tokens.append(token)
        try:
            resp = requests.post(
                GECKOAPI_ENDPOINT,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"target": "olx.com.br", "type": "pdp", "url": ad_url},
                timeout=14
            )
            if resp.status_code in [401, 402, 403, 429]:
                record_token_request(token, success=False)
                mark_token_exhausted(token, reason=f"PDP HTTP {resp.status_code}")
                continue
            if resp.status_code == 200:
                record_token_request(token, success=True)
                data = resp.json()
                inner = data.get("data") if isinstance(data, dict) else data
                if isinstance(inner, dict) and (inner.get("title") or inner.get("subject") or inner.get("description")):
                    return inner
        except Exception:
            record_token_request(token, success=False)
            continue
    return {}

# Cache em memória limitado e thread-safe para buscas recentes
HTML_CACHE = {}
CACHE_TTL_SECONDS = 300  # 5 minutos
CACHE_MAX_ENTRIES = 128

SEARCH_RESULT_CACHE = {}
SEARCH_RESULT_TTL_SECONDS = 120  # 2 minutos de cache real sincronizado


def _cache_get(key: str):
    with _CACHE_LOCK:
        item = HTML_CACHE.get(key)
        if not item:
            return None
        if isinstance(item, tuple):
            ts, val = item
        else:
            ts, val = item.get("ts", 0), item.get("value")
        if time.time() - ts > CACHE_TTL_SECONDS:
            HTML_CACHE.pop(key, None)
            return None
        return val


def _cache_set(key: str, value: str):
    with _CACHE_LOCK:
        if len(HTML_CACHE) >= CACHE_MAX_ENTRIES:
            oldest = min(
                HTML_CACHE.items(),
                key=lambda kv: kv[1][0] if isinstance(kv[1], tuple) else kv[1].get("ts", 0)
            )[0]
            HTML_CACHE.pop(oldest, None)
        HTML_CACHE[key] = {"ts": time.time(), "value": value}


def get_cached_search_result(search_key: str):
    with _CACHE_LOCK:
        item = SEARCH_RESULT_CACHE.get(search_key)
        if not item:
            return None
        age = time.time() - item["ts"]
        if age > SEARCH_RESULT_TTL_SECONDS:
            SEARCH_RESULT_CACHE.pop(search_key, None)
            return None
        return item["data"], int(age)


def set_cached_search_result(search_key: str, data: dict):
    with _CACHE_LOCK:
        if len(SEARCH_RESULT_CACHE) >= 64:
            oldest = min(SEARCH_RESULT_CACHE.items(), key=lambda kv: kv[1]["ts"])[0]
            SEARCH_RESULT_CACHE.pop(oldest, None)
        SEARCH_RESULT_CACHE[search_key] = {"ts": time.time(), "data": data}


def clear_scraper_caches():
    with _CACHE_LOCK:
        HTML_CACHE.clear()
        SEARCH_RESULT_CACHE.clear()

MONTH_MAP = {
    "jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
    "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12
}

def parse_olx_date(date_str: str) -> float:
    """
    Converte strings de data da OLX (ex: 'Hoje, 14:20', 'Ontem, 21:05', '12 out, 09:30', '08/10 às 15:00')
    em timestamp numérico Unix (segundos desde a epoch) para ordenação ultra-precisa e confiável.
    """
    if not date_str:
        return None
    s = str(date_str).lower().strip()
    now = datetime.now()

    try:
        # Padrão: "Hoje, 14:32" ou "Hoje às 14:32"
        if "hoje" in s:
            m = re.search(r"(\d{1,2}):(\d{2})", s)
            if m:
                h, mnt = int(m.group(1)), int(m.group(2))
                dt = now.replace(hour=h, minute=mnt, second=0, microsecond=0)
                return dt.timestamp()
            return None

        # Padrão: "Ontem, 21:40" ou "Ontem às 21:40"
        if "ontem" in s:
            yesterday = now - timedelta(days=1)
            m = re.search(r"(\d{1,2}):(\d{2})", s)
            if m:
                h, mnt = int(m.group(1)), int(m.group(2))
                dt = yesterday.replace(hour=h, minute=mnt, second=0, microsecond=0)
                return dt.timestamp()
            return None

        # Padrão: "12 out, 14:20" ou "12 de outubro"
        m_month = re.search(r"(\d{1,2})\s*(?:de\s+)?([a-z]{3})[a-z]*(?:,?\s*(\d{1,2}):(\d{2}))?", s)
        if m_month:
            day = int(m_month.group(1))
            month_str = m_month.group(2)[:3]
            month = MONTH_MAP.get(month_str, now.month)
            year = now.year if month <= now.month else now.year - 1
            h = int(m_month.group(3)) if m_month.group(3) else 12
            mnt = int(m_month.group(4)) if m_month.group(4) else 0
            dt = datetime(year, month, day, h, mnt)
            return dt.timestamp()

        # Padrão: "12/10 às 14:20" ou "12/10"
        m_slash = re.search(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", s)
        if m_slash:
            day = int(m_slash.group(1))
            month = int(m_slash.group(2))
            year = int(m_slash.group(3)) if m_slash.group(3) else now.year
            if year < 100:
                year += 2000
            m_time = re.search(r"(\d{1,2}):(\d{2})", s)
            h = int(m_time.group(1)) if m_time else 12
            mnt = int(m_time.group(2)) if m_time else 0
            dt = datetime(year, month, day, h, mnt)
            return dt.timestamp()

    except Exception:
        pass

    return 0.0

def parse_price(price_str: str) -> float:
    """Converte texto como 'R$ 4.400' ou 'R$ 1.250,50' ou 'R$ 650 em até 3x' em float seguro."""
    if not price_str:
        return 0.0
    # Procura pelo padrão monetário brasileiro R$ X.XXX,XX
    m = re.search(r"R\$\s*([\d\.,]+)", price_str)
    if not m:
        m = re.search(r"(\d+(?:[\.,]\d+)?)", price_str)
        if not m:
            return 0.0
    val_str = m.group(1).strip()
    if "." in val_str and "," in val_str:
        val_str = val_str.replace(".", "").replace(",", ".")
    elif "," in val_str:
        val_str = val_str.replace(",", ".")
    elif "." in val_str:
        parts = val_str.split(".")
        if len(parts[-1]) == 2:
            val_str = "".join(parts[:-1]) + "." + parts[-1]
        else:
            val_str = "".join(parts)
    try:
        return float(val_str)
    except ValueError:
        return 0.0

def build_olx_url(keyword: str = "", state_uf: str = "BR", category_id: str = "todas",
                  min_price: float = None, max_price: float = None, sort_by: str = "relevance",
                  page: int = 1, city_slug: str = "", neighborhood: str = "") -> str:
    """Constrói a URL oficial de consulta na OLX Brasil com suporte a cidade, bairro e paginação."""
    # Localiza o slug do estado
    state_slug = "brasil"
    for s in BRAZILIAN_STATES:
        if s["uf"].upper() == state_uf.upper():
            state_slug = s["slug"]
            break

    # Localiza a categoria
    cat_path = ""
    for c in CATEGORIES:
        if c["id"] == category_id:
            cat_path = c["path"]
            break

    # Se uma cidade/região foi selecionada (ex: sao-paulo-e-regiao/sao-paulo)
    location_path = state_slug
    if city_slug and city_slug.strip() and state_slug != "brasil":
        clean_city = city_slug.strip().strip("/")
        location_path = f"{state_slug}/{clean_city}"

    # Montagem da URL base
    base = "https://www.olx.com.br"
    if cat_path and location_path != "brasil":
        url_path = f"{base}/{cat_path}/{location_path}"
    elif cat_path:
        url_path = f"{base}/{cat_path}"
    elif location_path != "brasil":
        url_path = f"{base}/{location_path}"
    else:
        url_path = f"{base}/brasil"

    # Parâmetros de busca
    params = {}
    search_terms = []
    if keyword and keyword.strip():
        search_terms.append(keyword.strip())
    if neighborhood and neighborhood.strip():
        search_terms.append(neighborhood.strip())

    if search_terms:
        params["q"] = " ".join(search_terms)

    if min_price is not None and min_price > 0:
        params["ps"] = int(min_price)
    if max_price is not None and max_price > 0:
        params["pe"] = int(max_price)
    
    # Ordenação
    if sort_by == "recent":
        params["ot"] = 1
    elif sort_by == "cheapest":
        params["sp"] = 1
    elif sort_by == "expensive":
        params["sf"] = 1

    # Paginação (o=1, o=2, etc.)
    if page and int(page) > 1:
        params["o"] = int(page)

    query_str = urlencode(params)
    final_url = f"{url_path}?{query_str}" if query_str else url_path
    return final_url

# Fallback e motor anti-bot Cloudflare para OLX Brasil
try:
    import cloudscraper
    _CLOUDSCRAPER_INSTANCE = cloudscraper.create_scraper(browser={'browser': 'chrome', 'platform': 'windows', 'desktop': True})
except Exception:
    _CLOUDSCRAPER_INSTANCE = None

def fetch_olx_html(target_url: str, prefer_engine: str = None, return_meta: bool = False):
    """
    Motor inteligente de extração HTML com cache thread-safe e rotação multicamada:
    - Respeita a ordem configurada no Painel Supremo (primary_engine -> secondary_engine -> fallback)
    - Suporta Cloudscraper nativo, Pool ScraperAPI com auto-rotação de chaves e Conexão Direta camuflada
    - Registra alertas automáticos de cota baixa/esgotada para o Admin Supremo
    """
    cached_html = _cache_get(target_url)
    if cached_html:
        return (cached_html, {"engine": "cache", "fallbacks": []}) if return_meta else cached_html

    last_err = None
    fallbacks_used = []
    is_serverless = os.environ.get("VERCEL") == "1" or os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
    timeout_cs = 8 if is_serverless else 15
    timeout_direct = 6 if is_serverless else 10
    timeout_scraperapi = 12 if is_serverless else 22

    def is_valid_olx_html(content: str) -> bool:
        if not content or len(content) < 500:
            return False
        if "olx-adcard" in content or "adcard" in content or "__NEXT_DATA__" in content or "__next_f" in content:
            return True
        if ("schema.org" in content or "olx.com.br" in content) and ("<h1" in content or "description" in content.lower()):
            return True
        return False

    def _try_cloudscraper():
        nonlocal last_err
        try:
            import cloudscraper
            scraper = _CLOUDSCRAPER_INSTANCE or cloudscraper.create_scraper(browser={'browser': 'chrome', 'platform': 'windows', 'desktop': True})
            cs_resp = scraper.get(target_url, timeout=timeout_cs)
            if cs_resp.status_code == 200 and is_valid_olx_html(cs_resp.text):
                return cs_resp.text
            last_err = RuntimeError(f"Cloudscraper HTTP {cs_resp.status_code}")
        except Exception as cs_err:
            last_err = cs_err
        return None

    def _try_direct():
        nonlocal last_err
        user_agents = [
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:130.0) Gecko/20100101 Firefox/130.0",
        ]
        for ua in user_agents:
            try:
                direct_headers = {
                    "User-Agent": ua,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
                    "Sec-Fetch-Dest": "document",
                    "Sec-Fetch-Mode": "navigate",
                    "Upgrade-Insecure-Requests": "1"
                }
                direct_resp = requests.get(target_url, headers=direct_headers, timeout=timeout_direct)
                if direct_resp.status_code == 200 and is_valid_olx_html(direct_resp.text):
                    return direct_resp.text
                last_err = RuntimeError(f"Direct HTTP {direct_resp.status_code}")
            except Exception as de:
                last_err = de
        return None

    def _try_scraperapi():
        nonlocal last_err
        tried_tokens = []
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7"
        }
        pool_count = len([t for t in list_api_tokens("scraperapi") if t.get("is_active") == 1 and t.get("status") != "exhausted"])
        max_retries = max(3 if is_serverless else 5, min(pool_count, 10))
        for _ in range(max_retries):
            token = get_next_available_token("scraperapi", exclude_tokens=tried_tokens)
            if not token and SCRAPERAPI_KEY and SCRAPERAPI_KEY not in tried_tokens:
                token = SCRAPERAPI_KEY
            if not token or token in tried_tokens:
                break
            tried_tokens.append(token)
            is_env_key = (token == SCRAPERAPI_KEY and pool_count == 0)

            payload = {
                "api_key": token,
                "url": target_url,
                "follow_redirect": "false",
                "retry_404": "true",
                "device_type": "desktop",
                "keep_headers": "true"
            }

            try:
                resp = requests.get(SCRAPERAPI_URL, params=payload, headers=headers, timeout=timeout_scraperapi)
                if resp.status_code in [401, 402, 403, 429]:
                    body_low = (resp.text or "").lower()
                    is_quota_out = resp.status_code in [401, 402, 403] or any(
                        w in body_low for w in ("credit", "quota", "exhausted", "limit reached", "plan")
                    )
                    reason = (
                        f"ScraperAPI HTTP {resp.status_code} (Cota esgotada ou inválida)"
                        if is_quota_out
                        else f"ScraperAPI HTTP {resp.status_code} (Concorrência atingida, rotacionando)"
                    )
                    if not is_env_key:
                        record_token_request(token, success=False)
                        if is_quota_out:
                            mark_token_exhausted(token, reason=reason)
                    last_err = RuntimeError(reason)
                    continue

                resp.raise_for_status()
                if not is_env_key:
                    record_token_request(token, success=True)
                    rem_str = resp.headers.get("sa-credits-remaining") or resp.headers.get("x-credits-remaining")
                    if rem_str and str(rem_str).strip().isdigit():
                        update_token_credits(token, remaining=int(str(rem_str).strip()), status="ready")

                if is_valid_olx_html(resp.text):
                    return resp.text
                last_err = RuntimeError("ScraperAPI retornou HTML inválido da OLX")
            except requests.exceptions.RequestException as e:
                if not is_env_key:
                    record_token_request(token, success=False)
                last_err = e
                continue
        return None

    # Constrói ordem dinâmica de motores com base na configuração do Admin Supremo
    settings = get_system_settings()
    p_eng = (prefer_engine or settings.get("primary_engine") or "cloudscraper").lower()
    s_eng = (settings.get("secondary_engine") or "scraperapi").lower()

    ordered_html_engines = []
    for eng in [p_eng, s_eng, "cloudscraper", "scraperapi", "direct"]:
        if eng in ("cloudscraper", "scraperapi", "direct") and eng not in ordered_html_engines:
            ordered_html_engines.append(eng)

    engine_map = {
        "cloudscraper": _try_cloudscraper,
        "scraperapi": _try_scraperapi,
        "direct": _try_direct
    }

    for idx, eng_name in enumerate(ordered_html_engines):
        html_out = engine_map[eng_name]()
        if html_out:
            _cache_set(target_url, html_out)
            if idx > 0:
                create_admin_notification(
                    notif_type="ENGINE_FAILOVER",
                    severity="info",
                    title=f"Auto-Failover de Motor: {ordered_html_engines[0].upper()} -> {eng_name.upper()}",
                    message=f"O motor {ordered_html_engines[0].upper()} falhou ao buscar {target_url[:60]}. O sistema alternou automaticamente para {eng_name.upper()} e concluiu a extração.",
                    service=eng_name,
                    dedup_minutes=30
                )
            return (html_out, {"engine": eng_name, "fallbacks": fallbacks_used}) if return_meta else html_out
        fallbacks_used.append(eng_name)

    if last_err:
        raise last_err
    raise RuntimeError("Os servidores da OLX Brasil temporariamente não retornaram anúncios para este filtro.")

def clean_and_structure_olx_description(raw_desc: str) -> str:
    """
    Limpa ruídos, scripts e blocos de boilerplate de cabeçalho/rodapé da OLX,
    estruturando a descrição do produto de forma organizada, legível e profissional.
    """
    if not raw_desc:
        return ""

    # Remove tags HTML remanescentes
    text = re.sub(r"<[^>]+>", " ", raw_desc)
    # Decodifica quebras de linha escapadas
    text = text.replace("\\n", "\n").replace("\\r", "").replace("\r", "")

    # Limpa tentativas de ofuscação com pontos de interrogação entre dígitos: ?1?9?8?0? -> 1980...
    text = re.sub(r"\?(\d)\?", r"\1", text)
    text = re.sub(r"(\d)\?(\d)", r"\1\2", text)
    text = re.sub(r"(\d)\?(\d)", r"\1\2", text) # segunda passagem para encadeados

    # Normaliza sequências exageradas de travessões ou traços (e.g. -------------)
    text = re.sub(r"[-_=]{3,}", " — ", text)

    # Padrões comuns de boilerplates e menus da OLX capturados acidentalmente
    BOILERPLATES = [
        r"Ir para o menu principal.*?(?=Garantia da OLX|Detalhes|\Z)",
        r"Ir para o conteúdo da página",
        r"Ir para o rodapé",
        r"Menu\s*Página inicial.*?(?=Chat|Notificações|Detalhes|\Z)",
        r"Plano Profissional.*?Notificações",
        r"publicidade",
        r"Dicas de segurança.*?(?=Exibir mais dicas|Denunciar anúncio|\Z)",
        r"Exibir mais dicas",
        r"Denunciar anúncio",
        r"Ajuda\s*Dicas de segurança.*?(?=\Z)",
        r"Calcule o frete.*?(?=publicidade|Detalhes|\Z)",
        r"R\$\s*\d+OFF.*?etapa de pagamento\.\s*\*?Cupons limitados\.\s*Copiar",
        r"Mais opções de parcelamento",
        r"Não sei meu CEP",
        r"Grupo OLXZAP.*?(?=\Z)",
        r"Viva Real\s*©\s*Bom Negócio.*?(?=\Z)",
        r"Facebook\s*YouTube\s*TikTok\s*Instagram.*?(?=\Z)",
        r"Termos de uso\s*Política de privacidade.*?(?=\Z)"
    ]

    for b in BOILERPLATES:
        text = re.sub(b, "\n", text, flags=re.IGNORECASE | re.DOTALL)

    # Limpa linhas vazias repetidas e formata de modo profissional
    raw_lines = [l.strip() for l in text.split("\n")]
    filtered_lines = []
    for l in raw_lines:
        if not l:
            continue
        # Ignora linhas com resíduos irrelevantes
        if l.lower() in ["publicidade", "menu", "buscar", "notificações", "chat"]:
            continue
        # Limpa espaços duplicados
        clean_l = re.sub(r"[ \t]+", " ", l)
        filtered_lines.append(clean_l)

    structured = "\n\n".join(filtered_lines).strip()
    return structured or raw_desc.strip()

def _extract_balanced_json(text: str, start_idx: int):
    """Extrai objeto ou array JSON balanceado a partir de um índice inicial."""
    if start_idx < 0 or start_idx >= len(text):
        return None
    open_ch = text[start_idx]
    if open_ch not in ("{", "["):
        return None
    close_ch = "}" if open_ch == "{" else "]"
    depth = 0
    in_str = False
    escape = False
    for i in range(start_idx, min(len(text), start_idx + 120000)):
        ch = text[i]
        if escape:
            escape = False
            continue
        if ch == "\\" and in_str:
            escape = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start_idx:i + 1])
                except Exception:
                    return None
    return None


def _extract_datalayer_json(html_content: str) -> dict:
    """Extrai o objeto window.dataLayer da página OLX com dados estruturados reais."""
    if not html_content:
        return {}
    m = re.search(r"window\.dataLayer\s*=\s*\[", html_content)
    if not m:
        return {}
    arr = _extract_balanced_json(html_content, m.end() - 1)
    if isinstance(arr, list) and len(arr) > 0 and isinstance(arr[0], dict):
        return arr[0]
    return {}


def _extract_next_f_ads_map(html_content: str) -> dict:
    """Extrai metadados reais adicionais dos anúncios do payload Next.js (__next_f), indexados por listId."""
    ads_map = {}
    if not html_content or "__next_f" not in html_content:
        return ads_map
    try:
        # Decodifica strings escapadas dentro de self.__next_f.push([1,"..."])
        chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', html_content, re.DOTALL)
        joined = "\n".join(chunks).replace('\\"', '"').replace('\\\\', '\\')
        for m in re.finditer(r'"listId"\s*:\s*(\d{6,14})', joined):
            list_id = m.group(1)
            if list_id in ads_map:
                continue
            # Localiza início do objeto JSON que contém este listId
            obj_start = joined.rfind("{", max(0, m.start() - 1200), m.start())
            if obj_start == -1:
                continue
            parsed = _extract_balanced_json(joined, obj_start)
            if isinstance(parsed, dict) and str(parsed.get("listId", "")) == list_id:
                ads_map[list_id] = parsed
    except Exception:
        pass
    return ads_map


def _extract_ad_page_details(ad_html: str) -> dict:
    """Helper unificado para extrair descrição limpa, specs, vendas do vendedor e contato real de uma página de anúncio."""
    ad_soup = BeautifulSoup(ad_html, "html.parser")
    desc = ""
    product_data = None
    breadcrumbs = []
    for s in ad_soup.find_all("script", type="application/ld+json"):
        try:
            ld_data = json.loads(s.string or "")
            if isinstance(ld_data, dict):
                if ld_data.get("@type") == "Product":
                    product_data = ld_data
                    if ld_data.get("description") and not desc:
                        desc = re.sub(r"<[^>]+>", "\n", str(ld_data.get("description"))).strip()
                elif ld_data.get("@type") == "BreadcrumbList":
                    items = ld_data.get("itemListElement", [])
                    breadcrumbs = [it.get("item", {}).get("name", "") for it in items if isinstance(it, dict)]
        except Exception:
            continue

    if not desc:
        desc_tag = (
            ad_soup.find("span", attrs={"data-qa": "ad-description"}) or
            ad_soup.find("div", attrs={"data-ds-component": "DS-Text"}, class_=lambda c: c and "description" in c.lower() if c else False) or
            ad_soup.find("div", class_=lambda c: c and "ad-description" in c.lower() if c else False)
        )
        if desc_tag:
            desc = desc_tag.get_text(separator="\n", strip=True)

    desc_clean = clean_and_structure_olx_description(desc) if desc else ""

    # Extração estruturada do window.dataLayer
    dl = _extract_datalayer_json(ad_html)
    page_obj = dl.get("page") if isinstance(dl.get("page"), dict) else {}
    ad_detail = page_obj.get("adDetail") if isinstance(page_obj.get("adDetail"), dict) else {}
    detail_obj = page_obj.get("detail") if isinstance(page_obj.get("detail"), dict) else {}
    ad_props = page_obj.get("adProperties") if isinstance(page_obj.get("adProperties"), list) else []

    specs = {}
    for prop in ad_props:
        if isinstance(prop, dict) and prop.get("label") and prop.get("value"):
            specs[str(prop["label"]).strip()] = str(prop["value"]).strip()

    if not specs:
        for dt in ad_soup.find_all("dt"):
            dd = dt.find_next_sibling("dd")
            if dd:
                key = dt.get_text(strip=True).replace(":", "")
                if key:
                    specs[key] = dd.get_text(strip=True)

    # Histórico do vendedor (vendas concluídas, canceladas, tempo médio de despacho, anúncios)
    sales_completed = None
    cancelled_sales = None
    tempo_despacho = ""
    active_ads_180d = 0
    is_pro_seller = bool(ad_detail.get("professionalAd", False))

    page_text = ad_soup.get_text("\n", strip=True)
    m_concl = re.search(r"(\d+)\s*\n?\s*Vendas?\s+conclu[íi]das?", page_text, re.IGNORECASE)
    if m_concl:
        sales_completed = int(m_concl.group(1))
    m_canc = re.search(r"(\d+)\s*\n?\s*Vendas?\s+canceladas?", page_text, re.IGNORECASE)
    if m_canc:
        cancelled_sales = int(m_canc.group(1))
    m_desp = re.search(r"([^\n]{1,30})\s*\n\s*Tempo\s+m[ée]dio\s+de\s+despacho", page_text, re.IGNORECASE)
    if m_desp:
        tempo_despacho = m_desp.group(1).strip()
    m_ads = re.search(r"(\d+)\s*an[úu]ncios?\s*(?:ativos?|publicados?)", page_text, re.IGNORECASE)
    if m_ads:
        active_ads_180d = int(m_ads.group(1))

    # Extração de links diretos de WhatsApp, telefone e e-mail no HTML do anúncio
    contact_links = []
    for a_tag in ad_soup.find_all("a", href=True):
        href = str(a_tag.get("href") or "").strip()
        href_low = href.lower()
        if any(k in href_low for k in ("wa.me/", "api.whatsapp.com/", "whatsapp.com/send", "mailto:", "tel:")):
            contact_links.append(href)

    return {
        "soup": ad_soup,
        "product_data": product_data,
        "breadcrumbs": breadcrumbs,
        "description": desc_clean,
        "contact_links": contact_links,
        "datalayer": dl,
        "ad_detail": ad_detail,
        "detail": detail_obj,
        "specs": specs,
        "sales_completed": sales_completed,
        "cancelled_sales": cancelled_sales,
        "tempo_despacho": tempo_despacho,
        "active_ads_180d": active_ads_180d,
        "is_pro_seller": is_pro_seller
    }


def parse_search_ads(html_content: str, sort_by: str = "recent", min_price: float = None, max_price: float = None):
    """Extrai os anúncios reais da página da OLX Brasil combinando HTML + metadados Next.js reais."""
    soup = BeautifulSoup(html_content, "html.parser")
    next_ads_map = _extract_next_f_ads_map(html_content)
    ads = []
    prices = []

    sections = soup.find_all("section", class_=lambda c: c and "olx-adcard" in c)

    for sec in sections:
        try:
            link_tag = sec.find("a", attrs={"data-testid": "adcard-link"}) or sec.find("a", class_=lambda c: c and "olx-adcard__link" in c)
            if not link_tag or not link_tag.get("href"):
                link_tag = sec.find("a", href=lambda h: h and ("olx.com.br" in h or "/anuncio" in h))
            if not link_tag or not link_tag.get("href"):
                continue

            url = link_tag.get("href")
            if url.startswith("/"):
                url = "https://www.olx.com.br" + url

            id_match = re.search(r"-(\d{6,14})(?:\?|$)", url)
            ad_id = id_match.group(1) if id_match else ""
            next_meta = next_ads_map.get(ad_id, {})

            title_tag = sec.find("h2", class_=lambda c: c and "olx-adcard__title" in c) or sec.find("h2")
            if not title_tag:
                title_tag = sec.find(["h2", "h3", "span"], attrs={"data-testid": "adcard-title"})
            title = title_tag.get_text(strip=True) if title_tag else (next_meta.get("subject") or link_tag.get("title") or "Anúncio OLX")

            price_tag = sec.find("h3", class_=lambda c: c and "olx-adcard__price" in c) or sec.find("h3")
            if not price_tag:
                price_tag = sec.find(lambda e: e.name in ["h3", "span", "p"] and "R$" in e.get_text() if e.get_text() else False)
            price_raw = price_tag.get_text(strip=True) if price_tag else (next_meta.get("priceValue") or "")
            price_val = parse_price(price_raw)
            if price_val == 0.0:
                m_rgx = re.search(r"R\$\s*[\d\.,]+", sec.get_text())
                if m_rgx:
                    price_raw = m_rgx.group(0)
                    price_val = parse_price(price_raw)
            if price_val > 0:
                prices.append(price_val)

            installments = ""
            inst_tag = sec.find("div", attrs={"data-testid": "adcard-price-info"}) or sec.find(class_=lambda c: c and "installments" in c.lower() if c else False)
            if inst_tag:
                installments = inst_tag.get_text(strip=True)

            raw_badges = []
            for b in sec.find_all(["div", "span"], class_=lambda c: c and ("olx-core-badge" in c or "badge" in c.lower())):
                if b.find(["div", "span"], class_=lambda c: c and ("olx-core-badge" in c or "badge" in c.lower())):
                    continue
                btxt = b.get_text(strip=True)
                if btxt and len(btxt) < 30 and btxt not in raw_badges:
                    raw_badges.append(btxt)

            # Enriquecimento real com metadados do __next_f
            olx_pay_meta = next_meta.get("olxPay") if isinstance(next_meta.get("olxPay"), dict) else {}
            if olx_pay_meta.get("enabled") and "Garantia da OLX" not in raw_badges:
                raw_badges.append("Garantia da OLX")
            if next_meta.get("oldPrice"):
                raw_badges.append(f"De {next_meta.get('oldPrice')}")

            badges = []
            for b in raw_badges:
                if any(b != other and other in b for other in raw_badges):
                    continue
                badges.append(b)

            seller_name = ""
            seller_score = None
            s_name_tag = sec.find("span", class_=lambda c: c and "transactionalSellerName" in c) or sec.find(class_=lambda c: c and "seller" in c.lower() if c else False)
            if s_name_tag and s_name_tag.get_text(strip=True):
                seller_name = s_name_tag.get_text(strip=True)
            s_score_tag = sec.find("span", class_=lambda c: c and "transactionalSellerScore" in c) or sec.find(class_=lambda c: c and "rating" in c.lower() if c else False)
            if s_score_tag and s_score_tag.get_text(strip=True):
                seller_score = s_score_tag.get_text(strip=True)

            loc_tag = sec.find("p", class_=lambda c: c and "olx-adcard__location" in c) or sec.find(class_=lambda c: c and "location" in c.lower() if c else False)
            location = loc_tag.get_text(strip=True) if loc_tag else (next_meta.get("location") or "Brasil")

            date_tag = sec.find("p", class_=lambda c: c and "olx-adcard__date" in c) or sec.find(class_=lambda c: c and "date" in c.lower() if c else False)
            date_str = date_tag.get_text(strip=True) if date_tag else ""

            image_url = ""
            pic = sec.find("picture")
            if pic:
                source = pic.find("source")
                if source and source.get("srcset"):
                    image_url = source.get("srcset").split(",")[0].split(" ")[0]
                elif pic.find("img"):
                    image_url = pic.find("img").get("src") or pic.find("img").get("data-src")
            if not image_url:
                img_tag = sec.find("img")
                if img_tag:
                    image_url = img_tag.get("src") or img_tag.get("data-src") or ""
            if not image_url and isinstance(next_meta.get("images"), list) and next_meta["images"]:
                first_img = next_meta["images"][0]
                if isinstance(first_img, dict):
                    image_url = first_img.get("original") or first_img.get("originalWebp") or ""

            if image_url and image_url.startswith("//"):
                image_url = "https:" + image_url

            has_olx_pay = bool(olx_pay_meta.get("enabled")) or any("garantia" in b.lower() or "10x" in b.lower() or "pagamento seguro" in b.lower() for b in badges)
            has_delivery = any("entrega" in b.lower() or "frete" in b.lower() or "envio" in b.lower() for b in badges)

            # Extrai specs reais resumidas do __next_f
            specs = {}
            for prop in (next_meta.get("properties") or []):
                if isinstance(prop, dict) and prop.get("label") and prop.get("value"):
                    specs[str(prop["label"])] = str(prop["value"])

            # Detecção real de WhatsApp/Telefone APENAS no título (nunca em URLs/HTML bruto)
            contact = extract_phone_and_whatsapp(title)
            date_ts = parse_olx_date(date_str)

            if min_price is not None and min_price > 0:
                if price_val > 0 and price_val < min_price:
                    continue
            if max_price is not None and max_price > 0:
                if price_val > 0 and price_val > max_price:
                    continue

            ads.append({
                "id": ad_id,
                "title": title,
                "url": url,
                "price_raw": price_raw,
                "price": price_val,
                "old_price": next_meta.get("oldPrice") or "",
                "installments": installments,
                "badges": badges,
                "specs": specs,
                "seller_name": seller_name,
                "seller_score": seller_score,
                "is_pro": bool(next_meta.get("professionalAd", False)),
                "location": location,
                "date": date_str,
                "date_timestamp": date_ts,
                "image": image_url,
                "has_olx_pay": has_olx_pay,
                "has_delivery": has_delivery,
                "contact": contact
            })
        except Exception:
            continue

    stats = calculate_price_stats(prices)
    avg = stats["average"]
    for a in ads:
        if avg > 0 and a["price"] > 0:
            diff_pct = round(((a["price"] - avg) / avg) * 100, 1)
            diff_val = round(abs(a["price"] - avg), 2)
            a["diff_pct"] = diff_pct
            a["diff_val"] = diff_val

            if a["price"] < (avg * 0.45):
                a["price_tier"] = "alerta_baixo"
                a["price_badge"] = "Preço Suspeito (-55%+)"
                a["diff_label"] = f"{abs(diff_pct):.0f}% abaixo da média da busca ({brl(diff_val)} a menos)"
            elif a["price"] < (avg * 0.85):
                a["price_tier"] = "oportunidade"
                a["price_badge"] = f"Ótimo Preço ({abs(diff_pct):.0f}% abaixo)"
                a["diff_label"] = f"{abs(diff_pct):.0f}% abaixo da média da busca ({brl(diff_val)} de economia)"
            elif a["price"] > (avg * 1.5):
                a["price_tier"] = "alto"
                a["price_badge"] = "Acima da Média"
                a["diff_label"] = f"{diff_pct:.0f}% acima da média"
            else:
                a["price_tier"] = "medio"
                a["price_badge"] = "Na Média de Mercado"
                a["diff_label"] = "Na média de mercado"
        else:
            a["diff_pct"] = 0
            a["diff_val"] = 0
            a["price_tier"] = "normal"
            a["price_badge"] = "Preço Padrão"
            a["diff_label"] = "Preço a consultar"

        try:
            intel = analyze_lead_intelligence(a, market_stats=stats)
            a["lead_intel"] = intel
            a["lead_score"] = intel.get("lead_score", 50)
            a["lead_category"] = intel.get("lead_category", "PROSPECTO REGULAR")
            a["lead_badge_class"] = intel.get("lead_badge_class", "lead-regular")
            a["is_top_deal"] = intel.get("is_top_deal", False)
            a["deal_tag"] = intel.get("deal_tag", "")
            if not a.get("contact") or not a["contact"].get("has_phone"):
                if intel.get("contact") and intel["contact"].get("has_phone"):
                    a["contact"] = intel["contact"]
        except Exception:
            pass

    if sort_by == "recent":
        ads.sort(key=lambda x: x.get("date_timestamp") or 0.0, reverse=True)
    elif sort_by == "cheapest":
        ads.sort(key=lambda x: x.get("price", float('inf')))
    elif sort_by == "expensive":
        ads.sort(key=lambda x: x.get("price", 0.0), reverse=True)

    return ads, stats

def search_olx_advanced(keyword: str = "", state_uf: str = "BR", category_id: str = "todas",
                        min_price: float = None, max_price: float = None, sort_by: str = "relevance",
                        pages: int = 1, fetch_full_descriptions: bool = False,
                        only_new_sellers: bool = False, only_with_contact: bool = False,
                        max_seller_ads_180d: int = 3, city_slug: str = "", neighborhood: str = ""):
    """
    Executa busca avançada multi-página com:
    - Respeito real aos motores configurados (GeckoAPI, ScraperAPI, Cloudscraper) + Auto-Failover
    - Paginação real de 1 até 30 páginas (inclusive para GeckoAPI)
    - Filtro antecipado de 'Somente vendedores novos (0 vendas)'
    - Extração profunda de descrições completas e telefones/WhatsApp reais via ThreadPool (sem falsos positivos)
    - Filtro por Cidade e Bairro com análise inteligente
    """
    is_serverless = os.environ.get("VERCEL") == "1" or os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
    max_p = 10 if is_serverless else 30
    clamped_pages = max(1, min(max_p, int(pages or 1)))
    if min_price is not None and max_price is not None and min_price > 0 and max_price > 0 and min_price > max_price:
        min_price, max_price = max_price, min_price
    all_ads = []
    seen_ids = set()
    engines_used = set()

    sys_settings = get_system_settings()
    primary_engine = (sys_settings.get("primary_engine") or "cloudscraper").lower()
    secondary_engine = (sys_settings.get("secondary_engine") or "scraperapi").lower()

    def _filter_and_append(page_ads: list):
        for a in page_ads:
            if a.get("id") and a["id"] in seen_ids:
                continue
            if a.get("id"):
                seen_ids.add(a["id"])

            if min_price is not None and min_price > 0:
                if a.get("price", 0) > 0 and a["price"] < min_price:
                    continue
            if max_price is not None and max_price > 0:
                if a.get("price", 0) > 0 and a["price"] > max_price:
                    continue

            if only_new_sellers:
                badges_lower = [b.lower() for b in a.get("badges", [])]
                if a.get("is_pro") or any("pro" in b or "loja" in b or "revenda" in b or "distribuidor" in b for b in badges_lower):
                    continue
                if a.get("seller_name") and ("loja" in a["seller_name"].lower() or "store" in a["seller_name"].lower()):
                    continue

            all_ads.append(a)

    # 1. Se GeckoAPI estiver como motor principal, executa paginação completa
    if primary_engine == "geckoapi":
        for page_num in range(1, clamped_pages + 1):
            try:
                gecko_ads = extract_with_geckoapi(
                    keyword=keyword,
                    state_uf=state_uf,
                    category_path=category_id if category_id != "todas" else "",
                    page=page_num,
                    city=city_slug,
                    region=neighborhood
                )
                if not gecko_ads:
                    break
                engines_used.add("geckoapi")
                _filter_and_append(gecko_ads)
            except Exception as ge:
                logger.warning(f"Falha no motor primário GeckoAPI pág {page_num} ({ge}), alternando para secundário: {secondary_engine}")
                break

    # 2. Pipeline HTML (primário quando cloudscraper/scraperapi, ou failover automático quando geckoapi não retornou)
    if not all_ads:
        html_prefer = secondary_engine if primary_engine == "geckoapi" else primary_engine

        def _fetch_one_page(p_num: int):
            target_url = build_olx_url(
                keyword=keyword,
                state_uf=state_uf,
                category_id=category_id,
                min_price=min_price,
                max_price=max_price,
                sort_by=sort_by,
                page=p_num,
                city_slug=city_slug,
                neighborhood=neighborhood
            )
            html, fetch_meta = fetch_olx_html(target_url, prefer_engine=html_prefer, return_meta=True)
            p_ads, _ = parse_search_ads(html, sort_by=sort_by, min_price=min_price, max_price=max_price)
            return p_num, p_ads, (fetch_meta.get("engine") if fetch_meta else None)

        if clamped_pages > 1:
            page_results = {}
            with ThreadPoolExecutor(max_workers=5 if is_serverless else 6) as page_exec:
                futures = [page_exec.submit(_fetch_one_page, pn) for pn in range(1, clamped_pages + 1)]
                for fut in futures:
                    try:
                        pn, p_ads, eng_used = fut.result(timeout=25)
                        if eng_used:
                            engines_used.add(eng_used)
                        if p_ads:
                            page_results[pn] = p_ads
                    except Exception as p_err:
                        logger.warning(f"Erro paralelo ao consultar página na OLX: {p_err}")
            for pn in sorted(page_results.keys()):
                _filter_and_append(page_results[pn])
        else:
            try:
                _, page_ads, eng_used = _fetch_one_page(1)
                if eng_used:
                    engines_used.add(eng_used)
                if not page_ads and secondary_engine == "geckoapi" and primary_engine != "geckoapi":
                    logger.info("Tentando motor secundário GeckoAPI para resgate de anúncios...")
                    gecko_fallback = extract_with_geckoapi(
                        keyword=keyword,
                        state_uf=state_uf,
                        category_path=category_id if category_id != "todas" else "",
                        page=1,
                        city=city_slug,
                        region=neighborhood
                    )
                    if gecko_fallback:
                        engines_used.add("geckoapi")
                        page_ads = gecko_fallback
                if page_ads:
                    _filter_and_append(page_ads)
            except Exception as p_err:
                logger.warning(f"Erro ao consultar página 1 na OLX: {p_err}")

    # 3. Fallback inteligente de bairro: se a busca estrita com bairro em 'q' retornou 0 anúncios,
    # consulta sem o bairro na query e filtra/prioriza por localização em memória para evitar falsos zeros.
    if not all_ads and len(seen_ids) == 0 and neighborhood and neighborhood.strip():
        nb_clean = neighborhood.strip().lower()
        try:
            fallback_url = build_olx_url(
                keyword=keyword,
                state_uf=state_uf,
                category_id=category_id,
                min_price=min_price,
                max_price=max_price,
                sort_by=sort_by,
                page=1,
                city_slug=city_slug,
                neighborhood=""
            )
            html_fb, meta_fb = fetch_olx_html(fallback_url, prefer_engine=primary_engine, return_meta=True)
            if meta_fb and meta_fb.get("engine"):
                engines_used.add(meta_fb["engine"])
            fb_ads, _ = parse_search_ads(html_fb, sort_by=sort_by, min_price=min_price, max_price=max_price)
            if fb_ads:
                nb_matched = [
                    a for a in fb_ads
                    if nb_clean in (a.get("location") or "").lower()
                    or nb_clean in (a.get("title") or "").lower()
                ]
                _filter_and_append(nb_matched if nb_matched else fb_ads)
        except Exception as nb_err:
            logger.warning(f"Fallback inteligente de bairro falhou: {nb_err}")

    # Guarda todos os preços escaneados do mercado real antes de subamostragens/filtros
    market_prices = [a["price"] for a in all_ads if a.get("price", 0) > 0]

    def _enrich_ad_item(ad_item, check_seller_filters: bool = False):
        try:
            enrich_engine = "scraperapi" if ("scraperapi" in engines_used or primary_engine == "scraperapi") else primary_engine
            ad_html = fetch_olx_html(ad_item["url"], prefer_engine=enrich_engine)
            details = _extract_ad_page_details(ad_html)
            desc_clean = details.get("description") or ""
            ad_detail = details.get("ad_detail") or {}

            if desc_clean:
                ad_item["description"] = desc_clean
            if details.get("specs") and not ad_item.get("specs"):
                ad_item["specs"] = details["specs"]
            if ad_detail.get("sellerName") and not ad_item.get("seller_name"):
                ad_item["seller_name"] = ad_detail["sellerName"]

            default_ddd = str(ad_detail.get("ddd") or "")
            extra_contact_chunks = [
                str(ad_item.get("title", "")),
                str(desc_clean),
                " ".join(details.get("contact_links") or []),
                str(ad_detail.get("phone") or ""),
                str(ad_detail.get("sellerPhone") or ""),
                str(ad_detail.get("email") or ""),
                str(ad_detail.get("sellerEmail") or ""),
            ]
            contact = extract_phone_and_whatsapp("\n".join(extra_contact_chunks), default_ddd=default_ddd)
            if contact and (contact.get("has_phone") or contact.get("has_email") or contact.get("has_contact")):
                ad_item["contact"] = contact

            sales_completed = details.get("sales_completed")
            active_ads_180d = details.get("active_ads_180d", 0)
            is_pro_seller = bool(details.get("is_pro_seller") or ad_item.get("is_pro"))

            ad_item["sales_completed"] = sales_completed if sales_completed is not None else 0
            ad_item["active_ads_180d"] = active_ads_180d
            ad_item["is_new_seller"] = ((sales_completed or 0) == 0 and not is_pro_seller)

            if check_seller_filters:
                if (sales_completed or 0) > 0 or is_pro_seller:
                    ad_item["_discard"] = True
                elif max_seller_ads_180d and active_ads_180d > int(max_seller_ads_180d):
                    ad_item["_discard"] = True
        except Exception:
            pass
        return ad_item

    # Pré-detecção instantânea de contato já visível no título/snippet antes de abrir páginas
    for a in all_ads:
        if not (a.get("contact") and a["contact"].get("has_contact")):
            quick_c = extract_phone_and_whatsapp(f"{a.get('title', '')}\n{a.get('description', '')}")
            if quick_c and (quick_c.get("has_phone") or quick_c.get("has_email") or quick_c.get("has_contact")):
                a["contact"] = quick_c

    # Enriquecimento paralelo inteligente em ondas (garante extração real de WhatsApp/e-mail via ScraperAPI)
    if (fetch_full_descriptions or only_new_sellers or only_with_contact) and all_ads:
        max_enrich = 48 if is_serverless else 60
        target_contacts_goal = 15 if is_serverless else 20
        wave_size = 12
        enrich_start = time.time()
        candidates = [a for a in all_ads if not a.get("_discard")]
        enriched_idx = 0

        while enriched_idx < min(len(candidates), max_enrich):
            if is_serverless and (time.time() - enrich_start) > 35.0:
                break
            wave = candidates[enriched_idx:enriched_idx + wave_size]
            enriched_idx += wave_size
            with ThreadPoolExecutor(max_workers=12) as executor:
                list(executor.map(lambda item: _enrich_ad_item(item, check_seller_filters=only_new_sellers), wave))
            if only_with_contact:
                found_contacts = sum(
                    1 for a in all_ads
                    if not a.get("_discard") and (a.get("contact") or {}).get("has_contact")
                )
                if found_contacts >= target_contacts_goal:
                    break
            elif not only_new_sellers and enriched_idx >= (12 if is_serverless else 20):
                break

    if only_new_sellers:
        all_ads = [a for a in all_ads if not a.get("_discard")]

    # Ordenação global consistente após agregação multi-página
    if sort_by == "cheapest":
        all_ads.sort(key=lambda x: (x.get("price", 0) <= 0, x.get("price", 0)))
    elif sort_by == "expensive":
        all_ads.sort(key=lambda x: x.get("price", 0), reverse=True)
    elif sort_by == "recent":
        all_ads.sort(key=lambda x: x.get("timestamp", 0), reverse=True)

    contact_filtered_out = 0
    if only_with_contact:
        verified_contact_ads = []
        for a in all_ads:
            c = a.get("contact") or {}
            has_valid_contact = bool(c.get("has_phone") or c.get("has_email") or c.get("has_contact"))
            if has_valid_contact:
                verified_contact_ads.append(a)
            else:
                contact_filtered_out += 1
        all_ads = verified_contact_ads

    prices_for_stats = market_prices if len(market_prices) >= len(all_ads) and len(market_prices) > 0 else [a["price"] for a in all_ads if a["price"] > 0]
    stats = calculate_price_stats(prices_for_stats)

    avg = stats["average"]
    for a in all_ads:
        if avg > 0 and a["price"] > 0:
            diff_pct = round(((a["price"] - avg) / avg) * 100, 1)
            diff_val = round(abs(a["price"] - avg), 2)
            a["diff_pct"] = diff_pct
            a["diff_val"] = diff_val

            if a["price"] < (avg * 0.45):
                a["price_tier"] = "alerta_baixo"
                a["price_badge"] = "Preço Suspeito (-55%+)"
                a["diff_label"] = f"{abs(diff_pct):.0f}% abaixo da média da busca ({brl(diff_val)} a menos)"
            elif a["price"] < (avg * 0.85):
                a["price_tier"] = "oportunidade"
                a["price_badge"] = f"Ótimo Preço ({abs(diff_pct):.0f}% abaixo)"
                a["diff_label"] = f"{abs(diff_pct):.0f}% abaixo da média da busca ({brl(diff_val)} de economia)"
            elif a["price"] > (avg * 1.5):
                a["price_tier"] = "alto"
                a["price_badge"] = "Acima da Média"
                a["diff_label"] = f"{diff_pct:.0f}% acima da média"
            else:
                a["price_tier"] = "medio"
                a["price_badge"] = "Na Média de Mercado"
                a["diff_label"] = "Na média de mercado"
        else:
            a["diff_pct"] = 0
            a["diff_val"] = 0
            a["price_tier"] = "normal"
            a["price_badge"] = "Preço Padrão"
            a["diff_label"] = "Preço a consultar"

        try:
            intel = analyze_lead_intelligence(a, market_stats=stats)
            a["lead_intel"] = intel
            a["lead_score"] = intel.get("lead_score", 50)
            a["lead_category"] = intel.get("lead_category", "PROSPECTO REGULAR")
            a["lead_badge_class"] = intel.get("lead_badge_class", "lead-regular")
            a["is_top_deal"] = intel.get("is_top_deal", False)
            a["deal_tag"] = intel.get("deal_tag", "")
            if not a.get("contact") or not a["contact"].get("has_contact"):
                if intel.get("contact") and intel["contact"].get("has_contact"):
                    a["contact"] = intel["contact"]
        except Exception:
            pass

    diag = {
        "requested_pages": int(pages or 1),
        "scanned_pages": clamped_pages,
        "scanned_raw_count": len(seen_ids),
        "filtered_count": len(all_ads),
        "contact_filtered_out": contact_filtered_out,
        "only_with_contact": bool(only_with_contact),
        "min_price_applied": min_price,
        "max_price_applied": max_price,
        "fetch_full_descriptions": bool(fetch_full_descriptions),
        "only_new_sellers": bool(only_new_sellers),
        "engines_used": sorted(list(engines_used)) if engines_used else [primary_engine],
        "message": ""
    }

    if len(all_ads) == 0:
        if len(seen_ids) == 0:
            diag["status"] = "olx_no_results"
            diag["message"] = "Nenhum anúncio existe na OLX Brasil para os termos e localização solicitados."
        elif contact_filtered_out > 0:
            diag["status"] = "no_contact_info"
            diag["message"] = f"A busca retornou {len(seen_ids)} anúncio(s), mas nenhum apresentou contato direto identificável (telefone/WhatsApp/e-mail) nas descrições analisadas. Desative o filtro 'Somente Contato Direto' ou ative 'Descrições Completas' para ver todos os anúncios."
        else:
            diag["status"] = "strict_filter_depleted"
            diag["message"] = f"A busca retornou {len(seen_ids)} anúncio(s), mas nenhum atendeu aos filtros aplicados (preço, localidade ou vendedor)."
    elif len(all_ads) < len(seen_ids) and contact_filtered_out > 0:
        diag["status"] = "contacts_verified"
        diag["message"] = f"Exibindo {len(all_ads)} anúncio(s) com contato direto identificado. {contact_filtered_out} anúncio(s) sem telefone/e-mail público foram ocultados pelo filtro."
    else:
        diag["status"] = "ok"
        diag["message"] = f"Busca concluída: {len(all_ads)} anúncio(s) reais retornados (motor: {', '.join(diag['engines_used']).upper()})."

    return {"ads": all_ads, "stats": stats, "diagnosis": diag}

def calculate_price_stats(prices: list):
    """Calcula média, mediana, menor, maior e distribuição de preços."""
    if not prices:
        return {
            "count": 0,
            "average": 0.0,
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
            "std_dev": 0.0,
            "distribution": []
        }

    valid_prices = sorted([p for p in prices if p > 0])
    if not valid_prices:
        return {
            "count": 0,
            "average": 0.0,
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
            "std_dev": 0.0,
            "distribution": []
        }

    avg = round(sum(valid_prices) / len(valid_prices), 2)
    med = round(statistics.median(valid_prices), 2)
    min_p = round(min(valid_prices), 2)
    max_p = round(max(valid_prices), 2)
    std = round(statistics.stdev(valid_prices), 2) if len(valid_prices) > 1 else 0.0

    # Faixas de distribuição para os gráficos 3D
    step = (max_p - min_p) / 4 if max_p > min_p else 100
    b1 = round(min_p + step, 2)
    b2 = round(min_p + (step * 2), 2)
    b3 = round(min_p + (step * 3), 2)

    c1 = sum(1 for p in valid_prices if p <= b1)
    c2 = sum(1 for p in valid_prices if b1 < p <= b2)
    c3 = sum(1 for p in valid_prices if b2 < p <= b3)
    c4 = sum(1 for p in valid_prices if p > b3)

    distribution = [
        {"range": f"{brl(min_p, 0)} - {brl(b1, 0)}", "count": c1},
        {"range": f"{brl(b1, 0)} - {brl(b2, 0)}", "count": c2},
        {"range": f"{brl(b2, 0)} - {brl(b3, 0)}", "count": c3},
        {"range": f"> {brl(b3, 0)}", "count": c4}
    ]

    return {
        "count": len(valid_prices),
        "average": avg,
        "median": med,
        "min": min_p,
        "max": max_p,
        "std_dev": std,
        "distribution": distribution
    }

def validate_single_ad(ad_url: str, market_avg: float = 0.0):
    """
    Scraper Validador de Anúncio Individual da OLX Brasil (100% Real & Estruturado):
    - Respeita motor configurado (GeckoAPI PDP / ScraperAPI / Cloudscraper)
    - Extrai JSON-LD + window.dataLayer (adDetail, adProperties, olxPay, olxDelivery)
    - Extrai galeria de fotos em alta resolução e especificações técnicas reais
    - Analisa integridade, golpes conhecidos e calcula Score de Risco (0 - 100)
    - Compara com média real de mercado (passada ou obtida em tempo real na OLX)
    """
    if not ad_url.startswith("http"):
        ad_url = f"https://www.olx.com.br/anuncio-{ad_url}"

    settings = get_system_settings()
    primary_engine = (settings.get("primary_engine") or "cloudscraper").lower()
    pdp_data = {}
    if primary_engine == "geckoapi":
        pdp_data = extract_pdp_with_geckoapi(ad_url)

    html, fetch_meta = fetch_olx_html(ad_url, return_meta=True)
    details = _extract_ad_page_details(html)
    soup = details["soup"]
    product_data = details["product_data"]
    breadcrumbs = details["breadcrumbs"]
    ad_detail = details["ad_detail"]
    detail_obj = details["detail"]

    page_title_tag = soup.find("title")
    page_title_text = page_title_tag.get_text(strip=True) if page_title_tag else ""
    is_home_redirect = (
        ("maior site de compra e venda" in page_title_text.lower() or "olx brasil" in page_title_text.lower())
        and not soup.find("h1")
        and not ad_detail
    )

    if is_home_redirect and not product_data and not pdp_data:
        raise ValueError("Este anúncio foi finalizado, vendido ou excluído pelo anunciante na OLX Brasil (a OLX redirecionou para a página inicial). Tente validar um anúncio ativo com o código numérico no final da URL.")

    # Título
    title = (
        ad_detail.get("subject")
        or (product_data.get("name") if product_data else "")
        or pdp_data.get("title")
        or (soup.find("h1").get_text(strip=True) if soup.find("h1") else "")
        or (soup.title.string.split("|")[0].strip() if soup.title and soup.title.string else "")
    )

    # Preço
    price_val = 0.0
    if ad_detail.get("price"):
        try:
            price_val = float(ad_detail["price"])
        except Exception:
            pass
    if price_val == 0.0 and product_data and product_data.get("offers"):
        try:
            price_val = float(product_data["offers"].get("price", 0))
        except Exception:
            pass
    if price_val == 0.0 and pdp_data.get("price"):
        try:
            price_val = float(pdp_data["price"])
        except Exception:
            pass
    if price_val == 0.0:
        p_tag = soup.find(lambda e: e.name in ["h2", "h3", "span"] and e.get_text() and "R$" in e.get_text())
        if p_tag:
            price_val = parse_price(p_tag.get_text(strip=True))

    # Descrição Original e Estruturada
    description = details.get("description") or clean_and_structure_olx_description(pdp_data.get("description", ""))

    # Imagens
    images = []
    if product_data and product_data.get("image"):
        img_entry = product_data.get("image")
        if isinstance(img_entry, list):
            for item in img_entry:
                if isinstance(item, dict) and item.get("contentUrl"):
                    images.append(item.get("contentUrl"))
                elif isinstance(item, str):
                    images.append(item)
        elif isinstance(img_entry, str):
            images.append(img_entry)

    if not images and isinstance(pdp_data.get("images"), list):
        for item in pdp_data["images"]:
            u = item.get("url") or item.get("original") if isinstance(item, dict) else str(item)
            if u and u not in images:
                images.append(u)

    if not images:
        for img in soup.find_all("img"):
            src = img.get("src") or img.get("data-src")
            if src and "img.olx.com.br" in src and src not in images:
                images.append(src)

    # Especificações Reais (adProperties + <dt>/<dd>)
    specs = details.get("specs") or {}

    # Localização Real e Limpa (nunca captura <html>/<body>)
    loc_parts = []
    if ad_detail.get("neighbourhood"):
        loc_parts.append(str(ad_detail["neighbourhood"]).strip())
    if ad_detail.get("municipality"):
        loc_parts.append(str(ad_detail["municipality"]).strip())
    if ad_detail.get("state"):
        loc_parts.append(str(ad_detail["state"]).strip())
    location = ", ".join(loc_parts) if loc_parts else ""
    if ad_detail.get("state") and detail_obj.get("zipcode"):
        location = f"{location} • CEP {detail_obj['zipcode']}".strip(" •")

    if not location:
        loc_el = soup.find(["span", "p", "div"], attrs={"data-qa": "ad-location"})
        if loc_el:
            location = loc_el.get_text(" ", strip=True)
    if not location:
        m_loc = re.search(r"Localização\s*\n([^\n]{2,60})\s*\n([^\n]{2,60})", soup.get_text("\n", strip=True))
        if m_loc:
            location = f"{m_loc.group(1).strip()}, {m_loc.group(2).strip()}"
    if not location:
        location = "Brasil"

    # Badges reais da OLX (Garantia, Parcelamento, Pix, Entrega)
    olx_pay_obj = detail_obj.get("olxPay") if isinstance(detail_obj.get("olxPay"), dict) else {}
    has_olx_pay = bool(olx_pay_obj.get("enabled")) or ("garantia da olx" in html.lower() or "compra segura" in html.lower())
    ad_badges = []
    for tb in (olx_pay_obj.get("transactionalBadges") or []):
        if isinstance(tb, dict) and tb.get("text"):
            ad_badges.append(tb["text"])
    if has_olx_pay and "Garantia da OLX" not in ad_badges:
        ad_badges.append("Garantia da OLX")

    # Análise de Risco & Segurança (Score de 0 a 100)
    risk_score = 15
    red_flags = []
    positive_flags = []

    desc_lower = description.lower()
    if "sinal" in desc_lower or "segurar com sinal" in desc_lower or "metade antes" in desc_lower:
        risk_score += 40
        red_flags.append("Exige sinal/pagamento adiantado para segurar anúncio (Modo clássico de golpe)")

    if "uber flash" in desc_lower or "envio por uber" in desc_lower:
        risk_score += 30
        red_flags.append("Menção a envio via motorista de aplicativo/Uber Flash sem garantia presencial")

    if "comprovante" in desc_lower and ("envio" in desc_lower or "libero" in desc_lower):
        risk_score += 25
        red_flags.append("Exige envio mediante print de comprovante bancário")

    if "zap" in desc_lower or "whatsapp" in desc_lower or "chamar no whats" in desc_lower:
        risk_score += 20
        red_flags.append("Incentiva negociação estritamente fora do chat oficial da OLX")

    if len(images) <= 1:
        risk_score += 20
        red_flags.append("Apenas 1 foto identificada no anúncio (evidência visual limitada)")
    elif len(images) >= 4:
        positive_flags.append(f"Galeria completa com {len(images)} fotos reais do produto")

    if len(description) < 40:
        risk_score += 15
        red_flags.append("Descrição curta ou com pouca informação")
    else:
        positive_flags.append("Descrição com detalhes reais verificados")

    if has_olx_pay:
        risk_score = max(5, risk_score - 25)
        positive_flags.append("Proteção Garantia da OLX / OLX Pay ativa neste anúncio")
    else:
        red_flags.append("Selo explícito de Garantia OLX/OLX Pay não identificado na página")

    risk_score = min(100, max(5, risk_score))

    if risk_score <= 25:
        verdict = "BAIXO RISCO APARENTE - INDÍCIOS LIMITADOS"
        verdict_color = "green"
    elif risk_score <= 55:
        verdict = "RISCO MODERADO - VERIFICAR COM CUIDADO"
        verdict_color = "yellow"
    else:
        verdict = "ALTO RISCO APARENTE - SINAIS DE ALERTA"
        verdict_color = "red"

    # Perfil e Histórico Real do Vendedor
    seller_info = {
        "name": str(ad_detail.get("sellerName") or pdp_data.get("sellerName") or ""),
        "account_id": str(ad_detail.get("sellerPublicAccountId") or ""),
        "city_state": location,
        "ddd": str(ad_detail.get("ddd") or ""),
        "verified_items": [],
        "completed_sales": details.get("sales_completed"),
        "cancelled_sales": details.get("cancelled_sales"),
        "is_pro": bool(details.get("is_pro_seller")),
        "rating": None,
        "tempo_despacho": details.get("tempo_despacho") or "",
        "user_since": ""
    }

    # Verificações do perfil (E-mail, Telefone, Facebook, Identidade)
    found_tokens = []
    for v_item in soup.find_all(["div", "span", "li"], class_=lambda c: c and ("verified-item" in c.lower() or "verification" in c.lower()) if c else False):
        t = v_item.get_text(strip=True)
        if t:
            for token in ["E-mail", "Telefone", "Facebook", "Identidade"]:
                if token.lower() in t.lower() and token not in found_tokens:
                    found_tokens.append(token)

    page_text = soup.get_text("\n", strip=True)
    m_ver = re.search(r"Informaç[õo]es verificadas\s*\n?([^\n]{1,80})", page_text, re.IGNORECASE)
    if m_ver:
        raw_v = m_ver.group(1).strip()
        for token in ["E-mail", "Telefone", "Facebook", "Identidade"]:
            if token.lower() in raw_v.lower() and token not in found_tokens:
                found_tokens.append(token)

    seller_info["verified_items"] = found_tokens

    if not seller_info["name"]:
        prof_title = (
            soup.find("div", class_=lambda c: c and "mini-profile__title" in c if c else False) or
            soup.find("span", class_=lambda c: c and "seller-name" in c if c else False) or
            soup.find("h2", class_=lambda c: c and "seller" in c if c else False)
        )
        if prof_title and prof_title.get_text(strip=True):
            candidate_name = prof_title.get_text(strip=True)
            if len(candidate_name) < 60 and not any(k in candidate_name.lower() for k in ["anúncio", "olx", "publicidade", "menu"]):
                seller_info["name"] = candidate_name

    # Extração e Validação Estrita de Contato APENAS de Título + Descrição (nunca de URLs ou HTML bruto!)
    contact = extract_phone_and_whatsapp(f"{title}\n{description}", default_ddd=seller_info.get("ddd", ""))
    seller_info["contact"] = contact

    # Baseline Real de Mercado (usado pela IA para veredicto de preço real)
    market_stats = {}
    if market_avg and float(market_avg) > 0:
        market_stats = {"average": float(market_avg)}
    elif title and price_val > 0:
        try:
            uf_code = str(ad_detail.get("state") or "BR").upper()
            q_terms = " ".join(title.split()[:4])
            ref_url = build_olx_url(keyword=q_terms, state_uf=uf_code, page=1)
            ref_html = _cache_get(ref_url)
            if not ref_html:
                ref_html = fetch_olx_html(ref_url)
            ref_ads, ref_stats = parse_search_ads(ref_html)
            if ref_stats and ref_stats.get("count", 0) >= 3 and ref_stats.get("average", 0) > 0:
                market_stats = ref_stats
        except Exception:
            pass

    lead_intel = analyze_lead_intelligence(
        ad={
            "title": title,
            "description": description,
            "price": price_val,
            "badges": ad_badges,
            "location": location,
            "seller_name": seller_info.get("name", ""),
            "ddd": seller_info.get("ddd", "")
        },
        market_stats=market_stats
    )

    gemini_diagnosis = synthesize_with_gemini(
        ad_title=title,
        ad_desc=description,
        price=price_val,
        stats=market_stats
    )

    return {
        "ad_url": ad_url,
        "title": title or "",
        "price": price_val,
        "price_formatted": brl(price_val) if price_val > 0 else "",
        "description": description or "",
        "images": images,
        "specs": specs,
        "breadcrumbs": breadcrumbs,
        "location": location or "",
        "seller_info": seller_info,
        "risk_score": risk_score,
        "verdict": verdict,
        "verdict_color": verdict_color,
        "red_flags": red_flags,
        "positive_flags": positive_flags,
        "lead_intel": lead_intel,
        "gemini_diagnosis": gemini_diagnosis,
        "market_stats": market_stats,
        "engine_used": fetch_meta.get("engine") if isinstance(fetch_meta, dict) else primary_engine,
        "data_quality": {
            "market_baseline_available": bool(market_stats.get("average")),
            "title_available": bool(title),
            "description_available": bool(description),
            "price_available": price_val > 0
        }
    }
