"""Замер: когда источники публикуют тираж Süper Loto. Только чтение, ничего не меняет."""
import datetime as dt, json, sys, time, urllib.request, urllib.error
sys.path.insert(0, "tools")
import update_tr as tr
API = "https://www.lotobak.com.tr/api/v1/sonuclar/super-loto/"
day = dt.date(2026, 12, 27)
end = dt.datetime(2026, 12, 27, 21, 30, tzinfo=dt.timezone.utc)
def lotobak():
    r = urllib.request.Request(API, headers={"User-Agent": "lottery-data-updater"})
    with urllib.request.urlopen(r, timeout=30) as f:
        j = json.load(f)
    x = j["draws"][0]
    return (x["date"] == day.isoformat()), json.dumps({"fetchedAt": j.get("fetchedAt"), "date": x["date"], "number": x["number"], "numbers": x["numbers"], "time": x["time"], "extras": x["extras"], "tiers": len(x["tiers"])})
def extreme():
    p = tr.parse_draw_page(tr.http_request(tr.DRAW_URL.format(date=day), not_found_ok=True), day)
    return p is not None, str(p)
left = {"lotobak": lotobak, "lotteryextreme": extreme}
first = True
while left and dt.datetime.now(dt.timezone.utc) < end:
    for n, f in list(left.items()):
        try:
            ok, s = f()
        except Exception as e:
            ok, s = False, f"{type(e).__name__}: {e}"
        now = dt.datetime.now(dt.timezone.utc).strftime("%H:%M:%S")
        print(now, n, ok, s, flush=True)
        if first or ok:
            print(f"::notice title={n} {now} UTC ok={ok}::{s}", flush=True)
        if ok: del left[n]
    first = False
    time.sleep(120)
if left: print("::notice title=not published::" + ",".join(left))
