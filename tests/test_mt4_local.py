import base64
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from mt4_local import build_response, parse_request, FILENAME, MAX_BYTES
import test_csv_manual_mt4 as legacy

class LocalMT4Tests(unittest.TestCase):
    def setUp(self):
        self.req={"nonce":"a"*32,"scope":"b"*64,"kind":"direct"}
        self.original=legacy.ManualMT4Tests()
        self.original.setUp()
        self.payload=self.original.build()

    def test_request_validation(self):
        self.assertEqual(parse_request(json.dumps(self.req),self.req["scope"]),self.req)
        for bad in (None, {}, "null", "[]", "{}", "x"*500,
                    json.dumps({**self.req,"path":"x"}),
                    json.dumps({**self.req,"scope":"other"}),
                    json.dumps({**self.req,"nonce":12}),
                    json.dumps({**self.req,"kind":"cloud"})):
            self.assertIsNone(parse_request(bad,self.req["scope"]))

    def test_local_exact_bytes_and_no_cloud(self):
        builder=Mock(return_value=(self.payload,{"contract":"ESZ26"}))
        with patch("mt4_manual.publish") as publish, patch("mt4_manual.urlopen") as net:
            answer=build_response(self.req,"admin",builder)
            self.assertEqual(base64.b64decode(answer["b64"]),self.payload)
            self.assertEqual(answer["sha256"],sha256(self.payload).hexdigest())
            self.assertEqual(answer["size"],len(self.payload))
            self.assertIn("ESZ26",answer["detail"])
            publish.assert_not_called();net.assert_not_called()
        rows=list(csv.reader(io.StringIO(self.payload.decode())))
        self.assertEqual(len([r for r in rows if r[0]=="0DTE"]),100)
        self.assertEqual(len([r for r in rows if r[0]=="Weekly"]),100)

    def test_fail_closed_and_authority(self):
        builder=Mock(return_value=(self.payload,None))
        with self.assertRaises(PermissionError):
            build_response(self.req,"friend",builder)
        builder.assert_not_called()
        for data in (b"",b"x"*(MAX_BYTES+1),"not bytes"):
            result=build_response(self.req,"admin",lambda:(data,None))
            self.assertIn("error",result);self.assertNotIn("b64",result)
        result=build_response(self.req,"admin",lambda:(self.payload,None))
        self.assertIn("N/D",result["detail"])
        self.assertEqual(FILENAME,"Serafini_Manual100.csv")
        auto={**self.req,"kind":"auto"}
        self.assertEqual(parse_request(json.dumps(auto),auto["scope"]),auto)
        self.assertIn("error",build_response(auto,"admin",lambda:(self.payload,None)))
        self.assertEqual(base64.b64decode(build_response(auto,"admin",lambda:(self.payload,{"contract":"ESZ26"}))["b64"]),self.payload)

    def test_assistente_reads_actual_feed(self):
        import sys
        sys.path.insert(0,str(Path("windows").resolve()))
        try:
            from serafini_assistente import parse_csv
            stamp,pub=parse_csv(self.payload)
            self.assertEqual(pub,self.original.now)
            self.assertLess(stamp,pub)
        finally:
            sys.path.pop(0)

    def test_existing_cloud_and_local_roles(self):
        s=Path("app.py").read_text()
        self.assertIn('if role == "admin" and asia_panel:',s)
        self.assertIn('publish(target, payload, role)',s)
        self.assertIn('render_local(role, export_context, lambda: prepare_mt4_payload(asia_panel))',s)

if __name__=="__main__":
    unittest.main()
