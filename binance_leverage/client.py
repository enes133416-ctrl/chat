"""Küçük, bağımlılığı az bir Binance REST istemcisi.

- Public ve imzalı (HMAC-SHA256) GET istekleri
- Sunucu saati ile senkronizasyon (-1021 timestamp hatalarına karşı)
- Dakikalık "request weight" limitine göre otomatik bekleme
- 429 / 418 / 5xx durumlarında tekrar deneme
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from typing import Any, Callable
from urllib.parse import urlencode

import requests

log = logging.getLogger(__name__)

# Binance cevap başlıklarında kullanılan ağırlık sayaçları
_WEIGHT_HEADERS = (
    "x-mbx-used-weight-1m",
    "x-sapi-used-ip-weight-1m",
    "x-sapi-used-uid-weight-1m",
)


class BinanceAPIError(Exception):
    def __init__(self, status: int, code: Any = None, msg: str = "", path: str = ""):
        self.status = status
        self.code = code
        self.msg = msg
        self.path = path
        super().__init__(f"HTTP {status} {path} code={code} msg={msg}")


class RestrictedLocationError(BinanceAPIError):
    """HTTP 451: Binance bu IP'nin bulunduğu ülkeden hizmet vermiyor."""


class BinanceClient:
    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        api_secret: str | None = None,
        *,
        time_path: str | None = None,
        weight_limit: int = 2400,
        safety_ratio: float = 0.85,
        recv_window: int = 10_000,
        timeout: float = 15.0,
        max_retries: int = 5,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.api_secret = api_secret
        self.time_path = time_path
        self.weight_limit = weight_limit
        self.safety_ratio = safety_ratio
        self.recv_window = recv_window
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = session or requests.Session()
        self._sleep = sleep
        self._clock = clock
        self._time_offset_ms: int | None = None
        self._used_weight = 0
        self._window_minute = int(self._clock() // 60)

    # ------------------------------------------------------------------ util
    @property
    def has_credentials(self) -> bool:
        return bool(self.api_key and self.api_secret)

    def _now_ms(self) -> int:
        return int(self._clock() * 1000)

    def sync_time(self) -> None:
        if not self.time_path:
            self._time_offset_ms = 0
            return
        server = self.get(self.time_path, weight=1)
        self._time_offset_ms = int(server["serverTime"]) - self._now_ms()
        log.debug("%s saat farkı: %s ms", self.base_url, self._time_offset_ms)

    def _sign(self, params: dict[str, Any]) -> str:
        if not self.has_credentials:
            raise RuntimeError(
                "Bu istek API anahtarı gerektiriyor. BINANCE_API_KEY ve "
                "BINANCE_API_SECRET ortam değişkenlerini (veya .env dosyasını) ayarlayın."
            )
        if self._time_offset_ms is None:
            self.sync_time()
        params = dict(params)
        params["timestamp"] = self._now_ms() + (self._time_offset_ms or 0)
        params["recvWindow"] = self.recv_window
        query = urlencode(params)
        signature = hmac.new(
            self.api_secret.encode(), query.encode(), hashlib.sha256
        ).hexdigest()
        return f"{query}&signature={signature}"

    # -------------------------------------------------------- weight control
    def _roll_window(self) -> None:
        minute = int(self._clock() // 60)
        if minute != self._window_minute:
            self._window_minute = minute
            self._used_weight = 0

    def _throttle(self, weight: int) -> None:
        self._roll_window()
        budget = self.weight_limit * self.safety_ratio
        if self._used_weight + weight > budget:
            wait = 60 - (self._clock() % 60) + 1
            log.info(
                "Ağırlık limiti yaklaşıldı (%s/%s), %.0f sn bekleniyor...",
                self._used_weight, self.weight_limit, wait,
            )
            self._sleep(wait)
            self._roll_window()
            self._used_weight = 0

    def _update_weight(self, resp: requests.Response, weight: int) -> None:
        self._roll_window()
        seen = None
        for header in _WEIGHT_HEADERS:
            value = resp.headers.get(header)
            if value is not None:
                try:
                    seen = max(seen or 0, int(value))
                except ValueError:
                    pass
        self._used_weight = seen if seen is not None else self._used_weight + weight

    # ---------------------------------------------------------------- request
    def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        signed: bool = False,
        weight: int = 1,
    ) -> Any:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        attempt = 0
        while True:
            attempt += 1
            self._throttle(weight)
            headers = {}
            if signed:
                query = self._sign(params)
                headers["X-MBX-APIKEY"] = self.api_key
            else:
                query = urlencode(params)
                if self.api_key:
                    headers["X-MBX-APIKEY"] = self.api_key
            url = f"{self.base_url}{path}" + (f"?{query}" if query else "")

            try:
                resp = self.session.get(url, headers=headers, timeout=self.timeout)
            except requests.RequestException as exc:
                if attempt >= self.max_retries:
                    raise
                backoff = min(2 ** attempt, 30)
                log.warning("Ağ hatası (%s), %s sn sonra tekrar: %s", exc, backoff, path)
                self._sleep(backoff)
                continue

            self._update_weight(resp, weight)

            if resp.status_code == 200:
                return resp.json()

            code, msg = None, resp.text[:300]
            try:
                body = resp.json()
                code, msg = body.get("code"), body.get("msg", msg)
            except ValueError:
                pass

            if resp.status_code == 451:
                raise RestrictedLocationError(451, code, msg or "Restricted location", path)

            retryable = resp.status_code in (429, 418) or resp.status_code >= 500
            if code == -1021 and signed:  # timestamp senkron dışı
                self._time_offset_ms = None
                retryable = True

            if not retryable or attempt >= self.max_retries:
                raise BinanceAPIError(resp.status_code, code, msg, path)

            retry_after = resp.headers.get("Retry-After")
            wait = float(retry_after) if retry_after else min(2 ** attempt, 60)
            log.warning("HTTP %s (%s), %.0f sn sonra tekrar: %s", resp.status_code, code, wait, path)
            self._sleep(wait)
