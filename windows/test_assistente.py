import hashlib
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from serafini_assistente import transfer, verify_input, Rejected, scan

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
        self.folder=home/"MQL4"/"Files";self.folder.mkdir(parents=True)
        self.archive=home/"processed"
    def source(self,data,nonce="1",digest=None,suffix=""):
        p=self.inbox/("Serafini_MT4_"+(digest or hashlib.sha256(data).hexdigest())+"_"+nonce*32+suffix+".csv")
        p.write_bytes(data); return p
    def test_exact_delivery_and_archive(self):
        data=feed()
        src=self.source(data)
        self.assertEqual(transfer(src,self.folder,self.archive,NOW),"TRASFERITO")
        self.assertEqual((self.folder/src.name).read_bytes(),data)
        self.assertFalse(src.exists())
        self.assertEqual((self.archive/src.name).read_bytes(),data)
    def test_preserve_other_snapshot(self):
        first=self.source(feed(value=6))
        transfer(first,self.folder,self.archive,NOW)
        second=self.source(feed(stamp=NOW-timedelta(minutes=3),value=7))
        transfer(second,self.folder,self.archive,NOW)
        self.assertEqual((self.folder/first.name).read_bytes(),feed(value=6))
        self.assertTrue((self.folder/second.name).exists())
        self.assertEqual(len(list(self.folder.glob("*.csv"))),2)
    def test_wrong_hash_and_stale(self):
        wrong=self.source(feed(value=6),digest="0"*64)
        with self.assertRaises(Rejected): transfer(wrong,self.folder,self.archive,NOW)
        stale=self.source(feed(stamp=NOW-timedelta(hours=2),pub=NOW-timedelta(hours=1)))
        with self.assertRaises(Rejected): transfer(stale,self.folder,self.archive,NOW)
        self.assertEqual(list(self.folder.iterdir()),[])
        self.assertTrue(wrong.exists());self.assertTrue(stale.exists())
    def test_malformed_and_other_files(self):
        p=self.source(b"x"*400)
        with self.assertRaises(Rejected): verify_input(p,NOW)
        ordinary=self.inbox/"personal.csv";ordinary.write_bytes(feed())
        partial=self.inbox/(self.source(feed(),nonce="2").name+".crdownload")
        (self.inbox/partial.name[:-len(".crdownload")]).rename(partial)
        scan(self.inbox,self.folder,self.archive,{})
        self.assertTrue(ordinary.exists())
        self.assertTrue(partial.exists())
        self.assertEqual(list(self.folder.iterdir()),[])
    def test_atomic_failure_preserves_previous(self):
        first=self.source(feed(stamp=NOW-timedelta(minutes=3)))
        transfer(first,self.folder,self.archive,NOW)
        src=self.source(feed(value=7))
        with patch("serafini_assistente.os.replace",side_effect=PermissionError("locked")):
            with self.assertRaises(PermissionError): transfer(src,self.folder,self.archive,NOW)
        self.assertTrue((self.folder/first.name).exists());self.assertTrue(src.exists())
        self.assertEqual(list(self.folder.glob("*.tmp")),[])
    def test_retry_duplicate(self):
        p=self.source(feed(),suffix=" (1)")
        canonical=p.name.replace(" (1).csv",".csv")
        self.assertEqual(transfer(p,self.folder,self.archive,NOW),"TRASFERITO")
        self.assertEqual((self.folder/canonical).read_bytes(),feed())
        q=self.source(feed())
        self.assertEqual(transfer(q,self.folder,self.archive,NOW),"Gia presente")
        self.assertEqual(len(list(self.folder.glob("*.csv"))),1)
    def test_collision_never_overwrite(self):
        p=self.source(feed())
        t=self.folder/p.name
        t.write_bytes(b"other")
        with self.assertRaises(Rejected): transfer(p,self.folder,self.archive,NOW)
        self.assertEqual(t.read_bytes(),b"other")
        self.assertTrue(p.exists())
    def test_future(self):
        future=self.source(feed(stamp=NOW+timedelta(minutes=3),pub=NOW+timedelta(minutes=4)))
        with self.assertRaises(Rejected): transfer(future,self.folder,self.archive,NOW)
        self.assertFalse(list(self.folder.iterdir()))
if __name__=="__main__": unittest.main()
