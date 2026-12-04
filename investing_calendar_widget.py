"""Optional official Investing.com embed; no scraping or calendar-model input."""
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

CALENDAR = "https://it.investing.com/economic-calendar"
GENERATOR = "https://it.investing.com/webmaster-tools/economiccalendar"
ALLOWED_HOSTS = {"sslecal2.investing.com", "sslecal2.forexprostools.com"}
# Official iframe generated and supplied by the app owner; only palette changed.
DEFAULT_WIDGET_URL = (
    "https://sslecal2.investing.com?ecoDayBackground=%230B0C0E&defaultFont=%23252525&innerBorderColor=%23D1D5DB&borderColor=%2334363C&ecoDayFontColor=%23FFFFFF&columns=exc_flags,exc_currency,exc_importance,exc_actual,exc_forecast,exc_previous&importance=3&features=datepicker,timezone&countries=5&calType=week&timeZone=16&lang=9"
)



class _IframeSource(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.sources = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "iframe":
            self.sources.append(dict(attrs).get("src", ""))


def widget_url(value):
    """Extract only the HTTPS src of a generated widget; never execute pasted HTML."""
    if not isinstance(value, str) or not value.strip() or len(value) > 16000:
        return None
    value = value.strip()
    if value.startswith("<"):
        parser = _IframeSource()
        parser.feed(value)
        if len(parser.sources) != 1:
            return None
        value = parser.sources[0]
    try:
        parts = urlsplit(value)
        if (parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS
                or parts.username is not None or parts.password is not None
                or parts.port not in (None, 443) or parts.fragment
                or parts.path not in ("", "/")
                or not parts.query
                or any(c.isspace() or c in '<>"' for c in value)):
            return None
    except (ValueError, TypeError):
        return None
    return value


def dark_preview_url(url):
    """Prepare a light base palette for inversion, preserving calendar filters."""
    url = widget_url(url)
    if not url:
        return None
    parts = urlsplit(url)
    palette = {
        "ecoDayBackground": "#D8D4CE",
        "ecoDayFontColor": "#252525",
        "defaultFont": "#252525",
        "innerBorderColor": "#C9C6C3",
        "borderColor": "#BFBFBF",
    }
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k not in palette]
    query.extend(palette.items())
    return urlunsplit(parts._replace(query=urlencode(query)))


def render():
    import streamlit as st
    import streamlit.components.v1 as components

    with st.expander("Calendario Investing.com · fonte complementare", expanded=True):
        st.markdown("[Apri calendario Investing.com Italia ↗](" + CALENDAR + ")")
        try:
            configured = st.secrets.get("INVESTING_CALENDAR_WIDGET_URL", "")
        except Exception:
            configured = ""
        url = widget_url(configured) or widget_url(DEFAULT_WIDGET_URL)
        st.caption("Stati Uniti · ★★★ · settimana · fuso Roma")
        if url:
            dark = st.toggle("Tema scuro (sperimentale)", value=False,
                             key="investing_dark_preview")
            # Scope the cosmetic filter to this iframe only; leave the official
            # light calendar available and never alter values or scrape content.
            with st.container(key="investing_calendar_frame"):
                if dark:
                    st.markdown(
                        '<style>.st-key-investing_calendar_frame iframe {'
                        'filter: invert(0.94) hue-rotate(180deg);'
                        '}</style>', unsafe_allow_html=True)
                components.iframe(dark_preview_url(url) if dark else url,
                                  width=650, height=650, scrolling=True)
            if dark:
                st.caption("Tema sperimentale: i colori dei dati e del logo possono cambiare. "
                           "Disattiva per ripristinare i colori originali.")
            st.caption("Calendario economico fornito da [Investing.com Italia](https://it.investing.com/) - Il Portale di Trading sul Forex e sui titoli di borsa. Fonte complementare, non utilizzata nella selezione automatica dell’evento chiave.")
        else:
            st.caption("Widget non disponibile: usa il collegamento al calendario.")
