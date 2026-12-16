"""Check, from this machine, whether each government API can be reached and answers as expected.
Read-only: nothing is saved, and e-Jal is only checked for reachability (no AI run is started).

    python manage.py check_apis
"""
import json
import urllib.error
import urllib.parse
import urllib.request

from django.core.management.base import BaseCommand

from integrations import clients, codes
from workflow import masters


def probe(url, method="GET", headers=None, data=None, timeout=25):
    req = urllib.request.Request(url, method=method, data=data, headers={"User-Agent": clients.USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(400_000)
    except urllib.error.HTTPError as e:
        return e.code, e.read(2000)


class Command(BaseCommand):
    help = "Check that the government APIs are reachable from this machine"

    def line(self, ok, name, msg):
        self.stdout.write(f"{'OK  ' if ok else 'FAIL'}  {name:28} {msg}")

    def handle(self, *a, **o):
        cfg, gp = clients.config(), next((p["code"] for p in masters.panchayats(masters.BLOCK["code"]) if p["active"]), None)
        self.stdout.write(f"Modes: " + ", ".join(f"{s}={clients.mode(s)}" for s in clients.SOURCES))
        # 1. estimates
        try:
            st, body = probe(cfg["estimates"] + "?Scode=" + masters.STATE["code"])
            n = body.count(b"<template ")
            self.line(st == 200 and n > 0, "Estimates (Model Sharing)", f"HTTP {st}, {n} templates for state {masters.STATE['code']}")
        except Exception as e:  # noqa: BLE001
            self.line(False, "Estimates (Model Sharing)", str(e))
        # 2. e-Jal: an empty POST must be refused with 400 (key accepted) - no AI run starts
        try:
            st, body = probe(cfg["ejal"], "POST", {"X-API-Key": cfg["ejal_key"], "Content-Type": "application/json"}, b"{}")
            msg = {400: "reachable (empty test request refused as expected)", 401: "key missing (set EJAL_API_KEY)", 403: "key rejected"}.get(st, body[:120].decode("utf-8", "replace"))
            self.line(st == 400, "e-Jal recommended works", f"HTTP {st}, {msg}")
        except Exception as e:  # noqa: BLE001
            self.line(False, "e-Jal recommended works", str(e))
        # 3. eGramSwaraj: the example from the API document
        try:
            st, body = probe(cfg["egramswaraj"].rstrip("/") + "/23/134252/2024")
            rows = json.loads(body or b"[]")
            self.line(st == 200 and isinstance(rows, list), "eGramSwaraj assets", f"HTTP {st}, {len(rows) if isinstance(rows, list) else '?'} rows (document example GP)")
        except Exception as e:  # noqa: BLE001
            self.line(False, "eGramSwaraj assets", str(e))
        # 4. Jal Shakti: the example from the API document
        try:
            h, q = {}, {"LGD_StateId": 9, "LGD_PanchayatId": 78171}
            clients.jalshakti_auth(cfg, q, h)
            st, body = probe(cfg["jalshakti"] + "?" + urllib.parse.urlencode(q), headers=h)
            p = json.loads(body or b"{}")
            self.line(bool(p.get("Status")), "Jal Shakti water sources", f"HTTP {st}, {p.get('Message')}")
        except Exception as e:  # noqa: BLE001
            self.line(False, "Jal Shakti water sources", str(e))
        # 5. NRIS: get a token only (no work ID is created)
        try:
            clients.nris_token(force=True)
            self.line(True, "NRIS (assets, work IDs)", "token received (Generate Token API)" if not cfg["nris_token"] else "fixed token set (not checked)")
        except Exception as e:  # noqa: BLE001
            self.line(False, "NRIS (assets, work IDs)", str(e)[:200])
        # 6. NREGA permissible works (375 works with state limits): reads the state's list, saves nothing
        try:
            rows = clients.parse_works(clients._post_json(cfg["works"], {"State_Code": masters.STATE["code"]}, clients.works_headers(cfg)))
            self.line(bool(rows), "Permissible works (NREGA)", f"{len(rows)} works for state {masters.STATE['code']}")
        except Exception as e:  # noqa: BLE001
            self.line(False, "Permissible works (NREGA)", str(e)[:200])
        # LGD codes
        if gp:
            try:
                codes.lgd_for_gp(gp)
                self.line(True, "LGD codes", f"loaded for {gp}")
            except LookupError as e:
                self.line(False, "LGD codes", str(e))
