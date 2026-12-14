from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

# Ücret durumu kodları (filtrelemede kullanılır)
FREE = "free"              # maker ve taker ücretsiz
MAKER_FREE = "maker-free"  # sadece maker ücretsiz (veya iade)
TAKER_FREE = "taker-free"  # sadece taker ücretsiz
PAID = "paid"              # ikisi de ücretli
UNKNOWN = "unknown"        # komisyon çekilemedi

STATUS_LABELS = {
    FREE: "ÜCRETSİZ",
    MAKER_FREE: "MAKER ÜCRETSİZ",
    TAKER_FREE: "TAKER ÜCRETSİZ",
    PAID: "ÜCRETLİ",
    UNKNOWN: "BİLİNMİYOR",
}


def to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


@dataclass
class Instrument:
    market: str                     # "USDⓈ-M Futures", "COIN-M Futures", "Isolated Margin"
    symbol: str
    base_asset: str = ""
    quote_asset: str = ""
    contract_type: str = ""         # PERPETUAL, CURRENT_QUARTER, ..., MARGIN
    max_leverage: int | None = None
    # Max kaldıraçta açılabilecek pozisyon üst sınırı (USDⓈ-M: notional, COIN-M: kontrat adedi)
    max_leverage_cap: Decimal | None = None
    maker_fee: Decimal | None = None  # oran, ör. 0.0002 = %0.02
    taker_fee: Decimal | None = None
    fee_error: str | None = None
    brackets: list[dict[str, Any]] = field(default_factory=list, repr=False)

    @property
    def fee_status(self) -> str:
        if self.maker_fee is None or self.taker_fee is None:
            return UNKNOWN
        maker_free = self.maker_fee <= 0
        taker_free = self.taker_fee <= 0
        if maker_free and taker_free:
            return FREE
        if maker_free:
            return MAKER_FREE
        if taker_free:
            return TAKER_FREE
        return PAID

    @property
    def fee_status_label(self) -> str:
        label = STATUS_LABELS[self.fee_status]
        if self.maker_fee is not None and self.maker_fee < 0:
            label += " (maker iade)"
        return label

    def to_dict(self) -> dict[str, Any]:
        return {
            "market": self.market,
            "symbol": self.symbol,
            "base_asset": self.base_asset,
            "quote_asset": self.quote_asset,
            "contract_type": self.contract_type,
            "max_leverage": self.max_leverage,
            "max_leverage_cap": str(self.max_leverage_cap) if self.max_leverage_cap is not None else None,
            "maker_fee_rate": str(self.maker_fee) if self.maker_fee is not None else None,
            "taker_fee_rate": str(self.taker_fee) if self.taker_fee is not None else None,
            "maker_fee_pct": pct(self.maker_fee),
            "taker_fee_pct": pct(self.taker_fee),
            "fee_status": self.fee_status,
            "fee_status_label": self.fee_status_label,
        }


def pct(rate: Decimal | None) -> str:
    """0.0002 -> '0.0200%'"""
    if rate is None:
        return "-"
    return f"{rate * 100:.4f}%"
