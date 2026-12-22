"""Shared presentation geometry for the SPX NET GAMMA comparison charts."""
from html import escape
from math import ceil, isfinite


def profile_header(title, expiry_text, detail, highlight=""):
    """Same three single-line rows and spacing in every column."""
    import streamlit as st
    heading = escape(str(title))
    if highlight:
        heading += ' <span style="color:#55d5f6">' + escape(str(highlight)) + '</span>'
    st.markdown(
        '<div style="font-size:1.3rem;line-height:1.32;font-weight:700;'
        'margin:0 0 0.4rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" '
        'title="' + escape(str(title) + " " + str(highlight), quote=True) + '">'
        + heading + '</div>', unsafe_allow_html=True)
    st.caption(expiry_text)
    st.caption(detail)


def common_price_layout(groups, offset=None, reference=None, quote=None, *,
                        core_groups=None, show_full=False):
    shift = float(offset) if offset is not None and isfinite(float(offset)) else 0.0
    strikes = sorted({float(r["strike_spx"]) + shift
                      for group in groups.values() for r in group.get("rows", [])})
    if not strikes:
        return None
    anchors = []
    if offset is not None:
        if reference is not None and isfinite(float(reference)):
            anchors.append(float(reference) + shift)
        if isinstance(quote, dict):
            try:
                price, age = float(quote["price"]), float(quote["age_minutes"])
                if (quote.get("source") in ("YAHOO_FINANCE_CHART", "MASSIVE_FUTURES_5MIN")
                        and quote.get("observed_rome") and quote.get("symbol")
                        and isfinite(price) and price > 0 and isfinite(age) and 0 <= age <= 90):
                    anchors.append(price)
            except (KeyError, ValueError, TypeError, OverflowError):
                pass
    def padded_range(values):
        low, high = min(values), max(values)
        pad = max(2.0, (high-low)*.025)
        return [low-pad, high+pad]

    full_range = padded_range(strikes + anchors)
    count = max(len(g.get("rows", [])) for g in groups.values())
    full_height = max(520, min(1250, count * 12))
    full_ticks = strikes[::max(1, ceil(len(strikes) / 45))]
    visible = full_range
    if not show_full and core_groups:
        core = sorted({float(r["strike_spx"]) + shift
                       for group in core_groups.values()
                       for r in group.get("rows", [])})
        if core:
            clipped = padded_range(core + anchors)
            visible = [max(full_range[0], clipped[0]), min(full_range[1], clipped[1])]
    # Preserve the old pixels-per-price-point ratio: crop the viewport
    # instead of compressing the entire extended profile.
    plot_margins = 118  # top 48 + bottom 70, same for all three charts
    ratio = (visible[1] - visible[0]) / (full_range[1] - full_range[0])
    height = round(plot_margins + (full_height - plot_margins) * ratio)
    ticks = [v for v in full_ticks if visible[0] <= v <= visible[1]]
    return dict(height=height, range=visible, ticks=ticks)



def apply_common_price_layout(fig, layout):
    if layout is None:
        return
    # Same fixed plot area on all 2/3 columns: reserve room for full ES ticks,
    # axis titles and x-axis tick labels. A 15 px left margin clipped the prices.
    fig.update_layout(height=layout["height"],
                      autosize=True,
                      margin=dict(l=88, r=32, t=48, b=70, autoexpand=False),
                      title_font_size=13, showlegend=False)
    fig.update_yaxes(range=layout["range"], tickmode="array", tickvals=layout["ticks"],
                     ticktext=[f"{v:g}" for v in layout["ticks"]],
                     tickfont=dict(size=11), title_font=dict(size=11),
                     title_standoff=8, automargin=False)
    fig.update_xaxes(tickfont=dict(size=11), title_font=dict(size=11),
                     title_standoff=10, automargin=False)
