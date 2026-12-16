# ruff: noqa: E501, B905  (long SQL literals; host python3 is 3.9, so no zip(strict=))
"""Stage 8 evidence: N campaigns published through the worker pool under injected faults.
    python3 scripts/probes/stage8_reliability_500.py [N=50] [--fail-rate F] [--rl-duty D] [--drop-duty D] [--kill-worker]
Defaults give ~28% observed faults. `make probe-reliability` (N=500, 3 workers) uses the defaults;
`make probe-reliability-hard` raises the levels and adds --kill-worker: once ~30% of entries are
settled, one worker container is `docker kill`ed and left dead, the others must finish after its
job lease expires. Needs `make up` with >=2 workers for --kill-worker.

Fault mix (the fake platform has one global switch each, so a controller thread flips them in
short random windows while the workers run):
  failure_rate 0.15 constant      -> 15% of fresh requests get 503
  rate_limit window  (~20% duty)  -> 429 + Retry-After 1
  drop_response window (~20% duty)-> platform stores the post, replies after 7s; the adapter times
                                     out at 5s, so the reply is lost (the duplicate-causing case)
The *observed* mix is computed from /_stats and printed; nothing is assumed.
Duplicates, counted two ways:
  platform: posts per idempotency key in /_posts (>1 = duplicate)
  database: social_post_entries rows sharing an idempotency_key or a platform_post_id
Outcomes: delivered; failed (attempts exhausted, a legal outcome); stuck (entry not terminal); LOST (job not
done/failed after settling, or an entry marked failed that the platform actually holds); duplicates.
Exit 1 on any duplicate, stuck or lost entry, or if the run cannot settle. Resets the switches at the end.
"""

import argparse
import os
import random
import re
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stage3_tester as T

ap = argparse.ArgumentParser()
ap.add_argument("n", nargs="?", type=int, default=50)
ap.add_argument("--fail-rate", type=float, default=0.15)
ap.add_argument("--rl-duty", type=float, default=0.20)
ap.add_argument("--drop-duty", type=float, default=0.20)
ap.add_argument("--kill-worker", action="store_true")
ARGS = ap.parse_args()
N, FAIL_RATE, RL_DUTY, DROP_DUTY = ARGS.n, ARGS.fail_rate, ARGS.rl_duty, ARGS.drop_duty
KILL_AT = 0.30
kill_info = {}
SETTLE_TIMEOUT = max(300, N * 4)
LEASE_S = 30  # app/config.py job_lease_seconds
stop = threading.Event()
windows = Counter()


def controller():
    rnd = random.Random()
    while not stop.is_set():
        rl, dr = rnd.random() < RL_DUTY, rnd.random() < DROP_DUTY
        windows["429"] += rl
        windows["drop"] += dr
        windows["ticks"] += 1
        try:
            T.ctl(
                {
                    "rate_limit": {"enabled": rl, "retry_after_seconds": 1},
                    "drop_response": {"enabled": dr, "delay_seconds": 7},
                }
            )
        except Exception as e:  # keep injecting; the platform is the thing under test
            print("controller:", type(e).__name__)
        stop.wait(0.3)


def worker_ids():
    out = subprocess.run(
        ["docker", "compose", "ps", "-q", "worker"], capture_output=True, text=True, check=True
    )
    return out.stdout.split()


def inflight_job(cid):
    """Job id the container claimed but has not finished (from its own log), else None."""
    log = subprocess.run(
        ["docker", "logs", "--tail", "200", cid], capture_output=True, text=True
    ).stderr
    last = None
    for line in log.splitlines():
        m = re.search(r"job (\d+) (claimed|done|failed|pending|raised)", line)
        if m:
            last = (m.group(1), m.group(2))
    return last[0] if last and last[1] in ("claimed", "raised") else None


def kill_one_worker(settled_now):
    ids = worker_ids()
    pick, job = ids[0], None
    for cid in ids:  # prefer a worker that is mid-job, so the crash really orphans a lease
        j = inflight_job(cid)
        if j:
            pick, job = cid, j
            break
    subprocess.run(["docker", "kill", pick], check=True, capture_output=True)
    kill_info.update(
        container=pick[:12],
        workers_before=len(ids),
        settled_at_kill=settled_now,
        job=job,
        t=time.time(),
    )
    print(
        f"KILLED worker {pick[:12]} at {settled_now}/{N} settled; in-flight job: {job}; left dead"
    )


