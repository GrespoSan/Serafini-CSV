"""Experimental, admin-only browser-to-MT4 transfer. No cloud publication."""
from base64 import b64encode
from hashlib import sha256
import json
import re
import secrets

FILENAME = "Serafini_Manual100.csv"
MAX_BYTES = 512 * 1024
KEY = "serafini_mt4_local_ui"
SESSION = "_serafini_local_session"
RESPONSE = "_serafini_local_response"
_COMPONENT = None

HTML = """
<div class="local-transfer">
  <div class="actions">
    <button id="auto" class="primary" type="button">Scarica CSV locale</button>
    <button id="cancel" type="button" hidden>Annulla invio</button>
  </div>
  <details class="alternatives"><summary>Modalità alternative</summary>
    <div class="actions">
      <button id="configure" type="button">Configura cartella MT4</button>
      <button id="send" type="button" disabled>Invio diretto</button>
      <button id="download" type="button">Download manuale</button>
    </div>
    <div id="folder" class="muted">Seleziona la cartella MQL4 → Files.</div>
  </details>
  <div id="status" role="status" aria-live="polite"></div>
  <a id="download-link" download="Serafini_Manual100.csv" hidden>Scarica Serafini_Manual100.csv</a>
</div>
"""
CSS = """
.local-transfer { font-family: var(--st-font, sans-serif); font-size: .9rem; }
.actions { display:flex; flex-wrap:wrap; gap:.45rem; align-items:center; }
button { border:1px solid var(--st-border-color, #8888); border-radius:.45rem;
  color:var(--st-text-color, inherit); background:transparent; padding:.45rem .7rem;
  cursor:pointer; font:inherit; }
button.primary { background:#18834b; border-color:#18834b; color:white; font-weight:600; }
button:disabled { opacity:.5; cursor:not-allowed; }
button[hidden],a[hidden] {display:none!important;}
.alternatives {margin:.3rem 0;} .alternatives summary {cursor:pointer;font-size:.82rem;opacity:.85;} .alternatives .actions {margin-top:.35rem;}
.muted { opacity:.8; font-size:.82rem; margin:.4rem 0; }
#status { white-space:pre-wrap; overflow-wrap:anywhere; }
#status[data-kind="ok"] {color:#25955e;} #status[data-kind="error"] {color:#ea6666;}
#download-link {display:inline-block; margin-top:.4rem;}
"""

