import hashlib
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from serafini_assistente import transfer, verify_input, Rejected, FILENAME, scan

NOW=datetime(2026,12,28,17,15,tzinfo=timezone.utc)

def feed(stamp=NOW-timedelta(minutes=2),pub=NOW-timedelta(seconds=5),value=5):
    rows=["schema,serafini_mt4_v4","mode,Manuale","profile_strikes,100",
          "snapshot_sha256,"+"1"*64,"source_timestamp_utc,"+stamp.isoformat(),
          "published_utc,"+pub.isoformat(),"profile,expiry,strike_spx,price_es,net_gamma"]
    rows += [f"{label},2026-12-28,{7300+i},{7320+i},{value}" for label in ("0DTE","Weekly") for i in range(100)]
    return ("\n".join(rows)+"\n").encode()

class Watcher(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        home=Path(self.temp.name)
        self.inbox=home/"Downloads";self.inbox.mkdir()
        self.target=home/"MQL4"/"Files"/FILENAME;self.target.parent.mkdir(parents=True)
        self.archive=home/"processed"
    def source(self,data,nonce="1",digest=None):
        p=self.inbox/("Serafini_MT4_"+(digest or hashlib.sha256(data).hexdigest())+"_"+nonce*32+".csv")
        p.write_bytes(data); return p
    def test_exact_delivery_and_archive(self):
        data=feed()
        src=self.source(data)
        self.assertEqual(transfer(src,self.target,self.archive,NOW),"TRASFERITO")
        self.assertEqual(self.target.read_bytes(),data)
        self.assertFalse(src.exists())
        self.assertEqual((self.archive/src.name).read_bytes(),data)
    def test_never_replace_newer(self):
        newer=feed(value=6)
        self.target.write_bytes(newer)
        p=self.source(feed(stamp=NOW-timedelta(minutes=3),value=7))
        self.assertIn("Ignorato",transfer(p,self.target,self.archive,NOW))
        self.assertEqual(self.target.read_bytes(),newer)
    def test_wrong_hash_and_stale(self):
        self.target.write_bytes(feed())
        wrong=self.source(feed(value=6),digest="0"*64)
        with self.assertRaises(Rejected): transfer(wrong,self.target,self.archive,NOW)
        stale=self.source(feed(stamp=NOW-timedelta(hours=2),pub=NOW-timedelta(hours=1)))
        with self.assertRaises(Rejected): transfer(stale,self.target,self.archive,NOW)
        self.assertEqual(self.target.read_bytes(),feed())
        self.assertTrue(wrong.exists());self.assertTrue(stale.exists())
    def test_malformed_and_other_files(self):
        p=self.source(b"x"*400)
        with self.assertRaises(Rejected): verify_input(p,NOW)
        ordinary=self.inbox/"personal.csv";ordinary.write_bytes(feed())
        scan(self.inbox,self.target,self.archive,{})
        self.assertTrue(ordinary.exists())
        self.assertFalse(self.target.exists())
    def test_atomic_failure_preserves_previous(self):
        previous=feed(stamp=NOW-timedelta(minutes=3))
        self.target.write_bytes(previous)
        src=self.source(feed(value=7))
        with patch("serafini_assistente.os.replace",side_effect=PermissionError("locked")):
            with self.assertRaises(PermissionError): transfer(src,self.target,self.archive,NOW)
        self.assertEqual(self.target.read_bytes(),previous);self.assertTrue(src.exists())
        self.assertEqual(list(self.target.parent.glob("*.tmp")),[])
    def test_republish_same_snapshot(self):
        self.target.write_bytes(feed(pub=NOW-timedelta(minutes=1)))
        data=feed(value=9);p=self.source(data)
        self.assertEqual(transfer(p,self.target,self.archive,NOW),"TRASFERITO")
        self.assertEqual(self.target.read_bytes(),data)
if __name__=="__main__": unittest.main()