def main():
    t_start = time.time()
    T.reset()
    T.ctl({"failure_rate": FAIL_RATE})
    print(f"creating {N} single-platform campaigns")
    plats = ["instagram", "x"]

    def mk(i):
        return T.campaign([plats[i % 2]])[0]

    with ThreadPoolExecutor(8) as ex:
        cids = list(ex.map(mk, range(N)))
    lo, hi = min(cids), max(cids)
    print(f"campaigns {lo}..{hi}; publishing with faults on")
    ctl_t = threading.Thread(target=controller, daemon=True)
    ctl_t.start()
    t_pub = time.time()

    def pub(cid):
        s, _ = T.publish(cid)
        return s

    with ThreadPoolExecutor(8) as ex:
        codes = Counter(ex.map(pub, cids))
    print("publish enqueue status codes:", dict(codes))

    where = f"campaign_id between {lo} and {hi}"
    jwhere = f"kind='publish_campaign' and (payload->>'campaign_id')::int between {lo} and {hi}"
    settled = False
    while time.time() - t_pub < SETTLE_TIMEOUT:
        if ARGS.kill_worker and not kill_info:
            done_now = int(
                T.psql(
                    f"select count(*) from social_post_entries where {where} and status in ('published','failed')"
                )
            )
            if done_now >= KILL_AT * N:
                kill_one_worker(done_now)
        active = int(
            T.psql(f"select count(*) from jobs where {jwhere} and status in ('pending','running')")
        )
        pubg = int(
            T.psql(
                f"select count(*) from social_post_entries where {where} and status='publishing'"
            )
        )
        if active == 0 and pubg == 0:
            settled = True
            break
        time.sleep(3)
    # settled or not, stop injecting, and give leftovers a moment to resolve on a healthy platform
    stop.set()
    ctl_t.join()
    T.reset()
    if not settled:
        print(f"NOT SETTLED after {SETTLE_TIMEOUT}s; reporting what is there")
    secs = time.time() - t_pub
    if kill_info.get("job"):
        row = T.psql(f"select status||'|'||attempts from jobs where id={int(kill_info['job'])}")
        kill_info["job_final"] = row

    # ---- database view
    st = Counter(
        {
            k: int(v)
            for k, v in (
                r.split("|")
                for r in T.psql(
                    f"select status||'|'||c from (select status, count(*) c from social_post_entries where {where} group by status) x"
                ).splitlines()
                if r
            )
        }
    )
    jobs = Counter(
        {
            k: int(v)
            for k, v in (
                r.split("|")
                for r in T.psql(
                    f"select status||'|'||c from (select status, count(*) c from jobs where {jwhere} group by status) x"
                ).splitlines()
                if r
            )
        }
    )
    n_entries = int(T.psql(f"select count(*) from social_post_entries where {where}"))
    with_post = int(
        T.psql(
            f"select count(*) from social_post_entries where {where} and platform_post_id is not null"
        )
    )
    dup_key_db = int(
        T.psql(
            f"select count(*) from (select idempotency_key from social_post_entries where {where} and idempotency_key is not null group by 1 having count(*)>1) x"
        )
    )
    dup_pid_db = int(
        T.psql(
            f"select count(*) from (select platform_post_id from social_post_entries where {where} and platform_post_id is not null group by 1 having count(*)>1) x"
        )
    )
    dup_camp_db = int(
        T.psql(
            f"select count(*) from (select campaign_id, platform from social_post_entries where {where} group by 1,2 having count(*)>1) x"
        )
    )
    failed_keys = set(
        T.psql(
            f"select idempotency_key from social_post_entries where {where} and status='failed' and idempotency_key is not null"
        ).splitlines()
    )
    keys = {
        k
        for k in T.psql(
            f"select idempotency_key from social_post_entries where {where}"
        ).splitlines()
        if k
    }
    att = Counter(
        int(a)
        for a in T.psql(f"select attempts from social_post_entries where {where}").splitlines()
    )

    # ---- platform view (reset above cleared control only if we had not read yet, so read before: see note)
    return dict(
        t_start=t_start,
        secs=secs,
        st=st,
        jobs=jobs,
        n_entries=n_entries,
        with_post=with_post,
        dup_key_db=dup_key_db,
        dup_pid_db=dup_pid_db,
        dup_camp_db=dup_camp_db,
        keys=keys,
        att=att,
        failed_keys=failed_keys,
        settled=settled,
        codes=codes,
    )


