"""Contract-specific previous cash-session basis for the manual Serafini MT4 feed.

The existing continuous Yahoo basis is not relabelled as a dated contract.
We fetch the prior-session SPX 15m closes from Yahoo and ONLY
the explicit quarterly ES contract from Massive. The calculation uses the
same aligned cash-session average and coverage rules as es_spx_basis.
"""
from datetime import date, datetime, timedelta, timezone
from math import isfinite
from zoneinfo import ZoneInfo

import pandas as pd

from es_spx_basis import calculate_basis, _close_series
from mercati.quarterly_contract import quarterly_contract
from spx_massive_day_cache import fetch_json

MODE = "PREV_CASH_15M_EXPLICIT"
SOURCE = "MASSIVE_FUTURES_YAHOO_SPX"
NY = ZoneInfo("America/New_York")


def _day(value):
    return date.fromisoformat(str(value))


def contract_symbols(target):
    selected = quarterly_contract("ES", target)
    full = selected["tv_symbol"]
    return full[:3] + full[-2:], selected["ticker"]


def parse_futures_15m(payload, *, ticker, reference_date):
    """Massive window_start is a nanosecond UTC bar-open timestamp."""
    if (not isinstance(payload, dict) or payload.get("status") not in ("OK", "DELAYED")
            or payload.get("ticker") not in (None, ticker) or payload.get("next_url")):
        raise ValueError("Massive Futures: contratto/stato non valido o risposta incompleta.")
    rows = payload.get("results")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Massive Futures: barre 15m assenti.")
    values = {}
    for bar in rows:
        if not isinstance(bar, dict):
            continue
        if bar.get("ticker") not in (None, ticker):
            raise ValueError("Massive Futures: restituito un contratto diverso.")
        stamp = bar.get("window_start")
        if isinstance(stamp, bool) or not isinstance(stamp, int) or stamp < 10**17:
            continue
        try:
            t = pd.Timestamp(stamp, unit="ns", tz="UTC")
            if t.tz_convert(NY).date() != reference_date or t != t.floor("15min"):
                continue
            opening, high, low, close = (float(bar[k]) for k in ("open","high","low","close"))
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
        if not all(isfinite(x) and x > 0 for x in (opening,high,low,close)):
            continue
        if not (low <= opening <= high and low <= close <= high):
            continue
        if t in values and values[t] != close:
            raise ValueError("Massive Futures: chiusure discordanti per la stessa barra.")
        values[t] = close
    if not values:
        raise ValueError("Massive Futures: nessuna chiusura 15m valida.")
    return pd.Series(values, dtype="float64").sort_index()


def _download_spx_15m(reference_date):
    import yfinance as yf
    frame = yf.download("^GSPC", start=reference_date.isoformat(),
                        end=(reference_date + timedelta(days=1)).isoformat(),
                        interval="15m", auto_adjust=False, progress=False,
                        prepost=False, threads=False)
    return _close_series(frame, "^GSPC")


def fetch_contract_basis(doc, basis_info, *, api_key, get=None, fetch_spx=None):
    """No intraday estimation and no continuous fallback."""
    if not str(api_key or "").strip():
        raise ValueError("MASSIVE_API_KEY non configurata: basis contratto MT4 N/D.")
    if not basis_info or "reference_date" not in basis_info:
        raise ValueError("Seduta precedente non disponibile.")
    try:
        captured = datetime.strptime(doc["timestamp"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        ref = _day(basis_info["reference_date"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("Metadati SPX/basis non validi.") from exc
    target = captured.astimezone(NY).date()
    if ref >= target:
        raise ValueError("Data del basis non precedente alla seduta target.")
    # gamma_section deliberately strips the historical bars from its cache.
    # Download only the cash index's previous day on an explicit MT4 send.
    cached_bars = basis_info.get("bars")
    spx = (cached_bars["SPX"] if isinstance(cached_bars, pd.DataFrame)
           and "SPX" in cached_bars.columns else (fetch_spx or _download_spx_15m)(ref))
    if not isinstance(spx, pd.Series) or spx.empty or spx.index.tz is None:
        raise ValueError("Serie SPX non allineabile alla seduta precedente.")
    code, ticker = contract_symbols(target)
    # The selected contract follows the TARGET date, even on rollover Monday.
    # Previous cash session is complete; fetch its UTC day with extra boundary.
    params = {"resolution": "15min", "window_start.gte": ref.isoformat(),
              "window_start.lte": (ref + timedelta(days=1)).isoformat(),
              "sort": "window_start.asc", "limit": 500}
    data = fetch_json("https://api.massive.com/futures/v1/aggs/" + ticker,
                      params, str(api_key), get=get)
    es = parse_futures_15m(data, ticker=ticker, reference_date=ref)
    result = calculate_basis(es, spx, target)
    if result["reference_date"] != ref:
        raise ValueError("Sessione di riferimento del contratto diversa dal CSV.")
    return {"contract":code, "target_date":target, "reference_date":ref,
            "basis":result["basis"], "bar_count":result["bar_count"],
            "expected_bar_count":result["expected_bar_count"],
            "source":SOURCE, "mode":MODE}


def metadata(info, *, target, reference_date):
    """Validate before serializing; no relabelling a continuous basis."""
    code, _ = contract_symbols(target)
    try:
        value = float(info["basis"])
        count, expected = info["bar_count"], info["expected_bar_count"]
        if (info["contract"] != code or _day(info["target_date"]) != target
                or _day(info["reference_date"]) != reference_date or reference_date >= target
                or info["source"] != SOURCE or info["mode"] != MODE
                or not isfinite(value) or isinstance(count, bool) or isinstance(expected, bool)
                or not isinstance(count, int) or not isinstance(expected, int)
                or not 1 <= expected <= 26 or not (expected if expected < 26 else 20) <= count <= expected):
            raise ValueError("Basis contratto non coerente con ticker/target/sessione/copertura.")
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Basis contratto MT4 non verificabile.") from exc
    return [
        ("basis_contract", code),
        ("basis_contract_es_spx", f"{value:.6f}"),
        ("basis_contract_date", reference_date.isoformat()),
        ("basis_contract_target", target.isoformat()),
        ("basis_contract_mode", MODE),
        ("basis_contract_source", SOURCE),
        ("basis_contract_bars", str(count)),
        ("basis_contract_expected", str(expected)),
    ]
