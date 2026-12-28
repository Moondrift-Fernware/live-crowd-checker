"""Builds data/static.json: the slow-changing facts about each store.
Run once (and again after stores.json changes, or monthly for the bus pattern):
    python pipeline/build_static.py
Needs LTA_KEY in the environment for bus stops and the usual-busy pattern; everything else is keyless."""
import csv, datetime, io, json, pathlib, re, statistics, sys, time, zipfile
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import (CONFIG, ROOT, Grid, datagov_rows, fetch, fetch_json, km, load_stores, lta, lta_key,
                    overpass_csv, svy21_to_wgs84)

R = CONFIG['radius_km']
SG_BBOX = '1.15,103.6,1.48,104.1'
AB = {'AVE': 'AVENUE', 'ST': 'STREET', 'RD': 'ROAD', 'DR': 'DRIVE', 'CRES': 'CRESCENT', 'CTRL': 'CENTRAL',
      'NTH': 'NORTH', 'STH': 'SOUTH', 'UPP': 'UPPER', 'LOR': 'LORONG', 'PL': 'PLACE', 'CL': 'CLOSE', 'TER': 'TERRACE',
      'BT': 'BUKIT', 'JLN': 'JALAN', 'KG': 'KAMPONG', 'TG': 'TANJONG', 'CWEALTH': 'COMMONWEALTH', 'GDNS': 'GARDENS',
      'HTS': 'HEIGHTS', 'PK': 'PARK', 'MKT': 'MARKET', 'CTR': 'CENTRE', 'SQ': 'SQUARE', 'VW': 'VIEW', 'CT': 'COURT',
      'MT': 'MOUNT', 'GR': 'GROVE', 'HWAY': 'HIGHWAY', 'BLVD': 'BOULEVARD', 'PDE': 'PARADE', 'WK': 'WALK', 'LK': 'LINK'}


def norm_street(s):
    t = re.sub(r"[.'’]", ' ', s.upper()).replace("C WEALTH", 'CWEALTH').split()
    out = []
    for i, w in enumerate(t):
        out.append('SAINT' if w == 'ST' and i == 0 else AB.get(w, w))
    return ' '.join(out)


def flats_points():
    """HDB blocks (data.gov.sg) placed on the map by joining block + street to OpenStreetMap building addresses."""
    units = {}
    for r in datagov_rows('d_17f5382f26140b1fdae0ba2ef6239d2f'):
        if r.get('residential') == 'Y':
            units[(r['blk_no'].strip().upper(), norm_street(r['street']))] = int(r['total_dwelling_units'] or 0)
    rows = overpass_csv(f'[out:csv(::lat,::lon,"addr:housenumber","addr:street";false)][timeout:300];'
                        f'way["building"]["addr:housenumber"]["addr:street"]({SG_BBOX});out center;', 'osm_addr.tsv')
    pts, hit = [], set()
    for r in rows:
        if len(r) < 4 or not r[0]:
            continue
        key = (r[2].strip().upper(), norm_street(r[3]))
        if key in units and key not in hit:
            hit.add(key)
            pts.append((float(r[0]), float(r[1]), units[key]))
    tot = sum(units.values())
    got = sum(units[k] for k in hit)
    print(f'  HDB blocks placed: {len(hit)}/{len(units)} ({got / tot:.0%} of flats)')
    return pts, round(got / tot, 3)


def school_points():
    rows = overpass_csv(f'[out:csv(::lat,::lon,name;false)][timeout:200];nwr["amenity"="school"]({SG_BBOX});out center;',
                        'osm_schools.tsv')
    return [(float(r[0]), float(r[1]), r[2] if len(r) > 2 else '') for r in rows if r and r[0]]


def carpark_points():
    pts = []
    for r in datagov_rows('d_23f946fa557947f93a8043bbef41dd09'):
        try:
            lat, lon = svy21_to_wgs84(float(r['y_coord']), float(r['x_coord']))
            pts.append((lat, lon, r['car_park_no']))
        except (ValueError, KeyError):
            pass
    return pts


def holidays():
    meta = fetch_json('https://api-production.data.gov.sg/v2/public/api/collections/691/metadata',
                      cache='holiday_collection.json', max_age=7 * 86400)
    days = {}
    for ds in meta['data']['collectionMetadata']['childDatasets']:
        for r in datagov_rows(ds, cache_days=7):
            days[r['date']] = r['holiday']
    return dict(sorted(days.items()))


def holiday_factors(hol):
    """How much grocery trips changed on public holidays and their eves, from Google's 2022 Singapore
    Community Mobility Report (grocery & pharmacy). Compared with the same weekday in the weeks around it."""
    try:
        z = zipfile.ZipFile(io.BytesIO(fetch('https://www.gstatic.com/covid19/mobility/Region_Mobility_Report_CSVs.zip',
                                             cache='mobility_regions.zip')))
    except Exception as e:
        print('  mobility download failed:', e)
        return None
    vals = {}
    for name in z.namelist():
        if name.endswith('_SG_Region_Mobility_Report.csv') and name[:4] in ('2021', '2022'):
            for r in csv.DictReader(io.TextIOWrapper(z.open(name), encoding='utf8')):
                v = r.get('grocery_and_pharmacy_percent_change_from_baseline')
                if v and not r.get('sub_region_1'):
                    vals[r['date']] = float(v)
    d = lambda s: datetime.date.fromisoformat(s)
    special = set(hol)
    for h in hol:
        special.add(str(d(h) - datetime.timedelta(days=1)))
    eve, day = [], []
    for h in hol:
        if h[:4] not in ('2022',):  # 2022: restrictions mostly lifted from April
            continue
        for target, bucket in ((str(d(h) - datetime.timedelta(days=1)), eve), (h, day)):
            if target not in vals or target in hol and bucket is eve:
                continue
            ref = [vals[str(d(target) + datetime.timedelta(weeks=w))] for w in (-3, -2, -1, 1, 2, 3)
                   if str(d(target) + datetime.timedelta(weeks=w)) in vals and str(d(target) + datetime.timedelta(weeks=w)) not in special]
            if len(ref) >= 3:
                bucket.append((100 + vals[target]) / (100 + statistics.median(ref)))
    if not eve or not day:
        return None
    out = {'eve': round(statistics.median(eve), 3), 'day': round(statistics.median(day), 3), 'n_eve': len(eve), 'n_day': len(day),
           'source': 'Google COVID-19 Community Mobility Report, Singapore, grocery & pharmacy, 2022'}
    print('  holiday factors:', out)
    return out


