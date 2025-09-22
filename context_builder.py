# context_bolton.py — contextualizer bolt-on for Semodius
# Bootstraps into stack and writes summaries into self_thoughts.db

import os, sqlite3, threading, time, json, traceback
from datetime import datetime
from flask import Blueprint, request, jsonify, Response

APP_NAME = "Context"
VER = "1.0.0"

# Path to self_thoughts DB (adjust if your stack stores it elsewhere)
SELF_THOUGHTS_DB = os.environ.get("SELF_THOUGHTS_DB", r"D:\Semodius\self_thoughts.db")

# Flask blueprint
_CTX = Blueprint("context", __name__, url_prefix="/context")

# ------------- DB helper -------------
def _init_db():
    con = sqlite3.connect(SELF_THOUGHTS_DB)
    cur = con.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS self_thoughts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thought_text TEXT,
            created_at TEXT,
            source TEXT
        )
    """)
    con.commit()
    con.close()

def log_context(summary:str, source:str="context_builder"):
    """Insert a summarized thought into self_thoughts.db"""
    try:
        con = sqlite3.connect(SELF_THOUGHTS_DB)
        cur = con.cursor()
        cur.execute("INSERT INTO self_thoughts (thought_text, created_at, source) VALUES (?,?,?)",
                    (summary, datetime.utcnow().isoformat(), source))
        con.commit()
        con.close()
        print(f"[{APP_NAME}] Logged summary → {summary[:60]}...")
    except Exception as e:
        print(f"[{APP_NAME}] DB insert error:", e)

# ------------- Summarizer (dummy for now) -------------
def summarize_text(text:str, max_len:int=200) -> str:
    """
    Replace with a real summarizer if you have one (e.g. BART, Pegasus).
    For now, we just truncate / simplify.
    """
    text = text.strip().replace("\n", " ")
    if len(text) > max_len:
        return text[:max_len] + "..."
    return text


# ------------- Work queue for background processing -------------
_queue = []
_lock = threading.Lock()

def enqueue(text:str, source:str="context_feed"):
    with _lock:
        _queue.append((text, source))

def _worker_loop():
    while True:
        try:
            if not _queue:
                time.sleep(1)
                continue
            with _lock:
                text, source = _queue.pop(0)
            summary = summarize_text(text)
            log_context(summary, source)
        except Exception as e:
            print(f"[{APP_NAME}] worker error:", e)
            traceback.print_exc()
            time.sleep(2)

# ------------- API routes -------------
@_CTX.post("/add")
def add_text():
    """
    POST {"text": "...", "source": "BookX"}
    Queues text for summarization + storage into self_thoughts.db
    """
    data = request.get_json(force=True, silent=True) or {}
    text = (data.get("text") or "").strip()
    source = data.get("source") or "context_feed"
    if not text:
        return jsonify({"ok": False, "error": "missing text"}), 400
    enqueue(text, source)
    return jsonify({"ok": True, "queued": len(text)})

@_CTX.get("/recent")
def recent():
    """
    Return last N summaries from self_thoughts.db
    """
    limit = int(request.args.get("limit", 10))
    con = sqlite3.connect(SELF_THOUGHTS_DB)
    cur = con.cursor()
    cur.execute("SELECT thought_text, created_at, source FROM self_thoughts ORDER BY id DESC LIMIT ?", (limit,))
    rows = [{"text": r[0], "at": r[1], "source": r[2]} for r in cur.fetchall()]
    con.close()
    return jsonify({"ok": True, "rows": rows})


# ------------- Assets: CSS -------------
_ASSETS_CSS = r"""
:root {
  --ctx-bg:#0b0f14; --ctx-ink:#e6edf3; --ctx-muted:#9aa4ad; --ctx-line:#1e2633;
}
.ctx-btn{
  padding:6px 10px; border-radius:10px; border:1px solid var(--ctx-line);
  background:rgba(138,180,255,.12); color:#cfe0ff; font-weight:800; cursor:pointer;
}
#context-shell{
  position:fixed; top:140px; right:20px; z-index:2147483600; display:none;
  background:rgba(11,15,20,.97); border:1px solid var(--ctx-line); border-radius:12px;
  padding:12px; width:320px; font-size:13px; color:var(--ctx-ink);
}
#context-shell.on{ display:block }
.ctx-row{ margin-bottom:8px; padding:6px; border-bottom:1px solid var(--ctx-line) }
.ctx-src{ font-size:11px; color:var(--ctx-muted) }
"""

# ------------- Assets: JS -------------
_ASSETS_JS = r"""
(() => {
  if (window.__ctxInjected) return; window.__ctxInjected = true;
  const BTN_ID = 'context-btn';

  function ensureShell(){
    let el = document.getElementById('context-shell');
    if (el) return el;
    el = document.createElement('div'); el.id='context-shell';
    el.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px">
        <strong>Context</strong>
        <button id="ctx-close">×</button>
      </div>
      <div id="ctx-body">Loading…</div>
    `;
    document.body.appendChild(el);
    el.querySelector('#ctx-close').onclick = ()=> el.classList.remove('on');
    return el;
  }

  async function refreshSummaries(){
    const b=document.getElementById('ctx-body');
    try{
      const r=await fetch('/context/recent?limit=20'); const j=await r.json();
      if(!j.ok){ b.textContent="Error"; return; }
      if(!j.rows.length){ b.textContent="(no summaries yet)"; return; }
      b.innerHTML = j.rows.map(r=>`
        <div class="ctx-row">
          <div>${r.text}</div>
          <div class="ctx-src">${r.source} — ${r.at}</div>
        </div>`).join("");
    }catch(e){ b.textContent="Err: "+e; }
  }

function placeButton(){
  if(document.getElementById(BTN_ID)) return;
  const b=document.createElement('button'); 
  b.className='ctx-btn'; 
  b.id=BTN_ID; 
  b.textContent='Context';

  b.onclick=()=>{ 
    const s=ensureShell(); 
    s.classList.add('on'); 
    refreshSummaries(); 
    setInterval(refreshSummaries,6000); 
  };

  // Place third row right side
  b.style.position='fixed'; 
  b.style.top='96px'; 
  b.style.right='20px'; 
  b.style.zIndex=2147483600;

  document.body.appendChild(b);
}

  placeButton();
})();
"""

# ------------- Asset routes -------------
@_CTX.get("/assets.css")
def assets_css():
    return Response(_ASSETS_CSS, mimetype="text/css")

@_CTX.get("/assets.js")
def assets_js():
    return Response(_ASSETS_JS, mimetype="application/javascript")

# ------------- Injector hook -------------
def _inject_assets(resp: Response) -> Response:
    try:
        ct = (resp.headers.get("Content-Type") or "").lower()
        if "text/html" not in ct:
            return resp
        if request.path.startswith("/context/"):
            return resp
        html = resp.get_data(as_text=True)
        if "<!-- CONTEXT_ASSETS -->" in html:
            return resp
        snippet = f"""
<!-- CONTEXT_ASSETS -->
<link rel="stylesheet" href="/context/assets.css?v={VER}">
<script src="/context/assets.js?v={VER}"></script>
"""
        i = html.lower().rfind("</body>")
        html = (html[:i] + snippet + html[i:]) if i != -1 else (html + snippet)
        resp.set_data(html)
        return resp
    except Exception:
        return resp

# ------------- Mount hook -------------
def _mount_on(app):
    if getattr(app, "_context_installed", False):
        return
    _init_db()
    app.register_blueprint(_CTX)
    @app.after_request
    def _after(resp): return _inject_assets(resp)
    app._context_installed = True
    print(f"[{APP_NAME}] mounted at /context")

# auto-arm on Flask init
try:
    import flask as _fl
    _orig_init = _fl.Flask.__init__
    def _patched_init(self, *a, **k):
        _orig_init(self, *a, **k)
        try:
            _mount_on(self)
        except Exception as e:
            print(f"[{APP_NAME}] mount error: {e}")
    if getattr(_fl.Flask, "_context_patched", None) != True:
        _fl.Flask.__init__ = _patched_init
        _fl.Flask._context_patched = True
        print(f"[{APP_NAME}] init hook armed.")
except Exception as e:
    print(f"[{APP_NAME}] failed to arm init hook: {e}")

def mount(app): _mount_on(app)

# ------------- Standalone runner -------------
if __name__ == "__main__":
    from flask import Flask
    app = Flask("ContextStandalone")
    _mount_on(app)
    threading.Thread(target=_worker_loop, daemon=True).start()
    print(f"[{APP_NAME}] standalone at http://127.0.0.1:5597")
    app.run(host="0.0.0.0", port=5597, debug=False)


