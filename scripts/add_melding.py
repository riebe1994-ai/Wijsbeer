#!/usr/bin/env python3
"""Zet een goedgekeurde melding (GitHub-issue uit het formulier 'Pop-up of zaak melden') om naar een plaats
in aanvullingen.json. Draait in GitHub Actions; leest de issue-tekst uit de omgevingsvariabele BODY.
Schrijft een korte uitleg naar stdout (wordt de reactie op de melding)."""
import datetime, json, os, re, sys, urllib.parse, urllib.request

GROEP = {'pubs': 'pubs', 'drankspeciaal': 'special', 'algemene': 'general', 'hopeloos': 'hopeless'}


def velden(body):
    out, key = {}, None
    for line in body.replace('\r', '').split('\n'):
        m = re.match(r'^###\s+(.*)$', line)
        if m: key = m.group(1).strip().lower(); out[key] = ''; continue
        if key is not None: out[key] += line + '\n'
    return {k: ('' if v.strip() == '_No response_' else v.strip()) for k, v in out.items()}


def veld(f, begin):
    for k, v in f.items():
        if k.startswith(begin): return v
    return ''


def coords_uit(tekst):
    t = urllib.parse.unquote(tekst)
    for pat in (r'!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)', r'@(-?\d+\.\d+),(-?\d+\.\d+)',
                r'[?&](?:q|query|ll|center|destination)=(-?\d+\.\d+),\s*(-?\d+\.\d+)',
                r'^\s*(-?\d{1,2}\.\d+)\s*[,; ]\s*(-?\d{1,2}\.\d+)\s*$', r'(-?\d{2}\.\d{3,})\s*,\s*(-?\d\.\d{3,})'):
        m = re.search(pat, t)
        if m: return float(m.group(1)), float(m.group(2))
    return None


def volg_link(url):
    """Korte Google Maps-links (maps.app.goo.gl) volgen tot de lange link met coördinaten."""
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Wijsbeer-melding)'})
    with urllib.request.urlopen(req, timeout=30) as r:
        final = r.geturl()
        html = r.read(400000).decode('utf-8', 'ignore')
    q = urllib.parse.parse_qs(urllib.parse.urlparse(final).query)
    if 'continue' in q: final = q['continue'][0]                    # toestemmingspagina van Google
    return coords_uit(final) or coords_uit(html[:400000])


def fout(msg):
    print(f'Deze melding kon ik niet automatisch toevoegen: {msg}\n\nPas de melding aan en zet het label "goedgekeurd" opnieuw.')
    sys.exit(2)


def main():
    f = velden(os.environ.get('BODY', ''))
    naam = veld(f, 'naam')[:80]
    if not naam: fout('de naam ontbreekt.')
    soort = veld(f, 'soort').lower()
    groep = next((g for k, g in GROEP.items() if k in soort), 'pubs')
    loc = veld(f, 'locatie')
    ll = coords_uit(loc)
    if not ll:
        m = re.search(r'https?://\S+', loc)
        if m:
            try: ll = volg_link(m.group(0))
            except Exception as e: fout(f'de link kon niet gevolgd worden ({e}).')
    if not ll: fout('geen coördinaten gevonden in de locatie. Plak een Google Maps-link of iets als 51.1843, 3.5674.')
    lat, lon = ll
    if not (49.4 < lat < 51.6 and 2.4 < lon < 6.5): fout(f'de plek ({lat}, {lon}) ligt niet in België.')
    e = {'naam': naam, 'groep': groep, 'lat': round(lat, 6), 'lon': round(lon, 6),
         'bron': f'melding #{os.environ.get("NUMMER", "?")}'}
    adres = veld(f, 'adres')
    if adres: e['adres'] = adres[:120]
    for k in ('van', 'tot'):
        v = veld(f, k)
        if v:
            try: datetime.date.fromisoformat(v)
            except ValueError: fout(f'"{v}" is geen datum zoals 2026-12-18.')
            e[k] = v
    if 'van' in e and 'tot' not in e: e['tot'] = e['van']
    uren = veld(f, 'openingsuren')
    if uren: e['uren'] = uren[:200]
    path = 'aanvullingen.json'
    d = json.load(open(path, encoding='utf-8'))
    d['plaatsen'] = [p for p in d['plaatsen'] if p.get('bron') != e['bron']] + [e]   # opnieuw goedkeuren = bijwerken
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1); fh.write('\n')
    per = f", van {e['van']} tot en met {e['tot']}" if 'van' in e else ''
    print(f'Toegevoegd: **{naam}** ({groep}) op {lat:.5f}, {lon:.5f}{per}. '
          f'De gegevens worden nu bijgewerkt; binnen een kwartier staat de plek in de Wijsbeer.')


if __name__ == '__main__':
    main()