JS = r"""
const NAME = "Serafini_Manual100.csv";
const DB = "serafini-mt4-local-v1";
const STORE = "permission";
const MAX = 512 * 1024;
const TTL = 180000;
// Page memory only. Reload/logout cannot replay a write from a saved response.
// The selected folder handle alone is optionally retained via IndexedDB.
const stateKey = Symbol.for("serafini.mt4.local.v2.page");
const S = window[stateKey] || (window[stateKey] = {
  handle:null, restoring:false, loaded:false, pending:null, scope:null,
  busy:false, message:"", kind:"", url:null, filename:null, view:null
});
const supported = () => window.isSecureContext && window.top === window.self &&
  typeof window.showDirectoryPicker === "function" && !!globalThis.crypto?.subtle;

function dbOperation(mode, fn) {
  return new Promise((resolve,reject) => {
    if (!window.indexedDB) { reject(new Error("Memoria permessi non disponibile")); return; }
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    req.onerror = () => reject(req.error);
    req.onblocked = () => reject(new Error("Memoria permessi occupata"));
    req.onsuccess = () => {
      const db=req.result;
      try {
        const tx=db.transaction(STORE,mode);
        const op=fn(tx.objectStore(STORE));
        tx.oncomplete=()=>{db.close();resolve(op.result);};
        tx.onerror=()=>{db.close();reject(tx.error);};
        tx.onabort=()=>{db.close();reject(tx.error || new Error("Operazione annullata"));};
      } catch(e) {db.close();reject(e);}
    };
  });
}
function clearDownload() {
  if(S.url) URL.revokeObjectURL(S.url);
  S.url=null;S.filename=null;
}
function paint(){
  const v=S.view;if(!v)return;
  v.auto.disabled=S.busy || !!S.pending;
  v.configure.disabled=!supported() || S.busy || !!S.pending;
  v.send.disabled=!supported() || !S.handle || S.busy || !!S.pending;
  v.download.disabled=S.busy || !!S.pending;
  v.cancel.hidden=!S.pending || S.busy;
  v.folder.textContent=!supported()
    ? "Solo alternativa locale: salva il CSV nella cartella MQL4/Files (DownloadDiretto)."
    : S.handle
      ? "Cartella selezionata: Files (deve essere quella aperta da MT4 → File → Apri cartella dati → MQL4 → Files)."
      : S.restoring ? "Verifica autorizzazione cartella…" : "Alternativa per v3.73 FileLocale: seleziona MQL4 → Files di MT4.";
  v.status.textContent=S.message;v.status.dataset.kind=S.kind;
  v.link.hidden=!S.url;
  if(S.url) {v.link.href=S.url;v.link.download=S.filename;v.link.textContent=S.filename===NAME ? "Scarica "+NAME : "Ripeti download (se bloccato)";} else v.link.removeAttribute("href");
}
function status(message,kind=""){S.message=message;S.kind=kind;paint();}
function invalidateScope(scope){
  if(S.scope!==scope){
    S.scope=scope;S.pending=null;clearDownload();S.message="";S.kind="";
  }
}
function bytesFrom(response){
  if(typeof response.b64!=="string" || response.b64.length > Math.ceil(MAX/3)*4)
    throw new Error("CSV assente o troppo grande");
  const raw=atob(response.b64);
  const bytes=Uint8Array.from(raw,c=>c.charCodeAt(0));
  if(bytes.length!==response.size || bytes.length<200 || bytes.length>MAX)
    throw new Error("Dimensione CSV incoerente");
  return bytes;
}
async function digest(bytes){
  const hash=await crypto.subtle.digest("SHA-256",bytes);
  return Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,"0")).join("");
}
async function configure(){
  if(!supported() || S.busy || S.pending)return;
  S.busy=true;paint();
  try{
    // Called directly from a genuine user click, not a server rerun.
    const handle=await window.showDirectoryPicker({id:"serafini-mt4-files", mode:"readwrite"});
    if(handle.kind!=="directory" || handle.name.toLowerCase()!=="files"){
      status("Seleziona esattamente la cartella Files dentro MQL4. Nessun file scritto.","error");return;
    }
    S.handle=handle;S.loaded=true;
    try{
      await dbOperation("readwrite",s=>s.put(handle,"folder"));
      status("Cartella autorizzata. Ora puoi premere Invio diretto (v3.73 FileLocale).","ok");
    }catch(e){
      status("Cartella autorizzata per questa pagina. Il browser non ha conservato il permesso.","ok");
    }
  }catch(e){
    status(e.name==="AbortError"?"Selezione annullata.":"Cartella non autorizzata: "+e.name,"error");
  }finally{S.busy=false;paint();}
}
async function requestWrite(kind,data,trigger){
  if(S.busy || S.pending || S.scope!==data.scope)return;
  S.busy=true;clearDownload();paint();
  try{
    let handle=null;
    if(kind==="direct"){
      if(!supported() || !S.handle)throw new Error("Configura prima la cartella MT4");
      handle=S.handle;
      // Permission request must run in the click handler before a server roundtrip.
      if(await handle.requestPermission({mode:"readwrite"})!=="granted")
        throw new Error("Permesso di scrittura non concesso");
    }
    if(S.scope!==data.scope)throw new Error("Fotografia cambiata: ripeti l'invio");
    const nonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),
      x=>x.toString(16).padStart(2,"0")).join("");
    S.pending={nonce,scope:data.scope,kind,handle,at:Date.now()};
    status("Preparazione del CSV in corso…");
    setTimeout(()=>{
      if(S.pending?.nonce===nonce){S.pending=null;status("Tempo scaduto. Premi nuovamente il pulsante.","error");}
    },TTL);
    trigger("request",JSON.stringify({nonce,scope:data.scope,kind}));
  }catch(e){S.pending=null;status("Invio non avviato: "+e.message,"error");}
  finally{S.busy=false;paint();}
}
async function accept(data){
  const r=data.response,p=S.pending;
  if(!r || !p || r.nonce!==p.nonce || r.scope!==p.scope ||
     r.scope!==data.scope || Date.now()-p.at>TTL)return;
  // Claim exactly once, including if Streamlit remounts this component.
  S.pending=null;S.busy=true;paint();
  try{
    if(r.error)throw new Error(r.error);
    const bytes=bytesFrom(r);
    if(await digest(bytes)!==r.sha256)throw new Error("SHA256 del CSV non coincidente");
    if(S.scope!==p.scope)throw new Error("Fotografia cambiata: nessun file pubblicato");
    const detail=r.detail ? " — "+r.detail : "";
    if(p.kind==="download" || p.kind==="auto"){
      S.filename=p.kind==="auto"
        ? "Serafini_MT4_"+r.sha256+"_"+p.nonce+".csv" : NAME;
      S.url=URL.createObjectURL(new Blob([bytes],{type:"text/csv;charset=utf-8"}));
      if(p.kind==="auto"){
        status("CSV verificato. Download avviato; MT4 lo leggerà solo se salvato in MQL4/Files e impostato su DownloadDiretto"+detail+
          ". Se il browser lo blocca, usa il link di ripetizione.","ok");
        S.view.link.click();
      }else{
        status("CSV legacy: premi Scarica e salvalo in MQL4 → Files (modalità FileLocale)"+detail,"ok");
      }
      return;
    }
    if(!p.handle || p.handle.name.toLowerCase()!=="files" ||
       await p.handle.queryPermission({mode:"readwrite"})!=="granted")
      throw new Error("Autorizzazione scaduta: ripeti l'invio");
    if(S.scope!==p.scope)throw new Error("Fotografia cambiata: nessun file pubblicato");
    const file=await p.handle.getFileHandle(NAME,{create:true});
    const writer=await file.createWritable({keepExistingData:false});
    try{
      await writer.write(bytes);
      if(S.scope!==p.scope)throw new Error("Fotografia cambiata: invio annullato");
      await writer.close();
    }catch(e){try{await writer.abort();}catch{}throw e;}
    const saved=await file.getFile();
    if(saved.size!==bytes.length || await digest(await saved.arrayBuffer())!==r.sha256)
      throw new Error("File scritto ma rilettura non coincidente. Ripeti l'invio.");
    status("CSV salvato e verificato in Files/"+NAME+detail+
      ". MT4 lo leggerà al prossimo controllo, se il feed è valido.","ok");
  }catch(e){status("Invio locale non riuscito: "+e.message,"error");}
  finally{S.busy=false;paint();}
}

export default function render({parentElement,data,setTriggerValue}){
  if(!data || typeof data.scope!=="string")return;
  invalidateScope(data.scope);
  const q=id=>parentElement.querySelector("#"+id);
  S.view={auto:q("auto"),configure:q("configure"),send:q("send"),download:q("download"),
    cancel:q("cancel"),folder:q("folder"),status:q("status"),link:q("download-link")};
  S.view.auto.onclick=()=>requestWrite("auto",data,setTriggerValue);
  S.view.configure.onclick=configure;
  S.view.send.onclick=()=>requestWrite("direct",data,setTriggerValue);
  S.view.download.onclick=()=>requestWrite("download",data,setTriggerValue);
  S.view.cancel.onclick=()=>{
    S.pending=null;status("Invio annullato. Nessun nuovo file scritto.");
  };
  if(supported() && !S.loaded && !S.restoring){
    S.restoring=true;
    dbOperation("readonly",s=>s.get("folder")).then(h=>{
      if(!S.handle && h?.kind==="directory" && h.name.toLowerCase()==="files")S.handle=h;
    }).catch(()=>{}).finally(()=>{S.loaded=true;S.restoring=false;paint();});
  }
  paint();void accept(data);
}
"""


