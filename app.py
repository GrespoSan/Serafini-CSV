from datetime import datetime
from zoneinfo import ZoneInfo
from html import escape
import streamlit as st
import hmac
import hashlib

st.set_page_config(page_title="Serafini · Analisi CSV", page_icon="📊", layout="wide")

def verifica_password():
    inserita = st.session_state.pop("password_input", "")
    from mt4_manual import login_role
    configurata = st.secrets["APP_PASSWORD"]
    role = login_role(inserita, configurata, st.secrets.get("ADMIN_PASSWORD"))
    st.session_state.accesso = role is not None
    st.session_state.role = role

def esci():
    st.session_state.clear()

try:
    password_configurata = st.secrets.get("APP_PASSWORD")
except FileNotFoundError:
    password_configurata = None
if not isinstance(password_configurata, str) or not password_configurata.strip():
    st.error("Configura APP_PASSWORD nei Secrets di Streamlit per abilitare l’accesso.")
    st.stop()
if not st.session_state.get("accesso"):
    st.title("Serafini · Accesso")
    with st.form("login"):
        st.text_input("Password", type="password", key="password_input")
        st.form_submit_button("Accedi", on_click=verifica_password)
    if st.session_state.get("accesso") is False:
        st.error("Password errata.")
    st.stop()
# Sessions created before the role upgrade remain read-only until a new login.
role = st.session_state.get("role", "friend")
from mt4_manual import admin_enabled
if not admin_enabled(st.secrets.get("APP_PASSWORD"), st.secrets.get("ADMIN_PASSWORD")):
    role = "friend"
st.sidebar.caption("Accesso: " + ("Amministratore" if role == "admin" else "Lettore"))
st.sidebar.button("Esci", on_click=esci)
from csv_market import MARKETS, render_market, ticker_azione_da_csv
from offline_snapshot import load_local_snapshot, InvalidLocalSnapshot
from cboe_csv_import import InvalidCboeCSV, csv_coverage_warning
from gamma_section import render
from spx_massive_day_cache import purge_expired
try:
    if purge_expired():
        from daily_volatility import _fetch_massive_es
        _fetch_massive_es.clear()
except OSError:
    pass

st.title("Serafini · Analisi CSV")
st.markdown("""
<style>
[data-testid="stMainBlockContainer"],
[data-testid="stAppViewContainer"] .block-container {
    max-width: none !important;
    width: 100% !important;
    box-sizing: border-box;
    padding-left: clamp(1rem, 2vw, 3rem);
    padding-right: clamp(1rem, 2vw, 3rem);
}
/* Colora solo l'etichetta e il valore del selettore mercati. */
.st-key-mercato_selector label p,
.st-key-mercato_selector [data-baseweb="select"] > div,
.st-key-mercato_selector [data-baseweb="select"] span {
    color: #55d5f6 !important;
    font-weight: 700 !important;
}
/* Pulsante Research Lab: distinto da MT4, solo nel widget amministratore. */
.st-key-research_send button:not(:disabled) {
    background: #18834b !important;
    border-color: #18834b !important;
    color: #ffffff !important;
}
.st-key-research_send button:not(:disabled) p,
.st-key-research_send button:not(:disabled) span {
    color: #ffffff !important;
}
.st-key-research_send button:not(:disabled):hover {
    background: #136c3e !important;
    border-color: #136c3e !important;
}
.st-key-research_send button:focus-visible {
    outline: 2px solid #65d99b !important;
    outline-offset: 3px;
}
/* Evidenzia in rosso i due controlli Pine, senza modificare altri pulsanti. */
.st-key-pine_download_control button,
.st-key-pine_download_control button p,
.st-key-pine_download_control button span {
    color: #ff626b !important;
    font-weight: 750 !important;
}
.st-key-pine_copy_container [data-testid="stExpander"] summary,
.st-key-pine_copy_container [data-testid="stExpander"] summary p,
.st-key-pine_copy_container [data-testid="stExpander"] summary span {
    color: #ff626b !important;
    font-weight: 750 !important;
}
/* Gli stessi comandi Pine sono condivisi fra NDX, Russell, Dow, GLD, USO e Azioni. */
[class*="st-key-pine_download_"] button,
[class*="st-key-pine_download_"] button p,
[class*="st-key-pine_download_"] button span,
[class*="st-key-pine_copy_"] [data-testid="stExpander"] summary,
[class*="st-key-pine_copy_"] [data-testid="stExpander"] summary p,
[class*="st-key-pine_copy_"] [data-testid="stExpander"] summary span {
    color: #ff626b !important;
    font-weight: 750 !important;
}
</style>
""", unsafe_allow_html=True)



