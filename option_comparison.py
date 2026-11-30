"""Independent, descriptive comparison of raw SPX option data.
No changes to canonical NET GAMMA, GEX, or Pine export.
"""
from datetime import date
from math import isfinite, fsum
from net_gamma import parse_contract

COMPARISON_MODES = (
    "Volume opzioni",
    "Open Interest",
    "Volume + Open Interest",
    "Solo Gamma unitario",
    "Effetto della ponderazione Gamma",
)


def _nonnegative(item, field):
    try:
        value = float(item[field])
    except (KeyError, ValueError, TypeError, OverflowError):
        raise ValueError(f"{field} mancante o non valido.") from None
    if not isfinite(value) or value < 0:
        raise ValueError(f"{field} non valido.")
    if field != "gamma" and not value.is_integer():
        raise ValueError(f"{field} non intero.")
    return value


def build_comparison(snapshot, group):
    """Same expiry and exactly the same displayed strikes as NET GAMMA."""
    expiry = date.fromisoformat(group["expiry"])
    canonical = {float(r["strike_spx"]): float(r["net_gamma"])
                 for r in group["rows"]}
    if not canonical or not all(isfinite(k) and isfinite(v)
                                for k, v in canonical.items()):
        raise ValueError("Profilo NET GAMMA non valido.")
    totals = {k: {"C": [], "P": []} for k in canonical}
    seen = set()
    for item in snapshot["data"]["options"]:
        code = item.get("option", "")
        parsed = parse_contract(code)
        if parsed is None or parsed[0] != expiry or parsed[2] not in totals:
            continue
        if code in seen:
            raise ValueError("Contratto opzione duplicato.")
        seen.add(code)
        oi = _nonnegative(item, "open_interest")
        volume = _nonnegative(item, "volume")
        # A missing gamma is not a measured zero. Do not silently impute it.
        gamma = _nonnegative(item, "gamma")
        totals[parsed[2]][parsed[1]].append((oi, volume, gamma))

    rows = []
    for strike, sides in sorted(totals.items()):
        if not sides["C"] and not sides["P"]:
            raise ValueError("Strike selezionato non trovato nel CSV.")
        row = {"strike_spx": strike, "net_gamma": canonical[strike]}
        for side, prefix in (("C", "call"), ("P", "put")):
            contracts = sides[side]
            row[prefix + "_oi"] = fsum(c[0] for c in contracts)
            row[prefix + "_volume"] = fsum(c[1] for c in contracts)
            row[prefix + "_combined"] = row[prefix + "_oi"] + row[prefix + "_volume"]
            # Arithmetic mean over listed contracts (roots), not OI/volume weighted.
            row[prefix + "_gamma"] = (fsum(c[2] for c in contracts) / len(contracts)
                                     if contracts else None)
            row[prefix + "_n"] = len(contracts)
        row["net_unweighted"] = row["call_combined"] - row["put_combined"]
        rows.append(row)

    base_total = fsum(abs(r["net_unweighted"]) for r in rows)
    gamma_total = fsum(abs(r["net_gamma"]) for r in rows)
    effect_available = base_total > 0 and gamma_total > 0
    for row in rows:
        row["base_share"] = (100 * abs(row["net_unweighted"]) / base_total
                             if base_total > 0 else None)
        row["gamma_share"] = (100 * abs(row["net_gamma"]) / gamma_total
                              if gamma_total > 0 else None)
        row["effect"] = (row["gamma_share"] - row["base_share"]
                         if effect_available else None)
        row["sign_flip"] = row["net_unweighted"] * row["net_gamma"] < 0

    return {"expiry": expiry.isoformat(), "rows": rows,
            "effect_available": effect_available}


def top_overlap(rows, n=5):
    """Overlap of strongest signed positive/negative strikes, no zero padding."""
    overlap = total = 0
    for sign in (1, -1):
        a = sorted((r for r in rows if sign * r["net_unweighted"] > 0),
                   key=lambda r: (-sign*r["net_unweighted"], r["strike_spx"]))[:n]
        b = sorted((r for r in rows if sign * r["net_gamma"] > 0),
                   key=lambda r: (-sign*r["net_gamma"], r["strike_spx"]))[:n]
        overlap += len({r["strike_spx"] for r in a} & {r["strike_spx"] for r in b})
        total += len(b)
    return overlap, total


