"""Build an offline HTML report from completed drills, never from simulated tests."""
import json
from datetime import datetime
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def completed(entries):
    """Include standalone drills and verified, serial watcher runs."""
    attempt = {}
    for row in entries:
        event = row["event"]
        if event in {"failure_injected", "manual_restore", "stopped"}:
            attempt = {}
        if event in ("ready", "repeat_verified"):
            yield row
            attempt = {}
        elif event == "alert_cleared":
            if all(k in attempt for k in ("failure_injected", "alert_received",
                                          "crash_detected", "watch_recovered")):
                start = datetime.fromisoformat(attempt["failure_injected"]["time"])
                detected = datetime.fromisoformat(attempt["crash_detected"]["time"])
                detection = (detected-start).total_seconds()
                recovery = attempt["watch_recovered"]["recovery_seconds"]
                yield dict(time=row["time"], detection_seconds=detection,
                           recovery_seconds=recovery, total_seconds=detection+recovery,
                           verified=True)
            attempt = {}
        else:
            attempt[event] = row


def render(rows):
    cards = []
    for row in reversed(rows):
        detect = float(row["detection_seconds"])
        recover = float(row["recovery_seconds"])
        width = 100 * detect / max(detect + recover, 0.01)
        stamp = escape(row["time"][:19].replace("T", " "))
        badge = "Watcher · alert fired and cleared" if row.get("verified") else "Standalone drill"
        if row.get("event") == "repeat_verified":
            badge = f"Continuous watcher · cycle {int(row['cycle'])} · products verified"
        badge = escape(row.get("workload", "demo-web")) + " · " + badge
        cards.append(f"""
        <article><small>{badge}</small><header>{stamp} UTC <strong>{row['total_seconds']:.2f} s total</strong></header>
        <div class="bar"><div style="width:{width:.2f}%"></div></div>
        <footer><span>Detection &nbsp; {detect:.2f} s</span>
        <span>Recovery &nbsp; {recover:.2f} s</span></footer></article>""")
    return """<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Kubernetes recovery lab</title>
    <style>
    body{max-width:780px;margin:6vh auto;background:#f5f7fa;color:#182d40;
    font:16px/1.5 system-ui;padding:0 5vw}h1{font-size:clamp(27px,5vw,44px);
    letter-spacing:-.04em;margin:10px 0}small{font-weight:700;letter-spacing:.13em;color:#13665e}
    article{background:white;padding:24px;margin:16px 0;border:1px solid #dce3ea;border-radius:14px}
    header,footer{display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px}
    .bar{background:#168678;height:18px;border-radius:5px;overflow:hidden;margin:18px 0 10px}
    .bar div{height:100%;background:#385dc1}span{color:#294fa9;font-weight:600}
    span+span{color:#13665e}p{color:#495c70}article{font-variant-numeric:tabular-nums}
    </style><main><small>MINIKUBE &nbsp; / &nbsp; LOCAL SERVICES</small>
    <h1>Kubernetes recovery lab</h1>
    <p>Blue measures the time from fault injection to crash detection. Green measures recovery after detection.
    Continuous watcher runs include a successful catalog request after the pod becomes ready.
    Other runs measure recovery to pod readiness.</p>
    """ + "".join(cards) + """
    <p>Each bar represents one full drill. Durations include polling delays.
    Incomplete attempts are recorded separately in incidents.jsonl.</p></main></html>"""


if __name__ == "__main__":
    log = ROOT / "incidents.jsonl"
    if not log.exists():
        raise SystemExit("Run python lab.py drill first.")
    entries = [json.loads(line) for line in log.read_text(encoding="utf8").splitlines()]
    runs = list(completed(entries))
    if not runs:
        raise SystemExit("No completed drills yet.")
    (ROOT / "report.html").write_text(render(runs), encoding="utf8")
    print(f"Rendered {len(runs)} completed drill(s) in report.html")
