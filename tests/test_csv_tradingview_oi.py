import csv
import io
import unittest
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from csv_tradingview_oi import NY, SessionWindow, build_snapshot, cash_window

DAY = date(2026, 12, 17)
REF = date(2026, 12, 16)
NOW = datetime(2026, 12, 17, 6, 1, 21, tzinfo=NY)
WINDOW = SessionWindow(DAY, REF, datetime.combine(DAY, time(16), NY))
HEADER = ['Expiration Date','Calls','Last Sale','Net','Bid','Ask','Volume','IV','Delta','Gamma','Open Interest','Strike','Puts','Last Sale','Net','Bid','Ask','Volume','IV','Delta','Gamma','Open Interest']


def row(k, c, p, root='SPXW', expiry='261217', displayed=None):
    code = f'{int(k*1000):08d}'
    call = [root+expiry+'C'+code, '1','0','1','1','1','0.2','0.1','0.01',c]
    put = [root+expiry+'P'+code, '1','0','1','1','1','0.2','-0.1','0.01',p]
    return ['Thu Dec 17 2026'] + call + [str(k if displayed is None else displayed)] + put


def raw(rows, dt='December 17, 2026, 11:00 AM GMT+1'):
    out = io.StringIO(newline='')
    writer = csv.writer(out)
    writer.writerow(['S&P 500 INDEX (^SPX)','Last: 7000','Change: 1'])
    writer.writerow(['Date: '+dt])
    writer.writerow(HEADER)
    writer.writerows(rows)
    return out.getvalue().encode()


class TestTradingViewOi(unittest.TestCase):
    def test_exact_pine_format_and_nonstandard_roots_excluded(self):
        data = raw([row(7000, '100', '0'), row(6995, '0', '1,234'),
                    row(7000, '9999', '9999', root='SPX'),
                    row(7000, '9999', '9999', expiry='261218')])
        result = build_snapshot(data, NOW, WINDOW)
        self.assertEqual(result.text, 'SPXW,261217,261216,261217,0602\n6995,0,1234\n7000,100,0')
        self.assertEqual((result.pairs, result.candidates), (2, 2))

    def test_missing_duplicate_inconsistent_and_invalid_do_not_turn_into_zero(self):
        data = raw([row(7000, '42', '1'), row(7005, '', '2'),
                    row(7010, '2', '3'), row(7010, '2', '3'),
                    row(7015, '2', '-1'), row(7020, '7', '8', displayed=7025),
                    row(7030, '1.5', '12'), row(7040, '0', '0')])
        r = build_snapshot(data, NOW, WINDOW)
        self.assertEqual(r.text.splitlines()[1:], ['7000,42,1','7040,0,0'])
        self.assertEqual((r.pairs, r.candidates),(2,7))

    def test_no_nonzero_pairs(self):
        with self.assertRaisesRegex(ValueError, 'Nessuna coppia'):
            build_snapshot(raw([row(7000, '0','0'), row(7005,'','1')]),NOW,WINDOW)

    def test_wrong_csv_date_future_or_after_close(self):
        for dt in ('December 16, 2026, 11:00 AM GMT+1', 'December 17, 2026, 3:00 PM GMT+1'):
            with self.assertRaisesRegex(ValueError, 'raccolto oggi'):
                build_snapshot(raw([row(7000,1,1)],dt),NOW,WINDOW)
        with self.assertRaisesRegex(ValueError, 'scadenza'):
            build_snapshot(raw([row(7000,1,1)]),datetime.combine(DAY,time(16),NY),WINDOW)

    def test_cash_calendar_weekend_holiday_and_early_close(self):
        w = cash_window(NOW)
        self.assertEqual(w,WINDOW)
        monday = datetime(2026,12,21,6,tzinfo=NY)
        self.assertEqual(cash_window(monday).oi_date,date(2026,12,18))
        thanksgiving = datetime(2026,11,26,6,tzinfo=NY)
        with self.assertRaisesRegex(ValueError,'non è una seduta'):
            cash_window(thanksgiving)
        black_friday = datetime(2026,11,27,6,tzinfo=NY)
        self.assertEqual(cash_window(black_friday).close.hour,13)
        self.assertEqual(cash_window(black_friday).oi_date,date(2026,11,25))


if __name__ == '__main__':
    unittest.main()