def prepare_mt4_payload(asia_panel, *, require_contract=False):
    from mt4_manual import build_feed
    from mt4_contract_basis import fetch_contract_basis
    contract_basis = None
    try:
        contract_basis = fetch_contract_basis(
            asia_panel["snapshot"], asia_panel["basis_info"],
            api_key=st.secrets.get("MASSIVE_API_KEY"),
        )
    except Exception as basis_exc:
        if require_contract:
            detail = str(basis_exc)[:180] if isinstance(basis_exc, ValueError) else type(basis_exc).__name__
            raise ValueError("Differenziale del contratto ES non verificato: invio annullato. " + detail) from None
        # Keep the existing manual publication usable by v3.71.
        # v3.72 never assumes the continuous basis is the exact contract.
        st.warning("Basis contratto MT4 N/D: pubblicazione legacy, "
                   "richiede un basis verificato (o fallback Edge abilitato). "
                   + (str(basis_exc)[:180] if isinstance(basis_exc, ValueError) else type(basis_exc).__name__))
    payload = build_feed(
        asia_panel["snapshot"], asia_panel["reference_spx"],
        asia_panel["es_spx_basis"], asia_panel["basis_info"],
        st.session_state.get("csv_gex_current_source"),
        st.session_state.get("csv_gex_last_report"),
        st.session_state.get("csv_gex_iv_units", ""),
        contract_basis=contract_basis,
    )
    return payload, contract_basis

