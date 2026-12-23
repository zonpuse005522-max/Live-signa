"""
Live BIG/SMALL control website
- The DKWIN9 page fills the viewer background.
- A floating signal box appears above it.
- Admin changes the signal at /admin; viewers are read-only.
Run: pip install flask && python live_signal_server.py
"""

import os
import threading
from functools import wraps
from datetime import datetime

from flask import Flask, jsonify, redirect, render_template_string, request, session, url_for

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "replace-this-flask-secret-before-deploying")
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

# Set a strong ADMIN_PASSWORD environment variable before public deployment.
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "change-me-123")

_state = {"signal": "WAIT", "updated_at": "Not set"}
_state_lock = threading.Lock()
_viewers = {}

VIEWER_PAGE = r"""
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Live Signal</title>
<style>
*{box-sizing:border-box}
html,body{margin:0;width:100%;height:100%;overflow:hidden;background:#080b14;font-family:Arial,sans-serif}
#game-site{position:fixed;inset:0;width:100%;height:100%;border:0;background:#fff;z-index:0}
.signal-panel{
 position:fixed;z-index:5;top:12px;left:50%;transform:translateX(-50%);
 width:min(92vw,390px);padding:13px 16px 12px;text-align:center;
 color:#eef3ff;background:rgba(10,16,29,.91);backdrop-filter:blur(12px);
 -webkit-backdrop-filter:blur(12px);border:1px solid rgba(148,163,184,.42);
 border-radius:17px;box-shadow:0 10px 34px rgba(0,0,0,.38)
}
.brand{font-size:12px;font-weight:800;letter-spacing:1.5px;color:#b9cdf5}
.mode{font-size:10px;color:#a8b4c9;margin-top:3px}
#signal{margin:9px 0 5px;padding:11px 8px;border-radius:11px;
 font-size:clamp(27px,7vw,39px);font-weight:900;letter-spacing:2px;
 color:#e2e8f0;background:#263244}
#signal.BIG{background:#123d2a;color:#65e99a}
#signal.SMALL{background:#472020;color:#ff8585}
#signal.WAIT{background:#263244;color:#e2e8f0}
#time{font-size:10px;color:#a8b4c9}
@media(max-width:480px){.signal-panel{top:8px;padding:10px 12px}.brand{font-size:11px}#signal{margin:7px 0 4px;padding:9px}}
</style>
</head>
<body>
<iframe id="game-site"
 src="https://dkwin4.com/#/register?invitationCode=284662118520"
 title="DKWIN9 game website" allow="fullscreen"></iframe>

<div class="signal-panel" aria-live="polite">
 <div class="brand">LIVE SIGNAL BOARD</div>
 <div class="mode">VIEWER MODE · READ ONLY</div>
 <div id="signal" class="WAIT">WAIT</div>
 <div id="time">Waiting for admin signal…</div>
</div>

<script>
async function refresh(){
 try{
  const response=await fetch('/api/state',{cache:'no-store'});
  if(!response.ok) throw new Error('status');
  // Heartbeat lets the server estimate currently active viewer browsers.
  fetch('/api/heartbeat',{method:'POST',cache:'no-store'}).catch(()=>{});
  const data=await response.json();
  const signal=document.getElementById('signal');
  signal.textContent=data.signal;
  signal.className=data.signal;
  document.getElementById('time').textContent='Last update: '+data.updated_at;
 }catch(error){
  document.getElementById('time').textContent='Connection issue · reconnecting…';
 }
}
refresh();
setInterval(refresh,1000);
</script>
</body>
</html>
"""

