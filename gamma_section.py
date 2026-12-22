"""Modulo di sola lettura per l'app Serafini SPX Dashboard v2."""
import json
import math
from datetime import date
from zoneinfo import ZoneInfo
from datetime import datetime
import streamlit as st
from net_gamma import profile, read_snapshot, parse_contract, visual_profile, gamma_component_totals
from feed_quality import timestamp_state
from volatility_levels import weekly_expiry
from gamma_scale import profile_gamma_bounds, gamma_components
from csv_gex_quote_cache import _cached_es_quote
from gamma_es_quote_overlay import add_es_quote_to_net_gamma
from serafini_sigma import serafini_cash_levels, add_sigma_markers
from operational_levels import find_candidates
from es_spx_basis import download_and_calculate
from decimal import Decimal, ROUND_HALF_UP


@st.cache_data(ttl=86400, max_entries=24, show_spinner=False)
def _selected_snapshot(week, file_name, _store):
    """Snapshot immutabile: evita nuovi download e parsing sul semplice rerun UI."""
    return read_snapshot(_store.download(f'{week}/snapshots/{file_name}'))


@st.cache_data(ttl=86400, max_entries=90, show_spinner=False)
def _snapshot_cboe_stamp(week, file_name, _store):
    """Un solo timestamp storico aggiuntivo, cache 5 minuti, solo lettura."""
    item = read_snapshot(_store.download(f"{week}/snapshots/{file_name}"))
    return item.get("timestamp")








@st.cache_data(ttl=3600, max_entries=36, show_spinner=False)
def _snapshot_log_index(week, log_names, _store):
    """Un solo passaggio sui log Supabase per TUTTE le fotografie.

    Prima, le due funzioni di etichetta scaricavano ogni log per ogni
    fotografia (O(snapshot * log)). Ora i log sono letti una sola volta;
    la cache si invalida se appare un nuovo log e dopo massimo 120 s.
    Le regole di scelta dell'ora (primo download valido) restano identiche.
    """
    rome=ZoneInfo('Europe/Rome')
    earliest={}
    latest={}
    for log_name in log_names:
        try:
            item=json.loads(_store.download(f'{week}/logs/{log_name}'))
            if item.get('status') not in ('NUOVO','INVARIATO'):
                continue
            file_path=str(item.get('file') or '')
            if not file_path.startswith(f'{week}/snapshots/'):
                continue
            raw=item.get('download_rome') or item.get('download_utc')
            if not raw:
                continue
            dt=datetime.fromisoformat(str(raw).replace('Z','+00:00'))
            if dt.tzinfo is None:
                continue
            dt=dt.astimezone(rome)
            if file_path not in earliest or dt < earliest[file_path][0]:
                earliest[file_path]=(dt, str(item.get('scheduled_slot','')).strip())
            if file_path not in latest or dt > latest[file_path]:
                latest[file_path]=dt
        except (KeyError, TypeError, ValueError, OverflowError, OSError, RuntimeError):
            continue
    result={}
    for path, (dt,slot) in earliest.items():
        if slot == '30 7 * * 1-5':
            label='Mattina 07:30'
        elif slot == '30 13 * * 1-5':
            label=('Pre-USA 13:30 · ufficiale (11/11)' if dt.date() == date(2026, 11, 11)
                   else '13:30 (studio storico)' if dt.date() < date(2026, 11, 11)
                   else '13:30 · cron ufficiale ritirato')
        elif slot == '46 14 * * 1-5':
            label='07:46 Chicago · ufficiale (slot 14:46)'
        elif slot == '0 17 * * 1-5':
            label='USA · 10:00 Chicago (17:00 ordinario)'
        elif slot == '46 15 * * 1-5':
            label='Pomeriggio 15:46'
        elif slot == '50 15 * * 1-5':
            label='Pomeriggio · 08:50 Chicago (storico)'
        elif slot == '16 16 * * 1-5':
            label='Ufficiale · 09:16 Chicago (slot 16:16)'
        elif slot == '46 17 * * 1-5':
            label='Ufficiale · 10:46 Chicago (slot 17:46)'
        elif slot == '30 20 * * 1-5':
            label='Sera · 13:30 Chicago'
        elif slot == '30 15 * * 1-5':
            label='Pomeriggio 15:30 (storico)'
        elif slot == '45 7 * * 1-5':
            label='Recupero mattina 07:45'
        elif slot == '45 15 * * 1-5':
            label='Recupero pomeriggio 15:45'
        elif slot.lower() in ('','manuale','manual','test','workflow_dispatch'):
            label=f'Manuale {dt:%H:%M}'
        else:
            label=f'Download {dt:%H:%M}'
        result[path]=(label,dt.strftime('%H:%M'),latest[path])
    return result


def _latest_downloaded_snapshot(store, week, snaps, logs):
    """Choose the latest successful download, not the CBOE timestamp in filenames.

    Uses the cached acquisition-log index; selecting never downloads raw chains.
    """
    names = {item['name'] for item in snaps if item.get('name','').startswith('SPX_CBOE_')}
    if not names:
        return None
    index = _snapshot_log_index(week, tuple(item['name'] for item in logs), store)
    registered = [
        (index[f'{week}/snapshots/{name}'][2], name)
        for name in names if f'{week}/snapshots/{name}' in index
    ]
    # Legacy/local archives without logs: preserve previous filename fallback,
    # without claiming the true acquisition time is known.
    return max(registered)[1] if registered else max(names)


def _sync_snapshot_selection(store, week, snaps, logs):
    """Follow latest by default, preserving explicit manual historical selection."""
    names = sorted((item['name'] for item in snaps), reverse=True)
    if not names:
        return names, None
    selected_key = f'serafini_selected_snapshot_{week}'
    follow_key = f'serafini_follow_latest_{week}'
    latest = _latest_downloaded_snapshot(store, week, snaps, logs) or names[0]
    if st.session_state.pop(f'spx_refresh_latest_{week}', False):
        st.session_state[follow_key] = True
    if st.session_state.get(follow_key, True) or st.session_state.get(selected_key) not in names:
        st.session_state[selected_key] = latest
    return names, latest




def _acquisition_label(store, week, logs, file_name):
    """Etichetta dal PRIMO registro valido, mai dal timestamp Cboe."""
    idx=_snapshot_log_index(week,tuple(x['name'] for x in logs),store)
    return idx.get(f'{week}/snapshots/{file_name}',
                   ('Rilevamento non identificato',None))[0]


def _snapshot_download_clock(store, week, logs, file_name):
    """Orario di download a Roma; stessa cache per tutta la settimana."""
    idx=_snapshot_log_index(week,tuple(x['name'] for x in logs),store)
    return idx.get(f'{week}/snapshots/{file_name}',(None,None))[1]


