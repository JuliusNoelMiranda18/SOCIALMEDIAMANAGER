# ruff: noqa: E501, B905  (long SQL literals; host python3 is 3.9, so no zip(strict=))
"""Stage 8 evidence: forged, tampered, expired and replayed delivery callbacks are all rejected.
    python3 scripts/probes/stage8_webhook_attack.py [REQUESTS_PER_KIND=10] [--replay-wait 310]
Host python3, stdlib only. Needs `make up`. Takes ~6 minutes: the real-replay step waits for real.
Never prints the webhook secret or any signature.

Phases
 0 setup   platform callbacks go to a local capture server (one genuine signed callback is kept),
           then forged_signature=true so ~40 entries sit at `publishing` with a platform_post_id
 1 attack  16 attack kinds x N randomized requests over 8 threads against POST /webhook/social-delivery
           -> every one must be 400; webhook_events unchanged; every target entry still `publishing`
 2 control valid signed `delivered` for 20 other entries -> 200 applied (published); resend -> 200 duplicate
 3 replay  the captured genuine callback, resent unchanged after > 300 s of real waiting -> 400
 4 checks  no 5xx; one `webhook rejected` log line per rejected request; no secret/signature in any
           log or response; api healthy
Exit 1 on any non-400 attack, new attack row, state change, 5xx, log mismatch, leak or unhealthy api.
"""

import argparse
import hashlib
import hmac
import json
import os
import random
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stage3_tester as T

ap = argparse.ArgumentParser()
ap.add_argument("per_kind", nargs="?", type=int, default=10)
ap.add_argument("--replay-wait", type=int, default=310)
ARGS = ap.parse_args()
URL = T.B + "/webhook/social-delivery"
DEFAULT_HOOK = "http://api:8000/webhook/social-delivery"
N_ATTACK_TARGETS, N_CONTROLS = 20, 20
FAILS = []
RUN = "atk%d" % int(time.time())


def check(name, ok, detail=""):
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else "  " + detail))
    if not ok:
        FAILS.append(name)


# ---- secret: memory only -------------------------------------------------------------------
SECRET = subprocess.run(
    [
        "docker",
        "compose",
        "exec",
        "-T",
        "api",
        "python",
        "-c",
        "from app.config import settings; print(settings.webhook_secret)",
    ],
    capture_output=True,
    text=True,
    check=True,
).stdout.strip()
assert SECRET
SEEN_SIGS = (
    set()
)  # every signature value we ever send or capture; grepped for in logs, never printed


def sign(secret, ts, raw):
    s = hmac.new(secret.encode(), str(ts).encode() + b"." + raw, hashlib.sha256).hexdigest()
    SEEN_SIGS.add(s)
    return s


