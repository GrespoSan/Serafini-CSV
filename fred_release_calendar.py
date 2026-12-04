"""Public FRED release calendars, independent of BLS HTTP access."""
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from html import unescape

ROME = ZoneInfo("Europe/Rome")
CENTRAL = ZoneInfo("America/Chicago")
RELEASES = {
    "NFP": (50, "Employment Situation"),
    "CPI": (10, "Consumer Price Index"),
    "PPI": (46, "Producer Price Index"),
    "JOLTS": (192, "Job Openings and Labor Turnover Survey"),
    "Richieste iniziali sussidio (Jobless Claims)": (180, "Unemployment Insurance Weekly Claims Report"),
}


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def parse_fred_calendar(html, kind, first, last, url):
    _, title = RELEASES[kind]
    parser = _VisibleText()
    parser.feed(html)
    readable = " ".join(" ".join(parser.parts).split())
    if not re.search(r"US Central Time", readable, re.I):
        raise ValueError("FRED: fuso orario non verificato")
    pattern = (r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s+"
               r"([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})\s*(?:Updated\s*)?"
               r"(\d{1,2}):(\d{2})\s*(am|pm)\s*(?:\|\s*)?" + re.escape(title) + r"\b")
    matches = list(re.finditer(pattern, readable, re.I))
    if not matches:
        raise ValueError("FRED: nessuna riga calendario interpretabile")
    events = []
    for m in matches:
        month, day, year, hour, minute, meridiem = m.groups()
        d = datetime.strptime(f"{month} {day} {year}", "%B %d %Y")
        h = int(hour) % 12 + (12 if meridiem.lower() == "pm" else 0)
        when = d.replace(hour=h, minute=int(minute), tzinfo=CENTRAL).astimezone(ROME)
        if first <= when.date() <= last:
            events.append({"day": when.date(), "clock": when.strftime("%H:%M"),
                           "kind": kind, "priority": "ALTA", "status": "scheduled",
                           "source": url, "provider": "FRED / DOL" if kind.startswith("Richieste") else "FRED / BLS",
                           "official_schedule": True})
    return events


def fetch_fred_release(kind, first, last):
    rid, _ = RELEASES[kind]
    events = []
    month = first.replace(day=1)
    while month <= last:
        url = f"https://fred.stlouisfed.org/releases/calendar?rid={rid}&y={month.year}" + (f"&m={month.month}" if rid == 180 else "")
        request = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; SerafiniMacroCalendar/2.0)", "Accept": "text/html"})
        with urlopen(request, timeout=8) as response:
            payload = response.read(2_000_001)
        if len(payload) > 2_000_000:
            raise ValueError("FRED: risposta troppo grande")
        events.extend(parse_fred_calendar(payload.decode("utf-8", errors="replace"), kind, first, last, url))
        month = month.replace(year=month.year+1, month=1) if month.month == 12 else month.replace(month=month.month+1)
    return list({(e["day"], e["clock"], e["kind"]): e for e in events}.values())


def fetch_fred_bls(first, last):
    from concurrent.futures import ThreadPoolExecutor
    events, failed = [], []
    kinds = ("NFP", "CPI", "PPI", "JOLTS")
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {kind: pool.submit(fetch_fred_release, kind, first, last) for kind in kinds}
        for kind, future in futures.items():
            try:
                events.extend(future.result())
            except Exception:
                failed.append(kind)
    return events, failed


# Public calendar dates manually verified on 2026-12-04; not a recurring schedule.
# Retain partial-source warnings and never certify an ex-ante freeze from these.
VERIFIED_20261204 = (
    ("2026-12-01", "16:00", "JOLTS"),
    ("2026-12-03", "14:30", "Richieste iniziali sussidio (Jobless Claims)"),
    ("2026-12-04", "14:30", "NFP"),
    ("2026-12-10", "14:30", "CPI"),
    ("2026-12-10", "14:30", "Richieste iniziali sussidio (Jobless Claims)"),
    ("2026-12-15", "14:30", "PPI"),
    ("2026-12-17", "14:30", "Richieste iniziali sussidio (Jobless Claims)"),
)


def verified_snapshot(first, last):
    from datetime import date
    out = []
    for stamp, clock, kind in VERIFIED_20261204:
        day = date.fromisoformat(stamp)
        if first <= day <= last:
            rid, _ = RELEASES[kind]
            out.append(dict(day=day, clock=clock, kind=kind, priority="ALTA",
                            status="scheduled", provider="FRED · verifica 04/12/2026",
                            source=f"https://fred.stlouisfed.org/releases/calendar?rid={rid}&y=2026",
                            detail="Calendario verificato il 04/12/2026; eventuali variazioni da riconfermare."))
    return out
