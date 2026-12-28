"""Builds live.json: an estimate of how busy each store is right now, from public data.
    python pipeline/build_live.py --out out/live.json [--prev URL_or_path_of_last_live.json] [--history URL_or_path]
Every source is optional: if one fails, the estimate goes on without it and live.json says which failed."""
import argparse, concurrent.futures as cf, csv, datetime, io, json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import CONFIG, ROOT, Grid, datagov_headers, fetch, fetch_json, km, load_stores, lta, lta_key

SGT = datetime.timezone(datetime.timedelta(hours=8))
C = CONFIG


def read_any(src):
    if not src:
        return None
    try:
        if src.startswith('http'):
            return fetch(src + ('&' if '?' in src else '?') + 'x=' + datetime.datetime.now().strftime('%Y%m%d%H%M'), timeout=30, retries=1)
        p = pathlib.Path(src)
        return p.read_bytes() if p.exists() else None
    except Exception as e:
        print('  could not read', src, e)
        return None


def rain_now():
    d = fetch_json('https://api-open.data.gov.sg/v2/real-time/api/rainfall', headers=datagov_headers(), timeout=40)['data']
    st = {s['id']: (s['location']['latitude'], s['location']['longitude']) for s in d['stations']}
    vals = {r['stationId']: r['value'] for r in d['readings'][0]['data']}
    return Grid([(st[k][0], st[k][1], v) for k, v in vals.items() if k in st], cell=0.05), d['readings'][0]['timestamp']


def forecast_now():
    d = fetch_json('https://api-open.data.gov.sg/v2/real-time/api/two-hr-forecast', headers=datagov_headers(), timeout=40)['data']
    loc = {a['name']: (a['label_location']['latitude'], a['label_location']['longitude']) for a in d['area_metadata']}
    fc = {f['area']: f['forecast'] for f in d['items'][0]['forecasts']}
    return Grid([(loc[k][0], loc[k][1], v) for k, v in fc.items() if k in loc], cell=0.05)


def carparks_now():
    d = fetch_json('https://api.data.gov.sg/v1/transport/carpark-availability', timeout=40)
    out = {}
    for c in d['items'][0]['carpark_data']:
        for i in c['carpark_info']:
            if i['lot_type'] == 'C':
                out[c['carpark_number']] = [int(i['lots_available']), int(i['total_lots'])]
    return out