def post(raw, headers):
    """-> (status, body text). Never raises on HTTP errors."""
    h = {"Content-Type": "application/json"}
    h.update({k: v for k, v in headers.items() if v is not None})
    req = urllib.request.Request(URL, raw, h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")
    except Exception as e:  # connection reset etc: reported as 'err'
        return "err:" + type(e).__name__, ""


def body_json(pid, status="delivered", ts=None, event_id=None, **over):
    d = {
        "event_id": event_id or "%s-%s" % (RUN, random.getrandbits(48)),
        "post_id": pid,
        "status": status,
        "timestamp": ts,
    }
    d.update(over)
    return json.dumps(d).encode()


# ---- attack kinds: each fn(rnd, pid) -> (raw, headers) -------------------------------------
def now():
    return int(time.time())


def a_wrong_sig(r, pid):
    ts = now()
    return body_json(pid, ts=ts), {"X-Timestamp": str(ts), "X-Signature": "0" * 64}


def a_wrong_secret(r, pid):
    ts = now()
    raw = body_json(pid, ts=ts)
    other = "%032x" % r.getrandbits(128)
    assert other != SECRET
    return raw, {"X-Timestamp": str(ts), "X-Signature": sign(other, ts, raw)}


def a_body_1byte(r, pid):
    ts = now()
    raw = bytearray(body_json(pid, ts=ts))
    sig = sign(SECRET, ts, bytes(raw))
    i = r.randrange(len(raw))
    raw[i] = raw[i] ^ (1 << r.randrange(7))
    return bytes(raw), {"X-Timestamp": str(ts), "X-Signature": sig}


def a_stale(r, pid):
    ts = now() - r.randint(330, 3600)
    raw = body_json(pid, ts=ts)
    return raw, {"X-Timestamp": str(ts), "X-Signature": sign(SECRET, ts, raw)}


def a_future(r, pid):
    ts = now() + r.randint(330, 3600)
    raw = body_json(pid, ts=ts)
    return raw, {"X-Timestamp": str(ts), "X-Signature": sign(SECRET, ts, raw)}


def a_missing_sig(r, pid):
    ts = now()
    return body_json(pid, ts=ts), {"X-Timestamp": str(ts)}


def a_missing_ts(r, pid):
    ts = now()
    raw = body_json(pid, ts=ts)
    return raw, {"X-Signature": sign(SECRET, ts, raw)}


def a_hdr_ts_ne_body_ts(r, pid):  # signature valid over (header ts, body); body says another time
    hts = now()
    raw = body_json(pid, ts=hts - r.randint(1, 200))
    return raw, {"X-Timestamp": str(hts), "X-Signature": sign(SECRET, hts, raw)}


def a_swapped_body(r, pid):  # valid signature of a DIFFERENT body
    ts = now()
    other = body_json(pid, ts=ts, event_id="other-%s" % r.getrandbits(32))
    sig = sign(SECRET, ts, other)
    return body_json(pid, ts=ts), {"X-Timestamp": str(ts), "X-Signature": sig}


def a_rewritten_ts(r, pid):  # valid signature for an older ts, header ts rewritten to now
    ts0 = now() - r.randint(10, 250)
    raw = body_json(pid, ts=ts0)
    return raw, {"X-Timestamp": str(now()), "X-Signature": sign(SECRET, ts0, raw)}


def a_bad_sig_format(r, pid):
    ts = now()
    raw = body_json(pid, ts=ts)
    good = sign(SECRET, ts, raw)
    sig = r.choice(
        [
            "",
            " ",
            "   ",
            "zzzz" * 16,
            "not-hex!" * 8,
            good[:32],
            good[:-1],
            good.upper(),
            good + "00",
            "ab" * 2500,
            "\t",
        ]
    )
    return raw, {"X-Timestamp": str(ts), "X-Signature": sig}


def a_bad_ts_format(
    r, pid
):  # signed validly over the odd timestamp string, so only its format is attacked
    ts = now()
    raw = body_json(pid, ts=ts)
    t = r.choice(
        [
            "abc",
            "-5",
            "-%d" % ts,
            "%d.5" % ts,
            "%d.0" % ts,
            "9" * 30,
            "1_000",
            "0x10",
            "+%d" % ts,
            "%de3" % ts,
            "\u00b2\u00b3",  # latin-1 only: http.client cannot encode other non-ASCII header values
            "1" * 13,
            " %d" % ts,
            "%d " % ts,
        ]
    )
    return raw, {"X-Timestamp": t, "X-Signature": sign(SECRET, t, raw)}


def _signed(pid, raw_body, ts=None):
    ts = ts or now()
    return raw_body, {"X-Timestamp": str(ts), "X-Signature": sign(SECRET, ts, raw_body)}


def a_signed_bad_json(r, pid):
    return _signed(
        pid,
        r.choice(
            [
                b"{not json",
                b"",
                b"null",
                b"[]",
                b'"str"',
                b"\xff\xfe\x00bin",
                b"{" * 500,
                b'{"event_id":',
            ]
        ),
    )


def a_signed_bad_status(r, pid):
    ts = now()
    st = r.choice(["hacked", "", "DELIVERED", "published", None, 1, True, ["delivered"]])
    return _signed(pid, body_json(pid, status=st, ts=ts), ts)


def a_signed_wrong_types(r, pid):
    ts = now()
    over = r.choice(
        [
            {"post_id": 12345},
            {"post_id": None},
            {"post_id": ""},
            {"post_id": ["x"]},
            {"event_id": ["a"]},
            {"event_id": 7},
            {"event_id": ""},
            {"event_id": "e" * 201},
            {"event_id": "nul\u0000byte"},
            {"timestamp": str(ts)},
            {"timestamp": float(ts)},
            {"timestamp": True},
            {"timestamp": None},
        ]
    )
    d = {
        "event_id": "%s-%s" % (RUN, r.getrandbits(48)),
        "post_id": pid,
        "status": "delivered",
        "timestamp": ts,
    }
    d.update(over)
    return _signed(pid, json.dumps(d).encode(), ts)


KINDS = [
    ("wrong_signature_zeros", a_wrong_sig),
    ("wrong_secret_signature", a_wrong_secret),
    ("body_changed_1_byte", a_body_1byte),
    ("stale_timestamp", a_stale),
    ("future_timestamp", a_future),
    ("missing_X-Signature", a_missing_sig),
    ("missing_X-Timestamp", a_missing_ts),
    ("header_ts_ne_body_ts", a_hdr_ts_ne_body_ts),
    ("swapped_body", a_swapped_body),
    ("valid_sig_ts_rewritten", a_rewritten_ts),
    ("bad_signature_format", a_bad_sig_format),
    ("bad_timestamp_format", a_bad_ts_format),
    ("signed_invalid_json", a_signed_bad_json),
    ("signed_invalid_status", a_signed_bad_status),
    ("signed_wrong_types", a_signed_wrong_types),
]
# The 16th row of the table is the real replay (phase 3).


# ---- capture server for one genuine platform callback --------------------------------------
CAPTURED = []


class Cap(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        CAPTURED.append(
            (
                self.rfile.read(n),
                self.headers.get("X-Timestamp"),
                self.headers.get("X-Signature"),
                time.time(),
            )
        )
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


def entries_ready(cids, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        n = T.psql(
            "select count(*) from social_post_entries where campaign_id in (%s) and platform_post_id is not null"
            % ",".join(map(str, cids))
        )
        if int(n) == len(cids):
            return
        time.sleep(0.5)
    raise SystemExit("entries never got a platform_post_id")


def make_entries(n):
    cids = []
    for _ in range(n):
        cid, _p = T.campaign(["instagram"])
        T.publish(cid)
        cids.append(cid)
    entries_ready(cids)
    rows = T.psql(
        "select campaign_id||'|'||platform_post_id from social_post_entries where campaign_id in (%s) order by campaign_id"
        % ",".join(map(str, cids))
    )
    return [x.split("|") for x in rows.splitlines()]


def statuses(pids):
    q = (
        "select status, count(*) from social_post_entries where platform_post_id in (%s) group by 1"
        % ",".join("'%s'" % p for p in pids)
    )
    return dict((a.split("|")[0], int(a.split("|")[1])) for a in T.psql(q).splitlines())


def n_events():
    return int(T.psql("select count(*) from webhook_events"))


def logs(service, since):
    return subprocess.run(
        ["docker", "compose", "logs", "--no-color", "--since", since, service],
        capture_output=True,
        text=True,
    ).stdout


def main():
    t_start = time.time()
    T.reset()
    # phase 0
    srv = ThreadingHTTPServer(("0.0.0.0", 0), Cap)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        T.ctl({"forged_signature": False, "webhook_url": "http://host.docker.internal:%d/" % port})
        make_entries(1)
        end = time.time() + 20
        while not CAPTURED and time.time() < end:
            time.sleep(0.2)
        check("captured one genuine platform callback", len(CAPTURED) == 1)
        if not CAPTURED:
            return
        cap_raw, cap_ts, cap_sig, cap_at = CAPTURED[0]
        SEEN_SIGS.add(cap_sig)
        cap_post = json.loads(cap_raw)["post_id"]
        print(
            "captured callback timestamp is a real platform-signed one; replay will be sent unchanged"
        )
        T.ctl({"forged_signature": True, "webhook_url": DEFAULT_HOOK})
        targets = make_entries(N_ATTACK_TARGETS)
        controls = make_entries(N_CONTROLS)
        time.sleep(4)  # forged platform callbacks have arrived and been rejected
    finally:
        srv.shutdown()
        T.reset()
    tpids = [p for _, p in targets]
    cpids = [p for _, p in controls]
    check(
        "setup: attack targets sit at publishing",
        statuses(tpids) == {"publishing": N_ATTACK_TARGETS},
        str(statuses(tpids)),
    )
    check(
        "setup: control entries sit at publishing",
        statuses(cpids) == {"publishing": N_CONTROLS},
        str(statuses(cpids)),
    )
    check(
        "setup: captured replay target still publishing",
        statuses([cap_post]) == {"publishing": 1},
        str(statuses([cap_post])),
    )
    log_since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time()))
    rows0 = n_events()
    print("webhook_events rows before attacks: %d" % rows0)

    # phase 1
    jobs = []
    rnd = random.Random()
    for name, fn in KINDS:
        for _ in range(ARGS.per_kind):
            jobs.append((name, fn, rnd.choice(tpids), random.Random(rnd.getrandbits(64))))
    rnd.shuffle(jobs)
    table = defaultdict(Counter)
    others = []
    bodies = []
    lock = threading.Lock()

    def attack(j):
        name, fn, pid, r = j
        raw, hdr = fn(r, pid)
        st, txt = post(raw, hdr)
        with lock:
            table[name]["sent"] += 1
            if st == 400:
                table[name]["got400"] += 1
            else:
                table[name]["other"] += 1
                others.append((name, st, txt[:120]))
            if isinstance(st, int) and st >= 500:
                table[name]["5xx"] += 1
            bodies.append(txt)

    with ThreadPoolExecutor(8) as ex:
        list(ex.map(attack, jobs))
    rows1 = n_events()
    after = statuses(tpids)

    # phase 2: controls
    ctl_ok = Counter()
    ctl_events = []
    for pid in cpids:
        ev = "%s-ctl-%s" % (RUN, pid[-8:])
        ctl_events.append(ev)
        ts = now()
        raw = body_json(pid, ts=ts, event_id=ev)
        hdr = {"X-Timestamp": str(ts), "X-Signature": sign(SECRET, ts, raw)}
        s1, t1 = post(raw, hdr)
        s2, t2 = post(raw, hdr)
        bodies += [t1, t2]
        ctl_ok["applied"] += (s1, json.loads(t1).get("result") if s1 == 200 else None) == (
            200,
            "applied",
        )
        ctl_ok["duplicate"] += (s2, json.loads(t2).get("result") if s2 == 200 else None) == (
            200,
            "duplicate",
        )
    ctl_rows = int(
        T.psql("select count(*) from webhook_events where event_id like '%s-ctl-%%'" % RUN)
    )
    ctl_dups = int(
        T.psql(
            "select count(*) from (select event_id from webhook_events where event_id like '%s-ctl-%%' group by 1 having count(*)>1) x"
            % RUN
        )
    )
    ctl_status = statuses(cpids)

    # phase 3: genuine replay after a real wait
    wait_until = cap_at + ARGS.replay_wait
    print(
        "waiting for real until captured callback is %ds old (now %ds)..."
        % (ARGS.replay_wait, time.time() - cap_at),
        flush=True,
    )
    while time.time() < wait_until:
        time.sleep(5)
    age = int(time.time() - int(cap_ts))
    rs, rt = post(cap_raw, {"X-Timestamp": cap_ts, "X-Signature": cap_sig})
    bodies.append(rt)
    replay_after = statuses([cap_post])
    rows2 = n_events()
    table["real_replay_after_%ds" % ARGS.replay_wait]["sent"] += 1
    table["real_replay_after_%ds" % ARGS.replay_wait]["got400" if rs == 400 else "other"] += 1
    if rs != 400:
        others.append(("real_replay", rs, rt[:120]))
    time.sleep(2)

    # phase 4: cross-checks
    api_log = logs("api", log_since)
    all_logs = api_log + logs("fake-platform", log_since) + logs("worker", log_since)
    rej_lines = sum(1 for ln in api_log.splitlines() if "webhook rejected:" in ln)
    leak_secret = SECRET in all_logs or any(SECRET in b for b in bodies)
    leak_sig = [s for s in SEEN_SIGS if s in all_logs or any(s in b for b in bodies)]
    five = sum(c["5xx"] for c in table.values())
    try:
        health = T.http("GET", T.B + "/health")
    except Exception:
        health = (0, None)
    health_ok = health[0] == 200

    hdr = "%-28s %5s %8s %6s" % ("attack kind", "sent", "got 400", "other")
    print("\nWEBHOOK ATTACK PER-KIND TABLE\n" + hdr + "\n" + "-" * len(hdr))
    for name in [k for k, _ in KINDS] + [k for k in table if k.startswith("real_replay")]:
        c = table[name]
        print("%-28s %5d %8d %6d" % (name, c["sent"], c["got400"], c["other"]))
    tot_sent = sum(c["sent"] for c in table.values())
    tot_400 = sum(c["got400"] for c in table.values())
    for o in others[:10]:
        print("NOT 400: %s -> %s %s" % o)

    check("every attack request got 400", tot_400 == tot_sent, "%d of %d" % (tot_400, tot_sent))
    check("no new webhook_events row from attacks", rows1 == rows0, "%d -> %d" % (rows0, rows1))
    check(
        "no attack-sent event_id stored",
        int(
            T.psql(
                "select count(*) from webhook_events where event_id like '%s-%%' and event_id not like '%s-ctl-%%'"
                % (RUN, RUN)
            )
        )
        == 0,
    )
    check(
        "all attack target entries still publishing",
        after == {"publishing": N_ATTACK_TARGETS},
        str(after),
    )
    check("controls: valid events 200 applied", ctl_ok["applied"] == N_CONTROLS, str(ctl_ok))
    check("controls: resend 200 duplicate", ctl_ok["duplicate"] == N_CONTROLS, str(ctl_ok))
    check(
        "controls: 1 row per event_id, entries published",
        ctl_rows == N_CONTROLS and ctl_dups == 0 and ctl_status == {"published": N_CONTROLS},
        "%s %s %s" % (ctl_rows, ctl_dups, ctl_status),
    )
    check("replay waited > 300 s (real clock): captured age %ds" % age, age > 300, str(age))
    check(
        "real replay -> 400, no new row, entry still publishing",
        rs == 400 and rows2 == rows1 + N_CONTROLS and replay_after == {"publishing": 1},
        "%s rows %d->%d %s" % (rs, rows1, rows2, replay_after),
    )
    check("no 5xx anywhere", five == 0, str(five))
    check(
        "one 'webhook rejected' log line per rejected request",
        rej_lines == tot_400,
        "%d lines vs %d rejected" % (rej_lines, tot_400),
    )
    check("secret not in any log or response", not leak_secret)
    check(
        "no signature in any log or response",
        not leak_sig,
        "%d signature values found" % len(leak_sig),
    )
    check("api healthy after", health_ok, str(health))

    print("\nWEBHOOK ATTACK SUMMARY")
    print(
        "attack requests sent          %d (%d kinds x %d, plus 1 real replay)"
        % (tot_sent, len(KINDS), ARGS.per_kind)
    )
    print("answered 400                  %d" % tot_400)
    print(
        "answered other                %d  %s"
        % (tot_sent - tot_400, dict(Counter(str(o[1]) for o in others)))
    )
    print("5xx                           %d" % five)
    print(
        "webhook_events rows           before attacks %d, after attacks %d (attacks added %d)"
        % (rows0, rows1, rows1 - rows0)
    )
    print("attack target entries         %s (want all publishing)" % after)
    print(
        "real replay                   captured callback age %ds when resent unchanged -> HTTP %s"
        % (age, rs)
    )
    print(
        "controls                      %d applied, %d duplicate of %d; entries %s; rows per event_id 1"
        % (ctl_ok["applied"], ctl_ok["duplicate"], N_CONTROLS, ctl_status)
    )
    print("'webhook rejected' log lines  %d (rejected requests %d)" % (rej_lines, tot_400))
    print(
        "secret in logs/responses      %s; signatures in logs/responses %d"
        % ("YES" if leak_secret else "no", len(leak_sig))
    )
    print("api healthy after             %s" % health_ok)
    print("wall time                     %ds" % (time.time() - t_start))
    print("RESULT: %s" % ("FAIL " + "; ".join(FAILS) if FAILS else "PASS"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        T.reset()
    sys.exit(rc)
