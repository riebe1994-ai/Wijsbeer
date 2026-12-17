#!/usr/bin/env python3
"""Zet een geojsonseq-bestand met Belgische POI's (uit osmium export) om naar compacte JSON per groep in data/.
Alleen standaardbibliotheek nodig.

Gebruik:  python3 scripts/update_data.py poi.geojsonseq
Omgeving: MIN_SCALE (0 = geen ondergrens, voor tests), OUT_DIR
"""
import json, os, sys, datetime

OUT = os.environ.get('OUT_DIR', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data'))
SCALE = float(os.environ.get('MIN_SCALE', '1'))

# Zelfde groepen als in index.html. 'min' = ondergrens: minder resultaten betekent dat er iets misliep.
GROUPS = {
    'special':  {'min': 100,  'tags': {'shop': {'alcohol', 'wine', 'beverages'}}},
    'pubs':     {'min': 500,  'tags': {'amenity': {'pub', 'bar', 'biergarten'}}},
    'general':  {'min': 1000, 'tags': {'shop': {'supermarket', 'convenience', 'department_store'}}},
    'hopeless': {'min': 3000, 'tags': {'amenity': {'restaurant', 'fast_food', 'cafe', 'nightclub', 'stripclub', 'brothel'}, 'leisure': {'sports_centre', 'stadium'}}},
}

def centroid(geom):
    t, c = geom.get('type'), geom.get('coordinates')
    if t == 'Point': return c[1], c[0]
    ring = c[0] if t == 'Polygon' else c[0][0] if t == 'MultiPolygon' else None
    if not ring: return None
    pts = ring[:-1] if len(ring) > 1 and ring[0] == ring[-1] else ring
    return sum(p[1] for p in pts) / len(pts), sum(p[0] for p in pts) / len(pts)

def classify(tags):
    for g, d in GROUPS.items():                    # eerste passende groep wint (speciaalzaak voor winkel)
        for k, vals in d['tags'].items():
            if tags.get(k) in vals: return g
    return None

def main(src):
    rows = {g: [] for g in GROUPS}; seen = set()
    with open(src, encoding='utf-8') as fh:
        for line in fh:
            line = line.strip('\x1e\n ')
            if not line: continue
            try: f = json.loads(line)
            except ValueError: continue
            p = f.get('properties') or {}
            g = classify(p)
            ll = centroid(f.get('geometry') or {}) if g else None
            if not g or not ll: continue
            uid = p.get('@id') or f.get('id')
            if uid is not None:
                if uid in seen: continue
                seen.add(uid)
            name = (p.get('name') or p.get('brand') or p.get('operator') or '').strip()[:80]
            hours = (p.get('opening_hours') or '').strip()[:200]
            street = ' '.join(x for x in [(p.get('addr:street') or p.get('addr:place') or '').strip(), (p.get('addr:housenumber') or '').strip()] if x)
            town = ' '.join(x for x in [(p.get('addr:postcode') or '').strip(), (p.get('addr:city') or '').strip()] if x)
            addr = ', '.join(x for x in [street, town] if x)[:120]
            phone = (p.get('phone') or p.get('contact:phone') or '').strip()[:30]
            web = (p.get('website') or p.get('contact:website') or '').strip()[:120]
            rows[g].append([round(ll[0], 5), round(ll[1], 5), name, hours, addr, phone, web])
    os.makedirs(OUT, exist_ok=True)
    today = datetime.date.today().isoformat(); failed = []
    for g, d in GROUPS.items():
        r = sorted(rows[g], key=lambda x: (x[0], x[1], x[2]))   # vaste volgorde: ongewijzigde data = geen nieuwe commit
        if len(r) < d['min'] * SCALE:
            print(f'!! {g}: maar {len(r)} resultaten (minimum {int(d["min"] * SCALE)}), niet bijgewerkt', file=sys.stderr); failed.append(g); continue
        path = os.path.join(OUT, f'{g}.json'); old = None
        if os.path.exists(path):
            try: old = json.load(open(path, encoding='utf-8'))
            except Exception: pass
        updated = old['updated'] if old and old.get('rows') == r else today
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump({'updated': updated, 'fields': ['lat', 'lon', 'name', 'hours', 'addr', 'phone', 'web'], 'rows': r}, fh, ensure_ascii=False, separators=(',', ':'))
        print(f'{g}: {len(r)} plaatsen')
    meta = {}
    for g in GROUPS:
        p = os.path.join(OUT, f'{g}.json')
        if os.path.exists(p):
            j = json.load(open(p, encoding='utf-8')); meta[g] = {'updated': j['updated'], 'count': len(j['rows'])}
    json.dump(meta, open(os.path.join(OUT, 'meta.json'), 'w'), indent=1)
    if len(failed) == len(GROUPS): sys.exit('Alle groepen mislukt')

if __name__ == '__main__':
    if len(sys.argv) != 2: sys.exit(__doc__)
    main(sys.argv[1])