def bus_now(stops):
    """Share of buses due in the next few minutes that are standing-only or packed, per stop."""
    win = datetime.timedelta(minutes=C['bus']['window_min'])
    now = datetime.datetime.now(SGT)

    def one(code):
        try:
            d = lta(f'v3/BusArrival?BusStopCode={code}', timeout=20, retries=1)
        except Exception:
            return code, None
        n = p = 0
        for s in d.get('Services', []):
            for k in ('NextBus', 'NextBus2', 'NextBus3'):
                b = s.get(k) or {}
                t = b.get('EstimatedArrival')
                if t and datetime.datetime.fromisoformat(t) - now <= win:
                    n += 1
                    p += b.get('Load') in C['bus']['packed_loads']
        return code, (p / n if n else None)
    with cf.ThreadPoolExecutor(6) as ex:
        return dict(ex.map(one, stops))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'out' / 'live.json'))
    ap.add_argument('--prev')
    ap.add_argument('--history')
    a = ap.parse_args()
    stores = load_stores()
    S = json.loads((ROOT / 'data' / 'static.json').read_text(encoding='utf8'))
    assert len(S['stores']) == len(stores), 'static.json is out of date: run build_static.py'
    now = datetime.datetime.now(SGT)
    today, tmr = now.date().isoformat(), (now.date() + datetime.timedelta(days=1)).isoformat()
    hol = S['holidays']
    weekend = now.weekday() >= 5 or today in hol
    hf = S.get('holiday_factors') or {}
    src = {}

    def get(name, fn, *args):
        try:
            v = fn(*args)
            src[name] = 'ok'
            return v
        except Exception as e:
            src[name] = 'failed: ' + str(e)[:80]
            print(' ', name, 'failed:', e)
            return None
    rain = get('rain', rain_now)
    rain_grid, rain_t = rain if rain else (None, None)
    fc = get('forecast', forecast_now)
    cp = get('carparks', carparks_now) or {}
    prev = json.loads(read_any(a.prev) or b'{}')
    prev_cp, prev_t = prev.get('cp', {}), prev.get('t')
    stale = True
    if prev_t:
        age = (now - datetime.datetime.fromisoformat(prev_t)).total_seconds()
        stale = not (5 * 60 <= age <= 40 * 60)
    bus = {}
    if lta_key() and any('stops' in e for e in S['stores']):
        pr = C['priority_towns']
        order = sorted(range(len(stores)), key=lambda i: min(km(stores[i][2], stores[i][3], t[0], t[1]) for t in pr))
        pick = []
        for i in order:
            for c in S['stores'][i].get('stops', [])[:1]:
                if c not in pick:
                    pick.append(c)
            if len(pick) >= C['bus']['max_stops_per_run']:
                break
        bus = get('bus', bus_now, pick) or {}
    lv = C['levels']
    out, keep_cp = [], {}
    for i, (st, e) in enumerate(zip(stores, S['stores'])):
        lat, lon = st[2], st[3]
        why = []
        base = e.get('base')
        b = base['we' if weekend else 'wd'][now.hour] if base else None
        f = 1.0
        if e['flats']:
            r = (e['flats'] / S['median_flats']) ** C['catchment_weight']['power']
            f *= min(C['catchment_weight']['max'], max(C['catchment_weight']['min'], r))
        if tmr in hol and today not in hol:
            f *= hf.get('eve', C['holiday']['eve_fallback'])
            why.append('eve')
        elif today in hol:
            f *= hf.get('day', C['holiday']['day_fallback'])
            why.append('ph')
        if rain_grid:
            n = rain_grid.near(lat, lon, C['radius_km']['rain_station'])
            if n:
                mm = n[0][1][2]
                if mm >= C['rain_mm_5min']['heavy']:
                    f *= C['rain_factor']['heavy']
                    why.append('rain2')
                elif mm >= C['rain_mm_5min']['light']:
                    f *= C['rain_factor']['light']
                    why.append('rain1')
        if fc and not any(w.startswith('rain') for w in why):
            n = fc.near(lat, lon, 8)
            if n and 'thunder' in n[0][1][2].lower():
                why.append('storm')
        tot = gone = 0
        for c in e['cps']:
            if c in cp:
                keep_cp[c] = cp[c][0]
                if not stale and c in prev_cp:
                    gone += prev_cp[c] - cp[c][0]
                    tot += cp[c][1]
        if tot:
            share = gone / tot
            f *= 1 + max(-C['carpark']['cap'], min(C['carpark']['cap'], share * C['carpark']['gain']))
            if share >= C['carpark']['show_reason_at']:
                why.append('cars')
        for c in e.get('stops', [])[:1]:
            if bus.get(c) is not None and bus[c] >= C['bus']['packed_share']:
                f *= C['bus']['factor']
                why.append('bus')
        f = min(C['holiday']['cap'][1], max(C['holiday']['cap'][0], f))
        busy = None if b is None else max(0, min(100, round(100 * b * f)))
        if busy is not None:
            why.insert(0, 'uq' if busy < lv['quiet_below'] else 'ub' if busy >= lv['busy_from'] else 'um')
            prof = base['we' if weekend else 'wd']
            day = [max(0, min(100, round(100 * prof[h] * f))) for h in range(8, 23)]
        else:
            day = None
        out.append([busy, ' '.join(why), day])
    assert len(out) == len(stores)
    assert all(x[0] is None or 0 <= x[0] <= 100 for x in out)
    doc = {'v': 1, 'model': S['model'], 't': now.isoformat(timespec='seconds'), 'rain_t': rain_t,
           'weekend': weekend, 'src': src, 'wait': C['wait_min_by_level'], 'levels': lv, 'st': out, 'cp': keep_cp}
    op = pathlib.Path(a.out)
    op.parent.mkdir(parents=True, exist_ok=True)
    op.write_text(json.dumps(doc, separators=(',', ':'), ensure_ascii=False), encoding='utf8')
    # rolling history for the stores we time in Week 13 (compare.py reads it)
    watch = C.get('watch_stores') or []
    if watch:
        old = (read_any(a.history) or b'').decode('utf8')
        rows = [r for r in csv.reader(io.StringIO(old)) if r and r[0] != 't']
        cut = (now - datetime.timedelta(days=C['history_days'])).isoformat()
        rows = [r for r in rows if r[0] >= cut] + [[doc['t'], str(i), '' if out[i][0] is None else str(out[i][0]), out[i][1]] for i in watch]
        buf = io.StringIO()
        csv.writer(buf, lineterminator='\n').writerows([['t', 'store', 'busy', 'why']] + rows)
        (op.parent / 'history.csv').write_text(buf.getvalue(), encoding='utf8')
    n = sum(x[0] is not None for x in out)
    print(f"live.json: {n}/{len(out)} stores estimated | sources {src} | carparks kept {len(keep_cp)} | prev {'stale/none' if stale else 'ok'}")


if __name__ == '__main__':
    main()
