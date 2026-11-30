"""Pannello GEX diagnostico indipendente, fonte solo CSV caricato."""
from __future__ import annotations
import hashlib
import math
from html import escape

import plotly.graph_objects as go
import streamlit as st
from csv_gex_engine import MODEL_LABEL
from csv_gex_price_display import gex_display_price, gex_price_label
from csv_gex_quote_cache import _cached_es_quote
from csv_gex_curve import curve_extrema, quote_inside_curve
from csv_gex_source_display import describe_gex_sources
# Compatibilità con eventuali import precedenti: cache e configurazione dati
# vivono in un modulo autonomo, senza dipendere dalla presentazione Streamlit.
from csv_gex_services import (
    _cached_gex, _cached_occ, OI_LABELS, DEFAULT_OI_LABEL,
)


def _number(value):
    return f"{value:,.2f}" if value is not None else "N/D"


def _gex_metric(column, label, value, *, negative=False, key=""):
    """Colora solo il VALORE negativo; label e stile Streamlit restano intatti."""
    if negative:
        with column:
            with st.container(key=f"csv_gex_negative_{key}"):
                st.metric(label, value)
    else:
        column.metric(label, value)




def _gex_summary_card_html(name: str, report: dict | None, symbol: str,
                           es_spx_basis=None) -> str:
    """Due schede indipendenti 0DTE/Weekly, solo presentazione.

    Nessun ricalcolo: usa esclusivamente il report già validato per la
    sua scadenza. I livelli SPX->ES sono proiettati come prima solo se
    esiste il basis. Quando la qualità è insufficiente tutti i valori
    sono N/D, senza ripiegare sulla scadenza opposta.
    """
    if name not in ("0DTE", "Weekly"):
        raise ValueError("Scadenza GEX non riconosciuta")
    report = report or {}
    valid = report.get("status") == "DIAGNOSTICO"
    basis_ok = (symbol != "SPX" or (
        es_spx_basis is not None and math.isfinite(float(es_spx_basis))
    ))
    price_unit = gex_price_label(symbol)
    title = "0DTE · DAILY" if name == "0DTE" else "WEEKLY"
    expiry = str(report.get("expiry") or "N/D")
    contracts = report.get("contracts")
    usable = report.get("valid")
    subtitle = (
        f"Scadenza {expiry} · Contratti {contracts if contracts is not None else 'N/D'}"
        f" · Validi GEX {usable if usable is not None else 'N/D'}"
    )

    def price_value(field):
        if not valid or not basis_ok:
            return "N/D", "na"
        price = gex_display_price(report.get(field), symbol, es_spx_basis)
        if price is None:
            return "N/D", "na"
        return _number(price), "negative" if price < 0 else "normal"

    def gex_value(field):
        if not valid:
            return "N/D", "na"
        amount = report.get(field)
        if amount is None or not math.isfinite(float(amount)):
            return "N/D", "na"
        return f"{float(amount) / 1e9:+.3f}", (
            "negative" if amount < 0 else "normal"
        )

    regime = str(report.get("regime") or "").upper() if valid else ""
    regime_text = regime or "N/D"
    regime_style = ("positive" if regime == "POSITIVE" else
                    "negative" if regime == "NEGATIVE" else
                    "na" if regime_text == "N/D" else "normal")
    price_fields = [
        (f"Call Wall {price_unit}", price_value("call_wall")),
        (f"Put Wall {price_unit}", price_value("put_wall")),
        (f"Gamma Flip {price_unit}", price_value("flip")),
        ("Regime GEX modellato", (regime_text, regime_style)),
    ]
    exposure_fields = [
        ("NET GEX · mld USD / 1%", gex_value("net_gex")),
        ("CALL GEX · mld USD / 1%", gex_value("call_gex")),
        ("PUT GEX · mld USD / 1%", gex_value("put_gex")),
    ]

    def cells(items):
        return "".join(
            '<div class="csv-gex-cell"><div class="csv-gex-cell-label">'
            + escape(label) + '</div><div class="csv-gex-value '
            + value_type + '">' + escape(value) + '</div></div>'
            for label, (value, value_type) in items
        )

    status = ("GEX DIAGNOSTICO · NON CERTIFICATO" if valid else
              "GEX NON CALCOLABILE · N/D")
    detail = ""
    if not valid:
        detail = str(report.get("reason") or
                     "Scadenza priva di dati validi: nessun livello stimato.")
    elif not basis_ok:
        detail = "Basis ES−SPX N/D: livelli di prezzo ES non rappresentabili."

    # CSS volutamente locale alle due cards, non altera i metric
    # del NET GAMMA o gli stili globali dell'app.
    return (
        '<style>'
        '.csv-gex-card{background:#090b0f;color:#e8ebf0;border:1px solid #32363e;'
        'border-radius:13px;padding:16px 18px 15px;min-height:242px;}'
        '.csv-gex-card-head{display:flex;flex-wrap:wrap;gap:8px 12px;'
        'align-items:center;justify-content:space-between;margin-bottom:5px;}'
        '.csv-gex-card-name{font-size:1.04rem;font-weight:800;color:#55d5f6;}'
        '.csv-gex-card-status{font-size:.73rem;color:#9ca3af;letter-spacing:.02em;}'
        '.csv-gex-card-subtitle{font-size:.79rem;color:#aeb6c3;margin-bottom:14px;}'
        '.csv-gex-card-grid4{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));'
        'gap:8px 10px;}'
        '.csv-gex-card-grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));'
        'gap:8px 10px;border-top:1px solid #2a2d34;padding-top:12px;margin-top:13px;}'
        '.csv-gex-cell{min-width:0;}'
        '.csv-gex-cell-label{font-size:.72rem;color:#aeb6c3;line-height:1.4;'
        'min-height:29px;margin-bottom:5px;}'
        '.csv-gex-value{font-size:clamp(1.01rem,1.5vw,1.44rem);'
        'font-weight:600;white-space:nowrap;overflow-wrap:anywhere;}'
        '.csv-gex-value.positive{color:#18d46d;}'
        '.csv-gex-value.negative{color:#ff5967;}'
        '.csv-gex-value.na{color:#929baa;}'
        '.csv-gex-card-reason{font-size:.78rem;color:#c4a977;'
        'line-height:1.5;margin-top:12px;}'
        '@media(max-width:1400px){.csv-gex-card-grid4{grid-template-columns:'
        'repeat(2,minmax(0,1fr));}.csv-gex-card-grid3{grid-template-columns:'
        'repeat(2,minmax(0,1fr));}.csv-gex-card{min-height:0;}'
        '.csv-gex-value{font-size:1.22rem;}}'
        '@media(max-width:650px){.csv-gex-card-grid3{grid-template-columns:'
        'repeat(2,minmax(0,1fr));}}'
        '</style>'
        '<section class="csv-gex-card" aria-label="' + escape(title) + '">'
        '<div class="csv-gex-card-head"><span class="csv-gex-card-name">'
        + escape(title) + '</span><span class="csv-gex-card-status">'
        + escape(status) + '</span></div>'
        '<div class="csv-gex-card-subtitle">' + escape(subtitle) + '</div>'
        '<div class="csv-gex-card-grid4">' + cells(price_fields) + '</div>'
        '<div class="csv-gex-card-grid3">' + cells(exposure_fields) + '</div>'
        + ('<div class="csv-gex-card-reason">' + escape(detail) + '</div>'
           if detail else '')
        + '</section>'
    )