def _csv_cboe_capture_label(snapshot):
    """Ora della fotografia Cboe CSV, non dell'operazione di download.

    Il CSV ha un timestamp UTC verificato dal parser. Un file importato
    manualmente non ha registri di download: non utilizzare mai le vecchie
    etichette Supabase per rappresentarlo.
    """
    provenance = snapshot.get('_import_provenance') or {}
    if (provenance.get('source') != 'CBOE_CSV_MANUAL_USER_EXPORT'
            or provenance.get('timestamp_utc_converted') is not True):
        return None
    try:
        stamp = datetime.strptime(
            str(snapshot['timestamp']), '%Y-%m-%d %H:%M:%S'
        ).replace(tzinfo=ZoneInfo('UTC'))
        return f'Fotografia CSV Cboe · ore {stamp.astimezone(ZoneInfo("Europe/Rome")):%H:%M} Roma'
    except (KeyError, ValueError, TypeError):
        return 'Fotografia CSV Cboe · ora fonte non verificabile'


def render(store, week, snaps, logs, *, show_heading=True, selector_external=False):
    if show_heading:
        st.header('NET GAMMA · formula Serafini')
    if not snaps:
        st.info('Nessuno snapshot disponibile nella settimana selezionata.')
        return
    # When the selector was already rendered in app.py, never write its widget
    # session_state again in this same Streamlit run (widget-state restriction).
    if selector_external:
        names = sorted((item['name'] for item in snaps), reverse=True)
    else:
        names, _ = _sync_snapshot_selection(store, week, snaps, logs)
    selection_key = f'serafini_selected_snapshot_{week}'
    # La selezione resta nello stato della sessione; il controllo viene mostrato
    # immediatamente prima delle opzioni di scala dei profili.
    choice = st.session_state[selection_key]
    try:
        snap = _selected_snapshot(week, choice, store)
    except Exception as exc:
        st.error(f'Impossibile leggere lo snapshot: {type(exc).__name__}')
        return
    timestamp = str(snap.get('timestamp') or '')
    csv_capture_label = _csv_cboe_capture_label(snap)
    acquisition_label = (csv_capture_label if csv_capture_label is not None
                         else _acquisition_label(store, week, logs, choice))
    # Il timestamp originale Cboe NON prova l'ora di download del file.
    download_clock = (None if csv_capture_label is not None
                      else _snapshot_download_clock(store, week, logs, choice))
    # Confronto soltanto con il file precedente della STESSA giornata;
    # non interpreta il fuso del timestamp Cboe e non blocca il profilo.
    day_prefix = choice[:len('SPX_CBOE_') + 8]
    same_day_names = [name for name in names if name.startswith(day_prefix)]
    position = same_day_names.index(choice)
    preceding = same_day_names[position + 1] if position + 1 < len(same_day_names) else None
    if preceding is None:
        quality = timestamp_state(timestamp)
    else:
        try:
            previous_stamp = _snapshot_cboe_stamp(week, preceding, store)
            quality = timestamp_state(timestamp, previous_stamp, has_previous=True)
        except Exception:
            quality = "NON VERIFICABILE"
    quality_label = {
        "PRIMO RILEVAMENTO": "primo rilevamento",
        "DIVERSO": "timestamp diverso",
        "RIPETUTO": "timestamp ripetuto",
        "NON VERIFICABILE": "non verificabile",
    }[quality]
    # CSV: UTC is the real capture time, not the market session date.
    provenance = snap.get('_import_provenance') or {}
    csv_session = provenance.get('timestamp_utc_converted') is True
    try:
        if csv_session:
            from spx_csv_session import spx_csv_session
            captured = datetime.strptime(timestamp, '%Y-%m-%d %H:%M:%S').replace(tzinfo=ZoneInfo('UTC'))
            photo_day, day, _ = spx_csv_session(captured)
            st.caption(f"Fotografia Cboe: {captured.astimezone(ZoneInfo('Europe/Rome')):%d/%m/%Y %H:%M} Roma · "
                       f"Seduta operativa: {day:%d/%m/%Y}")
            if photo_day != day:
                st.warning(f"Fotografia della seduta precedente ({photo_day:%d/%m/%Y} New York): "
                           f"scadenze riferite al {day:%d/%m/%Y}, dati NON aggiornati alla seduta operativa.")
        else:
            day = date.fromisoformat(choice.split('SPX_CBOE_')[1][:8][:4] + '-' + choice.split('SPX_CBOE_')[1][4:6] + '-' + choice.split('SPX_CBOE_')[1][6:8])
    except Exception as exc:
        st.error(f'Data operativa dello snapshot non verificabile: {exc}')
        return
    previous = snap['data'].get('prev_day_close')
    @st.cache_data(ttl=3600, show_spinner=False)
    def _auto_basis(target_day):
        result = download_and_calculate(target_day)
        # Non memorizziamo frame grafici nel widget di selezione.
        result.pop('bars', None)
        return result

    # I dettagli esplicativi restano consultabili in un unico pannello
    # chiuso; NON cambiano condizioni, sorgenti, controlli o calcoli.
    technical_notes = []
    st.markdown('**Differenziale ES − SPX (sessione precedente)**')
    basis_key = f'basis_override_{day.isoformat()}'
    attempt_key = f'basis_auto_calendar_v2_attempted_{day.isoformat()}'
    if 'auto_basis_results' not in st.session_state:
        st.session_state.auto_basis_results = {}

    def _apply_auto_basis():
        result = _auto_basis(day)
        st.session_state.auto_basis_results[day.isoformat()] = result
        st.session_state[basis_key] = str(int(Decimal(str(result['basis'])).quantize(
            Decimal('1'), rounding=ROUND_HALF_UP)))
        return result

    recalc_error_key = f'basis_recalc_error_{day.isoformat()}'

    def _recalculate_basis():
        # Callback Streamlit: viene eseguita PRIMA della creazione dei widget
        # nel rerun. Evita la modifica di basis_key dopo st.text_input.
        try:
            with st.spinner('Acquisizione e confronto barre ES/SPX a 15 minuti...'):
                _apply_auto_basis()
            st.session_state.pop(recalc_error_key, None)
            st.session_state.pop(f'basis_auto_error_{day.isoformat()}', None)
        except Exception as exc:
            # Non sovrascrivere il valore inserito manualmente in caso di errore.
            st.session_state[recalc_error_key] = str(exc)[:250]

    # Una sola acquisizione automatica per giorno e sessione Streamlit.
    # Non sovrascrivere un valore gia' modificato manualmente.
    if attempt_key not in st.session_state:
        st.session_state[attempt_key] = True
        if not str(st.session_state.get(basis_key, '')).strip():
            try:
                with st.spinner('Calcolo automatico differenziale ES − SPX...'):
                    _apply_auto_basis()
            except Exception as exc:
                st.session_state.auto_basis_results[day.isoformat()] = None
                st.session_state[f'basis_auto_error_{day.isoformat()}'] = str(exc)[:250]

    # v41: Streamlit puo' conservare il risultato automatico ma lasciare vuoto
    # il widget dopo un cambio snapshot/rerun. Riallineiamo lo stato PRIMA
    # dell'istanziazione del text_input, senza sovrascrivere valori non vuoti
    # (anche se modificati manualmente dall'utente).
    cached_basis = st.session_state.auto_basis_results.get(day.isoformat())
    if cached_basis is not None and not str(st.session_state.get(basis_key, '')).strip():
        st.session_state[basis_key] = str(int(Decimal(str(cached_basis['basis'])).quantize(
            Decimal('1'), rounding=ROUND_HALF_UP)))

    col1, col2, col3 = st.columns([1.15, 1.45, 0.65], gap='small')
    with col1:
        ref = st.number_input('Chiusura SPX precedente', min_value=0.01,
                              value=float(previous or snap['data']['current_price']),
                              step=0.25, format='%.4f',
                              help='Riferimento per i 50 strike. Verificare con la chiusura cash ufficiale.')
    with col2:
        offset_txt = st.text_input('Differenziale ES − SPX applicato in automatico e modificabile',
                                   key=basis_key,
                                   placeholder='Es. 47',
                                   help='Calcolato automaticamente alla prima apertura; puoi correggerlo. Vuoto = grafico SPX.')
    with col3:
        # Allinea il pulsante all'altezza dei campi, anziché alle intestazioni.
        st.markdown('<div style="height: 29px"></div>', unsafe_allow_html=True)
        st.button('Ricalcola ES − SPX', key=f'auto_basis_{day}',
                  on_click=_recalculate_basis, width="stretch")
    if st.session_state.get(recalc_error_key):
        st.warning('Ricalcolo non disponibile: ' +
                   st.session_state[recalc_error_key] +
                   '. Mantengo il valore inserito.')
    if st.session_state.get(f'basis_auto_error_{day.isoformat()}'):
        st.caption('Calcolo automatico non disponibile: ' +
                   st.session_state[f'basis_auto_error_{day.isoformat()}'] +
                   '. Puoi inserire manualmente il differenziale.')
    auto_result = st.session_state.auto_basis_results.get(day.isoformat())
    if auto_result:
        if auto_result.get('early_close'):
            st.caption(f"Seduta precedente {auto_result['reference_date']:%d/%m/%Y} · "
                       f"chiusura anticipata · {auto_result['bar_count']}/{auto_result['expected_bar_count']} barre allineate.")
        technical_notes.append(
            f"**Differenziale automatico.** Proposta {auto_result['basis']:.2f} punti, "
            f"arrotondata a {int(Decimal(str(auto_result['basis'])).quantize(Decimal('1'), rounding=ROUND_HALF_UP))} punti · "
            f"seduta {auto_result['reference_date']} · {auto_result['bar_count']} barre a 15 minuti "
            f"· min {auto_result['minimum']:.2f} / max {auto_result['maximum']:.2f} "
            f"· ultimo {auto_result['last']:.2f}. Fonte: {auto_result['source']}."
        )
    try:
        offset = None if not offset_txt.strip() else float(offset_txt.replace(',', '.'))
    except ValueError:
        st.error('Differenziale non numerico'); return
    if day.weekday() >= 5:
        st.error('Snapshot in giorno non operativo: scegliere manualmente una giornata valida.'); return
    weekly_exp = weekly_expiry(day)
    st.caption(f"**Scadenze:** 0DTE {day:%d/%m/%Y} · Weekly {weekly_exp:%d/%m/%Y}")
    technical_notes.append(
        "Selezione Weekly Serafini: ultima seduta cash della settimana "
        "secondo il calendario XNYS; nell'ultima seduta si usa la settimana "
        "successiva. La scadenza deve essere effettivamente presente nel CSV."
    )
    # Mostra il perimetro REALE del CSV: una fotografia scaricata con
    # filtro "dicembre" non è la catena 0DTE della data di acquisizione.
    # Legge soltanto le scadenze dei contratti, senza aggiungere strike
    # né cambiare la regola Serafini o gli input del Pine.
    found_expiries = sorted({
        item[0]
        for option in snap['data']['options']
        if (item := parse_contract(str(option.get('option') or ''))) is not None
    })
    if found_expiries and day not in found_expiries:
        st.info(
            f"**0DTE del {day:%d/%m/%Y} assente nel CSV caricato.** "
            f"Scadenze effettivamente presenti: "
            f"**{found_expiries[0]:%d/%m/%Y} – "
            f"{found_expiries[-1]:%d/%m/%Y}**. "
            f"La Weekly di {weekly_exp:%d/%m/%Y} è una scadenza "
            "diversa da quella odierna, non un sostituto della 0DTE. "
            "Controlla i filtri per scadenza nel download Cboe."
        )
    st.session_state[f'gamma_compare_context_{week}'] = {
        'day': day, 'ref': ref, 'offset': offset, 'weekly_exp': weekly_exp,
        'snapshot': choice,
    }
    computed_profiles = {}
    candidate_0dte = None
    if (weekly_exp - day).days >= 5 or weekly_exp.weekday() != 4:
        st.caption(f"0DTE odierna · Weekly {weekly_exp:%d/%m/%Y} (calendario cash USA).")
    # Build both profiles before drawing so the same numeric range is available.
    profile_errors = {}
    for title, expiry in [('0DTE', day), ('Weekly', weekly_exp)]:
        try:
            computed_profiles[title] = profile(snap, expiry, ref)
        except ValueError as exc:
            profile_errors[title] = str(exc)
    # Nomi tecnici conservati come valori interni; il menu mostra gli orari
    # di acquisizione ricavati dai registri, non dal timestamp originale Cboe.
    snapshot_menu_labels = {}
    for snapshot_name in names:
        date_code = snapshot_name[len('SPX_CBOE_'):len('SPX_CBOE_') + 8]
        date_display = (f'{date_code[6:8]}/{date_code[4:6]}/{date_code[:4]}'
                        if len(date_code) == 8 and date_code.isdigit() else 'Data n.d.')
        if csv_capture_label is not None and snapshot_name == choice:
            slot_label, actual_clock = csv_capture_label, None
            clock_label = ''
        else:
            slot_label = _acquisition_label(store, week, logs, snapshot_name)
            actual_clock = _snapshot_download_clock(store, week, logs, snapshot_name)
            clock_label = (f' · download {actual_clock} Roma'
                           if actual_clock else ' · ora download non disponibile')
        snapshot_menu_labels[snapshot_name] = (
            f'{date_display} · {slot_label}{clock_label} · {snapshot_name}'
        )
    if selector_external:
        if quality != "PRIMO RILEVAMENTO":
            st.caption(f"Qualità Cboe: **{quality_label}**.")
    else:
        col_snapshot, col_snapshot_info = st.columns(
            [1.25, 2.75], gap='small', vertical_alignment='bottom')
        with col_snapshot:
            st.selectbox('Snapshot originale Cboe', names, key=selection_key,
                         format_func=lambda snapshot_name: snapshot_menu_labels.get(snapshot_name, snapshot_name))
        with col_snapshot_info:
            st.caption(f"Rilevamento: {acquisition_label} · qualità {quality_label}.")
    technical_notes.append(
        f"**Fotografia selezionata.** {acquisition_label} · "
        f"timestamp Cboe: {timestamp or 'N/D'} · "
        f"qualità {quality_label} · file {choice}."
    )
    if computed_profiles.get('0DTE', {}).get('rows'):
        technical_notes.append(
            "**Priorità descrittiva Serafini:** peso numerico indicato "
            "60% 0DTE, 23% Weekly; in caso di dubbio privilegiare "
            "le concentrazioni 0DTE più marcate. Non è un segnale validato."
        )
    elif computed_profiles.get('Weekly', {}).get('rows'):
        st.info(
            '**Solo Weekly disponibile nella fotografia.** '
            'La priorità Serafini alle 0DTE non si applica perché '
            'non esistono livelli 0DTE utilizzabili. '
            'La Weekly resta una lettura autonoma, non un sostituto '
            'dei livelli 0DTE mancanti.'
        )
    show_sigma_90 = st.checkbox(
        'Mostra StdDev 90 — solo LONG (Pine v1.4)',
        value=False, key='sigma_show_90_long_v14',
        help='Disattivata di default come nel Pine. Le due bande 350 restano sempre visibili.'
    )
    # Deviazioni Serafini cash M15, indipendenti dal riferimento SPX e dal
    # differenziale ES-SPX: prezzi di riferimento del future ES=F.
    # Un solo tentativo con cache; nessuna deviazione stimata se mancano M15.
    try:
        sigma_levels = serafini_cash_levels(day) if offset is not None else None
        sigma_error = None
    except Exception as exc:
        sigma_levels = None
        sigma_error = f'{type(exc).__name__}: {str(exc)[:115]}'
    # Estensione INTELLIGENTE, solo grafica. La spunta resta ON per default
    # ma non aggiunge strike se i 25+25 già coprono la fascia richiesta.
    # Calcolo Serafini, C1/P1 e valori riepilogativi rimangono identici.
    show_visual_extension = st.checkbox(
        'Estensione intelligente NET GAMMA — solo grafici',
        value=True, key='gamma_visual_extension_v1',
        help='ON di default. Copertura sui prezzi noti della fotografia '
             'e sul range delle ultime 3-5 sedute RTH M15 complete ES=F '
             '(preferibilmente 5), con basis ES-SPX attuale per la sola '
             'proiezione grafica. Se non verificabile: sicurezza ±5% SPX. '
             'Fino a 200 strike Cboe reali/scadenza; 25+25 originali, '
             'calcoli Serafini, C1/P1 e GEX invariati.'
    )
    known_low = known_high = None
    range_reference = 'Chiusura SPX precedente e spot fotografia Cboe'
    # Senza le 5 RTH complete e un basis ES-SPX utilizzabile, i soli
    # 50 strike possono occultare escursioni importanti (es. 23/11).
    # Fallback cautelativo: fascia ±5%, usando SOLO strike reali del CSV.
    # Non afferma che il prezzo sia realmente stato in quella fascia.
    fallback_buffer = .05
    if sigma_levels and offset is not None and math.isfinite(float(offset)):
        last_session = sigma_levels.get('recent_rth_end_chicago')
        recent_count = sigma_levels.get('recent_rth_sessions')
        recent_low = sigma_levels.get('recent_rth_low_es')
        recent_high = sigma_levels.get('recent_rth_high_es')
        if (recent_low is not None and recent_high is not None
                and isinstance(recent_count, int) and 3 <= recent_count <= 5
                and last_session is not None):
            candidate_low = float(recent_low) - float(offset)
            candidate_high = float(recent_high) - float(offset)
            # Solo sessioni CHIUSE prima del giorno CSV; mai includere
            # la seduta corrente o prezzi futuri per gli storici.
            if (date.fromisoformat(str(last_session)) < day
                    and 0 < candidate_low <= candidate_high
                    and abs(candidate_low / ref - 1.0) < .15
                    and abs(candidate_high / ref - 1.0) < .15):
                known_low, known_high = candidate_low, candidate_high
                fallback_buffer = None  # marginazione adattiva del motore
                range_reference = (
                    f'{recent_count} sedute RTH complete ES=F '
                    f'{sigma_levels["recent_rth_start_chicago"]}–'
                    f'{last_session} · minimo {float(recent_low):,.2f} '
                    f'· massimo {float(recent_high):,.2f} ES '
                    '(basis attuale costante; solo grafica)'
                )
    visual_profiles = {}
    for title, expiry in [('0DTE', day), ('Weekly', weekly_exp)]:
        if title not in computed_profiles:
            continue
        core = computed_profiles[title]
        if not core.get('rows') or not show_visual_extension:
            visual_profiles[title] = core
            continue
        try:
            visual_profiles[title] = visual_profile(
                snap, core, expiry, ref, snap['data'].get('current_price'),
                max_strikes=200, buffer_pct=fallback_buffer,
                known_low=known_low, known_high=known_high,
            )
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            st.caption(f'Estensione {title} non disponibile: {exc}. '
                       'Mostro soltanto i 50 strike Serafini originali.')
            visual_profiles[title] = core
    if show_visual_extension:
        if fallback_buffer is None:
            technical_notes.append(
                "**Estensione grafica:** " + range_reference + ". "
                "Margine adattivo di sicurezza 0,25–1% SPX; "
                "50 strike se sufficienti, fino a 200 strike Cboe "
                "autentici per scadenza quando il range multi-seduta lo richiede."
            )
        else:
            st.caption(
                "Estensione grafica: **fascia di sicurezza ±5%** "
                "(range RTH non verificabile)."
            )
            technical_notes.append(
                "**Estensione di sicurezza:** ±5% dalla fascia del "
                "riferimento SPX e dello spot Cboe perché le ultime "
                "3–5 RTH complete ES=F non sono verificabili, oppure "
                "manca il differenziale ES−SPX. Solo strike presenti "
                "nel CSV, massimo 200 per scadenza. Non è una misurazione "
                "del range effettivamente percorso."
            )
    # Riepilogo CANONICO: solo profili Serafini 25+25, non gli strike
    # selezionati per la grafica. Il valore NON cambia attivando
    # l'estensione, la sua copertura o il suo limite (140/200).
    core_summary = gamma_component_totals(
        computed_profiles.values(), require_core=True
    )
    if core_summary is not None:
        net_summary = core_summary['net']
        call_summary = core_summary['call']
        put_summary = core_summary['put']

        def _gamma_it(value, signed=False):
            formatted = f'{value:+,.2f}' if signed else f'{value:,.2f}'
            return formatted.replace(',', '_').replace('.', ',').replace('_', '.')

        net_col, call_col, put_col = st.columns(3)
        for col, label, value in (
            (net_col, 'NET GAMMA · Call − Put · 25+25', net_summary),
            (call_col, 'GAMMA CALL (+) · 25+25', call_summary),
            (put_col, 'GAMMA PUT (−) · 25+25', -put_summary),
        ):
            color = '#f05252' if value < 0 else '#f1f5f9'
            formatted = _gamma_it(value, signed=True).replace('-', '−')
            with col:
                st.markdown(
                    '<div style="font-size:0.88rem;color:#d1d5db;'
                    'margin-bottom:0.35rem">' + label + '</div>'
                    f'<div style="font-size:1.85rem;line-height:1.25;'
                    f'font-weight:400;color:{color};font-variant-numeric:tabular-nums">'
                    f'{formatted}</div>',
                    unsafe_allow_html=True,
                )
        technical_notes.append(
            f"**Totali originali Serafini:** {core_summary['profiles']} scadenze, "
            f"{core_summary['strikes']} strike (25 sopra e 25 sotto per scadenza). "
            "L'estensione modifica solo i grafici, mai questi totali."
        )
    shared_bounds = profile_gamma_bounds(visual_profiles.values())
    technical_notes.append(
        "**Formula e tooltip:** componente Call positiva, Put negativa e saldo "
        "netto Serafini (OI + Volume) × Gamma; non rappresentano "
        "valori monetari di posizioni osservate."
    )
    independent_scale = st.checkbox(
        'Ingrandisci ogni profilo con scala indipendente', value=False,
        key='gamma_independent_scale_v1',
        help='Disattivato: stessa scala per confrontare 0DTE e Weekly. '
             'Attivato: le lunghezze NON sono confrontabili tra i due profili.')
    from gamma_price_grid import build_gamma_price_grid, add_gamma_price_grid
    grid_col, labels_col, step_col = st.columns([1.25, 1.25, 1.0], gap="small")
    with grid_col:
        show_percent_lines = st.checkbox(
            "Mostra griglia % Net Gamma", value=False, key="gamma_grid_lines_v2",
            help="Griglia equidistante ancorata al massimo NET GAMMA in valore assoluto.")
    with labels_col:
        show_percent_labels = st.checkbox(
            "Mostra scritte percentuali", value=False, key="gamma_grid_labels_v2")
    with step_col:
        grid_step = st.number_input(
            "Punti ES per 50%", min_value=5.0, value=50.0, step=5.0,
            key="gamma_grid_step_v2",
            help="Passo fisso in punti; non una variazione percentuale di prezzo.")
    grid_levels = []
    grid_shift = float(offset) if offset is not None and math.isfinite(offset) else 0.0
    daily_grid_rows = (visual_profiles.get("0DTE") or {}).get("rows", [])
    daily_grid_range = None
    if daily_grid_rows:
        daily_prices = [float(row["strike_spx"]) + grid_shift for row in daily_grid_rows]
        daily_grid_range = (min(daily_prices), max(daily_prices))
    if show_percent_lines or show_percent_labels:
        try:
            grid_levels = build_gamma_price_grid(visual_profiles, ref, grid_shift, grid_step)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            st.caption(f"Griglia % non disponibile: {exc}. NET GAMMA invariato.")
        if grid_levels:
            st.caption("Griglia convenzionale come nel Pine: massimo NET GAMMA, "
                       "zero sulla linea più vicina al close di riferimento. "
                       "50% = passo fisso in punti " + ("ES." if offset is not None else "SPX."))
    # Cache ES Yahoo/Massive condivisa con la curva GEX: solo prezzi
    # futures osservati e validati <=90m; NON viene modificato basis,
    # snapshot Cboe, GEX o il Pine.
    try:
        es_quote = (_cached_es_quote() if offset is not None
                    and math.isfinite(offset) else None)
    except Exception as quote_error:
        es_quote = {"price": None, "error": type(quote_error).__name__}
    if offset is None:
        st.caption("Prezzo ES: N/D · differenziale ES−SPX non disponibile.")
        technical_notes.append(
            "La quotazione ES non è sovrapposta al grafico SPX senza "
            "un differenziale ES−SPX valido."
        )
    elif es_quote and es_quote.get("price") is not None:
        provider = ("Massive Futures · barra 5m chiusa" if
                    es_quote.get("source") == "MASSIVE_FUTURES_5MIN"
                    else "Yahoo Finance")
        st.caption(
            f"**Prezzo ES {es_quote['price']:,.2f}** · {provider} · "
            f"**{es_quote['observed_rome']} Roma** · "
            f"età {es_quote['age_minutes']:.1f} min (indicativo)."
        )
        technical_notes.append(
            f"**Prezzo futures ES:** {es_quote['price']:,.2f} · "
            f"{es_quote['symbol']} · {provider} · "
            f"ora fonte {es_quote['observed_rome']} Roma · "
            f"età {es_quote['age_minutes']:.1f} minuti. "
            "Quotazione potenzialmente ritardata, indipendente dal CSV Cboe. "
            "La linea arancione compare nei profili 0DTE e Weekly."
        )
    else:
        st.caption(
            "**Prezzo ES: N/D** · nessuna quotazione Yahoo/Massive "
            "validata entro 90 minuti."
        )
        technical_notes.append(
            "Il prezzo ES non viene ricostruito dal CSV: in assenza di "
            "osservazioni recenti resta N/D. Nessun prezzo inventato."
        )
        if es_quote and es_quote.get("error"):
            with st.expander("Diagnostica fonti prezzo ES", expanded=False):
                st.caption(str(es_quote["error"]))
    # Third profile is strictly optional and independent from Gamma calculations.
    from option_volume_profile import build_volume_profiles, render_volume_profile
    volume_groups = {}
    try:
        volume_groups = build_volume_profiles(snap, visual_profiles)
    except (ValueError, TypeError, KeyError, OverflowError):
        # A volume-only issue must never block the original charts or Pine.
        pass
    show_volume = st.checkbox("Mostra profilo volumi opzioni", value=True,
                              key="spx_show_option_volume")
    volume_expiry = None
    comparison_mode = "Volume opzioni"
    if show_volume:
        available_volume = list(volume_groups)
        if available_volume:
            expiry_col, mode_col = st.columns(2, gap="small")
            with expiry_col:
                volume_expiry = st.radio("Scadenza profilo di confronto", available_volume,
                                         horizontal=True, key="spx_option_volume_expiry")
            with mode_col:
                from option_comparison import COMPARISON_MODES
                comparison_mode = st.selectbox("Profilo di confronto", COMPARISON_MODES,
                                               key="spx_option_comparison_mode")
        else:
            st.info("Profilo volumi N/D per la fotografia selezionata.")
    from gamma_chart_layout import profile_header, common_price_layout, apply_common_price_layout
    show_full_prices = st.checkbox(
        "Mostra intero intervallo prezzi", value=False, key="gamma_show_full_prices",
        help="Disattivato: mostra la fascia dei 50 strike originali e i riferimenti ES "
             "senza comprimere la scala. Attivato: mostra anche tutta l'estensione. "
             "Non modifica calcoli, strike esportati o Pine.",
    )
    price_layout = common_price_layout(
        visual_profiles, offset, ref, es_quote,
        core_groups=computed_profiles, show_full=show_full_prices,
    )
    profile_cols = st.columns(3 if volume_expiry else 2, gap='small')
    for (title, expiry), profile_col in zip(
            [('0DTE', day), ('Weekly', weekly_exp)], profile_cols):
        with profile_col:
            if title in profile_errors:
                st.error(f'Impossibile costruire il profilo {title}: {profile_errors[title]}')
                continue
            result = computed_profiles[title]
            if title == '0DTE' and result['rows']:
                candidate_0dte = find_candidates(result['rows'], ref)
            capture_info = (
                csv_capture_label if csv_capture_label is not None else
                (f'{acquisition_label} · download ore {download_clock} Roma'
                 if download_clock else f'{acquisition_label} · ora download non disponibile')
            )
            technical_notes.append(
                f"**{title} · fonte.** Scadenza {expiry:%d/%m/%Y} · "
                f"timestamp originale Cboe {timestamp or 'N/D'} "
                "(UTC da intestazione CSV)."
            )
            if not result['rows']:
                st.warning('Nessun contratto trovato per questa scadenza nello snapshot: nessun risultato inventato.')
                continue
            visual = visual_profiles.get(title, result)
            extra_count = len(visual.get('rows', [])) - len(result['rows'])
            profile_header(
                f"{title} — RILEVAMENTO", f"**Scadenza opzioni:** {expiry:%d/%m/%Y}",
                f"**{len(result['rows'])} strike originali (25+25)**"
                + (f" · +{extra_count} per il solo grafico" if extra_count else ""),
                highlight=f"{day:%d/%m/%Y} · {capture_info}",
            )
            coverage_notices = []
            technical_notes.append(
                f"**{title} · profondità CSV:** {result['contracts']} contratti · "
                f"{result['available_strikes']} strike disponibili · "
                f"{len(result['rows'])} originali (25+25)"
                + (f" · {extra_count} aggiunti solo ai grafici."
                   if extra_count else " · nessuna estensione necessaria.")
            )
            if show_visual_extension and visual.get('requested_low') is not None:
                covered = bool(visual.get('coverage_complete'))
                omitted = visual.get('sampled_strikes', 0)
                shift = float(offset) if offset is not None and math.isfinite(offset) else 0.0
                axis = 'ES' if offset is not None and math.isfinite(offset) else 'SPX'
                if visual.get('decision') == '50_sufficienti':
                    technical_notes.append(
                        f"**{title} · estensione:** i 50 strike originali "
                        f"coprono già range {axis} e margine; nessuno strike "
                        "aggiunto nei grafici o nel Pine."
                    )
                else:
                    technical_notes.append(
                        f"**{title} · copertura grafica {axis}:** "
                        f"{visual['actual_low'] + shift:,.2f}–"
                        f"{visual['actual_high'] + shift:,.2f}"
                        f" · obiettivo {visual['requested_low'] + shift:,.2f}–"
                        f"{visual['requested_high'] + shift:,.2f}"
                        + (" · estremi coperti" if covered else
                           " · fascia non interamente coperta dai dati Cboe")
                        + (f" · {omitted} strike Cboe tralasciati per limite "
                           "grafico, senza interpolazioni" if omitted else "")
                    )
                    if not covered:
                        coverage_notices.append(("warning",
                            f"**{title}: copertura strike incompleta.** "
                            "La fascia richiesta non è interamente "
                            "rappresentata nel CSV; vedi dettagli tecnici."))
                    if omitted:
                        coverage_notices.append(("caption",
                            f"{title}: {omitted} strike Cboe esclusi solo "
                            "dal disegno per il limite grafico."))
            records = [{**r, 'strike_es': r['strike_spx'] + offset if offset is not None else None} for r in visual['rows']]
            import pandas as pd
            frame = pd.DataFrame(records)
            # Slide 144: profilo NET GAMMA, non componenti separate.
            # Il lato della barra deriva esclusivamente dal segno del NET GAMMA calcolato.
            # Nessun Gamma Flip imposto o stimato arbitrariamente.
            import plotly.graph_objects as go
            y = frame['strike_es' if offset is not None else 'strike_spx'].tolist()
            net = frame['net_gamma'].astype(float).tolist()
            colors = ['#2dbb72' if v >= 0 else '#e45757' for v in net]
            fig = go.Figure()
            fig.add_bar(
                x=net, y=y, orientation='h', name='NET GAMMA',
                marker_color=colors,
                customdata=[gamma_components(row) for row in records],
                hovertemplate=(
                    'Strike %{y:,.2f}<br>NET GAMMA: %{x:,.3f}'
                    '<br>Componente Call (+): %{customdata[0]:,.3f}'
                    '<br>Componente Put (−): %{customdata[1]:,.3f}<extra></extra>'
                ),
            )
            fig.update_layout(
                height=max(520, min(1250, len(y) * 12)),
                margin=dict(l=15, r=20, t=40, b=30),
                title='NET GAMMA per strike — positivo a destra / negativo a sinistra',
                xaxis=dict(title='NET GAMMA (unità della formula Serafini)', zeroline=True,
                           range=(profile_gamma_bounds([visual]) if independent_scale else shared_bounds),
                           fixedrange=not independent_scale,
                           zerolinewidth=1, zerolinecolor='#b7bec8'),
                yaxis=dict(title='Strike ES' if offset is not None else 'Strike SPX',
                           tickmode='array',
                           tickvals=y[::max(1, math.ceil(len(y) / 45))],
                           ticktext=[f'{v:g}' for v in y[::max(1, math.ceil(len(y) / 45))]],
                           type='linear'),
                showlegend=False,
                template='plotly_dark',
            )
            fig.add_vline(x=0, line_width=1, line_color='#b7bec8')
            # Riferimento ES comune ai due istogrammi: Close SPX precedente
            # (stesso ref usato per selezionare gli strike) + basis ES-SPX.
            # Non alterare l'ordinamento, le barre o il NET GAMMA.
            if offset is not None and math.isfinite(offset):
                previous_close_es = float(ref) + offset
                fig.add_hline(
                    y=previous_close_es, line_dash='dash',
                    line_width=1.5, line_color='#f0cc65',
                )
                # Il riferimento principale rimane visivamente prioritario.
                fig.add_annotation(
                    x=0.995, xref='paper', y=previous_close_es, yref='y',
                    text='Close prec.', showarrow=False,
                    xanchor='right', yanchor='bottom',
                    font=dict(color='#f0cc65', size=11),
                    bgcolor='rgba(13,17,23,0.85)', borderpad=2,
                )
            # Same shared lattice as Pine, including SPX fallback without basis.
            add_gamma_price_grid(
                fig, grid_levels, y, show_lines=show_percent_lines,
                show_labels=show_percent_labels,
                label_side="right" if title == "0DTE" else "left",
                skip_label_range=daily_grid_range if title == "Weekly" else None,
            )
            # SOLO 0DTE: due segmenti 350, terzo 90 solo quando attivato.
            if title == '0DTE' and sigma_levels is not None:
                _, clipped_sigma = add_sigma_markers(
                    fig, sigma_levels, y, show_90=show_sigma_90)
            else:
                clipped_sigma = []
            quote_overlay = add_es_quote_to_net_gamma(
                fig, y, es_quote, has_es_axis=(
                    offset is not None and math.isfinite(offset)
                ),
            )
            apply_common_price_layout(fig, price_layout)
            st.plotly_chart(fig, width="stretch", key=f'gamma_net_{title}_{choice}')
            for notice_kind, notice_text in coverage_notices:
                (st.warning if notice_kind == "warning" else st.caption)(notice_text)
            if quote_overlay.get("shown") and quote_overlay.get("outside_strikes"):
                st.caption(
                    "Prezzo ES Yahoo fuori dalla copertura strike del "
                    f"profilo {title}: scala verticale ampliata per "
                    "mostrarlo, NET GAMMA e strike invariati."
                )
            if title == '0DTE':
                if sigma_error:
                    st.caption("StdDev M15: N/D · dettagli tecnici.")
                    technical_notes.append(
                        "**StdDev M15 non disponibile:** " + sigma_error
                    )
                elif offset is None:
                    technical_notes.append(
                        "**StdDev M15:** necessario il differenziale "
                        "ES−SPX per allineare le bande al grafico."
                    )
                elif sigma_levels and sigma_levels.get('status') != 'VALIDO':
                    st.caption("StdDev M15: N/D · dati non verificabili.")
                    technical_notes.append(
                        "**StdDev M15 non disponibile:** " +
                        str(sigma_levels.get('reason', 'storico insufficiente')) +
                        ". Nessun livello ipotizzato."
                    )
                elif sigma_levels and sigma_levels.get('status') == 'VALIDO':
                    st.caption(
                        f"**StdDev 350:** L350 {sigma_levels['L350']:.2f} · "
                        f"S350 {sigma_levels['S350']:.2f}"
                        + (f" · L90 {sigma_levels['L90']:.2f}" if show_sigma_90
                           else "")
                    )
                    technical_notes.append(
                        "**StdDev Serafini v1.4:** ES=F M15, RTH Chicago "
                        "08:30–15:15; 350/90 chiusure inclusa la candela "
                        "15:00–15:15, livelli congelati per la seduta successiva. "
                        + f"L350 {sigma_levels['L350']:.2f} · "
                        + f"S350 {sigma_levels['S350']:.2f}"
                        + (f" · L90 LONG {sigma_levels['L90']:.2f}" if show_sigma_90
                           else " · L90 OFF")
                        + (". Fuori range: " + ", ".join(clipped_sigma)
                           if clipped_sigma else ".")
                        + " Fonte Yahoo ES=F: possibile differenza rispetto a TV ES1!."
                    )

    if volume_expiry:
        with profile_cols[2]:
            if comparison_mode == "Volume opzioni":
                render_volume_profile(volume_groups[volume_expiry], volume_expiry, offset,
                                      grid_levels=grid_levels, show_grid=show_percent_lines,
                                      price_layout=price_layout)
            else:
                from option_comparison import build_comparison, render_comparison
                try:
                    comparison = build_comparison(snap, visual_profiles[volume_expiry])
                    render_comparison(comparison, comparison_mode, volume_expiry, offset,
                                      grid_levels=grid_levels, show_grid=show_percent_lines,
                                      price_layout=price_layout)
                except (ValueError, KeyError, TypeError, OverflowError) as exc:
                    st.warning(f"Profilo di confronto non disponibile: {exc}. NET GAMMA invariato.")
    
    # Tutti i controlli di qualità e la metodologia restano consultabili,
    # senza duplicare lunghi paragrafi nel percorso operativo principale.
    with st.expander("Dettagli tecnici NET GAMMA · fonti e metodo", expanded=False):
        for note in technical_notes:
            st.caption(note)

    # Confronto facoltativo SPX/ES come su Nasdaq. Fetch prezzi solo a toggle ON.
    # La proiezione y usa il differenziale gia' calcolato; Gamma invariato.
    from mercati.gamma_price_compare import render_optional_compare
    render_optional_compare(
        label="S&P 500", key="spx", yahoo_ticker="ES=F",
        target_day=day, groups=visual_profiles,
        strike_field="strike_spx", gamma_field="net_gamma",
        source_name="SPX", price_name="ES",
        price_scale=1.0, price_shift=offset if offset is not None else 0.0,
        reference_close=ref, snapshot_doc=snap,
        available=offset is not None,
        unavailable_reason="Per confrontare le candele ES serve il "
                           "differenziale ES-SPX verificato.",
    )

    # Guida interpretativa: nessun effetto sui calcoli o sugli export.
    # Visibile sotto entrambi i grafici Net Gamma, chiusa per default.
    with st.expander('COME LEGGERE E USARE IL NET GAMMA SERAFINI', expanded=False):
        st.markdown("""
**Che cosa rappresenta**

Il Net Gamma Serafini è una mappa che ci aiuta a individuare i livelli di prezzo più sensibili, dove le opzioni possono reagire maggiormente.

Quando molte opzioni presentano una sensibilità significativa in determinati strike, l'esposizione complessiva al Delta può cambiare rapidamente mentre il sottostante si muove.

Pertanto, questi livelli sono interessanti non perché il prezzo debba necessariamente fermarsi o invertire, ma perché potrebbero essere associati alla necessità di aggiustare le coperture, se esistono posizioni effettive che richiedono hedging.

Chi gestisce queste opzioni potrebbe quindi avere bisogno di comprare o vendere strumenti collegati al sottostante per mantenere equilibrate le proprie posizioni.

**Il Net Gamma aiuta a individuare dove osservare con maggiore attenzione il comportamento del prezzo, ma non stabilisce da solo in quale direzione il mercato si muoverà.**

**Come leggere il grafico**

- **Barre verdi:** prevalenza della componente Call nel calcolo Serafini.
- **Barre rosse:** prevalenza della componente Put nel calcolo Serafini.
- **Barre più lunghe:** maggiore sensibilità complessiva stimata in corrispondenza di quel livello.
- **Barre che cambiano tra due rilevamenti:** indicano che la struttura delle opzioni sta cambiando, ma non necessariamente che gli operatori stiano aprendo o chiudendo posizioni.

**Perché il Net Gamma cambia durante la giornata**

La sensibilità delle opzioni non è fissa. Può cambiare perché:

- Il sottostante sale o scende.
- Si avvicina la scadenza delle opzioni, soprattutto quelle 0DTE.
- Cambia la volatilità attesa dal mercato.
- Cambiano i volumi e le posizioni presenti sulle opzioni.
        """)

    # Il laboratorio resta indipendente; il Quadro usa soltanto C1/P1
    # selezionati da una fotografia acquisita e verificata entro le 09:00.
    asia_c1 = None
    asia_p1 = None
    asia_level_context = None
    if candidate_0dte is not None:
        from option_structure_lab import render_lab
        snapshot_description = (
            csv_capture_label if csv_capture_label is not None else
            ('Ultimo rilevamento' if choice == names[0] else acquisition_label)
        )
        chosen = render_lab(
            candidate_0dte, computed_profiles.get('0DTE'), offset,
            day, choice, ref, snapshot_description, download_clock,
        )
        if (chosen and offset is not None and math.isfinite(offset)
                and download_clock is not None and download_clock <= '09:00'):
            asia_c1 = chosen['C1']['strike_spx'] + offset
            asia_p1 = chosen['P1']['strike_spx'] + offset
            asia_level_context = (
                'C1/P1 selezionati nello snapshot acquisito entro le 09:00 Roma. '
                'Metodo sperimentale; non costituisce conferma dei veri livelli Serafini.'
            )

    asia_panel = {
        'day': day, 'c1_es': asia_c1, 'p1_es': asia_p1,
        'research_core': core_summary, 'research_es_quote': es_quote,
        'level_context': asia_level_context,
        # Exact same ES-SPX basis already used for NET GAMMA and Pine.
        # A missing basis must NOT be silently replaced by zero.
        'es_spx_basis': offset if offset is not None and math.isfinite(offset) else None,
    }

    # Export in entrambe le condizioni:
    # A) 0DTE + Weekly originali 25+25 integri;
    # B) 0DTE assente/insufficiente, Weekly integra -> SOLO Weekly.
    # Non riutilizza scadenze precedenti né inventa un 0DTE.
    weekly_data = computed_profiles.get('Weekly')
    odte_data = computed_profiles.get('0DTE')
    valid_weekly = bool(weekly_data and len(weekly_data.get('rows') or []) == 50)
    valid_odte = bool(odte_data and len(odte_data.get('rows') or []) == 50)
    if offset is not None and math.isfinite(offset) and valid_weekly:
        from pine_export import make_pine, make_pine_weekly_only
        weekly_group = dict(weekly_data, display_rows=visual_profiles['Weekly']['rows'])
        if valid_odte:
            odte_group = dict(odte_data, display_rows=visual_profiles['0DTE']['rows'])
            script = make_pine(
                odte_group, weekly_group, offset, day.isoformat(),
                timestamp, current_only=True,
            )
            weekly_only = False
        else:
            script = make_pine_weekly_only(
                weekly_group, offset, day.isoformat(), timestamp,
                acquisition_label=acquisition_label, current_only=True,
            )
            weekly_only = True
            reason = (profile_errors.get('0DTE') or
                      'nessun contratto 0DTE nella fotografia Cboe')
            st.warning(
                "**Pine disponibile — SOLO WEEKLY.** "
                f"0DTE non utilizzabile: {reason}. "
                f"La Weekly scade il **{weekly_group['expiry']}** "
                "e usa soltanto strike della fotografia caricata. "
                "Non viene generato alcun profilo 0DTE; non è una "
                "conferma operativa di mercato aperto."
            )
        # Griglia grafica opzionale: picco reale, riferimento SPX traslato in ES.
        from pine_gamma_grid import append_gamma_grid
        script = append_gamma_grid(script, ref + offset, weekly_only=weekly_only, step=grid_step)
        # Export independent optional volume overlay using exactly the same CSV.
        if volume_groups:
            from option_volume_profile import append_volume_pine
            try:
                script = append_volume_pine(script, volume_groups, offset,
                                            weekly_only=weekly_only)
            except (ValueError, TypeError, KeyError, OverflowError) as exc:
                st.caption(f"Profilo volumi Pine non incluso: {exc}. NET GAMMA invariato.")
        # Net Gamma resta invariato. Overlay GEX facoltativo e separato.
        from mercati.pine_ui import prepare_pine_with_csv_gex
        script = prepare_pine_with_csv_gex(
            script, 'spx', source_ticker='SPX',
            price_factor=1.0, price_shift=offset,
        )
        pine_download_col, pine_copy_col = st.columns(2, gap='small')
        with pine_download_col:
            st.download_button(
                ('Scarica Pine SPX · SOLO WEEKLY' if weekly_only
                 else 'Scarica Pine SPX · fotografia corrente'),
                script,
                file_name=(f'SPX_NET_GAMMA_WEEKLY_ONLY_{day}.pine'
                           if weekly_only else f'SPX_NET_GAMMA_{day}.pine'),
                key='pine_download_control',
            )
        with pine_copy_col:
            with st.container(key='pine_copy_container'):
                with st.expander('Visualizza e copia codice Pine', expanded=False):
                    st.caption('Usa l’icona Copia in alto a destra del codice per incollarlo in TradingView.')
                    st.code(script, language=None, wrap_lines=False)
    elif offset is not None and not valid_weekly:
        st.info(
            "Pine NET GAMMA non disponibile: mancano anche i "
            "50 strike originali Weekly. Nessun profilo inventato."
        )

    return {**asia_panel, 'snapshot': snap, 'reference_spx': ref, 'basis_info': auto_result}