def render_comparison(group, mode, name, offset, *, grid_levels=(), show_grid=False, price_layout=None):
    import streamlit as st
    import plotly.graph_objects as go
    from gamma_price_grid import add_gamma_price_grid

    shift = float(offset) if offset is not None and isfinite(float(offset)) else 0.0
    rows = group["rows"]
    y = [r["strike_spx"] + shift for r in rows]
    from gamma_chart_layout import profile_header, apply_common_price_layout
    profile_header(mode.upper() + " · " + name,
                   "**Scadenza opzioni:** " + date.fromisoformat(group["expiry"]).strftime("%d/%m/%Y"),
                   f"**{len(rows)} strike** · stessa fotografia Cboe")
    summary = None
    fig = go.Figure()
    if mode == "Effetto della ponderazione Gamma":
        if not group["effect_available"]:
            st.info("Confronto non definito: uno dei due profili netti è interamente nullo.")
            return
        x = [r["effect"] for r in rows]
        custom = [[r["net_unweighted"], r["net_gamma"], r["base_share"],
                   r["gamma_share"], "Sì" if r["sign_flip"] else "No"] for r in rows]
        fig.add_bar(x=x, y=y, orientation="h", name="Effetto Gamma",
                    marker_color=["#2dbb72" if v >= 0 else "#e45757" for v in x],
                    customdata=custom,
                    hovertemplate=("Strike %{y:,.2f}<br>Variazione peso: %{x:+.3f} p.p."
                                   "<br>Saldo VOL+OI: %{customdata[0]:,.0f}"
                                   "<br>NET GAMMA: %{customdata[1]:,.4f}"
                                   "<br>Peso senza Gamma: %{customdata[2]:.3f}%"
                                   "<br>Peso con Gamma: %{customdata[3]:.3f}%"
                                   "<br>Inversione segno: %{customdata[4]}<extra></extra>"))
        peak = max(0.01, *(abs(v) for v in x))
        xlabel = "Variazione peso relativo (punti percentuali)"
        chart_title = "MENO PESO ← / PIÙ PESO →"
        overlap, count = top_overlap(rows)
        summary = (f"Picchi NET GAMMA ritrovati senza Gamma: {overlap}/{count}"
                   + f" · inversioni di segno: {sum(r['sign_flip'] for r in rows)}.")
        description = ("Peso = valore assoluto del saldo per strike diviso per la somma "
                       "dei valori assoluti su tutti gli strike visualizzati. "
                       "Verde: lo strike guadagna peso con il Gamma; rosso: lo perde. "
                       "Non è una direzione long/short. Il confronto dipende dalla fascia "
                       "visualizzata e non dimostra efficacia sul prezzo.")
    else:
        suffix, xlabel, numberformat, description = {
            "Open Interest": ("oi", "Contratti aperti", ",.0f",
                              "OI lordo Call/Put: posizioni aperte, non direzione dei dealer."),
            "Volume + Open Interest": ("combined", "OI + volume (somma convenzionale)", ",.0f",
                                       "Somma usata da Serafini prima della ponderazione. "
                                       "Non è il numero effettivo di posizioni aperte: stock e flusso sono distinti."),
            "Solo Gamma unitario": ("gamma", "Gamma unitario", ".6f",
                                   "Gamma originale Cboe per singola opzione; media aritmetica "
                                   "non ponderata se ci sono più contratti/root per lato e strike. "
                                   "Call e Put sono mostrati sui due lati solo per distinguerli. "
                                   "Un lato assente non viene disegnato."),
        }[mode]
        peak = 0.0
        chart_title = "PUT ← / CALL →"
        for prefix, sign, color, label in (("call", 1, "#568aff", "Call"),
                                           ("put", -1, "#e45757", "Put")):
            values = [r[prefix + "_" + suffix] for r in rows]
            peak = max(peak, *(v for v in values if v is not None), 0.0)
            custom = [[v, r[prefix + "_n"]] for v, r in zip(values, rows)]
            fig.add_bar(x=[None if v is None else sign*v for v in values],
                        y=y, orientation="h", name=label, marker_color=color,
                        customdata=custom,
                        hovertemplate=("Strike %{y:,.2f}<br>" + label + ": %{customdata[0]:"
                                       + numberformat + "}<br>Contratti/root quotati: %{customdata[1]}<extra></extra>"))
        if peak == 0:
            peak = 1e-6 if suffix == "gamma" else 1.0
    ticks = y[::max(1, (len(y)+44)//45)]
    fig.update_layout(template="plotly_dark", barmode="relative",
                      height=max(520, min(1250, len(y)*12)),
                      margin=dict(l=15, r=20, t=40, b=30),
                      title=chart_title,
                      xaxis=dict(title=xlabel, range=[-1.08*peak, 1.08*peak]),
                      yaxis=dict(title="Strike ES" if offset is not None else "Strike SPX",
                                 tickmode="array", tickvals=ticks, type="linear"),
                      legend=dict(orientation="h"))
    fig.add_vline(x=0, line_width=1, line_color="#b7bec8")
    add_gamma_price_grid(fig, grid_levels, y, show_lines=show_grid)
    apply_common_price_layout(fig, price_layout)
    st.plotly_chart(fig, width="stretch", key="spx_option_comparison_" + mode)
    if summary:
        st.caption(summary)
    else:
        st.caption("Call blu · Put rosse")
    st.caption(description)