@st.fragment(run_every=60)
def _live_es_curve(report, spot, *, symbol, es_spx_basis, selected):
    # Live quote has its own acquisition clock, independent of CSV snapshot.
    quote=_cached_es_quote() if symbol=="SPX" else None
    if symbol=="SPX":
        if quote and quote.get("price") is not None:
            k=quote["symbol"]
            is_massive=quote.get("source")=="MASSIVE_FUTURES_5MIN"
            provider=("Massive Futures · ultima barra 5m chiusa"
                      if is_massive else "Yahoo Finance · quotazione ritardata")
            label=("contratto trimestrale" if quote["contract_kind"]=="EXPLICIT"
                   else "futures continuo Yahoo: possibile differenza di contratto")
            st.caption(
                f"**ES · {quote['price']:,.2f}** · {provider} · {k} ({label}) · "
                f"**{quote['observed_rome']} Roma** · "
                f"età osservazione **{quote['age_minutes']:.1f} minuti**. "
                "Riferimento indicativo, non prezzo in tempo reale. "
                "La curva rimane riferita al CSV, non viene ricalcolata."
            )
        else:
            st.caption(
                "**Prezzo ES: N/D** — né Yahoo né Massive hanno fornito "
                "un'osservazione verificabile entro 90 minuti. "
                "Non significa che il future non sia quotato. "
                "Nessun prezzo ricostruito dal differenziale ES−SPX."
            )
            if quote and quote.get("error"):
                with st.expander("Diagnostica fonti prezzo ES", expanded=False):
                    st.caption(str(quote["error"]))
    if symbol=="SPX" and quote and quote.get("price") is not None and not quote_inside_curve(
            report,quote,symbol=symbol,es_spx_basis=es_spx_basis):
        st.caption("La quotazione ES è fuori dal range ±10% della fotografia CSV: "
                   "prezzo mostrato sopra ma pallino escluso per non alterare la scala.")
    st.plotly_chart(
        _curve_chart(report, spot, symbol=symbol,
                     es_spx_basis=es_spx_basis, es_quote=quote),
        use_container_width=True,key=f"csv_gex_curve_{selected}",
    )