def bus_data():
    """Bus stops plus the usual hourly tap-outs at each stop (LTA DataMall). Needs LTA_KEY."""
    if not lta_key():
        print('  no LTA_KEY: skipping bus stops and the usual-busy pattern')
        return None, None, None
    stops, skip = [], 0
    while True:
        v = lta(f'BusStops?$skip={skip}', cache=f'lta_stops_{skip}.json', max_age=30 * 86400)['value']
        stops += v
        if len(v) < 500:
            break
        skip += 500
    vol, month = {}, None
    today = datetime.date.today().replace(day=1)
    for back in range(1, 5):  # newest month LTA has published
        m = (today - datetime.timedelta(days=28 * back)).strftime('%Y%m')
        try:
            link = lta(f'PV/Bus?Date={m}', cache=f'lta_pv_link_{m}.json', max_age=30 * 86400)['value'][0]['Link']
            z = zipfile.ZipFile(io.BytesIO(fetch(link, cache=f'lta_pv_{m}.zip')))
        except Exception as e:
            print('  passenger volume', m, 'not available:', e)
            continue
        month = m
        for name in z.namelist():
            if name.lower().endswith('.csv'):
                for r in csv.DictReader(io.TextIOWrapper(z.open(name), encoding='utf8')):
                    if not (r.get('TIME_PER_HOUR') or '').strip().isdigit() or not r.get('PT_CODE'):
                        continue  # a few rows come without an hour
                    dt = 'we' if 'WEEKEND' in r['DAY_TYPE'].upper() else 'wd'
                    a = vol.setdefault(r['PT_CODE'], {'wd': [0] * 24, 'we': [0] * 24})
                    a[dt][int(r['TIME_PER_HOUR']) % 24] += int((r['TOTAL_TAP_OUT_VOLUME'] or '0').strip() or 0)
        break
    print(f'  bus stops: {len(stops)}, volume month: {month}, stops with volume: {len(vol)}')
    return stops, vol, month


def main():
    t0 = time.time()
    stores = load_stores()
    print('stores:', len(stores))
    print('flats…')
    flats, flat_share = flats_points()
    print('schools…')
    schools = school_points()
    print('carparks…')
    cps = carpark_points()
    print('holidays…')
    hol = holidays()
    print('mobility…')
    hf = holiday_factors(hol)
    print('bus…')
    stops, vol, month = bus_data()
    gF, gS, gC = Grid(flats), Grid(schools), Grid(cps)
    gB = Grid([(float(s['Latitude']), float(s['Longitude']), s['BusStopCode']) for s in stops]) if stops else None
    out = []
    for i, (brand, branch, lat, lon, addr) in enumerate(stores):
        e = {'flats': sum(it[2] for _, it in gF.near(lat, lon, R['flats'])),
             'schools': len(gS.near(lat, lon, R['schools'])),
             'cps': [it[2] for _, it in gC.near(lat, lon, R['carparks'])][:6]}
        if gB:
            near = gB.near(lat, lon, R['bus_stops']) or gB.near(lat, lon, R['bus_stops_fallback'])[:2]
            e['stops'] = [it[2] for _, it in near][:6]
            wd, we = [0] * 24, [0] * 24
            for c in e['stops']:
                if c in vol:
                    wd = [a + b for a, b in zip(wd, vol[c]['wd'])]
                    we = [a + b for a, b in zip(we, vol[c]['we'])]
            top = max(wd + we)
            if top:
                e['base'] = {'wd': [round(x / top, 3) for x in wd], 'we': [round(x / top, 3) for x in we]}
        out.append(e)
    med = statistics.median([e['flats'] for e in out if e['flats']] or [1])
    doc = {'built': datetime.datetime.now().isoformat(timespec='seconds'), 'model': 'v0', 'median_flats': med,
           'holidays': hol, 'holiday_factors': hf, 'bus_volume_month': month,
           'coverage': {'flats_placed_share': flat_share, 'stores_with_base': sum('base' in e for e in out),
                        'stores_with_carparks': sum(bool(e['cps']) for e in out)},
           'sources': ['HDB Property Information (HDB, data.gov.sg)', 'HDB Carpark Information (HDB, data.gov.sg)',
                       'Singapore Public Holidays (MOM, data.gov.sg)', 'OpenStreetMap contributors (ODbL)',
                       'Google COVID-19 Community Mobility Reports'] + (['LTA DataMall: bus stops, passenger volume'] if month else []),
           'stores': out}
    (ROOT / 'data').mkdir(exist_ok=True)
    (ROOT / 'data' / 'static.json').write_text(json.dumps(doc, separators=(',', ':')), encoding='utf8')
    print('coverage:', doc['coverage'], f'| {time.time() - t0:.0f}s')


if __name__ == '__main__':
    sys.exit(main())
