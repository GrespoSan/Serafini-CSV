"""Raw option volume by strike, independent of Serafini Gamma and GEX."""
from datetime import date
from math import isfinite

from net_gamma import parse_contract
from pine_export import _pine_array


def build_volume_profiles(snapshot, visual_profiles):
    """Use the exact selected strike universe per expiry; sum raw contract counts."""
    result = {}
    for name in ("0DTE", "Weekly"):
        group = visual_profiles.get(name) or {}
        strikes = sorted({float(r["strike_spx"]) for r in group.get("rows", [])})
        if not strikes:
            continue
        expiry = date.fromisoformat(group["expiry"])
        totals = {k: [0.0, 0.0] for k in strikes}
        seen = set()
        for item in snapshot["data"]["options"]:
            code = item.get("option", "")
            parsed = parse_contract(code)
            if parsed is None or parsed[0] != expiry or parsed[2] not in totals:
                continue
            if code in seen:
                raise ValueError("Contratto opzione duplicato.")
            seen.add(code)
            value = float(item["volume"])
            if not isfinite(value) or value < 0 or not value.is_integer():
                raise ValueError("Volume opzioni non valido.")
            totals[parsed[2]][0 if parsed[1] == "C" else 1] += value
        rows = [{"strike_spx": k, "call_volume": totals[k][0],
                 "put_volume": totals[k][1]} for k in strikes]
        result[name] = {"expiry": expiry.isoformat(), "rows": rows}
    return result


