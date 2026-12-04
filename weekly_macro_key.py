"""SPX weekly macro candidates: fixed rules, no price inputs, no hindsight."""
from datetime import datetime, timedelta
from pathlib import Path
import json
from zoneinfo import ZoneInfo

ROME = ZoneInfo("Europe/Rome")
VERSION = "SPX-macro-v1"
ARCHIVE = Path(__file__).resolve().parent / "weekly_macro_archive"
# A heuristic, not a measured probability or a reversal signal.
RULES = {
    "FOMC — decisione tassi": (100, "FOMC — Decisione tassi FED", "Politica monetaria, tassi e comunicazione Fed."),
    "CPI": (95, "CPI — Inflazione USA", "Inflazione e aspettative sui tassi."),
    "NFP": (95, "NFP — Occupazione USA", "Occupazione, salari e aspettative sui tassi."),
    "PCE / Redditi e consumi": (85, "PCE — Inflazione e consumi USA", "Inflazione PCE, incluso il Core PCE."),
    "ISM Services PMI": (75, "ISM Services PMI", "Attività dei servizi e pressioni sui prezzi."),
    "PIL USA (GDP)": (70, "PIL USA (GDP)", "Crescita economica."),
    "PPI": (70, "PPI — Prezzi alla produzione", "Pressioni sui prezzi."),
    "Vendite al dettaglio USA (Retail Sales)": (65, "Retail Sales — Vendite al dettaglio", "Domanda e consumi."),
    "ISM Manufacturing PMI": (65, "ISM Manufacturing PMI", "Attività manifatturiera."),
    "JOLTS": (60, "JOLTS — Mercato del lavoro", "Domanda di lavoro."),
}
MIN_DOMINANT_SCORE = 85
CORE_SOURCES = {"Fed", "BLS", "BEA"}


def week_bounds(day):
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=4)


def event_time(event):
    return datetime.fromisoformat(f"{event['day']}T{event['clock']}").replace(tzinfo=ROME)


def select_candidates(events, day):
    first, last = week_bounds(day)
    weekly = [e for e in events if first <= e["day"] <= last]
    candidates = []
    for e in weekly:
        rule = RULES.get(e["kind"])
        if not rule or rule[0] < MIN_DOMINANT_SCORE:
            continue
        score, title, reason = rule
        item = {**e, "day": e["day"].isoformat(), "score": score,
                "title": title, "reason": reason, "related": []}
        if e["kind"] == "FOMC — decisione tassi":
            item["related"] = [
                {"day": x["day"].isoformat(), "clock": x["clock"], "kind": x["kind"]}
                for x in weekly if x["day"] == e["day"] and x["kind"] == "Conferenza stampa Fed"
            ]
        candidates.append(item)
    candidates.sort(key=lambda e: (-e["score"], e["day"], e["clock"], e["kind"]))
    # At most two genuinely high-impact candidates close in priority.
    return [e for e in candidates if e["score"] >= candidates[0]["score"] - 10][:2] if candidates else []


def make_record(events, health, now):
    now = now.astimezone(ROME)
    first, last = week_bounds(now.date())
    selected = select_candidates(events, now.date())
    missing = sorted(set(health.get("failed", {})) | (CORE_SOURCES - set(health.get("healthy", []))))
    # Current provider calendars have explicitly limited year coverage.
    if first.year != 2026 or last.year != 2026:
        missing = sorted(set(missing) | {"Fed/ISM: calendario annuale da aggiornare"})
    before_events = all(now < event_time(e) for e in selected)
    ex_ante = now.date() == first and before_events and not missing
    return {"version": VERSION, "week_start": first.isoformat(), "week_end": last.isoformat(),
            "selected_at": now.isoformat(), "ex_ante": ex_ante,
            "missing_sources": missing, "candidates": selected}


def archive_path(day):
    return ARCHIVE / (week_bounds(day)[0].isoformat() + ".json")


