"""Optional official Investing.com embed; no scraping or calendar-model input."""
from html.parser import HTMLParser
from urllib.parse import urlsplit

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


def render():
    import streamlit as st
    import streamlit.components.v1 as components

    with st.expander("Calendario Investing.com · fonte complementare", expanded=False):
        st.markdown("[Apri il calendario economico di Investing.com Italia](" + CALENDAR + ")")
        st.caption("Consultazione indipendente: importanza, attuale, previsto e precedente. "
                   "Non alimenta la selezione automatica dell’evento chiave.")
        try:
            configured = st.secrets.get("INVESTING_CALENDAR_WIDGET_URL", "")
        except Exception:
            configured = ""
        url = widget_url(configured) or widget_url(DEFAULT_WIDGET_URL)
        st.caption("Stati Uniti · impatto alto (★★★) · settimana · fuso Roma")
        if url and st.checkbox("Mostra calendario integrato", value=True,
                               key="investing_widget_show"):
            # Browser-side official iframe; no server requests, data extraction or proxy.
            components.iframe(url, width=650, height=650, scrolling=True)
            st.markdown("Calendario economico fornito da [Investing.com Italia](https://it.investing.com/) - Il Portale di Trading sul Forex e sui titoli di borsa.")
            st.caption("Se il widget non si carica o il fuso non coincide con Roma, "
                       "usa il collegamento diretto sopra. I filtri dipendono dal codice generato.")
