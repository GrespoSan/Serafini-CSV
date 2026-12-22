from datetime import datetime, date
from daily_research_export import *
sha="x"*64
upload=datetime(2026,12,22,11,20,tzinfo=ROME)
panel={"day":date(2026,12,22),"snapshot":{"symbol":"SPX","timestamp":"2026-12-22 08:45:00","_import_provenance":{"timestamp_utc_converted":True,"original_csv_sha256":sha}},"research_core":{"net":-20,"call":80,"put":100,"profiles":2,"strikes":100},"es_spx_basis":45,"reference_spx":6800,"research_es_quote":{"price":6860,"symbol":"ESZ26","source":"YAHOO","observed_utc":"2026-12-22T08:45:00+00:00"}}
pre=build_row(panel,sha,upload)
post_panel={**panel,"snapshot":{**panel["snapshot"],"timestamp":"2026-12-22 08:48:00"}}
post=build_row(post_panel,sha,upload)
assert post[3].startswith("2026-12-22T09:48") and post[4].startswith("2026-12-22T11:20")
later_quote={**post_panel,"research_es_quote":{**panel["research_es_quote"],"observed_utc":"2026-12-22T10:20:00+00:00"}}
assert build_row(later_quote,sha,upload)[14]==""
try: build_row({**panel,"snapshot":{**panel["snapshot"],"timestamp":"2026-12-21 21:00:00"}},sha,upload)
except ValueError: pass
else: raise AssertionError("Previous day source accepted")
assert pre[2]=="PRE 09:46" and post[2]=="POST 09:46"
assert build_row({**panel,"snapshot":{**panel["snapshot"],"timestamp":"2026-12-22 08:46:00"}},sha,upload)[2]=="POST 09:46"
assert pre[12]==6845 and pre[14]==6860
class Fake:
    def __init__(self):self.rows=[];self.cells={}
    def ensure_audit(self):pass
    def read(self, area, render="FORMATTED_VALUE"):
        if "A2:J" in area:return [r[:10] for r in self.rows]
        if "A17:A18" in area:return [["Net Gamma totale pre 09:46"],["Net Gamma totale post 09:46"]]
        if "1:1" in area:return [["Data seduta","22/12/2026"]]
        return self.cells.get(area,[])
    def append(self,area,row):self.rows.append(row)
    def write(self,area,rows):self.cells[area]=rows
f=Fake()
try: publish(f,pre,"friend",True)
except PermissionError: pass
else: raise AssertionError("friend accepted")
assert not f.rows
publish(f,pre,"admin",True)
publish(f,pre,"admin",True)
assert len(f.rows)==1 and f.cells["'Diario'!B17"]==[[-20.0]]
f.cells["'Diario'!B18"]=[[999]]
publish(f,post,"admin",True)
assert len(f.rows)==2 and f.cells["'Diario'!B18"]==[[999]]
try:build_row({**panel,"es_spx_basis":None},sha,upload)
except ValueError:pass
else:raise AssertionError("missing ES basis")
print("OK: authorization, cutoff, ES price, dedupe, preserve occupied cells, missing basis")
