from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from . import report
from .client import RestrictedLocationError
from .collectors import build_markets, sort_by_leverage
from .models import FREE, MAKER_FREE, PAID, TAKER_FREE, UNKNOWN

FILTERS = {
    "all": None,
    "free": {FREE},
    "maker-free": {FREE, MAKER_FREE},
    "taker-free": {FREE, TAKER_FREE},
    "any-free": {FREE, MAKER_FREE, TAKER_FREE},
    "paid": {PAID},
    "unknown": {UNKNOWN},
}


def load_env_file(path: str | Path) -> None:
    """Basit .env okuyucu (python-dotenv bağımlılığı olmadan). Mevcut ortam değişkenlerini ezmez."""
    p = Path(path)
    if not p.is_file():
        return
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="python -m binance_leverage",
        description=(
            "Binance'teki kaldıraçlı tüm enstrümanları en yüksek kaldıraçtan en düşüğe sıralar "
            "ve her biri için hesabınıza ait maker/taker komisyonunu Binance API'sinden çeker."
        ),
    )
    p.add_argument(
        "--markets", nargs="+", choices=["usdm", "coinm", "margin"], default=["usdm", "coinm"],
        help="Taranacak piyasalar (varsayılan: usdm coinm). margin = izole margin.",
    )
    p.add_argument("--symbols", nargs="+", help="Sadece bu semboller (ör. BTCUSDT ETHUSDT)")
    p.add_argument("--top", type=int, help="Sadece en yüksek kaldıraçlı ilk N enstrüman (komisyon da sadece bunlar için çekilir)")
    p.add_argument("--min-leverage", type=int, default=0, help="Bu kaldıraçtan düşükleri gösterme")
    p.add_argument("--no-fees", action="store_true", help="Komisyonları çekme (sadece kaldıraç listesi, çok hızlı)")
    p.add_argument(
        "--only", choices=list(FILTERS), default="all",
        help="Komisyona göre filtre: free=ikisi de ücretsiz, maker-free, taker-free, any-free, paid",
    )
    p.add_argument("--csv", help="CSV çıktısı dosya yolu")
    p.add_argument("--json", help="JSON çıktısı dosya yolu")
    p.add_argument("--md", help="Markdown rapor dosya yolu")
    p.add_argument("--no-table", action="store_true", help="Konsola tabloyu basma")
    p.add_argument("--env-file", default=".env", help=".env dosyası (varsayılan: .env)")
    p.add_argument("-q", "--quiet", action="store_true", help="İlerleme mesajlarını gizle")
    p.add_argument("-v", "--verbose", action="store_true", help="Detaylı log")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else (logging.WARNING if args.quiet else logging.INFO),
        format="%(levelname)s: %(message)s",
    )
    load_env_file(args.env_file)
    api_key = os.environ.get("BINANCE_API_KEY")
    api_secret = os.environ.get("BINANCE_API_SECRET")
    if not (api_key and api_secret):
        print(
            "HATA: BINANCE_API_KEY ve BINANCE_API_SECRET gerekli.\n"
            "Kaldıraç kademeleri (leverageBracket) ve komisyon oranları (commissionRate) Binance'te\n"
            "hesaba özel (USER_DATA) uç noktalardır. Sadece OKUMA izinli bir API anahtarı yeterlidir.\n"
            ".env.example dosyasını .env olarak kopyalayıp doldurun.",
            file=sys.stderr,
        )
        return 2

    def progress(market: str, i: int, total: int, symbol: str) -> None:
        if not args.quiet:
            print(f"\r[{market}] komisyon {i}/{total} {symbol:<20}", end="", file=sys.stderr, flush=True)
            if i == total:
                print(file=sys.stderr)

    markets = build_markets(args.markets, api_key, api_secret)
    try:
        instruments = []
        for m in markets:
            if not args.quiet:
                print(f"[{m.name}] semboller ve kaldıraç kademeleri çekiliyor...", file=sys.stderr)
            found = m.instruments(args.symbols)
            instruments.extend(found)

        instruments = [i for i in instruments if (i.max_leverage or 0) >= args.min_leverage]
        instruments = sort_by_leverage(instruments)
        if args.top:
            instruments = instruments[: args.top]

        if not args.no_fees:
            for m in markets:
                subset = [i for i in instruments if i.market == m.name]
                if subset:
                    m.fill_fees(subset, progress)
    except RestrictedLocationError:
        print(
            "HATA (451): Binance bu IP adresinin bulunduğu ülkeden hizmet vermiyor "
            "(ör. ABD, bazı bulut sunucuları). Desteklenen bir ülkeden çalıştırın.",
            file=sys.stderr,
        )
        return 3

    allowed = FILTERS[args.only]
    if allowed is not None and not args.no_fees:
        instruments = [i for i in instruments if i.fee_status in allowed]

    if not args.no_table:
        print(report.render_table(instruments))
        print()
    print(report.summary(instruments, fees_fetched=not args.no_fees))

    if args.csv:
        report.write_csv(instruments, args.csv)
        print(f"CSV yazıldı: {args.csv}", file=sys.stderr)
    if args.json:
        report.write_json(instruments, args.json)
        print(f"JSON yazıldı: {args.json}", file=sys.stderr)
    if args.md:
        report.write_markdown(instruments, args.md, fees_fetched=not args.no_fees)
        print(f"Markdown yazıldı: {args.md}", file=sys.stderr)
    return 0
