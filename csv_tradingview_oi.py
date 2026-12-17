"""Read-only SPXW 0DTE export to G. GEX PRO v0.5/v0.6.

Read the original uploaded Cboe CSV, not the derived snapshot: the latter
normalizes missing OI to zero for legacy Net Gamma. No OI is downloaded,
recalculated, mixed with OCC, or filled here. Availability is never backdated.
"""
from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from cboe_csv_import import (
    MAX_CSV_BYTES, MAX_CSV_ROWS, _get_csv_fields, _match_source_header,
    _source_time,
)

NY = ZoneInfo("America/New_York")
ROME = ZoneInfo("Europe/Rome")
MAX_TEXT = 39000
_CODE = re.compile(r"^SPXW(\d{6})([CP])(\d{8})$")
_NUM = re.compile(r"^(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$")


@dataclass(frozen=True)
class SessionWindow:
    expiry: date
    oi_date: date
    close: datetime


@dataclass(frozen=True)
class OiExport:
    expiry: date
    oi_date: date
    csv_time: datetime
    available: datetime
    close: datetime
    pairs: int
    candidates: int
    text: str


def cash_window(now: datetime) -> SessionWindow:
    """Use XNYS as the cash-session reference, not as Cboe GTH calendar."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Orario di acquisizione privo di timezone.")
    day = now.astimezone(NY).date()
    import exchange_calendars as xcals
    import pandas as pd
    calendar = xcals.get_calendar("XNYS", start=day-timedelta(days=20),
                                  end=day+timedelta(days=5))
    label = pd.Timestamp(day)
    if not calendar.is_session(label):
        raise ValueError("Oggi non è una seduta cash USA (XNYS).")
    prior = calendar.previous_session(label).date()
    close = calendar.session_close(label).to_pydatetime().astimezone(NY)
    if now >= close:
        raise ValueError("La sessione cash di oggi è conclusa. L'export è solo SPXW 0DTE corrente.")
    return SessionWindow(day, prior, close)


def _decimal(value: str) -> Decimal | None:
    value = value.strip()
    if not _NUM.fullmatch(value):
        return None
    try:
        result = Decimal(value.replace(",", ""))
        return result if result.is_finite() else None
    except InvalidOperation:
        return None


def _oi(value: str) -> int | None:
    d = _decimal(value)
    if d is None or d < 0 or d != d.to_integral_value() or d > 2_147_483_647:
        return None
    return int(d)


def build_snapshot(payload: bytes, now: datetime, window: SessionWindow) -> OiExport:
    """Prepare after the user confirms the expected OI date; clock is injected in tests."""
    if now.tzinfo is None or now.utcoffset() is None or window.close.utcoffset() is None:
        raise ValueError("Timestamp privo di timezone.")
    now = now.astimezone(NY)
    if window.expiry != now.date() or window.oi_date >= window.expiry or now >= window.close:
        raise ValueError("La scadenza SPXW di oggi non è disponibile.")
    if not isinstance(payload, bytes) or not payload or len(payload) > MAX_CSV_BYTES:
        raise ValueError("CSV vuoto o troppo grande.")
    try:
        content = payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = payload.decode("cp1252")
    try:
        lines = list(csv.reader(io.StringIO(content, newline=""), strict=True))
    except csv.Error as exc:
        raise ValueError("CSV non valido.") from exc
    if not 3 <= len(lines) <= MAX_CSV_ROWS:
        raise ValueError("CSV vuoto o troppo esteso.")
    _match_source_header(lines[0])
    date_cell = next((cell.strip()[5:].strip() for row in lines[:7] for cell in row
                      if cell.strip().lower().startswith("date:")), None)
    if date_cell is None:
        raise ValueError("Manca il timestamp Cboe nel CSV.")
    stamp, _ = _source_time(date_cell)
    stamp = stamp.astimezone(NY)
    if stamp.date() != window.expiry or stamp > now:
        raise ValueError("Serve un CSV Cboe raccolto oggi (data New York), non storico o futuro.")
    header, strike_col, columns = _get_csv_fields(lines)
    code_day = window.expiry.strftime("%y%m%d")
    data: dict[Decimal, dict[str, list[int | None]]] = defaultdict(lambda: defaultdict(list))
    for row in lines[header+1:]:
        strike = _decimal(row[strike_col]) if strike_col < len(row) else None
        for side, letter in (("call", "C"), ("put", "P")):
            col = columns[side]
            if col["code"] >= len(row):
                continue
            ident = row[col["code"]].strip().replace(" ", "").lstrip("^").upper()
            match = _CODE.fullmatch(ident)
            if not match or match[1] != code_day:
                continue  # Exclude SPX AM, other expiries and non-standard roots.
            k = Decimal(int(match[3])) / 1000
            if k <= 0:
                continue
            value = None
            if match[2] == letter and strike == k and col["oi"] < len(row):
                value = _oi(row[col["oi"]])
            # Keep invalid/duplicate legs as evidence of incompleteness.
            data[k][match[2]].append(value)
    pairs = []
    for k, sides in sorted(data.items()):
        c, p = sides.get("C", []), sides.get("P", [])
        if len(c) == len(p) == 1 and c[0] is not None and p[0] is not None:
            pairs.append((k, c[0], p[0]))
    if not pairs or not any(c or p for _, c, p in pairs):
        raise ValueError("Nessuna coppia SPXW 0DTE con OI CALL e PUT utilizzabile.")
    available = now.replace(second=0, microsecond=0) + timedelta(minutes=bool(now.second or now.microsecond))
    if available >= window.close:
        raise ValueError("La scadenza odierna termina prima della disponibilità dello snapshot.")
    first = f"SPXW,{window.expiry:%y%m%d},{window.oi_date:%y%m%d},{available:%y%m%d},{available:%H%M}"
    body = "\n".join([first] + [f"{format(k.normalize(), 'f')},{c},{p}" for k,c,p in pairs])
    if len(body) > MAX_TEXT:
        raise ValueError("Snapshot troppo grande per il campo OI del Pine.")
    return OiExport(window.expiry, window.oi_date, stamp, available, window.close,
                    len(pairs), len(data), body)


def render(payload: bytes, digest: str) -> None:
    """Isolated UI, native browser copy control (no clipboard on the server)."""
    import streamlit as st
    with st.expander("COPIA DATI OI per TradingView", expanded=False):
        now = datetime.now(NY)
        try:
            window = cash_window(now)
        except Exception as exc:
            st.info("Export OI non disponibile: " + (str(exc) if isinstance(exc, ValueError)
                    else "calendario cash non verificabile."))
            return
        st.caption(f"SPXW 0DTE {window.expiry:%d/%m/%Y} · Fonte: OI originale del CSV Cboe caricato.")
        if window.close.hour < 16:
            st.warning(f"Chiusura cash ridotta alle {window.close:%H:%M} NY (XNYS): verificare Cboe e impostare l'orario di scadenza nel Pine.")
        confirmed = st.checkbox(
            f"Confermo OI attribuito alla seduta precedente ({window.oi_date:%d/%m/%Y})",
            key=f"tv_oi_confirm_{digest}_{window.expiry.isoformat()}",
            help="Il CSV Cboe non certifica la data OI per singolo contratto. La data proposta deriva dal calendario cash USA, non dall'ora del CSV.",
        )
        if not confirmed:
            return
        identity = (digest, window.expiry, window.oi_date)
        cached = st.session_state.get("tv_oi_export_current")
        if not isinstance(cached, tuple) or len(cached) != 2 or cached[0] != identity:
            try:
                snapshot = build_snapshot(payload, now, window)
            except ValueError as exc:
                st.warning(str(exc))
                return
            st.session_state["tv_oi_export_current"] = (identity, snapshot)
        else:
            snapshot = cached[1]
        if now >= snapshot.close:
            st.info("Scadenza SPXW terminata.")
            return
        st.caption(f"{snapshot.pairs}/{snapshot.candidates} strike · Disponibilità {snapshot.available:%H:%M} NY / {snapshot.available.astimezone(ROME):%H:%M} Roma · Data OI confermata dall'utente, non certificata dal CSV.")
        if snapshot.pairs < snapshot.candidates:
            st.warning(f"Esclusi {snapshot.candidates-snapshot.pairs} strike con OI mancante, non valido o duplicato. Nessuno zero inventato.")
        st.markdown("**Copia** con l'icona in alto a destra del riquadro e incolla in G. GEX PRO → Open Interest importato.")
        st.code(snapshot.text, language=None, height=160)
        st.download_button("Scarica dati OI (.txt)", data=snapshot.text,
                           file_name=f"SPXW_{snapshot.expiry:%y%m%d}_OI.txt",
                           mime="text/plain", key="tv_oi_download_txt", on_click="ignore")
