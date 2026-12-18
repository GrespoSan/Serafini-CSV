"""Gold / Dow: visual price window only. Original strikes and Gamma stay intact."""
import math

DEFAULT_FOCUS_PCT = {"GLD": 2.0, "DJX": 2.5}
FOCUS_EXPORT_VERSION = "FOCUS v2"
FOCUS_EXPORT_MARKER = "// SERAFINI_PINE_FOCUS_V2"


def validate_focus_pct(pct):
    value = float(pct)
    if not math.isfinite(value) or not 0.5 <= value <= 25.0:
        raise ValueError("Fascia grafica: percentuale ammessa 0,5–25%.")
    return value


def focus_range(price, pct, *, factor=1.0, shift=0.0):
    """Bounds in displayed instrument units, or None without a valid price."""
    pct = validate_focus_pct(pct)
    try:
        price, factor, shift = float(price), float(factor), float(shift)
        center = price * factor + shift
        if not (all(math.isfinite(x) for x in (price, factor, shift, center))
                and price > 0 and factor > 0 and center > 0):
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    half_width = center * pct / 100
    limits = [center - half_width, center + half_width]
    return limits if all(math.isfinite(x) for x in limits) else None


def visible_count(rows, limits, *, factor=1.0, shift=0.0):
    """Count original levels in the view, including zero NET Gamma."""
    if limits is None:
        return len(rows)
    return sum(limits[0] <= float(row["strike"]) * factor + shift <= limits[1]
               for row in rows)


def render_focus_controls(ticker):
    """Independent per-market controls; never use the calculation-band key."""
    import streamlit as st

    col1, col2 = st.columns(2)
    with col1:
        enabled = st.checkbox(
            "Limita fascia visiva NET GAMMA", value=True,
            key=f"gamma_focus_{ticker}_enabled_v1",
            help="Solo grafica. Mostra la fascia vicina al prezzo. "
                 "Non cambia strike, NET GAMMA, GEX, conversione o totali.")
    with col2:
        pct = st.number_input(
            "Fascia grafica ± % dal prezzo", min_value=0.5, max_value=25.0,
            value=DEFAULT_FOCUS_PCT[ticker], step=0.5,
            key=f"gamma_focus_{ticker}_pct_v1", disabled=not enabled)
    return bool(enabled), validate_focus_pct(pct)


def describe_focus(limits, pct, name, projected):
    """Explain source: the app uses the CSV spot, not a live futures feed."""
    import streamlit as st

    if limits is None:
        st.caption("Prezzo del CSV non valido: fascia grafica completa. "
                   "Il Pine usa comunque il prezzo del grafico TradingView.")
    else:
        source = "prezzo Cboe del CSV convertito sul future" if projected else "prezzo Cboe del CSV"
        st.caption(f"Vista ±{pct:g}% · {name} {limits[0]:,.2f} – {limits[1]:,.2f} "
                   f"· centro: {source}. Pine: segue il prezzo del grafico. "
                   "Calcoli e dati esportati integrali.")


# Pine: select existing coordinates only after any ETF/index transformation.
# Do not alter arrays of original Gamma or risk blocking a visible profile
# with the scale guard for an out-of-view strike.
PINE_FOCUS_FUNCTIONS = """gammaFocusContains(float y) =>
    not gammaFocusEnabled or na(close) or (math.abs(y - close) <= close * gammaFocusPct / 100.0)

gammaFocusProfile(array<float> levels, array<float> values, array<float> outLevels, array<float> outValues) =>
    int n = array.size(levels)
    if n > 0
        for i = 0 to n - 1
            float y = array.get(levels, i)
            if gammaFocusContains(y)
                array.push(outLevels, y)
                array.push(outValues, array.get(values, i))

gammaFocusTop(array<float> levels, array<float> outLevels) =>
    for y in levels
        if gammaFocusContains(y)
            array.push(outLevels, y)"""


def pine_focus_options(pct, enabled, transformed):
    """Inputs + local last-bar selections; raw export arrays stay unchanged."""
    pct = validate_focus_pct(pct)
    switch = "true" if enabled else "false"
    literal = str(pct)
    inputs = (
        f'\ngammaFocusEnabled = input.bool({switch}, "Limita fascia visiva NET GAMMA", group="Fascia grafica")'
        f'\ngammaFocusPct = input.float({literal}, "Fascia grafica ± % dal prezzo", minval=0.5, maxval=25.0, step=0.5, group="Fascia grafica")'
    )
    inputs += (
        '\n// Filtro solo visivo sul prezzo corrente del grafico; '
        'disattivare per mostrare tutti gli strike originali.'
    )
    names = ("plotMainLevels", "plotWeeklyLevels", "plotTopCalls", "plotTopPuts") if transformed else (
        "mainLevels", "weeklyLevels", "topCalls", "topPuts")
    prepare = "".join(
        f"    array<float> {name} = array.new_float()\n"
        for name in ("focusMainLevels", "focusMainValues", "focusWeeklyLevels",
                     "focusWeeklyValues", "focusTopCalls", "focusTopPuts")
    )
    prepare += (
        f"    gammaFocusProfile({names[0]}, mainValues, focusMainLevels, focusMainValues)\n"
        f"    gammaFocusProfile({names[1]}, weeklyValues, focusWeeklyLevels, focusWeeklyValues)\n"
        f"    gammaFocusTop({names[2]}, focusTopCalls)\n"
        f"    gammaFocusTop({names[3]}, focusTopPuts)\n"
    )
    return inputs, prepare, PINE_FOCUS_FUNCTIONS, names


def verify_focus_export(code):
    """Prevent presenting an old or incomplete Pine as the new export."""
    required = (FOCUS_EXPORT_MARKER, FOCUS_EXPORT_VERSION,
                "gammaFocusEnabled = input.bool(", "gammaFocusPct = input.float(",
                "gammaFocusProfile(", "renderProfile(focusMainLevels, focusMainValues,")
    if not all(token in code for token in required):
        raise ValueError("Pine FOCUS v2 non presente o incompleto: esportazione bloccata.")