def _curve_chart(report, spot, *, symbol, es_spx_basis=None, es_quote=None):
    """Curva teorica invariata; legenda reale e nessuna etichetta sovrapposta."""
    grid = report["curve"]
    xs = [gex_display_price(row["spot"], symbol, es_spx_basis) for row in grid]
    ys = [row["net_gex"] / 1e9 for row in grid]
    low, high = min(ys + [0]), max(ys + [0])
    padding = max((high - low) * .08, .05)
    ymin, ymax = low - padding, high + padding
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=xs, y=ys, mode="lines",
        line=dict(color="#43d6ee", width=3),
        name="Curva NET GEX",
        hovertemplate="Scenario %{x:,.2f}<br>NET GEX %{y:+.3f} mld/1%<extra></extra>",
    ))
    fig.add_hline(y=0, line_color="#777d8c", line_width=1)

    def vertical(price, name, color, dash="dash", width=1.5):
        if price is None:
            return
        # Tracce vere anziché annotazioni in alto: si identificano dalla
        # legenda e non si accavallano vicino a spot/wall/flip.
        fig.add_trace(go.Scatter(
            x=[price, price], y=[ymin, ymax],
            mode="lines", name=name,
            line=dict(color=color, width=width, dash=dash),
            hovertemplate=name + " %{x:,.2f}<extra></extra>",
        ))

    def point_on_curve(price):
        """Interpolazione LINEARE soltanto tra i 201 punti già calcolati.

        Serve esclusivamente alla posizione verticale del marker:
        non modifica curve, spot, Gamma, regime o livelli GEX.
        Mai estrapolare un valore fuori dai prezzi della fotografia.
        """
        if price is None or len(xs) < 2:
            return None
        for i in range(1, len(xs)):
            x0, x1 = xs[i - 1], xs[i]
            if x0 <= price <= x1 and x1 > x0:
                weight = (price - x0) / (x1 - x0)
                return ys[i - 1] + weight * (ys[i] - ys[i - 1])
        return None

    def marker_on_curve(price, name, color, edge, size):
        ordinate = point_on_curve(price)
        if ordinate is None:
            return
        fig.add_trace(go.Scatter(
            x=[price], y=[ordinate], mode="markers", name=name,
            marker=dict(size=size, color=color,
                        line=dict(width=1.6, color=edge)),
            hovertemplate=(
                f"{name}<br>Prezzo %{{x:,.2f}}<br>"
                "NET GEX teorico %{y:+.3f} mld/1%<extra></extra>"
            ),
        ))

    display_symbol = gex_price_label(symbol)
    marker_on_curve(
        gex_display_price(spot, symbol, es_spx_basis),
        "Prezzo CSV" if symbol == "SPX"
        else f"Spot CSV · {display_symbol} (ora fotografia)",
        "#e5e7eb", "#9ca3af", 10,
    )
    for field, label, color, dash in (
        ("call_wall", "Call Wall", "#8fe10a", "solid"),
        ("put_wall", "Put Wall", "#9b4de1", "solid"),
        ("flip", "Gamma Flip", "#facc15", "dot"),
    ):
        vertical(gex_display_price(report[field], symbol, es_spx_basis),
                 f"{label} · {display_symbol}", color, dash)

    # Prezzo reale futures: fonte/tempo diversi dal CSV. Il pallino indica
    # soltanto il NET GEX teorico in corrispondenza di QUEL prezzo, tramite
    # interpolazione sulla curva immutata. Nessun punto se fuori range.
    if quote_inside_curve(report, es_quote, symbol=symbol,
                          es_spx_basis=es_spx_basis):
        actual = float(es_quote["price"])
        marker_on_curve(
            actual,
            f"ES {'Massive 5m' if es_quote.get('source') == 'MASSIVE_FUTURES_5MIN' else 'Yahoo'}"
            f" · {actual:,.2f} ({es_quote['symbol']})",
            "#fb923c", "#fdba74", 12,
        )

    extrema = curve_extrema(report, symbol=symbol, es_spx_basis=es_spx_basis)
    if extrema:
        for key, color, label, position in (
            ("maximum", "#22c55e", "Picco MAX", "top center"),
            ("minimum", "#fb7185", "Picco MIN", "bottom center"),
        ):
            item = extrema[key]
            fig.add_trace(go.Scatter(
                x=[item["price"]], y=[item["gex"] / 1e9],
                mode="markers+text", text=[f"{item['price']:,.2f}"], textposition=position,
                textfont=dict(size=16, color=color, family="Arial"),
                marker=dict(size=11, color=color,
                            line=dict(width=1, color="#ffffff")),
                name=label, showlegend=False,
                hovertemplate=(f"{label}: prezzo %{{x:,.2f}}<br>"
                               "NET GEX %{y:+.3f} mld/1%<extra></extra>"),
            ))
    fig.update_layout(
        template="plotly_dark", height=520,
        margin=dict(l=52, r=35, t=92, b=52),
        paper_bgcolor="#0b0a12", plot_bgcolor="#0b0a12",
        xaxis_title=(f"Scenario teorico prezzo {display_symbol}"
                     + (" · basis costante della fotografia" if symbol == "SPX" else "")),
        yaxis_title="NET GEX (mld USD / movimento 1%)",
        legend=dict(orientation="h", x=0, y=1.19, xanchor="left",
                    yanchor="bottom", font=dict(size=11),
                    bgcolor="rgba(0,0,0,0)", traceorder="normal"),
        showlegend=True, hovermode="closest",
    )
    fig.update_yaxes(gridcolor="#2d2e3c", zeroline=False,
                     range=[ymin, ymax])
    fig.update_xaxes(gridcolor="#272936")
    return fig


GEX_STRIKE_WINDOWS = ("±2%", "±5%", "±10%", "Tutti")