asia_panel = None
photo_day = None
upload = None
store = None
# L'export GEX Pine non puo' riusare report di un file caricato in precedenza.
st.session_state['csv_gex_current_source'] = None
with st.expander("ANALISI NET GAMMA", expanded=True):
    st.header("NET GAMMA · formula Serafini")
    market = st.selectbox("Mercato", list(MARKETS), key="mercato_selector")
    equity = market == "Azioni"
    symbol = MARKETS[market]
    if symbol in ("SPX", "NDX", "RUT", "DJX", "GLD", "USO"):
        st.markdown(
            f"### Fotografia opzioni Cboe · {symbol} · "
            f"[↗ Apri Cboe](https://www.cboe.com/data/quotes/{symbol}/options)"
        )
    else:
        st.markdown(
            "### Fotografia opzioni Cboe · Azioni · "
            "[↗ Apri Cboe (NVDA)](https://www.cboe.com/data/quotes/NVDA/options)"
        )
    upload = st.file_uploader("Carica il CSV della catena opzioni Cboe", type=["csv"], key=f"csv_{market}")
    if upload is None and role == "admin":
        st.session_state.pop("research_upload", None)
    if upload is not None:
        try:
            if equity:
                symbol = ticker_azione_da_csv(upload.getvalue())
                st.caption(f"Titolo individuato automaticamente dal CSV Cboe: **{symbol}**")
            # Il GEX usa lo STESSO CSV del NET GAMMA, in automatico.
            # Si esegue prima della costruzione del Pine, con cache per file/IV.
            # Qualsiasi errore GEX non blocca il NET GAMMA Serafini.
            csv_bytes = upload.getvalue()
            csv_sha256 = hashlib.sha256(csv_bytes).hexdigest()
            if role == "admin" and market == "SP500":
                captured = st.session_state.get("research_upload")
                if not captured or captured[0] != csv_sha256:
                    st.session_state["research_upload"] = (csv_sha256, datetime.now(ZoneInfo("Europe/Rome")))
            # La visualizzazione GEX non deve mai essere una dipendenza
            # necessaria per caricare NET GAMMA, grafici o Pine originale.
            st.session_state['csv_gex_current_source'] = {
                'sha256': csv_sha256, 'symbol': symbol, 'oi_mode': 'auto',
            }
            st.session_state['csv_gex_last_report'] = None
            st.session_state['csv_gex_last_error'] = None
            try:
                # I servizi dati GEX sono separati da csv_gex_panel (solo UI).
                # Proteggere anche gli import: un errore GEX deve lasciare
                # il resto dell'app CSV perfettamente utilizzabile.
                from csv_gex_services import (
                    _cached_gex, _cached_occ, OI_LABELS, DEFAULT_OI_LABEL,
                )
                from csv_gex_pine import MODE_BY_LABEL
                oi_label = st.session_state.get('csv_gex_oi_source', DEFAULT_OI_LABEL)
                oi_mode = OI_LABELS.get(oi_label, 'auto')
                st.session_state['csv_gex_current_source']['oi_mode'] = oi_mode
                iv_label = st.session_state.get(
                    'csv_gex_iv_units',
                    'Rilevamento automatico (blocco se IV ambigua)',
                )
                iv_mode = MODE_BY_LABEL.get(iv_label, 'auto')
                if oi_mode == "csv":
                    gex_report = _cached_gex(csv_bytes, symbol, iv_mode)
                else:
                    # Non associare OI OCC corrente a una foto CSV storica.
                    from datetime import timezone
                    from cboe_csv_import import csv_to_snapshot
                    from csv_gex_core.calendar import NY
                    from csv_gex_oi import OiSourceError
                    occ_values, occ_provenance, occ_error = None, None, None
                    try:
                        doc = csv_to_snapshot(csv_bytes, symbol)
                        stamp = datetime.strptime(
                            doc["timestamp"], "%Y-%m-%d %H:%M:%S"
                        ).replace(tzinfo=timezone.utc)
                        if stamp.astimezone(NY).date() != datetime.now(NY).date():
                            raise OiSourceError(
                                "CSV non della seduta odierna: OCC corrente "
                                "non è un dato storico equivalente."
                            )
                        accepted = tuple(sorted(
                            {str(item["option"]) for item in doc["data"]["options"]}
                        ))
                        occ_values, occ_provenance = _cached_occ(symbol, accepted)
                    except (OiSourceError, ValueError, KeyError,
                            RuntimeError, TimeoutError, OSError) as occ_exc:
                        occ_error = str(occ_exc)[:230]
                    gex_report = _cached_gex(
                        csv_bytes, symbol, iv_mode, oi_mode,
                        occ_values, occ_provenance, occ_error
                    )
                st.session_state['csv_gex_last_report'] = (
                    (csv_sha256, symbol, iv_mode, oi_mode), gex_report,
                )
            except Exception as exc:
                # Fallback controllato: il NET GAMMA NON dipende dal GEX.
                st.session_state['csv_gex_last_error'] = (
                    type(exc).__name__ + ': ' + str(exc)[:250]
                )
            if market == "SP500":
                store = load_local_snapshot(upload.name, upload.getvalue())
                warning = csv_coverage_warning(store.import_provenance)
                if warning:
                    st.warning(warning)
                week = store.week
                snaps = store.list(f"{week}/snapshots/")
                st.session_state[f"serafini_selected_snapshot_{week}"] = store.filename
                asia_panel = render(store, week, snaps, [], show_heading=False, selector_external=True)
                if role == "admin" and asia_panel:
                    action_bar = st.container(horizontal=True, gap="small")
                    mt4_clicked = action_bar.button(
                        "INVIA A MT4", key="csv_mt4_send", type="primary",
                        help="Invio automatico tramite il feed privato Supabase. Non richiede il bridge Edge.",
                    )
                    try:
                        from daily_research_export import render_admin
                        render_admin(asia_panel, csv_sha256, role, action_bar)
                    except Exception as research_exc:
                        st.warning("Daily Research Lab non disponibile: " + type(research_exc).__name__)
                    if mt4_clicked:
                        try:
                            from mt4_manual import publish, ManualStore, MT4PublishError
                            payload, contract_basis = prepare_mt4_payload(asia_panel, require_contract=True)
                            target = ManualStore(st.secrets.get("SUPABASE_URL"),
                                                 st.secrets.get("SUPABASE_SERVICE_ROLE_KEY"))
                            publish(target, payload, role)
                            st.success("CSV pubblicato e verificato su Supabase. MT4 lo aggiornerà al prossimo controllo.")
                            if contract_basis is not None:
                                st.caption(f"Basis MT4 autonomo {contract_basis['contract']}: "
                                           f"{contract_basis['basis']:+.2f} pt · seduta {contract_basis['reference_date']} "
                                           f"· {contract_basis['bar_count']}/{contract_basis['expected_bar_count']} barre 15m allineate.")
                            if b"gex_model," not in payload:
                                st.warning("NET GAMMA inviato; GEX N/D: fotografia o modello non validi per GEX.")
                        except Exception as exc:
                            st.error("Invio MT4 non riuscito: " +
                                     (str(exc) if isinstance(exc, (ValueError, MT4PublishError)) else type(exc).__name__))
                    with st.expander("Invio locale (solo riserva)", expanded=False):
                        try:
                            from mt4_local import render_local
                            export_context = "|".join((csv_sha256,
                                str(st.session_state.get("csv_gex_oi_source", "")),
                                str(st.session_state.get("csv_gex_iv_units", ""))))
                            st.caption("Solo in caso di indisponibilità del cloud. Se usi DownloadDiretto, salva il file in MQL4/Files.")
                            render_local(role, export_context, lambda: prepare_mt4_payload(asia_panel))
                        except Exception as local_exc:
                            st.warning("Invio locale non disponibile: " + type(local_exc).__name__)
            else:
                photo_day = render_market(upload, symbol, equity)
        except (InvalidLocalSnapshot, InvalidCboeCSV, ValueError) as exc:
            st.error(str(exc))

