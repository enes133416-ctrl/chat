from decimal import Decimal

import pytest

from binance_leverage.client import BinanceAPIError
from binance_leverage.collectors import CoinmFutures, IsolatedMargin, UsdmFutures, sort_by_leverage
from binance_leverage.models import FREE, MAKER_FREE, PAID, UNKNOWN


class FakeClient:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, path, params=None, *, signed=False, weight=1):
        self.calls.append((path, params, signed, weight))
        handler = self.routes[path]
        return handler(params or {}) if callable(handler) else handler


USDM_INFO = {
    "symbols": [
        {"symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC", "quoteAsset": "USDT", "contractType": "PERPETUAL"},
        {"symbol": "ETHUSDC", "status": "TRADING", "baseAsset": "ETH", "quoteAsset": "USDC", "contractType": "PERPETUAL"},
        {"symbol": "XYZUSDT", "status": "TRADING", "baseAsset": "XYZ", "quoteAsset": "USDT", "contractType": "PERPETUAL"},
        {"symbol": "OLDUSDT", "status": "SETTLING", "baseAsset": "OLD", "quoteAsset": "USDT", "contractType": "PERPETUAL"},
    ]
}
USDM_BRACKETS = [
    {"symbol": "BTCUSDT", "brackets": [
        {"bracket": 1, "initialLeverage": 125, "notionalCap": 50000},
        {"bracket": 2, "initialLeverage": 100, "notionalCap": 600000},
    ]},
    {"symbol": "ETHUSDC", "brackets": [{"bracket": 1, "initialLeverage": 100, "notionalCap": 25000}]},
    {"symbol": "XYZUSDT", "brackets": [{"bracket": 1, "initialLeverage": 20, "notionalCap": 5000}]},
]
USDM_FEES = {
    "BTCUSDT": {"symbol": "BTCUSDT", "makerCommissionRate": "0.0002", "takerCommissionRate": "0.0005"},
    "ETHUSDC": {"symbol": "ETHUSDC", "makerCommissionRate": "0.0000", "takerCommissionRate": "0.0004"},
}


def usdm_fee(params):
    sym = params["symbol"]
    if sym not in USDM_FEES:
        raise BinanceAPIError(400, -1121, "Invalid symbol.", "/fapi/v1/commissionRate")
    return USDM_FEES[sym]


def make_usdm():
    return UsdmFutures(FakeClient({
        "/fapi/v1/exchangeInfo": USDM_INFO,
        "/fapi/v1/leverageBracket": USDM_BRACKETS,
        "/fapi/v1/commissionRate": usdm_fee,
    }))


def test_usdm_instruments_and_fees():
    m = make_usdm()
    items = m.instruments()
    assert [i.symbol for i in items] == ["BTCUSDT", "ETHUSDC", "XYZUSDT"]  # SETTLING atlandı
    btc = items[0]
    assert btc.max_leverage == 125
    assert btc.max_leverage_cap == Decimal("50000")

    m.fill_fees(items)
    by = {i.symbol: i for i in items}
    assert by["BTCUSDT"].fee_status == PAID
    assert by["ETHUSDC"].fee_status == MAKER_FREE
    assert by["XYZUSDT"].fee_status == UNKNOWN and by["XYZUSDT"].fee_error

    # commissionRate imzalı ve weight 20 olarak çağrılmalı
    fee_calls = [c for c in m.client.calls if c[0] == "/fapi/v1/commissionRate"]
    assert all(c[2] is True and c[3] == 20 for c in fee_calls)


def test_symbol_filter():
    items = make_usdm().instruments(["btcusdt"])
    assert [i.symbol for i in items] == ["BTCUSDT"]


def test_coinm():
    m = CoinmFutures(FakeClient({
        "/dapi/v1/exchangeInfo": {"symbols": [
            {"symbol": "BTCUSD_PERP", "contractStatus": "TRADING", "baseAsset": "BTC", "quoteAsset": "USD", "contractType": "PERPETUAL"},
        ]},
        "/dapi/v2/leverageBracket": [
            {"symbol": "BTCUSD_PERP", "notionalCoef": 1.0, "brackets": [
                {"bracket": 1, "initialLeverage": 125, "qtyCap": 5},
                {"bracket": 2, "initialLeverage": 100, "qtyCap": 10},
            ]},
        ],
        "/dapi/v1/commissionRate": {"symbol": "BTCUSD_PERP", "makerCommissionRate": "0", "takerCommissionRate": "0"},
    }))
    items = m.instruments()
    m.fill_fees(items)
    assert items[0].max_leverage == 125
    assert items[0].fee_status == FREE


def test_isolated_margin():
    tiers = {
        "BTCUSDT": [{"symbol": "BTCUSDT", "tier": 1, "effectiveMultiple": "10"}, {"symbol": "BTCUSDT", "tier": 2, "effectiveMultiple": "5"}],
        "BTCFDUSD": [{"symbol": "BTCFDUSD", "tier": 1, "effectiveMultiple": "5"}],
    }
    m = IsolatedMargin(FakeClient({
        "/sapi/v1/margin/isolated/allPairs": [
            {"symbol": "BTCUSDT", "base": "BTC", "quote": "USDT", "isMarginTrade": True},
            {"symbol": "BTCFDUSD", "base": "BTC", "quote": "FDUSD", "isMarginTrade": True},
            {"symbol": "OFFUSDT", "base": "OFF", "quote": "USDT", "isMarginTrade": False},
        ],
        "/sapi/v1/margin/isolatedMarginTier": lambda p: tiers[p["symbol"]],
        "/sapi/v1/asset/tradeFee": [
            {"symbol": "BTCUSDT", "makerCommission": "0.001", "takerCommission": "0.001"},
            {"symbol": "BTCFDUSD", "makerCommission": "0", "takerCommission": "0"},
        ],
    }))
    items = m.instruments()
    m.fill_fees(items)
    by = {i.symbol: i for i in items}
    assert set(by) == {"BTCUSDT", "BTCFDUSD"}
    assert by["BTCUSDT"].max_leverage == 10 and by["BTCUSDT"].fee_status == PAID
    assert by["BTCFDUSD"].max_leverage == 5 and by["BTCFDUSD"].fee_status == FREE


def test_sort_by_leverage_desc_unknown_last():
    m = make_usdm()
    items = m.instruments()
    items[2].max_leverage = None
    ordered = sort_by_leverage(items)
    assert [i.max_leverage for i in ordered] == [125, 100, None]


@pytest.mark.parametrize("maker,taker,expected", [
    ("0", "0", FREE),
    ("-0.0001", "0.0004", MAKER_FREE),
    ("0.0002", "0.0005", PAID),
])
def test_fee_status(maker, taker, expected):
    from binance_leverage.models import Instrument
    i = Instrument("x", "S", maker_fee=Decimal(maker), taker_fee=Decimal(taker))
    assert i.fee_status == expected
