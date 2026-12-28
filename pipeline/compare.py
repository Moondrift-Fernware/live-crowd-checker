"""Week 13 check: do the app's estimates match queue times we timed in person?
1. Put the stores you will time in config.json "watch_stores" (their row numbers in stores.json) a few days before.
2. Time real waits into pipeline/timings.csv with columns: date,time,store,wait_min,counters_open,notes
   (date 2027-01-12, time 18:05, store = row number, wait_min = minutes from joining the queue to paying)
3. python pipeline/compare.py   (reads history.csv from the data branch)
It prints each timing next to the estimate made closest to that moment, how well they line up,
and the wait range we actually saw for quiet, moderate and busy, to replace the placeholders in config.json."""
import csv, datetime, io, pathlib, statistics, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import CONFIG, ROOT, fetch

HIST = 'https://raw.githubusercontent.com/Moondrift-Fernware/live-crowd-checker/data/history.csv'
SGT = datetime.timezone(datetime.timedelta(hours=8))


def rank(v):
    s = sorted(range(len(v)), key=lambda i: v[i])
    r = [0] * len(v)
    for k, i in enumerate(s):
        r[i] = k
    return r


def main():
    tp = ROOT / 'pipeline' / 'timings.csv'
    if not tp.exists():
        tp.write_text('date,time,store,wait_min,counters_open,notes\n', encoding='utf8')
        print('Made an empty', tp, '- fill it in after timing queues, then run again.')
        return
    T = list(csv.DictReader(tp.open(encoding='utf8')))
    H = [r for r in csv.DictReader(io.StringIO(fetch(HIST, timeout=60).decode('utf8'))) if r['busy']]
    pairs = []
    for t in T:
        when = datetime.datetime.fromisoformat(f"{t['date']}T{t['time']}").replace(tzinfo=SGT)
        best = min((r for r in H if r['store'] == t['store']),
                   key=lambda r: abs((datetime.datetime.fromisoformat(r['t']) - when).total_seconds()), default=None)
        if best and abs((datetime.datetime.fromisoformat(best['t']) - when).total_seconds()) <= 20 * 60:
            pairs.append((t, int(best['busy']), float(t['wait_min'])))
    print(f'{len(pairs)} of {len(T)} timings have an estimate within 20 min')
    for t, b, w in pairs:
        print(f"  {t['date']} {t['time']} store {t['store']}: estimate {b}/100, timed {w:g} min")
    if len(pairs) >= 5:
        e, w = [p[1] for p in pairs], [p[2] for p in pairs]
        rho = statistics.correlation(rank(e), rank(w))
        print(f'Rank correlation (1 = estimate order matches timed order, 0 = no link): {rho:.2f}')
    lv = CONFIG['levels']
    for name, lo, hi in (('quiet', 0, lv['quiet_below']), ('moderate', lv['quiet_below'], lv['busy_from']), ('busy', lv['busy_from'], 101)):
        ws = sorted(p[2] for p in pairs if lo <= p[1] < hi)
        if len(ws) >= 3:
            q = statistics.quantiles(ws, n=4)
            print(f'  {name}: {len(ws)} timings, middle half waited {q[0]:g} to {q[2]:g} min')
        else:
            print(f'  {name}: too few timings ({len(ws)})')


if __name__ == '__main__':
    main()
