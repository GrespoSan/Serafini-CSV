import csv
import io
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock
from pathlib import Path
from cboe_csv_import import csv_to_snapshot
from mt4_manual import build_feed, publish, rows100, SOURCE, login_role, ManualStore, published_gex_summary
from net_gamma import profile
from datetime import date

def csv_fixture():
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["S&P 500 INDEX (^SPX)", "Last: 6000.00", "Change: 0.00"])
    writer.writerow(["Date: November 23, 2026, 10:47 AM GMT+1"])
    writer.writerow(["Expiration Date","Calls","Gamma","Volume","Open Interest","Strike","Puts","Gamma","Volume","Open Interest"])
    for day in (date(2026,11,23),date(2026,11,27)):
        for strike in range(5600,6401,5):
            writer.writerow([day.strftime("%a %b %d %Y"),f"SPXW{day:%y%m%d}C{strike*1000:08d}",
                "0.002","10","100",str(strike),f"SPXW{day:%y%m%d}P{strike*1000:08d}","0.002","20","200"])
    return out.getvalue().encode()


class ManualMT4Tests(unittest.TestCase):
    def setUp(self):
        self.doc=csv_to_snapshot(csv_fixture())
        self.now=datetime(2026,11,23,10,0,tzinfo=timezone.utc)
        self.basis={"reference_date":"2026-11-20"}
        self.sha=self.doc["_import_provenance"]["original_csv_sha256"]

    def build(self, saved=None, source=None, now=None):
        return build_feed(self.doc,6000,16,self.basis,source,saved,"",now or self.now)

    def test_manual_morning_and_100_real_strikes(self):
        lines=list(csv.reader(io.StringIO(self.build().decode())))
        meta=dict(r for r in lines if len(r)==2)
        self.assertEqual(meta["snapshot_source"],SOURCE)
        self.assertEqual(meta["snapshot_sha256"],self.sha)
        self.assertEqual(meta["download_clock_rome"],"10:47:00")
        self.assertEqual(meta["mode"],"Manuale")
        self.assertEqual(meta["serafini_net_gamma_core_strikes"],"100")
        core=sum(row["net_gamma"] for expiry in (date(2026,11,23),date(2026,11,27)) for row in profile(self.doc,expiry,6000)["rows"])
        self.assertAlmostEqual(float(meta["serafini_net_gamma_core_25x2"]),core)
        self.assertNotIn("gex_model",meta)
        self.assertIsNone(published_gex_summary(self.build()))
        for label,expiry in (("0DTE",date(2026,11,23)),("Weekly",date(2026,11,27))):
            rows=[r for r in lines if r[0]==label]
            self.assertEqual(len(rows),100)
            vals={float(r[2]):float(r[4]) for r in rows}
            self.assertEqual(len(vals),100)
            for row in profile(self.doc,expiry,6000)["rows"]:
                self.assertAlmostEqual(vals[row["strike_spx"]],row["net_gamma"])

    def test_exact_basis_metadata_preserves_original_gamma_rows_and_basis(self):
        from mt4_contract_basis import SOURCE as BASIS_SOURCE, MODE
        exact = {"contract":"ESZ26","target_date":date(2026,11,23),
                 "reference_date":date(2026,11,20),"basis":42.25,
                 "bar_count":26,"expected_bar_count":26,"source":BASIS_SOURCE,"mode":MODE}
        def with_exact(info):
            return build_feed(self.doc,6000,16,self.basis,None,None,"",self.now,contract_basis=info)
        bare=list(csv.reader(io.StringIO(self.build().decode())))
        updated=list(csv.reader(io.StringIO(with_exact(exact).decode())))
        meta=dict(r for r in updated if len(r)==2)
        self.assertEqual(meta["basis_contract"],"ESZ26")
        self.assertEqual(meta["basis_contract_es_spx"],"42.250000")
        self.assertEqual(meta["basis_contract_date"],"2026-11-20")
        self.assertEqual(meta["basis_es_spx"],"16.000000")
        self.assertEqual([r for r in bare if len(r)==5],[r for r in updated if len(r)==5])
        for bad in ({"contract":"ESH27"},{"target_date":date(2026,11,24)},
                    {"reference_date":date(2026,11,19)},{"basis":float("nan")},
                    {"bar_count":19},{"mode":"CONTINUOUS"},{"source":"UNKNOWN"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                with_exact({**exact, **bad})

    def test_same_csv_gex_only(self):
        source={"sha256":self.sha,"symbol":"SPX","oi_mode":"csv"}
        report={"sha256":self.sha,"symbol":"SPX","source":SOURCE,"quality_certified":False,
            "timestamp_utc":"2026-11-23T09:47:00+00:00","spot_info":{"method":"SPXW_0DTE_PUT_CALL_PARITY_R0_Q0"},"oi_info":{"requested_mode":"csv"},
            "reports":{"0DTE":{"status":"DIAGNOSTICO","expiry":"2026-11-23",
                "net_gex":-2e9,"regime":"negative","call_wall":6100.,"put_wall":5900.,"flip":None},
                "Weekly":{"status":"INSUFFICIENTE"}}}
        saved=((self.sha,"SPX","auto","csv"),report)
        body=self.build(saved,source).decode()
        self.assertIn("gex_call_wall_es,6116.000000",body)
        self.assertIn("gex_modeled_sign,Negative",body)
        self.assertIn("-2,00 mld USD / 1% · Regime NEGATIVO",published_gex_summary(body.encode()))
        self.assertNotIn("gex_gamma_flip_es",body)
        report["reports"]["0DTE"]["regime"]="neutral"
        self.assertIn("gex_modeled_sign,Zero",self.build(saved,source).decode())
        report["spot_info"]={"method":"CSV_LAST"}
        self.assertNotIn("gex_model",self.build(saved,source).decode())
        report["sha256"]="a"*64
        self.assertNotIn("gex_model",self.build(saved,source).decode())

    def test_stale_future_and_unauthorized(self):
        for now in (datetime(2026,11,24,10,tzinfo=timezone.utc),
                    datetime(2026,11,23,9,tzinfo=timezone.utc)):
            with self.assertRaises(ValueError):
                self.build(now=now)
        with self.assertRaises(PermissionError):
            publish(Mock(),self.build(),"friend")

    def test_roles_and_layout(self):
        self.assertEqual(login_role("admin-pass","read-pass","admin-pass"),"admin")
        self.assertEqual(login_role("read-pass","read-pass","admin-pass"),"friend")
        self.assertEqual(login_role("same","same","same"),"friend")
        self.assertEqual(login_role("read-pass","read-pass",None),"friend")
        self.assertIsNone(login_role("wrong","read-pass","admin-pass"))
        text=Path("app.py").read_text()
        self.assertIn('if role == "admin" and asia_panel:',text)
        self.assertIn('publish(target, payload, role)',text)
        self.assertIn('if market == "SP500":',text)
        with self.assertRaises(ValueError):
            ManualStore("https://other.supabase.co","key")

    def test_explicit_publish_and_readback(self):
        from unittest.mock import patch
        target=Mock(url="https://rnpnibdxuqlmuqmcixsd.supabase.co",bucket="spx-snapshots",key="test")
        payload=self.build()
        target._download_uncached.return_value=payload
        with patch("mt4_manual.urlopen") as call:
            call.return_value.__enter__.return_value.status=200
            publish(target,payload,"admin")
            req=call.call_args.args[0]
            self.assertTrue(req.full_url.endswith("/spx-snapshots/mt4/manual100.csv"))
            self.assertEqual(req.data,payload)
            target._download_uncached.assert_called_once_with("mt4/manual100.csv")
            target._download_uncached.return_value=b"wrong"
            with self.assertRaises(RuntimeError):
                publish(target,payload,"admin")

    def test_upload_timeout_recovers_only_on_exact_readback(self):
        from unittest.mock import patch
        from urllib.error import URLError
        from mt4_manual import MT4PublishError
        target=Mock(url="https://rnpnibdxuqlmuqmcixsd.supabase.co",bucket="spx-snapshots",key="private")
        payload=self.build()
        target._download_uncached.return_value=payload
        with patch("mt4_manual.urlopen",side_effect=URLError(TimeoutError())) as call, patch("mt4_manual.time.sleep"):
            publish(target,payload,"admin")
            self.assertEqual(call.call_count,1)
            target._download_uncached.return_value=b"other"
            with self.assertRaisesRegex(MT4PublishError,"Pubblicazione non confermata"):
                publish(target,payload,"admin")
            self.assertEqual(call.call_count,2)

    def test_auth_failure_and_readback_retry(self):
        from unittest.mock import patch
        from urllib.error import HTTPError, URLError
        from mt4_manual import MT4PublishError
        target=Mock(url="https://rnpnibdxuqlmuqmcixsd.supabase.co",bucket="spx-snapshots",key="private")
        payload=self.build()
        with patch("mt4_manual.urlopen",side_effect=HTTPError(target.url,403,"private",{},None)):
            with self.assertRaisesRegex(MT4PublishError,"HTTP 403") as exc:
                publish(target,payload,"admin")
            self.assertNotIn("private",str(exc.exception))
            target._download_uncached.assert_not_called()
        target._download_uncached.side_effect=[URLError(TimeoutError()),payload]
        with patch("mt4_manual.urlopen") as call, patch("mt4_manual.time.sleep"):
            call.return_value.__enter__.return_value.status=200
            publish(target,payload,"admin")
            self.assertEqual(call.call_count,1)
            self.assertEqual(target._download_uncached.call_count,2)

    def test_exact_basis_rollover_and_fail_closed(self):
        import pandas as pd
        from mt4_contract_basis import fetch_contract_basis
        # The target is rollover Monday. Prior session is Friday, but the
        # requested ES MUST already be March H27 (not December Z26).
        ref=date(2026,12,11)
        index=pd.date_range("2026-12-11 09:30",periods=26,freq="15min",tz="America/New_York")
        spx=pd.Series([6000.+i for i in range(26)],index=index)
        rows=[{"ticker":"ESH7","window_start":t.value,
               "open":x+35.5,"high":x+36.,"low":x+35.,"close":x+35.5}
              for t,x in spx.items()]
        doc={"timestamp":"2026-12-14 08:47:00"}
        info={"reference_date":ref} # actual app cache does not include bars
        def get_result(items, **extra):
            obj=Mock()
            obj.json.return_value={"status":"OK","results":items,**extra}
            return Mock(return_value=obj)
        getter=get_result(rows)
        fetch_spx=Mock(return_value=spx)
        result=fetch_contract_basis(doc,info,api_key="test-key",get=getter,fetch_spx=fetch_spx)
        self.assertEqual(result["contract"],"ESH27")
        self.assertAlmostEqual(result["basis"],35.5)
        self.assertEqual(result["bar_count"],26)
        self.assertTrue(getter.call_args.args[0].endswith("/ESH7"))
        self.assertEqual(getter.call_args.kwargs["params"]["resolution"],"15min")
        fetch_spx.assert_called_once_with(ref)
        for items,extra in ((rows[:19],{}),
                            ([{**rows[0],"ticker":"ESZ6"}]+rows[1:],{}),
                            (rows,{"next_url":"next"})):
            with self.assertRaises(ValueError):
                fetch_contract_basis(doc,info,api_key="test-key",
                                     get=get_result(items,**extra),fetch_spx=fetch_spx)
        with self.assertRaises(ValueError):
            fetch_contract_basis(doc,info,api_key="",get=getter,fetch_spx=fetch_spx)

    def test_negative_metrics_style(self):
        for path in ("gamma_section.py","mercati/v2_gamma_summary.py"):
            content=Path(path).read_text()
            self.assertIn("#f05252",content)
            self.assertIn("if value < 0",content)
            self.assertNotIn("put_col.metric(",content)