def _strike_window(rows, *, spot, symbol, es_spx_basis=None, window="±2%"):
    """Seleziona solo la VISUALIZZAZIONE, mai i dati GEX del motore.

    Percentuali riferite al prezzo equivalente del sottostante nella foto
    CSV. Non si usa la quotazione ES corrente per filtrare un CSV storico.
    """
    if window not in GEX_STRIKE_WINDOWS:
        raise ValueError("Intervallo strike non previsto")
    center = gex_display_price(spot, symbol, es_spx_basis)
    if center is None:
        raise ValueError("Prezzo della fotografia non convertibile")
    priced = [(r, gex_display_price(r["strike"], symbol, es_spx_basis))
              for r in rows]
    if window == "Tutti":
        if not priced:
            return [], center * .98, center * 1.02, center
        vals = [v for _, v in priced]
        lo, hi = min(vals), max(vals)
        pad = max((hi - lo) * .015, center * .0005)
        return priced, lo - pad, hi + pad, center
    pct = {"±2%": .02, "±5%": .05, "±10%": .10}[window]
    lo, hi = center * (1 - pct), center * (1 + pct)
    return [(row, value) for row, value in priced if lo <= value <= hi], lo, hi, center


def _add_priority_strike_annotations(fig, labels, *, low, high):
    """Cartellini leggibili: Walls prioritari, poi Flip e prezzi.

    Il prezzo di ancoraggio (y) rimane SEMPRE quello calcolato. Quando
    due etichette sono vicine, viene spostata di pochi pixel solo la
    presentazione della meno importante, non la linea o il livello.
    Le Walls vengono disegnate per ultime, quindi restano in primo piano.
    """
    priority = {
        "Call+Put Wall": -1, "Call Wall": 0, "Put Wall": 1,
        "Gamma Flip": 2, "Prezzo CSV": 3, "Prezzo ES": 4,
    }
    plot_height = 760 - 88 - 54  # altezza Plotly al netto dei margini
    separation = 27  # pixel: evita cartellini alti circa 20-23px
    used_pixels = []
    positioned = []
    for label in sorted(labels, key=lambda item: priority[item["kind"]]):
        original = (label["price"] - low) / (high - low) * plot_height
        # Mantiene fermo il primo Wall; gli altri possono spostarsi solo
        # quanto necessario, anche in caso di Wall/Wall coincidenti.
        candidates = (0, -30, 30, -60, 60, -90, 90, -120, 120,
                      -150, 150, -180, 180)
        valid = [
            shift for shift in candidates
            if 13 <= original + shift <= plot_height - 13
            and all(abs((original + shift) - other) >= separation
                    for other in used_pixels)
        ]
        if valid:
            shift = valid[0]
        else:
            # Fallback: massimizza la distanza dai cartellini prioritari;
            # le Walls rimangono comunque disegnate sopra gli altri.
            admissible = [
                shift for shift in candidates
                if 13 <= original + shift <= plot_height - 13
            ] or [0]
            shift = max(
                admissible,
                key=lambda val: (
                    min((abs(original + val - other)
                         for other in used_pixels), default=999),
                    -abs(val),
                ),
            )
        used_pixels.append(original + shift)
        positioned.append((label, shift))

    # L'ordine delle annotazioni Plotly determina lo z-order: Wall
    # sopra Flip, CSV e Yahoo/Massive. I livelli orizzontali non cambiano.
    for label, shift in reversed(positioned):
        fig.add_annotation(
            x=1.014, y=label["price"], xref="paper", yref="y",
            xanchor="left", yanchor="middle", yshift=shift,
            text=label["text"], showarrow=False, align="left",
            bgcolor=label["background"], bordercolor=label["color"],
            borderwidth=(2 if label["kind"] == "Call+Put Wall" else 1),
            borderpad=5,
            font=dict(family="Arial", size=11, color=label["foreground"]),
        )