def render_volume_profile(group, name, offset, *, grid_levels=(), show_grid=False, price_layout=None):
    import streamlit as st
    import plotly.graph_objects as go
    shift = float(offset) if offset is not None and isfinite(float(offset)) else 0.0
    rows = group["rows"]
    y = [r["strike_spx"] + shift for r in rows]
    calls = [r["call_volume"] for r in rows]
    puts = [r["put_volume"] for r in rows]
    peak = max(1.0, *calls, *puts)
    from gamma_chart_layout import profile_header, apply_common_price_layout
    profile_header("VOLUMI OPZIONI · " + name,
                   "**Scadenza opzioni:** " + date.fromisoformat(group["expiry"]).strftime("%d/%m/%Y"),
                   f"**{len(rows)} strike** · stessa fotografia Cboe")
    fig = go.Figure()
    for values, sign, color, title in ((calls, 1, "#568aff", "Call"),
                                        (puts, -1, "#e45757", "Put")):
        fig.add_bar(x=[sign*v for v in values], y=y, orientation="h",
                    name=title, marker_color=color, customdata=values,
                    hovertemplate="Strike %{y:,.2f}<br>" + title +
                                  ": %{customdata:,.0f} contratti<extra></extra>")
    ticks = y[::max(1, (len(y)+44)//45)]
    fig.update_layout(template="plotly_dark", barmode="relative",
                      height=max(520, min(1250, len(y)*12)),
                      margin=dict(l=15, r=20, t=40, b=30),
                      title="PUT ← / CALL →",
                      xaxis=dict(title="Contratti · scala autonoma",
                                 range=[-1.08*peak, 1.08*peak]),
                      yaxis=dict(title="Strike ES" if offset is not None else "Strike SPX",
                                 tickmode="array", tickvals=ticks, type="linear"),
                      legend=dict(orientation="h"))
    fig.add_vline(x=0, line_width=1, line_color="#b7bec8")
    from gamma_price_grid import add_gamma_price_grid
    add_gamma_price_grid(fig, grid_levels, y, show_lines=show_grid)
    apply_common_price_layout(fig, price_layout)
    st.plotly_chart(fig, width="stretch", key="spx_raw_volume_profile")
    st.caption("Call blu · Put rosse")
    st.caption("Volume lordo Call/Put, non flusso netto di acquisti/vendite. "
               "Nessuna ponderazione Gamma o Open Interest.")


_PINE = '''
// OPTIONAL RAW OPTION VOLUME · same CSV, same strikes, separate contract scale.
// Put left and Call right is a display convention, not direction of order flow.
volProfileShow = input.bool(false, "Mostra profilo volumi opzioni", group="Volumi opzioni")
volProfileGap = input.int(60, "Distanza volumi dalle Weekly", minval=20, maxval=200, group="Volumi opzioni")
volProfileWidth = input.int(25, "Larghezza massima per lato (barre)", minval=5, maxval=100, group="Volumi opzioni")
volCallColor = input.color(color.rgb(86, 138, 255), "Volume Call", group="Volumi opzioni")
volPutColor = input.color(color.rgb(228, 87, 87), "Volume Put", group="Volumi opzioni")
var array<box> volProfileBoxes = array.new_box()
var array<label> volProfileLabels = array.new_label()

volDraw(array<float> prices, array<float> calls, array<float> puts, int center, float coreLo, float coreHi, string expiryTitle) =>
    int n = array.size(prices)
    if n > 0
        float maximum = 0.0
        float bottom = na
        float top = na
        float strikeStep = na
        for j = 0 to n - 1
            float p = array.get(prices, j)
            if showExtension or (p >= coreLo and p <= coreHi)
                maximum := math.max(maximum, math.max(array.get(calls, j), array.get(puts, j)))
                bottom := na(bottom) ? p : math.min(bottom, p)
                top := na(top) ? p : math.max(top, p)
            if j > 0
                float gap = p - array.get(prices, j - 1)
                if gap > 0
                    strikeStep := na(strikeStep) ? gap : math.min(strikeStep, gap)
        if not na(top)
            float halfHeight = na(strikeStep) ? syminfo.mintick : strikeStep * 0.28
            if maximum > 0
                for j = 0 to n - 1
                    float p = array.get(prices, j)
                    if showExtension or (p >= coreLo and p <= coreHi)
                        float c = array.get(calls, j)
                        float v = array.get(puts, j)
                        if c > 0
                            int w = math.max(1, int(math.round(c / maximum * volProfileWidth)))
                            box cb = box.new(center, p + halfHeight, center + w, p - halfHeight, xloc=xloc.bar_index, border_color=na, bgcolor=volCallColor)
                            array.push(volProfileBoxes, cb)
                        if v > 0
                            int w = math.max(1, int(math.round(v / maximum * volProfileWidth)))
                            box pb = box.new(center - w, p + halfHeight, center, p - halfHeight, xloc=xloc.bar_index, border_color=na, bgcolor=volPutColor)
                            array.push(volProfileBoxes, pb)
            if showTitles
                string heading = "VOLUMI " + expiryTitle + " | max " + str.tostring(maximum, "#") + " contr."
                label h = label.new(center, top + math.max(5.0, (top - bottom) / 20.0), heading, xloc=xloc.bar_index, yloc=yloc.price, style=label.style_label_down, color=color.new(color.black, 50), textcolor=color.white, size=labelTextSize)
                array.push(volProfileLabels, h)

if barstate.islast
    for b in volProfileBoxes
        box.delete(b)
    array.clear(volProfileBoxes)
    for l in volProfileLabels
        label.delete(l)
    array.clear(volProfileLabels)
    if volProfileShow and validTicker
'''

def append_volume_pine(code, groups, offset, *, weekly_only=False):
    """Use boxes, not Gamma line objects: max 2*200 independent boxes."""
    if "volProfileShow = " in code or "max_lines_count=500" not in code:
        raise ValueError("Intestazione Pine volumi non riconosciuta.")
    modes = [name for name in ("0DTE", "Weekly")
             if name in groups and (not weekly_only or name == "Weekly")]
    if not modes:
        return code
    offset = float(offset)
    if not isfinite(offset):
        raise ValueError("Differenziale non valido.")
    arrays = []
    for name in modes:
        rows = groups[name]["rows"]
        if not 1 <= len(rows) <= 200:
            raise ValueError("Profilo volumi: massimo 200 strike reali.")
        prefix = "volDaily" if name == "0DTE" else "volWeekly"
        arrays.extend([
            f"var array<float> {prefix}Price = {_pine_array(rows, 'strike_spx', offset)}",
            f"var array<float> {prefix}Call = {_pine_array(rows, 'call_volume')}",
            f"var array<float> {prefix}Put = {_pine_array(rows, 'put_volume')}",
        ])
    choices = ", ".join(f'"{m}"' for m in modes)
    inputs = f'\nvolProfileExpiry = input.string("{modes[0]}", "Scadenza volumi", options=[{choices}], group="Volumi opzioni")\n'
    center = "offsetWeekly + volProfileGap" if weekly_only else "offsetOdte + offsetWeekly + volProfileGap"
    draw = f"""        int volCenterOffset = {center}
        int volCenter = bar_index + volCenterOffset
        if volCenterOffset + volProfileWidth > 480
            label warning = label.new(bar_index + 10, close, "Volumi: riduci distanza o larghezza per il limite TradingView.", xloc=xloc.bar_index, style=label.style_label_left, color=color.orange, textcolor=color.black, size=labelTextSize)
            array.push(volProfileLabels, warning)
        else
"""
    for i, name in enumerate(modes):
        prefix = "volDaily" if name == "0DTE" else "volWeekly"
        core = "odte" if name == "0DTE" else "weekly"
        branch = "if" if i == 0 else "else if"
        expiry = date.fromisoformat(groups[name]["expiry"]).strftime("%d/%m/%Y")
        draw += f'            {branch} volProfileExpiry == "{name}"\n'
        draw += f'                volDraw({prefix}Price, {prefix}Call, {prefix}Put, volCenter, {core}CoreLow, {core}CoreHigh, "{name} {expiry}")\n'
    code = code.replace("max_lines_count=500", "max_lines_count=500, max_boxes_count=400", 1)
    return code.rstrip() + "\n" + inputs + "\n".join(arrays) + "\n" + _PINE + draw
