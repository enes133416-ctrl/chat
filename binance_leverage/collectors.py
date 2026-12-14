"""Her Binance piyasası için kaldıraç + komisyon toplayıcıları.

Kullanılan uç noktalar (endpoint):

USDⓈ-M Futures (https://fapi.binance.com)
  GET /fapi/v1/exchangeInfo         public   -> sembol listesi
  GET /fapi/v1/leverageBracket      imzalı   -> kaldıraç kademeleri (max kaldıraç)
  GET /fapi/v1/commissionRate       imzalı   -> sembol bazında maker/taker (weight 20)

COIN-M Futures (https://dapi.binance.com)
  GET /dapi/v1/exchangeInfo         public
  GET /dapi/v2/leverageBracket      imzalı
  GET /dapi/v1/commissionRate       imzalı   (weight 20)

Isolated Margin (https://api.binance.com)
  GET /sapi/v1/margin/isolated/allPairs   imzalı -> izole margin çiftleri
  GET /sapi/v1/margin/isolatedMarginTier  imzalı -> kademeler (effectiveMultiple = kaldıraç)
  GET /sapi/v1/asset/tradeFee             imzalı -> tüm spot/margin çiftleri için maker/taker

Not: Komisyon oranları HESABA ÖZELDİR (VIP seviyesi, promosyonlar). API sizin
hesabınızın gerçek oranlarını döndürür. BNB ile ödeme indirimi bu oranlara dahil değildir.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any, Callable, Iterable

from .client import BinanceAPIError, BinanceClient
from .models import Instrument, to_decimal

log = logging.getLogger(__name__)

FAPI_URL = "https://fapi.binance.com"
DAPI_URL = "https://dapi.binance.com"
SPOT_URL = "https://api.binance.com"

Progress = Callable[[str, int, int, str], None]


def _as_list(data: Any) -> list[dict[str, Any]]:
    if data is None:
        return []
    if isinstance(data, dict):
        return [data]
    return list(data)


def _bracket_max(brackets: list[dict[str, Any]], lev_key: str, cap_key: str) -> tuple[int | None, Decimal | None]:
    """Kademeler arasından en yüksek kaldıracı ve o kademenin pozisyon üst sınırını bulur."""
    best_lev, best_cap = None, None
    for b in brackets:
        try:
            lev = int(Decimal(str(b[lev_key])))
        except (KeyError, ArithmeticError, ValueError):
            continue
        if best_lev is None or lev > best_lev:
            best_lev, best_cap = lev, to_decimal(b.get(cap_key))
    return best_lev, best_cap


class Market:
    name: str = ""
    key: str = ""

    def __init__(self, client: BinanceClient):
        self.client = client

    def instruments(self, symbols: Iterable[str] | None = None) -> list[Instrument]:
        raise NotImplementedError

    def fill_fees(self, instruments: list[Instrument], progress: Progress | None = None) -> None:
        raise NotImplementedError


class _FuturesMarket(Market):
    exchange_info_path = ""
    bracket_path = ""
    commission_path = ""
    status_field = "status"
    cap_field = ""

    def _brackets(self) -> dict[str, list[dict[str, Any]]]:
        data = self.client.get(self.bracket_path, signed=True, weight=1)
        return {row["symbol"]: row.get("brackets", []) for row in _as_list(data)}

    def instruments(self, symbols: Iterable[str] | None = None) -> list[Instrument]:
        wanted = {s.upper() for s in symbols} if symbols else None
        info = self.client.get(self.exchange_info_path, weight=1)
        brackets = self._brackets()
        result = []
        for s in info.get("symbols", []):
            if s.get(self.status_field) != "TRADING":
                continue
            if wanted and s["symbol"] not in wanted:
                continue
            br = brackets.get(s["symbol"], [])
            lev, cap = _bracket_max(br, "initialLeverage", self.cap_field)
            result.append(
                Instrument(
                    market=self.name,
                    symbol=s["symbol"],
                    base_asset=s.get("baseAsset", ""),
                    quote_asset=s.get("quoteAsset", ""),
                    contract_type=s.get("contractType", ""),
                    max_leverage=lev,
                    max_leverage_cap=cap,
                    brackets=br,
                )
            )
        return result

    def fill_fees(self, instruments: list[Instrument], progress: Progress | None = None) -> None:
        total = len(instruments)
        for i, inst in enumerate(instruments, 1):
            if progress:
                progress(self.name, i, total, inst.symbol)
            try:
                data = self.client.get(
                    self.commission_path, {"symbol": inst.symbol}, signed=True, weight=20
                )
                row = _as_list(data)[0] if data else {}
                inst.maker_fee = to_decimal(row.get("makerCommissionRate"))
                inst.taker_fee = to_decimal(row.get("takerCommissionRate"))
            except BinanceAPIError as exc:
                inst.fee_error = str(exc)
                log.warning("%s %s komisyon alınamadı: %s", self.name, inst.symbol, exc)


class UsdmFutures(_FuturesMarket):
    name = "USDⓈ-M Futures"
    key = "usdm"
    exchange_info_path = "/fapi/v1/exchangeInfo"
    bracket_path = "/fapi/v1/leverageBracket"
    commission_path = "/fapi/v1/commissionRate"
    status_field = "status"
    cap_field = "notionalCap"


class CoinmFutures(_FuturesMarket):
    name = "COIN-M Futures"
    key = "coinm"
    exchange_info_path = "/dapi/v1/exchangeInfo"
    bracket_path = "/dapi/v2/leverageBracket"
    commission_path = "/dapi/v1/commissionRate"
    status_field = "contractStatus"
    cap_field = "qtyCap"


class IsolatedMargin(Market):
    name = "Isolated Margin"
    key = "margin"

    def instruments(self, symbols: Iterable[str] | None = None) -> list[Instrument]:
        wanted = {s.upper() for s in symbols} if symbols else None
        pairs = self.client.get("/sapi/v1/margin/isolated/allPairs", signed=True, weight=10)
        result = []
        for p in _as_list(pairs):
            if not p.get("isMarginTrade", True):
                continue
            if wanted and p["symbol"] not in wanted:
                continue
            try:
                tiers = _as_list(
                    self.client.get(
                        "/sapi/v1/margin/isolatedMarginTier",
                        {"symbol": p["symbol"]}, signed=True, weight=1,
                    )
                )
            except BinanceAPIError as exc:
                log.warning("Isolated margin kademe alınamadı %s: %s", p["symbol"], exc)
                tiers = []
            lev, _ = _bracket_max(tiers, "effectiveMultiple", "quoteAssetMaxBorrowable")
            result.append(
                Instrument(
                    market=self.name,
                    symbol=p["symbol"],
                    base_asset=p.get("base", ""),
                    quote_asset=p.get("quote", ""),
                    contract_type="MARGIN",
                    max_leverage=lev,
                    brackets=tiers,
                )
            )
        return result

    def fill_fees(self, instruments: list[Instrument], progress: Progress | None = None) -> None:
        if not instruments:
            return
        if progress:
            progress(self.name, 1, 1, "tradeFee (toplu)")
        data = self.client.get("/sapi/v1/asset/tradeFee", signed=True, weight=1)
        fees = {row["symbol"]: row for row in _as_list(data)}
        for inst in instruments:
            row = fees.get(inst.symbol)
            if row is None:
                inst.fee_error = "tradeFee cevabında yok"
                continue
            inst.maker_fee = to_decimal(row.get("makerCommission"))
            inst.taker_fee = to_decimal(row.get("takerCommission"))


def build_markets(keys: Iterable[str], api_key: str | None, api_secret: str | None) -> list[Market]:
    markets: list[Market] = []
    for key in keys:
        if key == "usdm":
            client = BinanceClient(FAPI_URL, api_key, api_secret, time_path="/fapi/v1/time", weight_limit=2400)
            markets.append(UsdmFutures(client))
        elif key == "coinm":
            client = BinanceClient(DAPI_URL, api_key, api_secret, time_path="/dapi/v1/time", weight_limit=2400)
            markets.append(CoinmFutures(client))
        elif key == "margin":
            client = BinanceClient(SPOT_URL, api_key, api_secret, time_path="/api/v3/time", weight_limit=6000)
            markets.append(IsolatedMargin(client))
        else:
            raise ValueError(f"Bilinmeyen piyasa: {key}")
    return markets


def sort_by_leverage(instruments: list[Instrument]) -> list[Instrument]:
    """En yüksek kaldıraçtan en düşüğe; kaldıracı bilinmeyenler en sonda."""
    return sorted(
        instruments,
        key=lambda i: (i.max_leverage is None, -(i.max_leverage or 0), i.market, i.symbol),
    )
