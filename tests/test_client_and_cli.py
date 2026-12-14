import hashlib
import hmac
from urllib.parse import parse_qsl, urlsplit

import pytest

from binance_leverage import cli
from binance_leverage.client import BinanceAPIError, BinanceClient, RestrictedLocationError


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}
        self.text = str(payload)

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.urls = []
        self.headers = []

    def get(self, url, headers=None, timeout=None):
        self.urls.append(url)
        self.headers.append(headers)
        return self.responses.pop(0)


def make_client(responses, **kw):
    sleeps = []
    session = FakeSession(responses)
    client = BinanceClient(
        "https://fapi.example", "KEY", "SECRET",
        time_path="/fapi/v1/time", session=session,
        sleep=sleeps.append, clock=lambda: 1_700_000_000.0, **kw,
    )
    return client, session, sleeps


def test_signed_request_has_valid_signature():
    client, session, _ = make_client([
        FakeResponse(payload={"serverTime": 1_700_000_000_500}),
        FakeResponse(payload={"ok": True}),
    ])
    assert client.get("/fapi/v1/commissionRate", {"symbol": "BTCUSDT"}, signed=True) == {"ok": True}
    url = session.urls[1]
    query = urlsplit(url).query
    unsigned, signature = query.rsplit("&signature=", 1)
    expected = hmac.new(b"SECRET", unsigned.encode(), hashlib.sha256).hexdigest()
    assert signature == expected
    params = dict(parse_qsl(unsigned))
    assert params["symbol"] == "BTCUSDT"
    assert params["timestamp"] == "1700000000500"  # sunucu saatine göre düzeltilmiş
    assert session.headers[1]["X-MBX-APIKEY"] == "KEY"


def test_retry_on_429():
    client, session, sleeps = make_client([
        FakeResponse(429, {"code": -1003, "msg": "Too many"}, {"Retry-After": "7"}),
        FakeResponse(payload=[1]),
    ])
    assert client.get("/fapi/v1/exchangeInfo") == [1]
    assert sleeps == [7.0]


def test_451_raises_restricted():
    client, _, _ = make_client([FakeResponse(451, {"code": 0, "msg": "restricted"})])
    with pytest.raises(RestrictedLocationError):
        client.get("/fapi/v1/exchangeInfo")


def test_client_error_not_retried():
    client, session, _ = make_client([FakeResponse(400, {"code": -1121, "msg": "Invalid symbol."})])
    with pytest.raises(BinanceAPIError) as e:
        client.get("/fapi/v1/exchangeInfo")
    assert e.value.code == -1121 and len(session.urls) == 1


def test_throttle_waits_when_weight_high():
    client, _, sleeps = make_client([
        FakeResponse(payload={}, headers={"x-mbx-used-weight-1m": "2390"}),
        FakeResponse(payload={}),
    ])
    client.get("/fapi/v1/exchangeInfo")
    client.get("/fapi/v1/exchangeInfo", weight=20)
    assert len(sleeps) == 1 and sleeps[0] > 0


def test_cli_requires_keys(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("BINANCE_API_KEY", raising=False)
    monkeypatch.delenv("BINANCE_API_SECRET", raising=False)
    assert cli.main(["--env-file", str(tmp_path / "none.env")]) == 2
    assert "BINANCE_API_KEY" in capsys.readouterr().err


def test_cli_end_to_end(monkeypatch, tmp_path, capsys):
    from tests.test_collectors import make_usdm

    monkeypatch.setenv("BINANCE_API_KEY", "k")
    monkeypatch.setenv("BINANCE_API_SECRET", "s")
    monkeypatch.setattr(cli, "build_markets", lambda keys, k, s: [make_usdm()])
    out_csv, out_json, out_md = tmp_path / "r.csv", tmp_path / "r.json", tmp_path / "r.md"
    rc = cli.main(["-q", "--csv", str(out_csv), "--json", str(out_json), "--md", str(out_md), "--env-file", "/nonexistent"])
    assert rc == 0
    out = capsys.readouterr().out
    assert out.index("BTCUSDT") < out.index("ETHUSDC") < out.index("XYZUSDT")
    assert "125x" in out and "MAKER ÜCRETSİZ" in out
    assert out_csv.exists() and out_json.exists() and out_md.exists()

    rc = cli.main(["-q", "--only", "maker-free", "--no-table", "--env-file", "/nonexistent"])
    out = capsys.readouterr().out
    assert "ETHUSDC" in out and "BTCUSDT" not in out
