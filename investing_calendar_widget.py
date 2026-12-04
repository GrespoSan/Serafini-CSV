"""Optional official Investing.com embed; no scraping or calendar-model input."""
from html.parser import HTMLParser
from urllib.parse import urlsplit

CALENDAR = "https://it.investing.com/economic-calendar"
GENERATOR = "https://it.investing.com/webmaster-tools/economiccalendar"
ALLOWED_HOSTS = {"sslecal2.investing.com", "sslecal2.forexprostools.com"}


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
        url = widget_url(configured)
        if not url:
            st.caption("Widget non configurato. Dal generatore ufficiale seleziona Stati Uniti, "
                       "importanza alta (3), settimana, fuso Roma, colonne importanza/attuale/"
                       "previsto/precedente. Accetta le condizioni del fornitore e genera il codice.")
            st.markdown("[Generatore ufficiale del widget](" + GENERATOR + ")")
            raw = st.text_area("Codice HTML o URL iframe generato", key="investing_widget_input",
                               height=90, placeholder="Incolla il codice ufficiale qui")
            url = widget_url(raw)
            if raw.strip() and not url:
                st.warning("URL del widget non valido. Usa il codice iframe del generatore ufficiale.")
            if url:
                st.caption("Configurazione temporanea, valida per questa sessione. "
                           "Per renderla permanente imposta INVESTING_CALENDAR_WIDGET_URL nei Secrets.")
        if url and st.checkbox("Mostra calendario integrato", value=False,
                               key="investing_widget_show"):
            # Browser-side official iframe; no server requests, data extraction or proxy.
            components.iframe(url, height=650, scrolling=True)
            st.markdown("Calendario economico fornito da [Investing.com Italia](https://it.investing.com/).")
            st.caption("Se il widget non si carica o il fuso non coincide con Roma, "
                       "usa il collegamento diretto sopra. I filtri dipendono dal codice generato.")
