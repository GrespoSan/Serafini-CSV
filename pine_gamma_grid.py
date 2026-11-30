"""Optional equidistant price grid for the SPX/ES CSV Pine export.

No net gamma values or GEX levels are modified. 50% is a conventional
grid interval, not a percentage return, probability or gamma magnitude.
"""
from math import isfinite


_INPUTS = '''
// NET GAMMA GRID: fixed price spacing, anchored to a real visible peak.
ngGridShow = input.bool(false, "Mostra griglia % Net Gamma", group="Griglia % Net Gamma")
ngGridShowLabels = input.bool(false, "Mostra scritte percentuali", group="Griglia % Net Gamma")
ngGridStep = input.float(50.0, "Punti ES per 50%", minval=5.0, step=5.0, group="Griglia % Net Gamma", tooltip="50% = un intervallo fisso in punti ES, non una variazione percentuale del prezzo.")
ngGridColor = input.color(color.rgb(211, 158, 48), "Colore griglia", group="Griglia % Net Gamma")
'''

_FUNCTIONS = '''
var array<line> ngGridLines = array.new_line()
var array<label> ngGridLabels = array.new_label()

ngGridPeak(array<float> prices, array<float> values, float coreLo, float coreHi) =>
    float bestPrice = na
    float bestStrength = 0.0
    int n = array.size(prices)
    if n > 0
        for j = 0 to n - 1
            float p = array.get(prices, j)
            float g = math.abs(array.get(values, j))
            if (showExtension or (p >= coreLo and p <= coreHi)) and g > 0.0
                if na(bestPrice) or g > bestStrength or (g == bestStrength and p < bestPrice)
                    bestPrice := p
                    bestStrength := g
    [bestPrice, bestStrength]

ngGridDraw(float peak, float bottom, float top, int labelX) =>
    if not na(peak) and not na(bottom) and not na(top) and not na(labelX) and top >= bottom
        // The nearest grid line to the previous SPX close projected onto ES
        // is the conventional 0%. The strongest real gamma strike is on-grid.
        float zero = peak + math.round((ngGridReference - peak) / ngGridStep) * ngGridStep
        int firstIndex = int(math.ceil((bottom - zero) / ngGridStep - 0.0000001))
        int lastIndex = int(math.floor((top - zero) / ngGridStep + 0.0000001))
        if lastIndex >= firstIndex
            // Reserve object budget: at most 60 grid lines, even on extreme ranges.
            int peakIndex = int(math.round((peak - zero) / ngGridStep))
            int startIndex = firstIndex
            if lastIndex - firstIndex + 1 > 60
                startIndex := math.min(lastIndex - 59, math.max(firstIndex, peakIndex - 29))
            int endIndex = math.min(lastIndex, startIndex + 59)
            for k = startIndex to endIndex
                float y = zero + k * ngGridStep
                if ngGridShow
                    line gl = line.new(bar_index, y, bar_index + 1, y, xloc=xloc.bar_index, extend=extend.both, color=ngGridColor, style=line.style_dotted, width=1)
                    array.push(ngGridLines, gl)
                if ngGridShowLabels
                    string pct = str.replace_all(str.tostring(float(k * 50), "0.00"), ".", ",") + "%"
                    string detail = "Griglia convenzionale in punti ES; non un rendimento. Picco: " + str.tostring(peak, format.mintick) + " | Zero: " + str.tostring(zero, format.mintick)
                    label lb = label.new(labelX, y, pct, xloc=xloc.bar_index, yloc=yloc.price, style=label.style_label_center, color=color.new(color.black, 100), textcolor=ngGridColor, size=labelTextSize, tooltip=detail)
                    array.push(ngGridLabels, lb)

if barstate.islast
    for gl in ngGridLines
        line.delete(gl)
    array.clear(ngGridLines)
    for lb in ngGridLabels
        label.delete(lb)
    array.clear(ngGridLabels)
    if (ngGridShow or ngGridShowLabels) and validTicker
        float gridPeak = na
        float gridStrength = 0.0
        float gridBottom = na
        float gridTop = na
'''

_WEEKLY = '''
        if showCurrentWeekly and array.size(weeklyLevels) > 0
            [wp, wg] = ngGridPeak(weeklyLevels, weeklyValues, weeklyCoreLow, weeklyCoreHigh)
            if not na(wp)
                gridPeak := wp
                gridStrength := wg
            gridBottom := showExtension ? array.min(weeklyLevels) : weeklyCoreLow
            gridTop := showExtension ? array.max(weeklyLevels) : weeklyCoreHigh
'''

_DAILY = '''
        if showCurrentOdte and array.size(odteLevels) > 0
            [dp, dg] = ngGridPeak(odteLevels, odteValues, odteCoreLow, odteCoreHigh)
            if not na(dp)
                if na(gridPeak) or dg > gridStrength or (dg == gridStrength and dp < gridPeak)
                    gridPeak := dp
                    gridStrength := dg
            float dLow = showExtension ? array.min(odteLevels) : odteCoreLow
            float dHigh = showExtension ? array.max(odteLevels) : odteCoreHigh
            gridBottom := na(gridBottom) ? dLow : math.min(gridBottom, dLow)
            gridTop := na(gridTop) ? dHigh : math.max(gridTop, dHigh)
'''

_DRAW_BOTH = '''
        // Midpoint between the two profile baselines; single-profile fallbacks.
        int gridLabelX = na
        if showCurrentOdte and showCurrentWeekly
            gridLabelX := bar_index + offsetOdte + int(math.round(offsetWeekly / 2.0))
        else if showCurrentWeekly
            gridLabelX := bar_index + offsetOdte + offsetWeekly - 12
        else if showCurrentOdte
            gridLabelX := bar_index + offsetOdte + 12
        if not na(gridLabelX)
            ngGridDraw(gridPeak, gridBottom, gridTop, math.min(gridLabelX, bar_index + 480))
'''

_DRAW_WEEKLY_ONLY = '''
        if showCurrentWeekly
            ngGridDraw(gridPeak, gridBottom, gridTop, bar_index + offsetWeekly - 12)
'''


def append_gamma_grid(code: str, reference_es: float, *, weekly_only: bool = False, step: float = 50.0) -> str:
    """Append one independent overlay, with a fixed reference from the export."""
    reference = float(reference_es)
    if not isfinite(reference) or reference <= 0:
        raise ValueError("Riferimento ES per griglia non valido.")
    if "ngGridShow = " in code:
        raise ValueError("Griglia Net Gamma gia presente.")
    if code.count("max_labels_count=20") != 1:
        raise ValueError("Intestazione Pine SPX non riconosciuta.")
    # 60 grid labels + existing profile labels and GEX labels. Existing
    # 500 line budget: 400 profile bars + 2 baselines + 6 top projections
    # + 6 GEX + 60 grid lines = at most 474.
    code = code.replace("max_labels_count=20", "max_labels_count=90", 1)
    step = float(step)
    if not isfinite(step) or step < 5:
        raise ValueError("Passo griglia non valido.")
    inputs = _INPUTS.replace("ngGridStep = input.float(50.0,", f"ngGridStep = input.float({step:.8f},")
    if step == 50.0:
        inputs = _INPUTS
    return (code.rstrip() + "\n" + inputs
            + f"\nfloat ngGridReference = {reference:.8f}\n"
            + _FUNCTIONS + _WEEKLY + ("" if weekly_only else _DAILY)
            + (_DRAW_WEEKLY_ONLY if weekly_only else _DRAW_BOTH))
