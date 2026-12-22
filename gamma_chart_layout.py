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


def common_price_layout(groups, offset=None, reference=None, quote=None):
    shift = float(offset) if offset is not None and isfinite(float(offset)) else 0.0
    strikes = sorted({float(r["strike_spx"]) + shift
                      for group in groups.values() for r in group.get("rows", [])})
    if not strikes:
        return None
    bounds = list(strikes)
    if offset is not None:
        if reference is not None and isfinite(float(reference)):
            bounds.append(float(reference) + shift)
        if isinstance(quote, dict):
            try:
                price, age = float(quote["price"]), float(quote["age_minutes"])
                if (quote.get("source") in ("YAHOO_FINANCE_CHART", "MASSIVE_FUTURES_5MIN")
                        and quote.get("observed_rome") and quote.get("symbol")
                        and isfinite(price) and price > 0 and isfinite(age) and 0 <= age <= 90):
                    bounds.append(price)
            except (KeyError, ValueError, TypeError, OverflowError):
                pass
    low, high = min(bounds), max(bounds)
    pad = max(2.0, (high-low)*.025)
    # Compact dashboard: preserve every plotted strike and the shared
    # vertical bounds; reduce only height and label density.
    count = max(len(g.get("rows", [])) for g in groups.values())
    height = max(440, min(620, count * 5))
    tick_limit = max(12, min(24, (height - 118) // 22))
    ticks = strikes[::max(1, ceil(len(strikes) / tick_limit))]
    return dict(height=height, range=[low-pad, high+pad], ticks=ticks)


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
