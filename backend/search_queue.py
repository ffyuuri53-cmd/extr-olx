import asyncio
import json
import math
import secrets
import time
from typing import Dict, List, Optional
from .database import _get_upstash_creds, _upstash_cmd


class SearchQueueCoordinator:
    """
    Coordenador assíncrono de Fila Inteligente e Cooldown Protetor de Buscas.
    Serializa buscas concorrentes entre múltiplos leads e aplica cooldown entre
    requisições para evitar falhas por rate-limit / bloqueios da OLX e APIs.
    Sincroniza estado via Upstash Redis automaticamente quando configurado (Vercel Serverless).
    """

    REDIS_STATE_KEY = "nexus:search:queue_state"
    REDIS_LOCK_KEY = "nexus:search:queue_lock"

    def __init__(
        self,
        global_cooldown_sec: float = 4.0,
        lead_cooldown_sec: float = 6.0,
        slot_poll_ttl_sec: float = 20.0,
        ready_claim_ttl_sec: float = 15.0,
        active_ttl_sec: float = 75.0,
    ):
        self.global_cooldown_sec = global_cooldown_sec
        self.lead_cooldown_sec = lead_cooldown_sec
        self.slot_poll_ttl_sec = slot_poll_ttl_sec
        self.ready_claim_ttl_sec = ready_claim_ttl_sec
        self.active_ttl_sec = active_ttl_sec

        self._lock = asyncio.Lock()
        self._active_ticket: Optional[dict] = None
        self._ready_ticket: Optional[dict] = None
        self._waiting_queue: List[dict] = []
        self._last_global_finish: float = 0.0
        self._last_lead_finish: Dict[str, float] = {}

    @staticmethod
    def _lead_key(vulgo: str, ip: str) -> str:
        clean_v = (vulgo or "").strip().lower()
        return clean_v if clean_v else f"ip:{ip or '127.0.0.1'}"

    def _export_state(self) -> dict:
        return {
            "active_ticket": self._active_ticket,
            "ready_ticket": self._ready_ticket,
            "waiting_queue": self._waiting_queue,
            "last_global_finish": self._last_global_finish,
            "last_lead_finish": self._last_lead_finish,
        }

    def _import_state(self, data: dict):
        if not isinstance(data, dict):
            return
        self._active_ticket = data.get("active_ticket")
        self._ready_ticket = data.get("ready_ticket")
        self._waiting_queue = data.get("waiting_queue") or []
        self._last_global_finish = float(data.get("last_global_finish") or 0.0)
        self._last_lead_finish = data.get("last_lead_finish") or {}

    def _redis_pull_state(self):
        if not _get_upstash_creds()[0]:
            return
        raw = _upstash_cmd("GET", self.REDIS_STATE_KEY)
        if raw:
            try:
                self._import_state(json.loads(raw))
            except Exception:
                pass

    def _redis_push_state(self):
        if not _get_upstash_creds()[0]:
            return
        # Limpa entradas antigas de _last_lead_finish (> 5 min) para manter payload enxuto
        cutoff = time.time() - 300.0
        self._last_lead_finish = {
            k: v for k, v in self._last_lead_finish.items() if v >= cutoff
        }
        try:
            payload = json.dumps(self._export_state(), ensure_ascii=False)
            _upstash_cmd("SET", self.REDIS_STATE_KEY, payload, "EX", "300")
        except Exception:
            pass

    async def _acquire_dist_lock(self) -> Optional[str]:
        if not _get_upstash_creds()[0]:
            return None
        nonce = secrets.token_hex(8)
        for _ in range(8):
            res = await asyncio.to_thread(_upstash_cmd, "SET", self.REDIS_LOCK_KEY, nonce, "NX", "PX", "3000")
            if res == "OK":
                return nonce
            await asyncio.sleep(0.08)
        return None

    async def _release_dist_lock(self, nonce: Optional[str]):
        if not nonce or not _get_upstash_creds()[0]:
            return
        try:
            cur = await asyncio.to_thread(_upstash_cmd, "GET", self.REDIS_LOCK_KEY)
            if cur == nonce:
                await asyncio.to_thread(_upstash_cmd, "DEL", self.REDIS_LOCK_KEY)
        except Exception:
            pass

    def _cooldown_remaining_for(self, lead_key: str, now: float) -> float:
        rem_global = 0.0
        if self._last_global_finish > 0:
            rem_global = max(0.0, self.global_cooldown_sec - (now - self._last_global_finish))
        rem_lead = 0.0
        last_lead = self._last_lead_finish.get(lead_key, 0.0)
        if last_lead > 0:
            rem_lead = max(0.0, self.lead_cooldown_sec - (now - last_lead))
        return max(rem_global, rem_lead)

    def _cleanup_and_advance(self, now: float):
        if self._active_ticket is not None:
            if (now - self._active_ticket["started_at"]) > self.active_ttl_sec:
                self._active_ticket = None
                self._last_global_finish = now

        if self._ready_ticket is not None:
            if (now - self._ready_ticket["ready_at"]) > self.ready_claim_ttl_sec:
                self._ready_ticket = None

        self._waiting_queue = [
            t for t in self._waiting_queue
            if (now - t["last_seen"]) <= self.slot_poll_ttl_sec
        ]

        if self._active_ticket is None and self._ready_ticket is None and self._waiting_queue:
            head = self._waiting_queue[0]
            rem = self._cooldown_remaining_for(head["lead_key"], now)
            if rem <= 0.05:
                self._waiting_queue.pop(0)
                head["ready_at"] = now
                self._ready_ticket = head

    def _build_snapshot(self, ticket_id: str, now: float) -> dict:
        if self._active_ticket and self._active_ticket["ticket_id"] == ticket_id:
            return {
                "ticket_id": ticket_id,
                "status": "active",
                "position": 0,
                "cooldown_remaining": 0.0,
                "queue_size": len(self._waiting_queue),
                "phase_title": "EXTRAINDO ANÚNCIOS REAIS...",
                "phase_message": "Conectando ao motor de extração em tempo real...",
            }

        if self._ready_ticket and self._ready_ticket["ticket_id"] == ticket_id:
            return {
                "ticket_id": ticket_id,
                "status": "ready",
                "position": 0,
                "cooldown_remaining": 0.0,
                "queue_size": len(self._waiting_queue),
                "phase_title": "INICIANDO EXTRAÇÃO INTELIGENTE...",
                "phase_message": "Filtros validados! Iniciando varredura na OLX Brasil...",
            }

        for idx, t in enumerate(self._waiting_queue):
            if t["ticket_id"] == ticket_id:
                rem = self._cooldown_remaining_for(t["lead_key"], now)
                busy = self._active_ticket is not None or self._ready_ticket is not None or idx > 0
                if busy:
                    pos = idx + (1 if (self._active_ticket or self._ready_ticket) else 0)
                    return {
                        "ticket_id": ticket_id,
                        "status": "filtering",
                        "position": pos,
                        "cooldown_remaining": round(rem, 1),
                        "queue_size": len(self._waiting_queue),
                        "phase_title": "FILTRANDO E CALIBRANDO BUSCA...",
                        "phase_message": "Filtrando critérios e validando parâmetros da sua consulta...",
                    }
                rem_ceil = max(1, int(math.ceil(rem))) if rem > 0.05 else 0
                return {
                    "ticket_id": ticket_id,
                    "status": "cooldown",
                    "position": 0,
                    "cooldown_remaining": round(rem, 1),
                    "queue_size": len(self._waiting_queue),
                    "phase_title": "CALIBRANDO FILTROS DE PRECISÃO...",
                    "phase_message": f"Sincronizando janela segura anti-falhas ({rem_ceil}s)...",
                }

        return {
            "ticket_id": ticket_id,
            "status": "not_found",
            "position": -1,
            "cooldown_remaining": 0.0,
            "queue_size": len(self._waiting_queue),
            "phase_title": "REINICIANDO FILA...",
            "phase_message": "Revalidando parâmetros da consulta...",
        }

    async def acquire(self, vulgo: str = "", ip: str = "127.0.0.1") -> dict:
        async with self._lock:
            dlock = await self._acquire_dist_lock()
            try:
                await asyncio.to_thread(self._redis_pull_state)
                now = time.time()
                lead_key = self._lead_key(vulgo, ip)

                self._waiting_queue = [t for t in self._waiting_queue if t["lead_key"] != lead_key]
                if self._ready_ticket and self._ready_ticket["lead_key"] == lead_key:
                    self._ready_ticket = None

                self._cleanup_and_advance(now)

                ticket = {
                    "ticket_id": secrets.token_hex(12),
                    "lead_key": lead_key,
                    "created_at": now,
                    "last_seen": now,
                    "ready_at": 0.0,
                    "started_at": 0.0,
                }
                self._waiting_queue.append(ticket)
                self._cleanup_and_advance(now)
                snap = self._build_snapshot(ticket["ticket_id"], now)
                await asyncio.to_thread(self._redis_push_state)
                return snap
            finally:
                await self._release_dist_lock(dlock)

    async def poll(self, ticket_id: str) -> dict:
        async with self._lock:
            dlock = await self._acquire_dist_lock()
            try:
                await asyncio.to_thread(self._redis_pull_state)
                now = time.time()
                for t in self._waiting_queue:
                    if t["ticket_id"] == ticket_id:
                        t["last_seen"] = now
                        break
                if self._ready_ticket and self._ready_ticket["ticket_id"] == ticket_id:
                    self._ready_ticket["last_seen"] = now
                self._cleanup_and_advance(now)
                snap = self._build_snapshot(ticket_id, now)
                await asyncio.to_thread(self._redis_push_state)
                return snap
            finally:
                await self._release_dist_lock(dlock)

    async def cancel(self, ticket_id: str) -> bool:
        async with self._lock:
            dlock = await self._acquire_dist_lock()
            try:
                await asyncio.to_thread(self._redis_pull_state)
                removed = False
                before = len(self._waiting_queue)
                self._waiting_queue = [t for t in self._waiting_queue if t["ticket_id"] != ticket_id]
                if len(self._waiting_queue) != before:
                    removed = True
                if self._ready_ticket and self._ready_ticket["ticket_id"] == ticket_id:
                    self._ready_ticket = None
                    removed = True
                self._cleanup_and_advance(time.time())
                await asyncio.to_thread(self._redis_push_state)
                return removed
            finally:
                await self._release_dist_lock(dlock)

    async def claim_for_execution(self, ticket_id: Optional[str], vulgo: str = "", ip: str = "127.0.0.1") -> str:
        if not ticket_id:
            snap = await self.acquire(vulgo=vulgo, ip=ip)
            ticket_id = snap["ticket_id"]

        deadline = time.time() + self.active_ttl_sec
        while True:
            async with self._lock:
                dlock = await self._acquire_dist_lock()
                try:
                    await asyncio.to_thread(self._redis_pull_state)
                    now = time.time()
                    for t in self._waiting_queue:
                        if t["ticket_id"] == ticket_id:
                            t["last_seen"] = now
                            break
                    self._cleanup_and_advance(now)

                    if self._ready_ticket and self._ready_ticket["ticket_id"] == ticket_id:
                        ticket = self._ready_ticket
                        self._ready_ticket = None
                        ticket["started_at"] = now
                        self._active_ticket = ticket
                        await asyncio.to_thread(self._redis_push_state)
                        return ticket_id

                    snap = self._build_snapshot(ticket_id, now)
                    if snap["status"] == "not_found":
                        lead_key = self._lead_key(vulgo, ip)
                        new_t = {
                            "ticket_id": ticket_id,
                            "lead_key": lead_key,
                            "created_at": now,
                            "last_seen": now,
                            "ready_at": 0.0,
                            "started_at": 0.0,
                        }
                        self._waiting_queue.append(new_t)
                        self._cleanup_and_advance(now)
                        if self._ready_ticket and self._ready_ticket["ticket_id"] == ticket_id:
                            ticket = self._ready_ticket
                            self._ready_ticket = None
                            ticket["started_at"] = now
                            self._active_ticket = ticket
                            await asyncio.to_thread(self._redis_push_state)
                            return ticket_id
                    await asyncio.to_thread(self._redis_push_state)
                finally:
                    await self._release_dist_lock(dlock)

            if time.time() >= deadline:
                raise TimeoutError("Tempo limite aguardando fila de extração.")
            await asyncio.sleep(0.35)

    async def release(self, ticket_id: str, vulgo: str = "", ip: str = "127.0.0.1"):
        async with self._lock:
            dlock = await self._acquire_dist_lock()
            try:
                await asyncio.to_thread(self._redis_pull_state)
                now = time.time()
                lead_key = self._lead_key(vulgo, ip)
                if self._active_ticket and self._active_ticket["ticket_id"] == ticket_id:
                    self._active_ticket = None
                self._last_global_finish = now
                self._last_lead_finish[lead_key] = now
                self._cleanup_and_advance(now)
                await asyncio.to_thread(self._redis_push_state)
            finally:
                await self._release_dist_lock(dlock)

    async def get_status(self) -> dict:
        async with self._lock:
            await asyncio.to_thread(self._redis_pull_state)
            now = time.time()
            self._cleanup_and_advance(now)
            rem = max(0.0, self.global_cooldown_sec - (now - self._last_global_finish)) if self._last_global_finish > 0 else 0.0
            return {
                "busy": self._active_ticket is not None or self._ready_ticket is not None,
                "queue_size": len(self._waiting_queue),
                "global_cooldown_remaining": round(rem, 1),
            }


search_coordinator = SearchQueueCoordinator()
