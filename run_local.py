"""Run the VGPP MVP on a laptop WITHOUT Docker (for local testing only).

    python run_local.py            -> open http://localhost:6036/vbgramg/vgpp/
    python run_local.py check      -> only test the government APIs (uses .env), then stop
    python run_local.py manage load_location_codes <file>  -> run any manage.py command on the laptop database

It does what the two Docker containers do:
  1. prepares the SQLite database and demo accounts (backend/local_var/), then starts the Django API on 127.0.0.1:8000;
  2. serves the web pages from frontend/html at /vbgramg/vgpp/ and passes /vbgramg/vgpp/api/ on to the API (what nginx does).
Stop with Ctrl+C. Delete backend/local_var/ to start again with an empty database.
"""
import http.server
import os
import posixpath
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
HTML = ROOT / "frontend" / "html"
WEB_PORT = int(os.environ.get("VGPP_WEB_PORT", "6036"))
API_PORT = int(os.environ.get("VGPP_API_PORT", "8000"))
API = f"http://127.0.0.1:{API_PORT}"
PFX = "/vbgramg/vgpp/"
# VGPP_LOCAL_VAR: another folder for the database and files (e.g. a throw-away copy for testing)
VAR = Path(os.environ.get("VGPP_LOCAL_VAR") or BACKEND / "local_var")

env = dict(os.environ)
# Read .env (API keys, live/sample mode) the way Docker does; values already set in the shell win.
if (ROOT / ".env").exists():
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        k, sep, v = line.strip().partition("=")
        if sep and k and not k.startswith("#"):
            env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
env.update({
    "VGPP_VAR_DIR": str(VAR),
    "DJANGO_DEBUG": "0",
    "DJANGO_SECURE_COOKIES": "0",  # plain http on this laptop
    "DJANGO_ALLOWED_HOSTS": "localhost,127.0.0.1",
    "DJANGO_CSRF_TRUSTED_ORIGINS": f"http://localhost:{WEB_PORT},http://127.0.0.1:{WEB_PORT}",
    "PYTHONUNBUFFERED": "1",
})
(VAR / "db").mkdir(parents=True, exist_ok=True)
(VAR / "media").mkdir(parents=True, exist_ok=True)


def manage(*args, **kw):
    return subprocess.run([sys.executable, "manage.py", *args], cwd=BACKEND, env=env, check=True, **kw)


print("Preparing the database and demo accounts ...")
manage("migrate", "--noinput")
manage("seed_demo")
# District, Block and Panchayat logins. DEMO ONLY: data/demo_users.csv holds plain passwords; delete it before production.
users_csv = env.get("VGPP_USERS_CSV") or str(BACKEND / "data" / "demo_users.csv")
if os.path.exists(users_csv):
    manage("load_users", users_csv)
if sys.argv[1:2] == ["manage"]:  # python run_local.py manage <command> ... -> run a manage.py command on the laptop database
    sys.exit(subprocess.run([sys.executable, "manage.py", *sys.argv[2:]], cwd=BACKEND, env=env).returncode)
if sys.argv[1:] == ["check"]:  # python run_local.py check -> test the government APIs with the .env settings, then stop
    subprocess.run([sys.executable, "manage.py", "check_apis"], cwd=BACKEND, env=env)
    sys.exit(0)
api = subprocess.Popen([sys.executable, "manage.py", "runserver", f"127.0.0.1:{API_PORT}", "--noreload"], cwd=BACKEND, env=env)
time.sleep(2)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPENER = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _proxy(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else None
        req = urllib.request.Request(API + self.path, data=body, method=self.command)
        for k, v in self.headers.items():
            if k.lower() not in ("content-length", "connection"):
                req.add_header(k, v)
        try:
            r = OPENER.open(req, timeout=120)
        except urllib.error.HTTPError as e:
            r = e
        data = r.read()
        self.send_response(getattr(r, "status", None) or r.code)
        for k, v in r.headers.items():
            if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith(PFX + "api/"):
            return self._proxy()
        if self.path in ("/", PFX[:-1]):
            self.send_response(302)
            self.send_header("Location", PFX)
            self.end_headers()
            return
        return super().do_GET()

    do_POST = do_PUT = do_DELETE = do_PATCH = _proxy

    def end_headers(self):
        # pages, scripts and styles: always ask for the newest copy, so a code update shows without a hard refresh
        if not self.path.startswith(PFX + "api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def translate_path(self, path):
        path = path.split("?")[0].split("#")[0]
        if not path.startswith(PFX):
            return str(HTML / "__none__")
        rel = posixpath.normpath(path[len(PFX):] or "index.html").lstrip("/")
        if rel.startswith(".."):
            return str(HTML / "__none__")
        full = HTML / rel
        return str(full / "index.html" if full.is_dir() else full)


def stop(*_):
    api.terminate()
    sys.exit(0)


signal.signal(signal.SIGINT, stop)
print(f"\nVGPP is running:  http://localhost:{WEB_PORT}/vbgramg/vgpp/")
print("Demo users: sureli_planner, kanker_block, kanker_district  (password: demo-password)")
print("Press Ctrl+C to stop.\n")
try:
    http.server.ThreadingHTTPServer(("127.0.0.1", WEB_PORT), Handler).serve_forever()
finally:
    api.terminate()
