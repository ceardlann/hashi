#!/usr/bin/env python3
"""hashi.py - data helper for the Linux scripts (the bash scripts do the talking to you and the phone).

Same data files as the Windows version, at the repo root:
  apps-cache.txt  appdb.csv  categories.csv  bookmarks.csv  aliases.txt  launch-log.csv

Subcommands (called by the bash scripts, not usually by hand):
  refresh                 rebuild apps-cache.txt + appdb.csv from the phone
  apps [--all] [--refresh] [FILTER]   print the app list (the `apps` command)
  resolve QUERY           print ONE package for a name/alias/package (asks on the terminal if ambiguous)
  rows VIEW [SORT]        tab-separated rows for the fzf launcher (VIEW: home recent top all cat:<name> bms acts:<pkg>)
  log PKG WHAT            append to launch-log.csv
  bm GET|DEL INDEX        print / delete a bookmark (index into bookmarks.csv)
  bm-add GROUP NAME PKG INTENT
  cats                    list categories in use
  setcat PKG CATEGORY     save a category to categories.csv
  name PKG                print the app's display name
  current-screen          print "pkg<TAB>class<TAB>intent<TAB>data" for the screen open on the phone
  db-age                  print the age of appdb.csv in days (999 if missing)
"""
import csv, os, re, subprocess, sys, time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda n: os.path.join(ROOT, n)
CACHE, DB, CATS, BMS, ALIASES, LOG = (P('apps-cache.txt'), P('appdb.csv'), P('categories.csv'),
                                      P('bookmarks.csv'), P('aliases.txt'), P('launch-log.csv'))
DB_COLS = ['Name', 'Package', 'Category', 'Type', 'Installer', 'Installed', 'Updated', 'LastUsed',
           'MinWeek', 'MinMonth', 'MinYear', 'PhoneLaunches', 'Version']
ADB = os.environ.get('HASHI_ADB', 'adb')
SCRCPY = os.environ.get('HASHI_SCRCPY', P('scrcpy/scrcpy'))

# Fresh clone: create the editable data files from the shipped examples (never overwrites yours).
for src, dst in (('aliases.example.txt', ALIASES), ('bookmarks.example.csv', BMS), ('categories.example.csv', CATS)):
    if os.path.exists(P(src)) and not os.path.exists(dst):
        with open(P(src), encoding='utf-8-sig') as a, open(dst, 'w', encoding='utf-8') as b:
            b.write(a.read())


def err(*a):
    print(*a, file=sys.stderr, flush=True)


def adb(*args):
    pre = ['-s', os.environ['ANDROID_SERIAL']] if os.environ.get('ANDROID_SERIAL') else []
    r = subprocess.run([ADB, *pre, *args], capture_output=True, text=True, errors='replace')
    return (r.stdout + r.stderr).splitlines()


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline='', encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def write_csv(path, cols, rows):
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=cols, quoting=csv.QUOTE_ALL, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)


# ------------------------------------------------------------------ app list cache
def update_cache():
    err('Reading app list from phone (a few seconds)...')
    pre = ['-s', os.environ['ANDROID_SERIAL']] if os.environ.get('ANDROID_SERIAL') else []
    env = dict(os.environ, ADB=ADB)
    r = subprocess.run([SCRCPY, *pre, '--list-apps'], capture_output=True, text=True, errors='replace', env=env)
    rows = []
    for line in (r.stdout + r.stderr).splitlines():
        m = re.match(r'^\s*([*-])\s+(.+?)\s{2,}(\S+)\s*$', line)
        if m:
            # scrcpy marks system apps with '*' and user apps with '-' (the Windows applist.ps1 has these swapped)
            rows.append('%s\t%s\t%s' % (m.group(2).strip(), m.group(3), 'S' if m.group(1) == '*' else 'U'))
    if not rows:
        err('Could not read apps (is the phone connected?)')
        return
    with open(CACHE, 'w', encoding='utf-8') as f:
        f.write('#v3\n' + '\n'.join(rows) + '\n')