def _strikes_chart(report, *, symbol, spot, es_spx_basis=None, window="±2%", es_quote=None):
    """GEX per strike specchiato, finestra selezionabile, livelli a destra.

    Usa esattamente report['rows'] e i livelli calcolati, senza ricampionare,
    interpolare o risommare i contratti. Colori e gerarchia visiva del
    riferimento fornito dall'utente, non una copia di codice di terzi.
    """
    shown, low, high, center = _strike_window(
        report["rows"], spot=spot, symbol=symbol,
        es_spx_basis=es_spx_basis, window=window,
    )
    fig = go.Figure()
    levels = [v for _, v in shown]
    # Spessore correlato al passo reale delle quotazioni, senza inventare
    # strike intermedi. Non altera i valori delle barre.
    sorted_levels = sorted(set(levels))
    steps = [b - a for a, b in zip(sorted_levels, sorted_levels[1:])
             if b > a]
    min_step = min(steps) if steps else max((high - low) / 40, .5)
    bar_width = max(min_step * .82, .001)
    y = [price for _, price in shown]

    for key, label, color in (
        ("put_gex", "PUTS −", "#9134d7"),
        ("call_gex", "CALLS +", "#80d80c"),
    ):
        values = [float(r[key]) / 1e9 for r, _ in shown]
        fig.add_trace(go.Bar(
            x=values, y=y, orientation="h", width=bar_width,
            name=label, marker=dict(color=color, line=dict(width=0)),
            hovertemplate=(f"{label} · {gex_price_label(symbol)} %{{y:,.2f}}"
                           "<br>GEX %{x:+.4f} mld USD / 1%<extra></extra>"),
        ))

    maxabs = max([abs(float(r[key]) / 1e9)
                  for r, _ in shown for key in ("call_gex", "put_gex")] or [0])
    x_extent = max(maxabs * 1.10, .005)
    fig.add_vline(x=0, line_color="#6c7281", line_width=1.1)
    display_symbol = gex_price_label(symbol)

    # Riferimenti orizzontali e box a destra come nel campione visivo.
    # I dati originali rimangono invariati, conversione SPX->ES solo asse.
    markers = [
        ("Call Wall", report["call_wall"], "#8fe10a", "solid", "#8fe10a", "#13210c"),
        ("Put Wall", report["put_wall"], "#9634db", "solid", "#9634db", "#ffffff"),
        ("Gamma Flip", report["flip"], "#facc15", "dot", "#332806", "#fff0a3"),
        ("Prezzo CSV", spot, "#e2e8f0", "dash", "#e2e8f0", "#111827"),
    ]
    offscreen = []
    pending_labels = []
    for label, raw, color, dash, background, foreground in markers:
        price = gex_display_price(raw, symbol, es_spx_basis)
        if price is None:
            continue
        if not (low <= price <= high):
            offscreen.append(label)
            continue
        legend_label = ("Prezzo CSV" if label == "Prezzo CSV"
                        else f"{label} / {display_symbol}")
        box_label = ("PREZZO CSV" if label == "Prezzo CSV"
                     else f"{label.upper()} / {display_symbol}")
        fig.add_trace(go.Scatter(
            x=[-x_extent, x_extent], y=[price, price],
            mode="lines", name=legend_label,
            line=dict(color=color, width=1.35, dash=dash),
            hovertemplate=f"{legend_label} %{{y:,.2f}}<extra></extra>",
        ))
        pending_labels.append({
            "kind": label, "price": price,
            "text": f"<b>{box_label} &nbsp; {price:,.2f}</b>",
            "background": background, "color": color,
            "foreground": foreground,
        })

    # Coincidenza REALE del Call Wall e Put Wall: un solo cartellino
    # che dichiara entrambi. I due livelli/tracce restano separati,
    # con gli stessi prezzi e lo stesso GEX. Non unire livelli solo vicini.
    call_label = next((m for m in pending_labels
                       if m["kind"] == "Call Wall"), None)
    put_label = next((m for m in pending_labels
                      if m["kind"] == "Put Wall"), None)
    if (call_label is not None and put_label is not None
            and math.isclose(call_label["price"], put_label["price"],
                             rel_tol=0.0, abs_tol=1e-9)):
        pending_labels = [
            m for m in pending_labels
            if m["kind"] not in ("Call Wall", "Put Wall")
        ]
        common_price = call_label["price"]
        pending_labels.append({
            "kind": "Call+Put Wall", "price": common_price,
            "text": (f"<b>CALL WALL + PUT WALL / {display_symbol}"
                     f" &nbsp; {common_price:,.2f}</b>"),
            # Ciano brillante = coincidenza eccezionale, non bias LONG/SHORT.
            "background": "#0e4652", "color": "#22d3ee",
            "foreground": "#ecfeff",
        })

    # Riferimento ES indipendente dal CSV, ottenuto dallo stesso cache
    # Yahoo/Massive della curva. Non ricampiona strike né calcola GEX.
    # Mostra una linea SOLO se la quotazione è vera, identificata, recente
    # (<=90 minuti) e interna alla finestra verticale scelta dall'utente.
    external_quote = None
    external_outside = None
    if symbol == "SPX" and isinstance(es_quote, dict):
        try:
            quote_price = float(es_quote["price"])
            quote_age = float(es_quote["age_minutes"])
            quote_source = es_quote["source"]
            if (quote_source in ("YAHOO_FINANCE_CHART", "MASSIVE_FUTURES_5MIN")
                    and es_quote.get("observed_rome") and es_quote.get("symbol")
                    and math.isfinite(quote_price) and quote_price > 0
                    and math.isfinite(quote_age) and 0 <= quote_age <= 90):
                provider = ("Yahoo" if quote_source == "YAHOO_FINANCE_CHART"
                            else "Massive 5m")
                external_quote = (quote_price, provider)
                if low <= quote_price <= high:
                    fig.add_trace(go.Scatter(
                        x=[-x_extent, x_extent], y=[quote_price, quote_price],
                        mode="lines", name=f"Prezzo {provider} · {quote_price:,.2f}",
                        line=dict(color="#fb923c", width=2, dash="dash"),
                        hovertemplate=(
                            f"Prezzo ES {provider}: %{{y:,.2f}}"
                            f"<br>Ora fonte: {es_quote['observed_rome']} Roma"
                            f"<br>Età: {quote_age:.1f} minuti<extra></extra>"
                        ),
                    ))
                    pending_labels.append({
                        "kind": "Prezzo ES", "price": quote_price,
                        "text": (f"<b>PREZZO {provider.upper()} &nbsp; "
                                 f"{quote_price:,.2f}</b>"),
                        "background": "#332012", "color": "#fb923c",
                        "foreground": "#fdba74",
                    })
                else:
                    external_outside = f"{provider}: {quote_price:,.2f}"
        except (TypeError, ValueError, KeyError, OverflowError):
            pass

    _add_priority_strike_annotations(fig, pending_labels, low=low, high=high)

    # Asse leggibile anche su schermi 1080p; invece di scrivere ogni strike
    # si mantiene la risoluzione originaria ma si diradano le tacche.
    span = high - low
    dtick = 10 if span <= 350 else 20 if span <= 700 else 50
    fig.update_layout(
        template="plotly_dark", height=760,
        paper_bgcolor="#0b0a12", plot_bgcolor="#0b0a12",
        margin=dict(l=66, r=250, t=88, b=54),
        barmode="relative", bargap=.05,
        xaxis_title="GEX stimato (mld USD / movimento sottostante 1%)",
        yaxis_title=(f"Prezzo equivalente {display_symbol}"
                     if symbol == "SPX" else f"Prezzo {display_symbol}"),
        showlegend=True, hovermode="closest",
        legend=dict(orientation="h", x=0, y=1.15, xanchor="left",
                    yanchor="bottom", font=dict(size=11),
                    bgcolor="rgba(0,0,0,0)"),
    )
    fig.update_xaxes(range=[-x_extent, x_extent], showgrid=True,
                     gridcolor="#272936", zeroline=False,
                     tickformat=".2f")
    fig.update_yaxes(range=[low, high], showgrid=True,
                     gridcolor="#262937", zeroline=False,
                     tickformat=",.0f", dtick=dtick)
    # Informazioni per le didascalie Streamlit; nessun effetto sui calcoli.
    fig.update_layout(meta={
        "strike_visible": len(shown),
        "strike_total": len(report["rows"]),
        "window": window,
        "offscreen_levels": offscreen,
        "spot_display": center,
        "es_quote_shown": bool(external_quote and external_outside is None),
        "es_quote_outside_window": external_outside,
    })
    return fig