# Calendario CASH USA indipendente dalla data del CSV caricato: quando
# l'expander è chiuso deve comunque evidenziare Thanksgiving/chiusure.
# Non viene usato per inferire prezzi, scadenze 0DTE o orari CME/Cboe.
from us_market_calendar import today_rome_market_status, NYSE_SOURCE, CBOE_SOURCE, CME_SOURCE
nyse_status = today_rome_market_status()
if nyse_status["status"] == "holiday":
    context_suffix = " · 🇺🇸 FESTIVITÀ USA — CASH CHIUSO"
elif nyse_status["status"] == "early_close":
    context_suffix = " · 🇺🇸 CHIUSURA ANTICIPATA CASH"
else:
    context_suffix = ""

with st.expander(
    "ANALISI DEL CONTESTO — News · Volatilità · Trend Daily" + context_suffix,
    expanded=False,
):
    if nyse_status["status"] in ("holiday", "early_close"):
        # Stile "Modifica completata": badge verde compatto a pillola,
        # NON un avviso a tutta larghezza. La festività resta informativa;
        # il calendario non implica la chiusura di CME o Cboe.
        st.markdown(
            '<div style="padding:6px 0 12px 0;">'
            '<div style="display:inline-flex;align-items:center;gap:10px;'
            'max-width:100%;box-sizing:border-box;'
            'border-radius:999px;background:#0d3020;'
            'color:#18d46d;padding:8px 16px;'
            'font-size:1.04rem;font-weight:750;line-height:1.4;">'
            '<span aria-hidden="true" style="display:inline-flex;'
            'align-items:center;justify-content:center;flex-shrink:0;'
            'width:19px;height:19px;border:2px solid #18d46d;'
            'border-radius:50%;font-size:13px;line-height:1;">&#10003;</span>'
            '<span style="overflow-wrap:anywhere;">'
            + escape(f"{nyse_status['title']} — {nyse_status['day']}")
            + '</span></div>'
            '<div style="color:#18d46d;font-size:0.96rem;'
            'line-height:1.55;margin-top:10px;">'
            + escape(nyse_status["detail"])
            + '</div></div>',
            unsafe_allow_html=True,
        )
        st.caption(
            "Calendario **mercato azionario cash USA** (non calendario "
            "futures/opzioni): "
            f"[NYSE]({NYSE_SOURCE}) · "
            f"[Cboe SPX]({CBOE_SOURCE}) · "
            f"[CME futures ES]({CME_SOURCE}). "
            "Verificare gli orari speciali dei singoli prodotti."
        )
    elif nyse_status["status"] == "weekend":
        st.info(
            f"**{nyse_status['title']} — {nyse_status['day']}**. "
            "Non determina automaticamente l'orario di negoziazione "
            "degli strumenti futures."
        )
    elif nyse_status["status"] == "unknown":
        st.info(nyse_status["detail"])
    # L'analisi viene visualizzata automaticamente; il download Massive ES
    # viene gestito dalla cache condivisa giornaliera. Anche con expander
    # chiuso il codice esegue, ma i dati Massive già letti non si riscaricano.
    from macro_calendar import render as render_macro_calendar
    render_macro_calendar(market_status=nyse_status)
    st.divider()

    # Il quadro VX e il Daily usano le proprie fonti CBOE/Massive.
    # La data corrente italiana non dipende dalla presenza di snapshot
    # Supabase, dal numero di registri o dal file CBOE selezionato.
    from vix_regime import render as render_vix_context
    trend_day = datetime.now(ZoneInfo('Europe/Rome')).date()
    es_daily_context = None
    daily_error = None
    try:
        context_data = render_vix_context(trend_day, return_context=True)
        es_daily_context = context_data.get('previous_daily_range')
    except Exception:
        st.info('Il quadro volatilità VX non è disponibile per la giornata corrente.')
        # Il Trend Daily conserva la sua fonte Massive anche se la
        # lettura dei settlement CBOE fallisce.
        try:
            from daily_volatility import previous_es_daily_range
            es_daily_context = previous_es_daily_range(trend_day)
        except Exception:
            daily_error = 'Massive ES non disponibile: verificare Secrets e contratto.'
    st.divider()
    from trend_daily_section import render as render_trend_daily
    es_daily_context = es_daily_context or {}
    render_trend_daily(reference_day=trend_day,
                       daily_bars=es_daily_context.get('daily_bars'),
                       contract=es_daily_context.get('ticker'),
                       daily_error=daily_error,
                       modeled_gex=None)

    # Il Quadro è sempre visibile dopo il Trend Daily. Senza uno snapshot SPX
    # resta la lettura autonoma dell'Asia ES, senza inventare candidati C1/P1.
    st.divider()
    st.subheader("QUADRO OPERATIVO — ORE 09:00")
    from asia_gamma import render_auto as render_asia_gamma
    if asia_panel is not None:
        render_asia_gamma(
            asia_panel['day'], asia_panel['c1_es'], asia_panel['p1_es'],
            level_context=asia_panel['level_context'],
        )
    else:
        render_asia_gamma(trend_day, None, None)

# Modulo rigorosamente isolato: usa solo il CSV caricato, nessun archivio remoto.
# Un'eventuale indisponibilita' del GEX non deve bloccare il NET GAMMA.
with st.expander("ANALISI GEX · Edge-style da CSV — modulo indipendente", expanded=False):
    try:
        from csv_gex_panel import render as render_csv_gex
        render_csv_gex(
            upload.getvalue() if upload is not None else None,
            symbol,
            es_spx_basis=(asia_panel.get('es_spx_basis')
                          if market == "SP500" and asia_panel is not None else None),
        )
    except Exception as exc:
        st.error("Modulo GEX separato non disponibile: " + type(exc).__name__ +
                 ". Le analisi NET GAMMA precedenti restano utilizzabili.")