ADMIN_PAGE = r"""
<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Admin Control</title>
<style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:#080b14;color:#eef3ff;font-family:Arial,sans-serif}
.card{width:min(92vw,460px);padding:26px;border:1px solid #26334c;border-radius:22px;background:#111827;text-align:center}
h1{font-size:22px}.muted{color:#9aa9c2;font-size:13px}
input{width:100%;padding:13px;margin:10px 0;background:#080b14;color:white;border:1px solid #34425d;border-radius:10px}
button{border:0;border-radius:12px;padding:16px 10px;font-size:18px;font-weight:800;cursor:pointer;width:100%;margin:7px 0}
.big{background:#14532d;color:#86efac}.small{background:#7f1d1d;color:#fecaca}.wait{background:#334155;color:#fff}
.row{display:grid;grid-template-columns:1fr 1fr;gap:10px}.notice{color:#fca5a5;font-size:13px}.ok{color:#86efac}
a{color:#93c5fd}.current{margin:18px 0;font-size:14px;color:#cbd5e1}
</style></head><body><main class="card">
<h1>ADMIN CONTROL PANEL</h1><p class="muted">Only the admin can change the public signal.</p>
{% if not logged_in %}
<form method="post" action="/admin/login">
<input type="password" name="password" placeholder="Admin password" required>
<button class="wait" type="submit">LOGIN</button>
</form>
{% if error %}<p class="notice">{{error}}</p>{% endif %}
{% else %}
<p class="current">Current signal: <strong>{{signal}}</strong></p>
<p class="current">VIEWERS ONLINE: <strong class="ok">{{viewer_count}}</strong></p>
<p class="muted">Approximate active viewers (recent page activity).</p>
<form method="post" action="/admin/set">
<div class="row"><button class="big" name="signal" value="BIG">BIG</button><button class="small" name="signal" value="SMALL">SMALL</button></div>
<button class="wait" name="signal" value="WAIT">WAIT</button>
</form>
<p class="ok">{{message}}</p>
<form method="post" action="/admin/logout"><button class="wait" style="font-size:14px;padding:10px">LOG OUT</button></form>
{% endif %}
<p class="muted">Viewer page: <a href="/">open signal board</a></p>
</main></body></html>
"""


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("admin"))
        return fn(*args, **kwargs)
    return wrapper


@app.get("/")
def viewer():
    return render_template_string(VIEWER_PAGE)


@app.get("/api/state")
def api_state():
    with _state_lock:
        return jsonify(dict(_state))


@app.post("/api/heartbeat")
def viewer_heartbeat():
    # Session cookie identifies one browser session without exposing viewer details.
    viewer_id = session.get("viewer_id")
    if not viewer_id:
        import secrets
        viewer_id = secrets.token_urlsafe(16)
        session["viewer_id"] = viewer_id
    now = datetime.now().timestamp()
    with _state_lock:
        _viewers[viewer_id] = now
        stale = [key for key, seen in _viewers.items() if now - seen > 60]
        for key in stale:
            _viewers.pop(key, None)
    return ("", 204)


@app.get("/admin")
def admin():
    now = datetime.now().timestamp()
    with _state_lock:
        current = _state["signal"]
        active_count = sum(1 for seen in _viewers.values() if now - seen < 15)
    return render_template_string(ADMIN_PAGE, logged_in=session.get("is_admin", False),
                                  signal=current, viewer_count=active_count,
                                  message="", error="")


@app.post("/admin/login")
def admin_login():
    if request.form.get("password", "") == ADMIN_PASSWORD:
        session["is_admin"] = True
        return redirect(url_for("admin"))
    return render_template_string(ADMIN_PAGE, logged_in=False, signal="WAIT",
                                  message="", error="Incorrect password."), 401


@app.post("/admin/set")
@admin_required
def set_signal():
    signal = request.form.get("signal", "")
    if signal not in {"BIG", "SMALL", "WAIT"}:
        return "Invalid signal", 400
    with _state_lock:
        _state["signal"] = signal
        _state["updated_at"] = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    return redirect(url_for("admin"))


@app.post("/admin/logout")
@admin_required
def admin_logout():
    session.clear()
    return redirect(url_for("admin"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=False)