@st.fragment(run_every=60)
def _live_es_strikes(report, *, symbol, spot, es_spx_basis, window):
    """Rinfresca soltanto lo strike chart con l'ES verificato.

    Stessa cache e fonte della curva GEX; nessuna modifica ai report o
    all'intervallo strike scelto. Non allarga silenziosamente ±2/5/10%.
    """
    try:
        es_quote = _cached_es_quote() if symbol == "SPX" else None
    except Exception:
        es_quote = None
    strike_fig = _strikes_chart(
        report, symbol=symbol, spot=spot,
        es_spx_basis=es_spx_basis, window=window,
        es_quote=es_quote,
    )
    st.plotly_chart(
        strike_fig, use_container_width=True,
        key="csv_gex_strikes_0DTE",
    )
    meta = strike_fig.layout.meta or {}
    st.caption(
        f"**{meta.get('strike_visible', 0)} strike visualizzati** su "
        f"{meta.get('strike_total', 0)} disponibili · finestra {window} · "
        "unità in miliardi USD per movimento dell'1%. "
        "La selezione agisce solo sulla visualizzazione."
    )
    if meta.get("es_quote_outside_window"):
        st.caption(
            f"**Prezzo ES {meta['es_quote_outside_window']}** disponibile "
            f"ma fuori dalla finestra {window}; linea arancione non "
            "disegnata. Allarga la finestra per visualizzarla."
        )
    if meta.get("strike_visible", 0) == 0:
        st.info(
            "Nessuno strike Cboe disponibile nella finestra selezionata: "
            "allarga a ±5%, ±10% o Tutti."
        )
    if meta.get("offscreen_levels"):
        st.caption(
            "Fuori dalla finestra selezionata: "
            + ", ".join(meta["offscreen_levels"])
            + ". I livelli rimangono calcolati e non vengono modificati."
        )



