"""Local authenticated CaseDesk workflow with synthetic accounts only."""
import argparse
from contextlib import closing
from getpass import getpass
from hashlib import pbkdf2_hmac
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
import json
from secrets import compare_digest, token_bytes, token_urlsafe
import sqlite3
import time
from uuid import uuid4

from app import Handler, ROOT, investigate

ACCOUNTS = {"member-a": "pending", "member-b": "posted", "reviewer": None}
PASSWORD_ITERATIONS = 600_000
DB = ROOT / "portal.sqlite3"


def password_hash(password, salt):
    return pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)


def configure_accounts(db):
    credentials = []
    for username in ACCOUNTS:
        while True:
            password = getpass(f"Choose a demo password for {username}: ")
            if not 12 <= len(password) <= 128:
                print("Use 12 to 128 characters.")
                continue
            if any(compare_digest(password_hash(password, salt), digest)
                   for _, salt, digest in credentials):
                print("Use a different password for each account.")
                continue
            if password != getpass("Confirm password: "):
                print("Passwords do not match.")
                continue
            salt = token_bytes(16)
            credentials.append((username, salt, password_hash(password, salt)))
            break
    with db:
        db.executemany("INSERT OR REPLACE INTO accounts VALUES (?,?,?)", credentials)
        db.execute("DELETE FROM sessions")
    print("Demo accounts configured. Start the portal with py -3 portal.py.")


class Portal(Handler):
    def reply(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; frame-ancestors 'none'; "
                         "script-src 'self'; style-src 'self' 'unsafe-inline'")
        if getattr(self, "cookie", None):
            self.send_header("Set-Cookie", self.cookie)
        self.end_headers()
        self.wfile.write(body)

    def dispatch(self, method):
        self.cookie = None
        assets = {"/": ("portal.html", "text/html; charset=utf-8"),
                  "/portal.js": ("portal.js", "application/javascript")}
        if method == "GET" and self.path in assets:
            filename, kind = assets[self.path]
            return self.reply(200, (ROOT / filename).read_bytes(), kind)

        data = {}
        if method == "POST":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096 or self.headers.get_content_type() != "application/json":
                    raise ValueError()
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError()
            except (ValueError, UnicodeError):
                return self.send_json(400, {"error": "Send a valid JSON request."})

        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        token = cookie["case_session"].value if "case_session" in cookie else ""
        now = int(time.time())
        if data.get("decision") not in ("approved", "needs_information"):
            decision = None
        else:
            decision = data["decision"]
        with closing(sqlite3.connect(DB, timeout=10)) as db, db:
            row = db.execute("SELECT username FROM sessions WHERE token=? AND expires>?",
                             (token, now)).fetchone()
            username = row[0] if row else None
            if method == "POST" and self.path == "/api/login":
                candidate, password = data.get("username"), data.get("password")
                if not isinstance(candidate, str) or not isinstance(password, str) or len(password) > 128:
                    return self.send_json(401, {"error": "Incorrect demo credentials."})
                credentials = db.execute("SELECT salt, digest FROM accounts WHERE username=?",
                                         (candidate,)).fetchone()
                salt, digest = credentials or (bytes(16), bytes(32))
                if not compare_digest(password_hash(password, salt), digest) or not credentials:
                    return self.send_json(401, {"error": "Incorrect demo credentials."})
                new_token = token_urlsafe(32)
                db.execute("DELETE FROM sessions WHERE expires<=? OR token=?", (now, token))
                db.execute("INSERT INTO sessions VALUES (?,?,?)", (new_token, candidate, now + 3600))
                db.commit()
                self.cookie = f"case_session={new_token}; Path=/; Max-Age=3600; HttpOnly; SameSite=Strict"
                return self.send_json(200, {"username": candidate})
            if not username:
                return self.send_json(401, {"error": "Sign in with a demo account."})
            if method == "POST" and self.path == "/api/logout":
                db.execute("DELETE FROM sessions WHERE token=?", (token,))
                db.commit()
                self.cookie = "case_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"
                return self.send_json(200, {})
            if method == "GET" and self.path == "/api/me":
                return self.send_json(200, {"username": username})
            if method == "POST" and self.path == "/api/investigate":
                scenario = ACCOUNTS[username]
                if not scenario:
                    return self.send_json(403, {"error": "Only a member can open a dispute."})
                trace = []
                result = investigate(scenario, None, trace.append)
                case_id = uuid4().hex
                status = "awaiting_review" if result["status"] == "review" else "explained"
                db.execute("INSERT INTO disputes VALUES (?,?,?,?,?)",
                           (case_id, username, status, json.dumps(result), now))
                db.execute("INSERT INTO audit VALUES (?,?,?,?)", (case_id, username, status, now))
                db.commit()
                return self.send_json(200, {"id": case_id, **result, "trace": trace})
            if method == "GET" and self.path == "/api/cases":
                query = "SELECT id, owner, status, evidence FROM disputes"
                params = ()
                if username != "reviewer":
                    query += " WHERE owner=?"
                    params = (username,)
                cases = []
                for case_id, owner, status, evidence in db.execute(query + " ORDER BY created DESC, rowid DESC", params):
                    events = db.execute("SELECT actor, action, created FROM audit WHERE case_id=? ORDER BY rowid",
                                        (case_id,)).fetchall()
                    cases.append({"id": case_id, "owner": owner, "status": status,
                                  "result": json.loads(evidence), "audit": events})
                return self.send_json(200, cases)
            if method == "POST" and self.path == "/api/review":
                if username != "reviewer":
                    return self.send_json(403, {"error": "Reviewer access is required."})
                case_id = data.get("id")
                if not isinstance(case_id, str) or not decision:
                    return self.send_json(400, {"error": "Invalid decision."})
                count = db.execute("UPDATE disputes SET status=? WHERE id=? AND status='awaiting_review'",
                                   (decision, case_id)).rowcount
                if not count:
                    return self.send_json(409, {"error": "Case unavailable or already reviewed."})
                db.execute("INSERT INTO audit VALUES (?,?,?,?)", (case_id, username, decision, now))
                db.commit()
                return self.send_json(200, {"status": decision})
            return self.send_json(404, {"error": "Endpoint unavailable."})

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--setup", action="store_true", help="Set or reset individual demo passwords")
    args = parser.parse_args()
    with closing(sqlite3.connect(DB)) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (username TEXT PRIMARY KEY, salt BLOB NOT NULL, digest BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, username TEXT, expires INTEGER);
            CREATE TABLE IF NOT EXISTS disputes (id TEXT PRIMARY KEY, owner TEXT, status TEXT,
                evidence TEXT, created INTEGER);
            CREATE TABLE IF NOT EXISTS audit (case_id TEXT, actor TEXT, action TEXT, created INTEGER);
        """)
        if args.setup:
            configure_accounts(db)
            return
        if db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] != len(ACCOUNTS):
            parser.exit(1, "Configure your demo accounts first: py -3 portal.py --setup\n")
    with ThreadingHTTPServer(("127.0.0.1", args.port), Portal) as server:
        print(f"CaseDesk Portal running at http://127.0.0.1:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
