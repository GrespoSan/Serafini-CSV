"""Private admin-only Serafini research export. No credentials in source."""
from datetime import datetime, time, timezone
from math import isfinite, isclose
from threading import RLock
from urllib.parse import quote
from zoneinfo import ZoneInfo
import re
import json

ROME = ZoneInfo("Europe/Rome")
CUTOFF = time(9, 46)
AUDIT = "Serafini snapshot ES"
HEADERS = [
    "ID snapshot", "Data seduta", "Fascia Roma", "Ora rilevazione da CSV Roma",
    "Ora caricamento app Roma", "Timestamp fonte CBOE Roma", "SHA256 CSV",
    "Net Gamma Serafini SPX 25+25", "Gamma Call", "Gamma Put (negativo)",
    "Numero profili", "Numero strike", "Riferimento ES (SPX + basis)",
    "Basis ES-SPX", "Prezzo futures ES osservato", "Simbolo ES",
    "Fonte prezzo ES", "Timestamp prezzo ES UTC", "Età prezzo alla fotografia CSV min",
]
LOCK = RLock()

def require_admin(role, authenticated):
    if role != "admin" or authenticated is not True:
        raise PermissionError("Funzione riservata all'amministratore.")

def csv_capture(panel, sha, uploaded):
    """Use exactly the verified CBOE timestamp displayed by the CSV dashboard."""
    if uploaded.tzinfo is None:
        raise ValueError("Orario di caricamento senza fuso.")
    uploaded = uploaded.astimezone(ROME)
    snap = panel["snapshot"]
    prov = snap.get("_import_provenance") or {}
    if (snap.get("symbol") not in ("SPX", "_SPX")
            or prov.get("timestamp_utc_converted") is not True
            or prov.get("original_csv_sha256") != sha):
        raise ValueError("Provenienza CSV SPX non verificabile.")
    stamp = datetime.strptime(snap["timestamp"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    if stamp > uploaded:
        raise ValueError("Timestamp CBOE futuro.")
    acquired = stamp.astimezone(ROME)
    if acquired.date() != panel["day"]:
        raise ValueError("La fotografia CBOE è di una data diversa dalla seduta operativa.")
    if uploaded.date() != panel["day"]:
        raise ValueError("Caricamento non della seduta odierna.")
    return acquired

def build_row(panel, sha, uploaded):
    acquired = csv_capture(panel, sha, uploaded)
    uploaded = uploaded.astimezone(ROME)
    day = panel["day"]
    core = panel.get("research_core") or {}
    if core.get("profiles") != 2 or core.get("strikes") != 100:
        raise ValueError("Servono entrambi i profili originali 25+25.")
    net, call, put = (float(core[k]) for k in ("net", "call", "put"))
    if not all(isfinite(x) for x in (net, call, put)) or not isclose(net, call-put, abs_tol=1e-7, rel_tol=1e-10):
        raise ValueError("Totali Gamma incoerenti.")
    basis = panel.get("es_spx_basis")
    ref = panel.get("reference_spx")
    if basis is None or ref is None or not all(isfinite(float(x)) for x in (basis, ref)):
        raise ValueError("Differenziale ES-SPX non disponibile.")
    ref_es = float(ref) + float(basis)
    if ref_es <= 0:
        raise ValueError("Riferimento ES non valido.")
    slot = "PRE 09:46" if acquired.time() < CUTOFF else "POST 09:46"
    key = f"{day.isoformat()}|{slot}|{sha}"
    price_fields = ["", "", "", "", ""]
    q = panel.get("research_es_quote") or {}
    try:
        price = float(q["price"])
        observed = datetime.fromisoformat(str(q["observed_utc"]).replace("Z", "+00:00"))
        age = (acquired - observed).total_seconds() / 60
        if observed.tzinfo and isfinite(price) and price > 0 and 0 <= age <= 90:
            price_fields = [price, str(q["symbol"]), str(q["source"]),
                            observed.astimezone(timezone.utc).isoformat(), round(age, 2)]
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    return [key, day.isoformat(), slot, acquired.isoformat(), uploaded.isoformat(),
            acquired.isoformat(), sha, net, call, -put, 2, 100,
            ref_es, float(basis), *price_fields]

class Sheets:
    def __init__(self, config):
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession
        ident = str(config["spreadsheet_id"])
        if not re.fullmatch(r"[A-Za-z0-9_-]+", ident):
            raise ValueError("ID foglio non valido.")
        raw = config.get("service_account_json")
        account = json.loads(raw) if raw else dict(config["service_account"])
        credentials = Credentials.from_service_account_info(
            account,
            scopes=["https://www.googleapis.com/auth/spreadsheets"],
        )
        self.http = AuthorizedSession(credentials)
        self.base = "https://sheets.googleapis.com/v4/spreadsheets/" + ident
    def request(self, method, path="", **kwargs):
        response = self.http.request(method, self.base+path, timeout=20, **kwargs)
        response.raise_for_status()
        return response.json()
    def read(self, area, render="FORMATTED_VALUE"):
        return self.request("GET", "/values/"+quote(area, safe=""),
                            params={"valueRenderOption":render}).get("values", [])
    def write(self, area, rows):
        return self.request("PUT", "/values/"+quote(area, safe=""),
                            params={"valueInputOption":"RAW"}, json={"values":rows})
    def append(self, area, row):
        return self.request("POST", "/values/"+quote(area, safe="")+":append",
                            params={"valueInputOption":"RAW","insertDataOption":"INSERT_ROWS"},
                            json={"values":[row]})
    def ensure_audit(self):
        sheets = self.request("GET", params={"fields":"sheets(properties(title))"})["sheets"]
        if AUDIT not in [s["properties"]["title"] for s in sheets]:
            self.request("POST", ":batchUpdate", json={"requests":[
                {"addSheet":{"properties":{"title":AUDIT,"gridProperties":{
                    "columnCount":len(HEADERS),"rowCount":1000,"frozenRowCount":1}}}}
            ]})
        header = self.read(f"'{AUDIT}'!A1:S1")
        if not header:
            self.write(f"'{AUDIT}'!A1:S1", [HEADERS])
        elif header != [HEADERS]:
            raise ValueError("Intestazione archivio non corrispondente; nessuna scrittura.")

def col_letter(n):
    result = ""
    while n:
        n, rem = divmod(n-1, 26)
        result = chr(65+rem) + result
    return result

def diary_target(client, row):
    labels = client.read("'Diario'!A17:A18")
    expected = [["Net Gamma totale pre 09:46"], ["Net Gamma totale post 09:46"]]
    if labels != expected:
        return None, "Registro salvato; intestazioni Diario diverse, nessuna modifica."
    dates = client.read("'Diario'!1:1")[0]
    day = datetime.fromisoformat(row[1]).date()
    valid = {day.isoformat(), day.strftime("%d/%m/%Y"), f"{day.day}/{day.month}/{day.year}"}
    cols = [i+1 for i, v in enumerate(dates) if str(v).strip() in valid]
    if len(cols) != 1:
        return None, "Registro salvato; data seduta assente o duplicata nel Diario."
    number = 17 if row[2] == "PRE 09:46" else 18
    return f"'Diario'!{col_letter(cols[0])}{number}", None

def publish(client, row, role, authenticated):
    require_admin(role, authenticated)
    with LOCK:
        client.ensure_audit()
        old = client.read(f"'{AUDIT}'!A2:J", "UNFORMATTED_VALUE")
        same = [r for r in old if len(r) >= 10 and r[1:3] == row[1:3]]
        if not any(r[0] == row[0] for r in same):
            client.append(f"'{AUDIT}'!A:S", row)
        first = same[0] if same else row
        target, status = diary_target(client, first)
        if not target:
            return status
        existing = client.read(target, "FORMULA")
        if existing and existing[0] and existing[0][0] != "":
            return "Registro salvato; cella Diario già compilata, lasciata invariata."
        client.write(target, [[float(first[7])]])
        if client.read(target, "UNFORMATTED_VALUE") != [[float(first[7])]]:
            raise RuntimeError("Verifica scrittura Diario non riuscita.")
        return "Snapshot archiviato; valore Net Gamma inserito nel Diario."

def render_admin(panel, sha, role):
    import streamlit as st
    require_admin(role, st.session_state.get("accesso") is True
                  and st.session_state.get("role") == "admin")
    cfg = st.secrets.get("daily_research")
    with st.expander("Daily Research Lab · ES (amministratore)", expanded=False):
        if not cfg or cfg.get("enabled") is not True:
            st.info("Collegamento non ancora configurato nei Secrets privati.")
            return
        captured = st.session_state.get("research_upload")
        if not captured or captured[0] != sha:
            captured = (sha, datetime.now(ROME))
            st.session_state["research_upload"] = captured
        uploaded = captured[1]
        st.caption("Prezzi futures ES; gamma calcolato su opzioni SPX (formula Serafini originale).")
        try:
            acquired = csv_capture(panel, sha, uploaded)
        except (ValueError, KeyError, TypeError) as exc:
            st.warning(str(exc) if isinstance(exc, ValueError) else "Timestamp CSV non verificabile.")
            return
        slot = "PRE 09:46" if acquired.time() < CUTOFF else "POST 09:46"
        st.markdown(f"**Fotografia CSV CBOE: {acquired:%d/%m/%Y · %H:%M} Roma · {slot}**")
        st.caption("Orario rilevato automaticamente dal CSV, indipendente dall'ora di caricamento.")
        automatic = st.checkbox("Invio automatico al caricamento",
                                value=False, key="research_auto")
        click = st.button("INVIA AL DAILY RESEARCH LAB", key="research_send")
        if not (automatic or click):
            return
        try:
            row = build_row(panel, sha, uploaded)
            guard = row[0]
            if automatic and not click and st.session_state.get("research_sent") == guard:
                st.caption("Snapshot già trasmesso in questa sessione.")
                return
            try:
                client = Sheets(cfg)
            except Exception:
                st.error("Configurazione privata Google Sheets non valida.")
                return
            result = publish(client, row, role, st.session_state.get("accesso") is True)
            st.session_state["research_sent"] = guard
            st.success(result)
        except ValueError as exc:
            st.warning(str(exc) if type(exc) is ValueError else "Dati/configurazione non validi.")
        except Exception as exc:
            st.error("Invio non riuscito: " + type(exc).__name__)
