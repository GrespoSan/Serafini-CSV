"""Serafini local inbox v1.1. No network connections, Python standard library only."""
import csv
import hashlib
import io
import json
import logging
from logging.handlers import RotatingFileHandler
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

PATTERN = re.compile(r"Serafini_MT4_([a-f0-9]{64})_([a-f0-9]{32})(?: \([1-9][0-9]*\))?\.csv\Z")
MAX_BYTES = 512 * 1024
MAX_AGE = timedelta(minutes=30)
CLOCK_TOLERANCE = timedelta(minutes=2)

class Rejected(ValueError):
    pass

def parse_time(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise Rejected("Data UTC senza fuso orario")
    return dt.astimezone(timezone.utc)

def parse_csv(data):
    if not 200 <= len(data) <= MAX_BYTES:
        raise Rejected("Dimensione CSV non valida")
    try:
        rows = list(csv.reader(io.StringIO(data.decode("utf-8"), newline=""), strict=True))
        header = ["profile","expiry","strike_spx","price_es","net_gamma"]
        cut = rows.index(header)
        meta = {}
        for row in rows[:cut]:
            if len(row) != 2 or not row[0] or row[0] in meta:
                raise Rejected("Metadati CSV non univoci")
            meta[row[0]] = row[1]
        if (meta.get("schema"),meta.get("mode"),meta.get("profile_strikes")) != ("serafini_mt4_v4","Manuale","100"):
            raise Rejected("Feed non Serafini MT4 manuale")
        if not re.fullmatch(r"[a-f0-9]{64}", meta.get("snapshot_sha256","")):
            raise Rejected("Hash della fotografia assente")
        stamp = parse_time(meta["source_timestamp_utc"])
        pub = parse_time(meta["published_utc"])
        if stamp > pub:
            raise Rejected("Fotografia successiva alla pubblicazione")
        # Expect exactly 100 real unique prices for each of the two profiles.
        strikes = {"0DTE":set(), "Weekly":set()}
        for row in rows[cut+1:]:
            label, expiry, strike, es, gamma = row
            if label not in strikes:
                raise Rejected("Profilo non riconosciuto")
            strike, es, gamma = map(float,(strike,es,gamma))
            if not all(map(math.isfinite,(strike,es,gamma))) or strike<=0 or es<=0 or strike in strikes[label]:
                raise Rejected("Prezzo o volume non valido")
            strikes[label].add(strike)
        if any(len(x)!=100 for x in strikes.values()):
            raise Rejected("Profilo incompleto")
        return stamp, pub
    except (UnicodeError, ValueError, KeyError, TypeError, csv.Error) as exc:
        if isinstance(exc, Rejected):
            raise
        raise Rejected("CSV non valido: "+type(exc).__name__) from exc

def verify_input(path, now):
    m = PATTERN.fullmatch(path.name)
    if not m or path.is_symlink() or not path.is_file():
        raise Rejected("Nome o tipo file non autorizzato")
    if path.stat().st_size>MAX_BYTES:
        raise Rejected("File troppo grande")
    with path.open("rb") as f:
        data=f.read(MAX_BYTES+1)
    if hashlib.sha256(data).hexdigest()!=m.group(1):
        raise Rejected("SHA256 non coincidente")
    key = parse_csv(data)
    if key[1]>now+CLOCK_TOLERANCE or now-key[1]>MAX_AGE:
        raise Rejected("Pubblicazione scaduta o futura: premi nuovamente INVIA A MT4")
    return data,key

def write_atomic(target,data):
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(prefix=".serafini-",suffix=".tmp",
                                         dir=target.parent,delete=False) as f:
            tmp=Path(f.name)
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,target)
        tmp=None
        if target.read_bytes()!=data:
            raise OSError("Rilettura del file MT4 non coincidente")
    finally:
        if tmp is not None:
            try: tmp.unlink()
            except OSError: pass

def transfer(source, folder, archive, now=None):
    """Write only a verified exact-name file to MT4; never overwrite another snapshot."""
    now=now or datetime.now(timezone.utc)
    data,key=verify_input(source,now)
    # Remove browser duplicate suffix. Content hash and nonce remain unchanged.
    m=PATTERN.fullmatch(source.name)
    target=folder/("Serafini_MT4_"+m.group(1)+"_"+m.group(2)+".csv")
    if target.is_symlink():
        raise Rejected("Destinazione simbolica non autorizzata")
    if target.exists():
        if target.stat().st_size != len(data) or target.read_bytes()!=data:
            raise Rejected("File MT4 omonimo diverso; nessuna sovrascrittura")
        action="Gia presente"
    else:
        write_atomic(target,data)
        action="TRASFERITO"
    # Preserve the source in a private local archive, but only if still identical.
    if source.is_symlink() or source.stat().st_size!=len(data) or source.read_bytes()!=data:
        raise Rejected("File sorgente cambiato durante il trasferimento")
    archive.mkdir(parents=True,exist_ok=True)
    dest=archive/source.name
    if not dest.exists():
        try:
            os.replace(source,dest)
        except OSError as exc:
            import errno
            if exc.errno!=errno.EXDEV and getattr(exc,"winerror",None)!=17:
                raise
            _copy_archive(source,dest,data)
    elif not dest.is_symlink() and dest.stat().st_size==len(data) and dest.read_bytes()==data:
        source.unlink()
    else:
        raise OSError("Archivio omonimo diverso; file originale conservato")
    return action

def _copy_archive(source,dest,data):
    # Downloads may be on a different partition.
    write_atomic(dest,data)
    if source.read_bytes()==data:
        source.unlink()

def scan(inbox,folder,archive,reported):
    for source in sorted(inbox.glob("Serafini_MT4_*.csv")):
        if not PATTERN.fullmatch(source.name):
            continue
        sig=None
        try:
            sig=(source.stat().st_size,source.stat().st_mtime_ns)
            if reported.get(source.name)==sig:
                continue
            action=transfer(source,folder,archive)
            logging.info("%s: %s",action,source.name)
            reported.pop(source.name,None)
        except Rejected as exc:
            logging.warning("Ignorato %s: %s",source.name,exc)
            if sig is not None: reported[source.name]=sig
        except OSError as exc:
            # Browser or MT4 may still hold the file. Retry on the next poll.
            logging.warning("Riprovo %s: %s",source.name,type(exc).__name__)

def main():
    home=Path(__file__).resolve().parent
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s",
      handlers=[RotatingFileHandler(home/"stato.log",maxBytes=512_000,backupCount=1,encoding="utf-8")])
    config=json.loads((home/"config.json").read_text(encoding="utf-8"))
    inbox=Path(config["downloads"])
    folder=Path(config["mt4_files"])
    if folder.name.lower()!="files" or folder.parent.name.lower()!="mql4" or not folder.is_dir() or not inbox.is_dir():
        logging.error("Cartella non valida. Eseguire di nuovo INSTALLA."); return
    if inbox.resolve()==folder.resolve():
        logging.error("Cartella download e MT4 devono essere separate.");return
    # Prevent multiple watchers after another installation or Windows logon.
    import msvcrt
    with open(home/"assistente.lock","a+b") as lock:
        lock.seek(0,2)
        if lock.tell()==0: lock.write(b"0");lock.flush()
        lock.seek(0)
        try: msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError: return
        logging.info("Assistente v1.1 attivo. Cartella MT4: %s",folder)
        reported={}
        while True:
            try:
                scan(inbox,folder,home/"ricevuti",reported)
            except Exception:
                logging.exception("Controllo cartella fallito; riprovo.")
            time.sleep(2)

if __name__=="__main__":
    main()
