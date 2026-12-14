from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .models import FREE, MAKER_FREE, PAID, STATUS_LABELS, TAKER_FREE, UNKNOWN, Instrument, pct

COLUMNS = ["#", "Piyasa", "Sembol", "Tür", "Max Kaldıraç", "Max Kaldıraç Limiti", "Maker", "Taker", "Durum"]


def _fmt_cap(inst: Instrument) -> str:
    if inst.max_leverage_cap is None:
        return "-"
    value = inst.max_leverage_cap
    text = f"{value:,.0f}" if value == value.to_integral_value() else f"{value:,}"
    if inst.market.startswith("USD"):
        return f"{text} {inst.quote_asset}".strip()
    if inst.market.startswith("COIN"):
        return f"{text} kontrat"
    return text


def rows(instruments: Iterable[Instrument]) -> list[list[str]]:
    out = []
    for n, inst in enumerate(instruments, 1):
        out.append([
            str(n),
            inst.market,
            inst.symbol,
            inst.contract_type or "-",
            f"{inst.max_leverage}x" if inst.max_leverage is not None else "-",
            _fmt_cap(inst),
            pct(inst.maker_fee),
            pct(inst.taker_fee),
            inst.fee_status_label,
        ])
    return out


def render_table(instruments: list[Instrument]) -> str:
    data = rows(instruments)
    widths = [len(c) for c in COLUMNS]
    for r in data:
        widths = [max(w, len(cell)) for w, cell in zip(widths, r)]
    right = {0, 4, 5, 6, 7}

    def line(cells: list[str]) -> str:
        return " | ".join(
            c.rjust(w) if i in right else c.ljust(w) for i, (c, w) in enumerate(zip(cells, widths))
        )

    sep = "-+-".join("-" * w for w in widths)
    return "\n".join([line(COLUMNS), sep, *(line(r) for r in data)])


def summary(instruments: list[Instrument], fees_fetched: bool = True) -> str:
    lines = [f"Toplam kaldıraçlı enstrüman: {len(instruments)}"]
    for market, count in Counter(i.market for i in instruments).items():
        lines.append(f"  - {market}: {count}")
    levs = [i.max_leverage for i in instruments if i.max_leverage is not None]
    if levs:
        top = max(levs)
        top_syms = [i.symbol for i in instruments if i.max_leverage == top]
        lines.append(f"En yüksek kaldıraç: {top}x ({', '.join(top_syms[:10])}{' ...' if len(top_syms) > 10 else ''})")
        lines.append(f"En düşük kaldıraç : {min(levs)}x")
    if fees_fetched:
        counts = Counter(i.fee_status for i in instruments)
        lines.append("Komisyon durumu:")
        for code in (FREE, MAKER_FREE, TAKER_FREE, PAID, UNKNOWN):
            if counts.get(code):
                lines.append(f"  - {STATUS_LABELS[code]}: {counts[code]}")
        free = [i for i in instruments if i.fee_status in (FREE, MAKER_FREE, TAKER_FREE)]
        if free:
            lines.append("Ücretsiz (maker ve/veya taker) olanlar:")
            for i in free:
                lines.append(
                    f"  * {i.symbol:<16} {i.market:<16} {str(i.max_leverage) + 'x':>6}  "
                    f"maker {pct(i.maker_fee)}  taker {pct(i.taker_fee)}  -> {i.fee_status_label}"
                )
    return "\n".join(lines)


def write_csv(instruments: list[Instrument], path: str | Path) -> None:
    dicts = [i.to_dict() for i in instruments]
    fields = list(dicts[0].keys()) if dicts else list(Instrument("", "").to_dict().keys())
    with open(path, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: Excel uyumlu
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(dicts)


def write_json(instruments: list[Instrument], path: str | Path) -> None:
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(instruments),
        "instruments": [i.to_dict() for i in instruments],
    }
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def write_markdown(instruments: list[Instrument], path: str | Path, fees_fetched: bool = True) -> None:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    out = [f"# Binance kaldıraç ve komisyon raporu", "", f"Oluşturulma: {now}", "", "```", summary(instruments, fees_fetched), "```", ""]
    out.append("| " + " | ".join(COLUMNS) + " |")
    out.append("|" + "|".join("---:" if i in (0, 4, 5, 6, 7) else "---" for i in range(len(COLUMNS))) + "|")
    for r in rows(instruments):
        out.append("| " + " | ".join(r) + " |")
    Path(path).write_text("\n".join(out) + "\n", encoding="utf-8")
