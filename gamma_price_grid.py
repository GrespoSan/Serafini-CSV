"""Fixed-spacing price grid matching the Pine overlay, not returns."""
from math import ceil, floor, isfinite

GRID_COLOR = "#d39e30"


def build_gamma_price_grid(groups, reference, shift=0.0, step=50.0):
    """Use the strongest absolute Net Gamma strike across visible profiles."""
    reference, shift, step = float(reference), float(shift), float(step)
    if not all(isfinite(x) for x in (reference, shift, step)) or step < 5:
        raise ValueError("Riferimento o passo griglia non valido.")
    rows = [(round(float(r["strike_spx"]) + shift, 8),
             round(float(r["net_gamma"]), 8))
            for group in groups.values() for r in group.get("rows", [])]
    if any(not isfinite(p) or not isfinite(g) for p, g in rows):
        raise ValueError("Dati Net Gamma non finiti.")
    nonzero = [(p, g) for p, g in rows if g != 0]
    if not nonzero:
        return []
    peak, _ = min(nonzero, key=lambda r: (-abs(r[1]), r[0]))
    # Pine math.round resolves ties upward (not Python bankers' rounding).
    zero = peak + floor((round(reference + shift, 8) - peak) / step + 0.5) * step
    first = ceil((min(p for p, _ in rows) - zero) / step - 1e-7)
    last = floor((max(p for p, _ in rows) - zero) / step + 1e-7)
    peak_index = floor((peak - zero) / step + 0.5)
    if last - first + 1 > 60:
        first = min(last - 59, max(first, peak_index - 29))
    last = min(last, first + 59)
    return [{"price": zero + k * step, "percent": k * 50}
            for k in range(first, last + 1)]


def add_gamma_price_grid(fig, levels, prices, *, show_lines=False,
                         show_labels=False, label_side="right", skip_label_range=None):
    """Draw common levels only within the chart's actual strike range."""
    if not prices:
        return
    low, high = min(prices), max(prices)
    for level in levels:
        y = level["price"]
        if not low - 1e-7 <= y <= high + 1e-7:
            continue
        if show_lines:
            fig.add_hline(y=y, line_dash="dot", line_width=1,
                          line_color=GRID_COLOR)
        if show_labels:
            if skip_label_range and skip_label_range[0] <= y <= skip_label_range[1]:
                continue
            right = label_side == "right"
            fig.add_annotation(x=1.0 if right else 0.0, xref="paper",
                               y=y, yref="y",
                               text=f'{level["percent"]:.2f}%'.replace(".", ","),
                               showarrow=False,
                               xanchor="right" if right else "left",
                               yanchor="middle",
                               font=dict(color=GRID_COLOR, size=11),
                               bgcolor="rgba(13,17,23,0.85)", borderpad=1)