def render(payload: bytes | None, symbol: str | None, *, es_spx_basis=None) -> None:
    st.caption(
        "GEX Edge-style da CSV Cboe · OI da CSV o OCC · "
        "NET GAMMA Serafini separato."
    )
    if not payload or not symbol:
        st.info("Carica una fotografia CSV Cboe nel modulo NET GAMMA "
                "per analizzare separatamente il GEX.")
        return
    digest = hashlib.sha256(payload).hexdigest()
    st.selectbox(
        "Fonte Open Interest per il GEX",
        list(OI_LABELS),
        key="csv_gex_oi_source",
        help=("Auto: prova OCC solo sul CSV della seduta corrente; "
              "se la riconciliazione non supera il 95%, torna al CSV con avviso. "
              "OCC only: nessun fallback. La data OI non è certificata "
              "dal file OCC Series Search.")
    )
    st.caption(
        f"**Sottostante:** {symbol}"
        + (" · **Prezzi su ES/MES**" if symbol == "SPX" else "")
    )
    labels = {
        "Rilevamento automatico (blocco se IV ambigua)": "auto",
        "IV decimale · 0,20 = 20%": "decimal",
        "IV percentuale · 20 = 20%": "percent",
    }
    choice = st.selectbox(
        "Unità della volatilità implicita nel CSV",
        list(labels), key="csv_gex_iv_units",
        help="Rilevamento automatico predefinito. Se l'unità IV è ambigua, "
             "è possibile correggerla qui: l'app ricalcola da sola al cambio.",
    )
    mode = labels[choice]
    oi_mode=OI_LABELS.get(st.session_state.get("csv_gex_oi_source",
                                               DEFAULT_OI_LABEL),"auto")
    signature = (digest, symbol, mode, oi_mode)
    # Il report è stato preparato automaticamente prima dei Pine.
    # Qui si visualizza soltanto: nessun pulsante, rerun o secondo download.
    saved = st.session_state.get("csv_gex_last_report")
    if not saved or saved[0] != signature:
        error = st.session_state.get("csv_gex_last_error")
        if error:
            st.warning("GEX non calcolabile da questo CSV: " + error)
        else:
            st.info("GEX non disponibile per la fotografia selezionata. "
                    "Il NET GAMMA e il relativo Pine restano utilizzabili.")
        return
    info = saved[1]
    oi = info.get("oi_info") or {}
    provenance = describe_gex_sources(info)
    st.markdown(f"#### {provenance['title']}")
    source_col, oi_col = st.columns(2, gap="medium")
    with source_col:
        st.markdown(
            "**Fotografia opzioni — prezzo, IV, contratti**  \n"
            f"{provenance['snapshot_source']}  \n"
            f"**Ora fotografia:** {provenance['snapshot_clock']}"
        )
    with oi_col:
        st.markdown(
            "**Open Interest effettivamente impiegato**  \n"
            f"{provenance['oi_source']}  \n"
            f"**Ora download OCC:** {provenance['oi_download_clock']}"
        )
    # Riepilogo operativo: fonte e orari sono già leggibili sopra.
    # Modello, audit OI/IV, identity, spot implicito e conversione ES
    # rimangono consultabili, senza duplicare paragrafi sullo schermo.
    reports = info["reports"]
    report = reports.get("0DTE") or {}
    if symbol == "SPX":
        from datetime import datetime
        from zoneinfo import ZoneInfo
        photo_day = datetime.fromisoformat(info["timestamp_utc"]).astimezone(ZoneInfo("America/New_York")).date()
        operational = report.get("expiry")
        if operational and operational != photo_day.isoformat():
            st.warning(f"Fotografia precedente ({photo_day:%d/%m/%Y} New York) · "
                       f"seduta operativa {operational}. GEX calcolato al timestamp originale del CSV, "
                       "non aggiornato alla seduta operativa.")
    spot_info = info.get("spot_info") or {}
    basis_available = (
        symbol != "SPX"
        or (es_spx_basis is not None and math.isfinite(float(es_spx_basis)))
    )
    if symbol == "SPX":
        if basis_available:
            st.caption(
                f"**Prezzi in ES/MES** · basis ES−SPX "
                f"**{es_spx_basis:+.2f} pt** · "
                "**GEX modellato, non certificato**."
            )
        else:
            st.warning(
                "**Basis ES−SPX non disponibile:** "
                "Call Wall, Put Wall e Gamma Flip in ES sono N/D. "
                "Il GEX resta calcolato sul CSV senza inventare prezzi."
            )
    else:
        st.caption("**GEX modellato, non certificato** · "
                   "livelli sul sottostante del CSV.")

    # Il fallback OCC→CSV è un cambio di fonte: non va nascosto.
    if oi.get("fallback_reason"):
        st.warning(
            "**OI: fallback OCC → CSV** · "
            + str(oi["fallback_reason"])
            + ". I livelli sono calcolati con l'OI CSV."
        )

    with st.expander("Dettagli tecnici · fonti, qualità e metodo", expanded=False):
        st.caption(
            f"**Identità CSV:** {digest[:12]} · "
            f"**Data reale OI:** {provenance['oi_vintage']}. "
            f"**Alpaca/OPRA:** {provenance['alpaca']}. "
            + provenance["note"]
        )
        st.caption(
            f"**Modello:** {MODEL_LABEL} · "
            "Il Pine include i livelli GEX solo quando superano "
            "i controlli di qualità. "
            f"Contratti analizzati: {info['csv_contracts']} · "
            f"OI assenti nel CSV: {info['oi_missing']} · "
            f"IV assenti: {info['iv_missing']}."
        )
        if oi.get("effective_source") == "OCC_SERIES_SEARCH":
            st.caption(
                f"**Riconciliazione OCC:** "
                f"{oi.get('matched')}/{oi.get('eligible')} contratti "
                f"nella banda ±10% spot ({oi.get('match_pct')}%). "
                "Il prezzo e la IV restano quelli della fotografia Cboe."
            )
        st.caption(info["iv_note"])
        if spot_info.get("method") == "SPXW_0DTE_PUT_CALL_PARITY_R0_Q0":
            st.caption(
                f"**SPX implicito dalle opzioni: {info['spot']:,.2f}** · "
                f"Last CSV (cash precedente): {info['csv_last']:,.2f} · "
                f"{spot_info['pairs']} coppie SPXW 0DTE coerenti · "
                "stima diagnostica, non quotazione cash live."
            )
        if symbol == "SPX" and basis_available:
            st.caption(
                f"**Livelli ES/MES:** differenziale ES−SPX "
                f"{es_spx_basis:+.2f} punti, uguale al Pine. "
                "La curva GEX è calcolata su SPX: "
                "si trasla soltanto l'asse prezzi."
            )
        st.caption(
            "La Daily e la Weekly usano la stessa fotografia e fonte OI, "
            "ma sono calcolate su contratti di scadenze diverse. "
            "Il GEX è diagnostico: non rappresenta posizioni dealer "
            "osservate né un segnale operativo."
        )
    # I dati del report e gli avvisi di qualità sono invariati.
    # Due riquadri DARK, ciascuno legge esclusivamente la propria
    # scadenza GEX già calcolata; nessuna Weekly usata al posto della 0DTE.
    left, right = st.columns(2, gap="medium")
    with left:
        st.html(_gex_summary_card_html(
            "0DTE", reports.get("0DTE"), symbol, es_spx_basis,
        ))
    with right:
        st.html(_gex_summary_card_html(
            "Weekly", reports.get("Weekly"), symbol, es_spx_basis,
        ))
    daily_expiry = (reports.get("0DTE") or {}).get("expiry")
    weekly_expiry = (reports.get("Weekly") or {}).get("expiry")
    same_expiry = bool(daily_expiry and weekly_expiry and
                       daily_expiry == weekly_expiry)
    if same_expiry:
        st.caption(
            "**Attenzione:** Daily e Weekly indicano la stessa scadenza "
            f"({reports['0DTE']['expiry']}); i due riquadri NON sono "
            "esposizioni indipendenti. I livelli sono ripetuti per "
            "trasparenza, non sommati."
        )
    if report.get("status") != "DIAGNOSTICO":
        st.info(
            "**Grafici Daily 0DTE non disponibili** — "
            + str(report.get("reason") or
                  "assenza di dati validi per la scadenza 0DTE.")
            + " La scheda Weekly rimane visualizzata senza grafici "
            "e non sostituisce quelli della Daily."
        )
        return
    st.caption(
        "Scenario **solo 0DTE · Daily**: 201 punti, ±10% dallo spot; "
        "IV, OI e tempo alla scadenza T congelati. Gamma BSM r=q=0; "
        "Gamma Flip solo se la curva attraversa realmente lo zero."
    )
    if basis_available:
        st.subheader("GEX by Strike · composizione Call / Put — 0DTE (Daily)")
        with st.expander("Come leggere il grafico", expanded=False):
            st.caption("**PUTS ←** viola · **CALLS →** verde. "
                       "Prezzi e livelli sono indicati nella legenda.")
            st.caption(
                "La linea chiara indica il Prezzo CSV alla fotografia "
                + ("in equivalente ES; NON è la quotazione ES attuale. "
                   "La linea arancione tratteggiata indica il prezzo futures "
                   "Yahoo/Massive validato entro 90 minuti, se disponibile."
                   if symbol == "SPX" else "del sottostante.") +
                " Wall e Gamma Flip sono contrassegnati da linee orizzontali "
                "e cartellini a destra. I grafici utilizzano lo stesso report GEX."
            )
            st.markdown("""
### Come interpretare e utilizzare il GEX

**1. Regime GEX**

- **POSITIVO:** nel modello, le coperture potrebbero contribuire a contenere le oscillazioni e favorire movimenti più ordinati.
- **NEGATIVO:** nel modello, le coperture potrebbero amplificare i movimenti e aumentare la volatilità.

Il segno del GEX non indica automaticamente LONG o SHORT.

**2. Call Wall, Put Wall e Gamma Flip**

Le **Wall** individuano concentrazioni modellate di esposizione Gamma: sono aree nelle quali osservare possibili reazioni del prezzo, non supporti o resistenze garantiti.

Il **Gamma Flip** rappresenta il prezzo teorico in cui il NET GEX cambia segno nello scenario calcolato. Non è necessariamente un livello di inversione del mercato.

**3. Come utilizzare i livelli**

Confrontare il prezzo ES attuale con Call Wall, Put Wall e Gamma Flip. Verificare se il prezzo respinge, attraversa o consolida intorno a questi riferimenti, cercando conferme su candele chiuse, VWAP e struttura del movimento.

Utilizzare **0DTE per il contesto intraday** e **Weekly per il contesto delle scadenze successive**, senza sommarne automaticamente le esposizioni.

**Importante:** il GEX è modellato e diagnostico, non certificato. Prima di utilizzarlo, verificare fonte, orario e qualità dei dati. Nessun livello costituisce da solo una conferma d'ingresso.
            """)
        selected_window = st.segmented_control(
            "Intervallo di prezzo attorno allo spot utilizzato dal modello GEX",
            options=list(GEX_STRIKE_WINDOWS),
            default="±2%", key="csv_gex_strike_window",
            help="Riduce solo gli strike visibili; non modifica GEX, "
                 "Wall, Flip, regime o codice Pine.",
        )
        window = selected_window or "±2%"
        _live_es_strikes(
            report, symbol=symbol, spot=info["spot"],
            es_spx_basis=es_spx_basis, window=window,
        )

        st.divider()
        st.subheader("Curva teorica GEX · scenario prezzo — 0DTE (Daily)")
        st.caption(
            "Legenda superiore: curva NET GEX azzurra, Prezzo CSV come pallino "
            "grigio chiaro, ultimo ES Yahoo/Massive come pallino arancione (se disponibile). "
            "Call Wall, Put Wall e Gamma Flip rimangono linee verticali "
            "di riferimento, non previsioni del percorso futuro."
        )
        _live_es_curve(
            report,info["spot"],symbol=symbol,
            es_spx_basis=es_spx_basis,selected="0DTE",
        )