def read_record(day):
    path = archive_path(day)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if (record["week_start"] == week_bounds(day)[0].isoformat()
                and record["version"] == VERSION and record["ex_ante"] is True):
            return record
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def freeze_record(record, path):
    if not record["ex_ante"]:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        return True
    except FileExistsError:
        return False


def render_weekly_key(events, health, now):
    import streamlit as st
    from html import escape
    now = now.astimezone(ROME)
    record = read_record(now.date())
    frozen = record is not None
    if not frozen:
        record = make_record(events, health, now)
    first, last = week_bounds(now.date())
    esc = lambda s: escape(str(s), quote=True)
    rows = []
    for item in record["candidates"]:
        scheduled = event_time(item)
        passed = now >= scheduled
        status = "Orario programmato trascorso · esito non verificato" if passed else "In attesa dell’orario programmato"
        # Never silently replace a frozen selection when the calendar changes.
        if frozen and not passed:
            current = [e for e in events if e["kind"] == item["kind"]
                       and e["day"].isoformat() == item["day"] and e["clock"] == item["clock"]]
            if not current:
                status = "Orario/data da riconfermare sul calendario ufficiale"
        related = "".join(
            f'<div style="color:#c1c6cf">{esc(x["clock"])} Roma · {esc(x["kind"])}</div>'
            for x in item["related"])
        impact = "MOLTO ALTO" if item["score"] >= 95 else "ALTO"
        rows.append(f'<div style="padding:10px 0;border-top:1px solid #34363c">'
                    f'<div style="font-weight:750;font-size:1.13rem;color:#f4f5f6">{esc(item["title"])}</div>'
                    f'<div style="color:#fbbf24;font-weight:650">{scheduled:%d/%m/%Y} · {esc(item["clock"])} Roma</div>'
                    + related +
                    f'<div style="color:#ff626b;font-weight:650">Impatto potenziale: {impact}</div>'
                    f'<div style="color:#c1c6cf">{esc(item["reason"])}</div>'
                    f'<div style="color:#c1c6cf;font-size:.83rem">{esc(status)} · <a href="{esc(item["source"])}" target="_blank" rel="noopener noreferrer">Fonte ufficiale</a></div></div>')
    if not rows:
        rows.append('<div style="padding:10px 0;color:#c1c6cf">Nessun evento dominante individuato con le regole V1 nelle fonti disponibili.</div>')
    missing = sorted(set(record["missing_sources"]) | set(health.get("failed", {})))
    label = ("Selezione congelata lunedì · " + record["selected_at"][:16].replace("T", " ") + " Roma"
             if frozen else "Selezione indicativa · non congelata ex ante")
    if missing:
        label += " · Calendario parziale: " + ", ".join(missing)
    st.markdown(
        '<div style="background:#0b0c0e;border:1px solid #34363c;border-left:3px solid #ff626b;'
        'border-radius:8px;padding:13px 17px;margin:6px 0 15px">'
        f'<div style="color:#ff626b;font-weight:750">EVENTO CHIAVE DELLA SETTIMANA · SPX / ES</div>'
        f'<div style="color:#aab1bc;font-size:.86rem">{first:%d/%m} – {last:%d/%m/%Y}</div>'
        + "".join(rows) +
        f'<div style="color:#aab1bc;font-size:.79rem">{esc(label)} · {VERSION}. '
        'Catalizzatore potenziale, non previsione di inversione.</div></div>',
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    from macro_calendar import load_calendar
    now = datetime.now(ROME)
    first, last = week_bounds(now.date())
    if now.date() != first:
        print("Not Monday: no retrospective freeze.")
    elif archive_path(now.date()).exists():
        print("Weekly record already frozen.")
    else:
        events, health = load_calendar(first, last)
        record = make_record(events, health, datetime.now(ROME))
        print(json.dumps(record, ensure_ascii=False, indent=2))
        if not freeze_record(record, archive_path(now.date())):
            print("No ex-ante record: incomplete sources or late selection.")