if __name__ == "__main__":
    # /_control/reset also clears the platform logs, so snapshot them before main() resets.
    snap = {}
    orig_reset = T.reset
    calls = {"n": 0}

    def reset_keep_logs():
        calls["n"] += 1
        if calls["n"] > 1:  # the final reset: snapshot logs first
            snap["posts"] = T.http("GET", T.F + "/_posts")[1]
            snap["stats"] = T.http("GET", T.F + "/_stats")[1]["post_requests"]
        orig_reset()

    T.reset = reset_keep_logs
    r = main()
    posts, reqs = snap["posts"], snap["stats"]
    per_key_posts = Counter(p["idempotency_key"] for p in posts)
    dup_keys_plat = {k: c for k, c in per_key_posts.items() if c > 1}
    real = [q for q in reqs if q["status"] != 401 and q["idempotency_key"] in r["keys"]]
    per_key_req = Counter(q["idempotency_key"] for q in real)
    sc = Counter(q["status"] for q in real)
    total_req = len(real)
    orphan = [k for k in per_key_posts if k not in r["keys"]]
    delivered = r["with_post"]
    failed = r["st"].get("failed", 0)
    stuck = r["st"].get("publishing", 0) + r["st"].get("draft", 0) + r["st"].get("queued", 0)

    def pct(c):
        return f"{100 * c / total_req:.1f}%" if total_req else "n/a"

    # /_stats logs only the final status. A dropped reply shows up as the platform answering 201 to the
    # same key more than once: the first call stored the post (reply lost), the retry got the stored reply.
    replays = sum(
        1
        for k in per_key_req
        if sum(q["status"] == 201 for q in real if q["idempotency_key"] == k) >= 2
    )
    dups = len(dup_keys_plat) + r["dup_key_db"] + r["dup_pid_db"] + r["dup_camp_db"]
    print()
    print("=" * 60)
    print(f"RELIABILITY SUMMARY  N={N} campaigns (1 platform each), {r['secs']:.0f}s publish phase")
    print("=" * 60)
    print(f"entries created               {r['n_entries']}")
    print(f"delivered (has platform post) {delivered}")
    print(f"  entry status counts         {dict(r['st'])}")
    print(f"failed (attempts exhausted)   {failed}   (legal outcome)")
    print(f"stuck (publishing/draft)      {stuck}")
    print(f"job status counts             {dict(r['jobs'])}")
    print(f"settled before timeout        {r['settled']}")
    print(f"platform posts total          {len(posts)}   (orphans not in DB: {len(orphan)})")
    print(f"duplicate keys, platform log  {len(dup_keys_plat)}")
    print(
        f"duplicate keys, DB            {r['dup_key_db']}  (platform_post_id dup: {r['dup_pid_db']}, campaign+platform dup: {r['dup_camp_db']})"
    )
    print(f"max requests per key          {max(per_key_req.values()) if per_key_req else 0}")
    print(f"requests per key histogram    {dict(sorted(Counter(per_key_req.values()).items()))}")
    print(
        f"keys answered 201 more than once {replays}  (lost reply, retry served from the idempotency store)"
    )
    print(f"platform requests (post log)  {total_req}  statuses {dict(sorted(sc.items()))}")
    dup201 = sum(
        max(0, sum(1 for q in real if q["idempotency_key"] == k and q["status"] == 201) - 1)
        for k in per_key_req
    )
    print(
        f"observed fault share          {pct(total_req - sc.get(201, 0) + dup201)}  (429 {pct(sc.get(429, 0))}, 503 {pct(sc.get(503, 0))}, replayed-201 {pct(dup201)})"
    )
    print(
        f"controller windows            {windows['ticks']} ticks, 429 on {windows['429']}, drop on {windows['drop']}"
    )
    print(f"attempts per entry histogram  {dict(sorted(r['att'].items()))}")
    # lost: a job neither done nor failed after settling, or an entry marked failed that the platform holds
    lost_jobs = sum(c for k, c in r["jobs"].items() if k not in ("done", "failed"))
    ff_keys = [k for k in per_key_posts if k in r["failed_keys"]]
    false_failed = len(ff_keys)
    for k in ff_keys:
        reqs_k = [(q["status"]) for q in real if q["idempotency_key"] == k]
        print(
            f"  FALSE-FAILED key {k[:12]}: platform holds {per_key_posts[k]} post; request statuses in order {reqs_k}"
        )
        print(
            "   ",
            T.psql(
                f"select 'entry '||id||' campaign '||campaign_id||' status '||status||' attempts '||attempts||' err '||coalesce(last_error,'') from social_post_entries where idempotency_key='{k}'"
            ),
        )
    lost = lost_jobs + false_failed
    print(f"lost: jobs not terminal        {lost_jobs}")
    print(f"lost: failed but on platform   {false_failed}")
    if ARGS.kill_worker:
        killed = bool(kill_info)
        print(
            f"worker killed                 {killed}  {({k: v for k, v in kill_info.items() if k != 't'}) if killed else '(run settled before 30% mark)'}"
        )
        if killed:
            print(
                f"seconds from kill to settle   {time.time() - kill_info['t']:.0f}  (job lease {LEASE_S}s)"
            )
    verdict = (
        dups == 0
        and stuck == 0
        and lost == 0
        and r["settled"]
        and (not ARGS.kill_worker or bool(kill_info))
    )
    print(
        f"RESULT: {'PASS' if verdict else 'FAIL'}  delivered={delivered} failed_max_attempts={failed} stuck={stuck} lost={lost} duplicates={dups} settled={r['settled']}"
    )
    sys.exit(0 if verdict else 1)