def parse_request(value, scope):
    """Treat component events as untrusted; never accept paths or external URLs."""
    if not isinstance(value, str) or len(value) > 400:
        return None
    try:
        req = json.loads(value)
    except (ValueError, TypeError):
        return None
    if not isinstance(req, dict) or set(req) != {"nonce", "scope", "kind"}:
        return None
    if req["scope"] != scope or req["kind"] not in ("direct", "download", "auto"):
        return None
    if not isinstance(req["nonce"], str) or not re.fullmatch(r"[a-f0-9]{32}", req["nonce"]):
        return None
    return req


def build_response(request, role, make_payload):
    if role != "admin":
        raise PermissionError("Solo amministratore")
    result = {"nonce": request["nonce"], "scope": request["scope"]}
    try:
        payload, contract = make_payload()
        if request["kind"] == "auto" and not contract:
            raise ValueError("Basis specifico del contratto non verificato: invio automatico annullato.")
        if not isinstance(payload, bytes) or not 200 <= len(payload) <= MAX_BYTES:
            raise ValueError("CSV non valido o troppo grande")
        notes = [
            ("Basis " + contract["contract"] + " verificato" if contract else
             "Basis specifico contratto N/D: MT4 potrebbe rifiutare il feed")
        ]
        if b"gex_model," not in payload:
            notes.append("GEX N/D")
        return {**result, "b64": b64encode(payload).decode("ascii"),
                "size": len(payload), "sha256": sha256(payload).hexdigest(),
                "detail": " | ".join(notes)}
    except Exception as exc:
        # Match existing policy: no raw exception/network secret in the client.
        return {**result, "error": str(exc)[:240] if isinstance(exc, ValueError)
                else type(exc).__name__}


def render_local(role, snapshot_key, make_payload):
    """Mount only inside the existing authenticated SPX-admin section."""
    if role != "admin":
        return
    import streamlit as st
    global _COMPONENT
    if not hasattr(st.components, "v2"):
        st.warning("Invio locale richiede Streamlit 1.52 o superiore.")
        return
    if _COMPONENT is None:
        _COMPONENT = st.components.v2.component(
            "serafini_mt4_local_transfer_v2", html=HTML, css=CSS, js=JS
        )
    session = st.session_state.setdefault(SESSION, secrets.token_hex(16))
    scope = sha256((session + "|" + snapshot_key).encode()).hexdigest()
    prior = st.session_state.get(RESPONSE)
    if not isinstance(prior, dict) or prior.get("scope") != scope:
        prior = None
        st.session_state.pop(RESPONSE, None)
    result = _COMPONENT(key=KEY, data={"scope": scope, "response": prior},
                        on_request_change=lambda: None)
    req = parse_request(getattr(result, "request", None), scope)
    if req and (not prior or prior["nonce"] != req["nonce"]):
        st.session_state[RESPONSE] = build_response(req, role, make_payload)
        st.rerun()