def get_apps(refresh=False):
    first = ''
    if os.path.exists(CACHE):
        with open(CACHE, encoding='utf-8-sig') as f:
            first = f.readline().strip()
    if refresh or first != '#v3':
        update_cache()
    if not os.path.exists(CACHE):
        return []
    out = []
    with open(CACHE, encoding='utf-8-sig') as f:
        for line in list(f)[1:]:
            parts = line.rstrip('\n').split('\t')
            if len(parts) >= 3:
                out.append({'Name': parts[0], 'Pkg': parts[1], 'Sys': parts[2] == 'S'})
    return sorted(out, key=lambda a: a['Name'].lower())


# ------------------------------------------------------------------ app table (appdb.csv)
def to_sec(t):
    t = (t or '').strip().strip('"')
    if not t:
        return 0.0
    if re.fullmatch(r'\d+(:\d+)+', t):
        s = 0.0
        for p in t.split(':'):
            s = s * 60 + float(p)
        return s
    if t.isdigit():
        return float(t) / 1000
    s = 0.0
    for n, u in re.findall(r'(\d+)(ms|d|h|m|s)', t):
        s += float(n) * {'d': 86400, 'h': 3600, 'm': 60, 's': 1, 'ms': 0.001}[u]
    return s


def to_stamp(t):
    t = (t or '').strip().strip('"')
    if re.fullmatch(r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d', t):
        return t
    if re.fullmatch(r'\d{12,}', t):
        try:
            return datetime.fromtimestamp(int(t) / 1000).strftime('%Y-%m-%d %H:%M:%S')
        except (ValueError, OSError):
            return ''
    return ''


def cat_map():
    return {r['Package']: r for r in read_csv(CATS) if r.get('Package')}


def save_cat_map(m):
    rows = sorted(m.values(), key=lambda r: (r.get('Category', ''), r.get('Name', '')))
    write_csv(CATS, ['Package', 'Category', 'Name', 'DisplayName'], rows)


def refresh():
    err('Building the app table from the phone (about 20-40 seconds)...')
    err('  1/4 app names')
    update_cache()
    apps = get_apps()
    if not apps:
        err('No apps read - is the phone connected? Run connect.')
        return 1

    err('  2/4 where each app was installed from')
    inst = {}
    for l in adb('shell', 'pm list packages -i'):
        m = re.match(r'^package:(\S+)\s+installer=(\S+)', l)
        if m:
            inst[m.group(1)] = m.group(2)

    err('  3/4 usage statistics (last used, time in app)')
    use, sec = {}, ''
    raw = adb('shell', 'dumpsys usagestats')
    for l in raw:
        if not re.match(r'^\s*package=', l):
            m = re.search(r'(?i)\b(daily|weekly|monthly|yearly)\b.{0,12}\bstats\b', l)
            if m:
                sec = m.group(1).lower()
            continue
        if not sec:
            continue
        m = re.search(r'package=(\S+)', l)
        if not m:
            continue
        p = m.group(1)
        m = re.search(r'totalTimeUsed="?([^"\s]+)', l); t = to_sec(m.group(1)) if m else 0.0
        m = re.search(r'lastTimeUsed="([^"]*)"', l); lu = to_stamp(m.group(1)) if m else ''
        m = re.search(r'appLaunchCount=(\d+)', l); lc = int(m.group(1)) if m else 0
        u = use.setdefault(p, {'daily': 0.0, 'weekly': 0.0, 'monthly': 0.0, 'yearly': 0.0, 'last': '', 'launches': 0})
        if t > u[sec]:
            u[sec] = t
        if lu and not lu.startswith('19') and lu > u['last']:
            u['last'] = lu
        u['launches'] = max(u['launches'], lc)
    if not use:
        err('     no usage data understood. Phone said: %s' % (raw[0] if raw else '(nothing)'))

    err('  4/4 install dates and versions (the slow one)')
    pk, cur = {}, None
    for l in adb('shell', 'dumpsys package packages'):
        m = re.match(r'^\s*Package \[([^\]]+)\]', l)
        if m:
            cur = None if m.group(1) in pk else pk.setdefault(m.group(1), {'ver': '', 'first': '', 'upd': ''})
            continue
        if cur is None:
            continue
        m = re.match(r'^\s+versionName=(\S+)', l)
        if m and not cur['ver']:
            cur['ver'] = m.group(1); continue
        m = re.search(r'firstInstallTime=(\d{4}-\d\d-\d\d)', l)
        if m and not cur['first']:
            cur['first'] = m.group(1); continue
        m = re.search(r'lastUpdateTime=(\d{4}-\d\d-\d\d)', l)
        if m and not cur['upd']:
            cur['upd'] = m.group(1)

    cats, rows = cat_map(), []
    for a in apps:
        c, u, k = cats.get(a['Pkg']), use.get(a['Pkg']), pk.get(a['Pkg'])
        cat = (c or {}).get('Category') or ('System & Carrier' if a['Sys'] else 'Uncategorized')
        src = inst.get(a['Pkg'], '')
        src = 'Play Store' if src == 'com.android.vending' else ('preinstalled or sideloaded' if src in ('', 'null') else src)
        o = {'Name': (c or {}).get('DisplayName') or a['Name'], 'Package': a['Pkg'], 'Category': cat,
             'Type': 'system' if a['Sys'] else 'user', 'Installer': src, 'Installed': '', 'Updated': '',
             'LastUsed': '', 'MinWeek': 0, 'MinMonth': 0, 'MinYear': 0, 'PhoneLaunches': 0, 'Version': ''}
        if k:
            o.update(Installed=k['first'], Updated=k['upd'], Version=k['ver'])
        if u:
            o.update(LastUsed=u['last'], MinWeek=round(u['weekly'] / 60), MinMonth=round(u['monthly'] / 60),
                     MinYear=round(u['yearly'] / 60), PhoneLaunches=u['launches'])
        rows.append(o)
    rows.sort(key=lambda r: r['Name'].lower())
    write_csv(DB, DB_COLS, rows)
    nu = sum(1 for r in rows if r['LastUsed'] or r['MinYear'])
    nc = sum(1 for r in rows if r['Category'] == 'Uncategorized')
    err('Done: %d apps, usage data for %d, %d uncategorized -> appdb.csv' % (len(rows), nu, nc))
    return 0


def num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return 0.0


def load_db():
    cats = cat_map()
    out = []
    for r in read_csv(DB):
        c = cats.get(r['Package'])
        if c:
            r['Category'] = c.get('Category') or r['Category']
            r['Name'] = c.get('DisplayName') or r['Name']
        r['nMonth'], r['nYear'] = num(r.get('MinMonth')), num(r.get('MinYear'))
        out.append(r)
    return out


def launches():
    return [r for r in read_csv(LOG) if r.get('Time')]


# ------------------------------------------------------------------ launcher rows
def rel(stamp):
    if not stamp:
        return ''
    try:
        s = time.time() - datetime.strptime(stamp, '%Y-%m-%d %H:%M:%S').timestamp()
    except ValueError:
        return ''
    if s < 60: return 'now'
    if s < 3600: return '%dm ago' % (s // 60)
    if s < 172800: return '%dh ago' % (s // 3600)
    return '%dd ago' % (s // 86400)


def dur(m):
    if m <= 0: return ''
    return '%dm' % m if m < 60 else '%dh%02dm' % (m // 60, m % 60)


def cut(s, n):
    return s if len(s) <= n else s[:n - 1] + '~'


GREY, RESET = '\033[90m', '\033[0m'


def app_row(a):
    line = '%-30s %-22s %-9s %-8s %s' % (cut(a['Name'], 30), cut(a['Category'], 22), rel(a.get('LastUsed')),
                                         dur(a['nMonth']), a['Package'])
    if a.get('Type') == 'system':
        line = GREY + line + RESET
    return 'app:%s\t%s' % (a['Package'], line)


def top(apps, n):
    t = [a for a in apps if a['nMonth'] > 0 or a['nYear'] > 0]
    t.sort(key=lambda a: (-a['nMonth'], -a['nYear']))
    if not t:  # no usage stats: fall back to what you opened most from the launcher
        by = {a['Package']: a for a in apps}
        cnt = {}
        for r in launches():
            cnt[r['Package']] = cnt.get(r['Package'], 0) + 1
        t = [by[p] for p in sorted(cnt, key=lambda p: -cnt[p]) if p in by]
    return t[:n]


def rows(view, sort='name'):
    apps = load_db()
    by = {a['Package']: a for a in apps}
    out = []
    if view == 'home':
        bms = read_csv(BMS)
        out.append('nav:recent\tRecent  (opened from this launcher)')
        out.append('nav:top\tTop used  (by time on the phone)')
        out.append('nav:all\t%-44s %d apps' % ('All apps', len(apps)))
        out.append('nav:bms\t%-44s %d saved' % ('Bookmarks and settings pages', len(bms)))
        groups = {}
        for a in apps:
            groups[a['Category']] = groups.get(a['Category'], 0) + 1
        for g in sorted(groups):
            out.append('nav:cat:%s\t%-44s %d apps' % (g, g, groups[g]))
        # then every app, most used first, so typing on Home searches all apps
        out += [app_row(a) for a in sorted(apps, key=lambda a: (-a['nMonth'], -a['nYear'], a['Name'].lower()))]
    elif view == 'recent':
        seen, lst = set(), []
        for r in reversed(launches()):
            p = r['Package']
            if p in by and p not in seen and len(lst) < 30:
                seen.add(p); lst.append(by[p])
        out = [app_row(a) for a in lst]
    elif view == 'top':
        out = [app_row(a) for a in top(apps, 30)]
    elif view == 'all' or view.startswith('cat:'):
        src = apps if view == 'all' else [a for a in apps if a['Category'] == view[4:]]
        if sort == 'last used':
            src.sort(key=lambda a: a.get('LastUsed') or '', reverse=True)
        elif sort == 'most used':
            src.sort(key=lambda a: (-a['nMonth'], -a['nYear']))
        elif sort == 'newest installed':
            src.sort(key=lambda a: a.get('Installed') or '', reverse=True)
        else:
            src.sort(key=lambda a: a['Name'].lower())
        out = [app_row(a) for a in src]
    elif view == 'bms':
        bms = read_csv(BMS)
        order = sorted(range(len(bms)), key=lambda i: (bms[i].get('Group', ''), bms[i].get('Name', '')))
        for i in order:
            b = bms[i]
            if b.get('Name'):
                out.append('bm:%d\t%-22s %-38s %s' % (i, cut(b.get('Group', ''), 22), cut(b['Name'], 38), b.get('Intent', '')))
    elif view.startswith('acts:'):
        p = view[5:]
        a = by.get(p, {'Category': '?'})
        out = ['act:launch0\tOpen in a landscape window',
               'act:launch1\tOpen in a phone-shaped window',
               'act:launch2\tOpen in a big 1080p window',
               'act:info\tAndroid "App info" page for it  (permissions, storage, battery, force stop)',
               'act:notif\tIts notification settings',
               'act:store\tIts Play Store page',
               'act:cat\tChange category  (now: %s)' % a['Category'],
               'act:copy\tCopy package name  (%s)' % p]
    print('\n'.join(out))


# ------------------------------------------------------------------ name -> package
def find(apps, q):
    exact = [a for a in apps if a['Name'].lower() == q.lower()]
    if exact:
        return exact
    part = [a for a in apps if q.lower() in a['Name'].lower()]
    user = [a for a in part if not a['Sys']]
    return user or part


def resolve(q):
    if '.' in q:
        print(q); return 0
    if os.path.exists(ALIASES):
        with open(ALIASES, encoding='utf-8-sig') as f:
            for l in f:
                m = re.match(r'^\s*([^=#]+?)\s*=\s*(\S+)', l)
                if m and m.group(1).lower() == q.lower():
                    print(m.group(2)); return 0
    hits = find(get_apps(), q) or find(get_apps(refresh=True), q)  # maybe newly installed
    if len(hits) == 1:
        print(hits[0]['Pkg']); return 0
    if not hits:
        err("No app matching '%s'. Try:  apps %s   or   phone" % (q, q)); return 1
    err("Several apps match '%s':" % q)
    for i, a in enumerate(hits, 1):
        err('  %d) %-30s %s' % (i, a['Name'], a['Pkg']))
    try:
        with open('/dev/tty') as tty:
            err('Pick a number (remembered in aliases.txt): ', end='')
            c = tty.readline().strip()
    except OSError:
        return 1
    if c.isdigit() and 1 <= int(c) <= len(hits):
        pkg = hits[int(c) - 1]['Pkg']
        with open(ALIASES, 'a', encoding='utf-8') as f:
            f.write('%s=%s\n' % (q.lower(), pkg))
        print(pkg); return 0
    return 1


def apps_cmd(args):
    show_all = '--all' in args or '-All' in args
    rf = '--refresh' in args or '-Refresh' in args
    words = [a for a in args if not a.startswith('-')]
    lst = get_apps(refresh=rf)
    if not show_all:
        lst = [a for a in lst if not a['Sys']]
    if words:
        f = words[0].lower()
        lst = [a for a in lst if f in ('%s %s' % (a['Name'], a['Pkg'])).lower()]
    for a in lst:
        print('%-34s %s%s' % (a['Name'], a['Pkg'], '  (system)' if a['Sys'] else ''))
    err('%d app(s)%s. Launch with:  droid <name or package>   or   phone'
        % (len(lst), '' if show_all else ' (user apps; add --all for system apps)'))


def current_screen():
    raw = adb('shell', 'dumpsys activity activities')
    pkg = cls = None
    for pat in (r'topResumedActivity=ActivityRecord\{\S+ \S+ ([^\s/]+)/([^\s}]+)',
                r'ResumedActivity: ?ActivityRecord\{\S+ \S+ ([^\s/]+)/([^\s}]+)'):
        for l in raw:
            m = re.search(pat, l)
            if m:
                pkg, cls = m.groups(); break
        if pkg:
            break
    if not pkg:
        return 1
    act = dat = ''
    hit = False
    for l in raw:
        if not hit:
            hit = 'Hist' in l and ('%s/%s' % (pkg, cls)) in l
            continue
        m = re.search(r'Intent \{(.*)\}', l)
        if m:
            b = m.group(1)
            m2 = re.search(r'act=(\S+)', b); act = m2.group(1) if m2 else ''
            m2 = re.search(r'dat=(\S+)', b); dat = m2.group(1) if m2 else ''
            break
        if 'Hist' in l:
            break
    intent = '-n %s/%s' % (pkg, cls)
    if act:
        intent += ' -a ' + act
    if dat and '...' not in dat and "'" not in dat:
        intent += " -d '%s'" % dat
    print('\t'.join((pkg, cls, intent, dat)))
    return 0


def main(argv):
    if not argv:
        print(__doc__); return 1
    cmd, a = argv[0], argv[1:]
    if cmd == 'refresh':
        return refresh()
    if cmd == 'apps':
        apps_cmd(a); return 0
    if cmd == 'resolve':
        return resolve(a[0])
    if cmd == 'rows':
        rows(a[0], a[1] if len(a) > 1 else 'name'); return 0
    if cmd == 'log':
        new = not os.path.exists(LOG)
        with open(LOG, 'a', newline='', encoding='utf-8') as f:
            if new:
                f.write('Time,Package,What\n')
            f.write('%s,%s,"%s"\n' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), a[0], a[1].replace('"', '')))
        return 0
    if cmd == 'bm':
        bms, i = read_csv(BMS), int(a[1])
        if a[0] == 'GET':
            b = bms[i]
            print('\t'.join((b.get('Group', ''), b.get('Name', ''), b.get('Package', ''), b.get('Intent', ''))))
        elif a[0] == 'DEL':
            del bms[i]
            write_csv(BMS, ['Group', 'Name', 'Package', 'Intent'], bms)
        return 0
    if cmd == 'bm-add':
        bms = read_csv(BMS) + [dict(zip(['Group', 'Name', 'Package', 'Intent'], a))]
        write_csv(BMS, ['Group', 'Name', 'Package', 'Intent'], bms)
        return 0
    if cmd == 'cats':
        print('\n'.join(sorted({r['Category'] for r in load_db()}))); return 0
    if cmd == 'setcat':
        m = cat_map()
        if a[0] in m:
            m[a[0]]['Category'] = a[1]
        else:
            name = next((r['Name'] for r in load_db() if r['Package'] == a[0]), a[0])
            m[a[0]] = {'Package': a[0], 'Category': a[1], 'Name': name, 'DisplayName': ''}
        save_cat_map(m); return 0
    if cmd == 'name':
        print(next((r['Name'] for r in load_db() if r['Package'] == a[0]), a[0])); return 0
    if cmd == 'current-screen':
        return current_screen()
    if cmd == 'db-age':
        print(int((time.time() - os.path.getmtime(DB)) / 86400) if os.path.exists(DB) else 999); return 0
    err('unknown command: ' + cmd); return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
