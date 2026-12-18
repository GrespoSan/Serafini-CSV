"""Confronto descrittivo tra soglie di volatilità inserite e livelli Gamma.

Nessuna stima arbitraria di sigma o Gamma Flip.
"""
from datetime import date, timedelta


def weekly_expiry(trading_day: date) -> date:
    """Weekly: ultima seduta cash della settimana, distinta dalla 0DTE.

    XNYS è lo stesso calendario cash usato da spx_csv_session (proxy
    per le chiusure USA, non calendario delle ore estese Cboe).
    Se il venerdì è festivo, la scadenza EOW è anticipata all'ultima
    seduta della settimana. In tale seduta, Weekly passa alla settimana
    seguente, evitando di conteggiare due volte la 0DTE.
    """
    if trading_day.weekday() >= 5:
        raise ValueError('Data dello snapshot non feriale')
    import exchange_calendars as xcals

    friday = trading_day + timedelta(days=4 - trading_day.weekday())
    monday = friday - timedelta(days=4)
    next_friday = friday + timedelta(days=7)
    cal = xcals.get_calendar("XNYS", start=monday - timedelta(days=7),
                             end=next_friday + timedelta(days=7))
    sessions = cal.schedule.index.date

    def last_session(week_end: date) -> date:
        week_start = week_end - timedelta(days=4)
        dates = [d for d in sessions if week_start <= d <= week_end]
        if not dates:
            raise ValueError(f"Nessuna seduta cash verificabile per la settimana del {week_end:%d/%m/%Y}.")
        return max(dates)

    expiry = last_session(friday)
    return last_session(next_friday) if trading_day >= expiry else expiry


def gamma_comparison(levels: dict, offset: float, upper: float, lower: float):
    """Restituisce righe per confronto informativo, senza assegnare ruoli."""
    if offset is None:
        raise ValueError('Differenziale ES–SPX necessario')
    if not (upper > lower > 0):
        raise ValueError('Soglie di volatilità non coerenti')
    rows = []
    for label in ('C1','C2','C3','P1','P2','P3'):
        if label not in levels:
            continue
        price = float(levels[label]['strike_spx']) + float(offset)
        boundary = upper if label.startswith('C') else lower
        rows.append({'Livello': label, 'Gamma ES': round(price, 2),
                     'Soglia volatilità ES': round(boundary, 2),
                     'Differenza (Gamma − soglia)': round(price-boundary, 2),
                     'Distanza assoluta': round(abs(price-boundary), 2)})
    return rows


def breakout_reference(levels: dict, offset: float, buffer: int = 10):
    """Soglie indicative, NON ingressi automatici e NON sostituisce il contesto."""
    if offset is None:
        return []
    result=[]
    for label, step, direction in (('C1',buffer,'sopra'),('P1',-buffer,'sotto'),
                                   ('C3',buffer,'sopra'),('P3',-buffer,'sotto')):
        if label in levels:
            es = float(levels[label]['strike_spx']) + float(offset)
            result.append({'Riferimento':label,'Livello ES':round(es,2),
                           'Copertura indicativa ES':round(es+step,2),
                           'Conferma':f'Chiusura 5m {direction} {es+step:g}'})
    return result
