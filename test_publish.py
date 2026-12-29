import hashlib, json, lzma, re, shutil, subprocess, tempfile, unittest
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
import build
import scan

DAY = date(2026, 12, 24)


def line(day, kind, i='', login='', total=0):
    return [str(day), kind, i, login, str(total)]


class RankChanges(unittest.TestCase):
    def was(self, *history):
        rows = [dict(id='a', login='a', total=9), dict(id='b', login='b', total=5)]
        return scan.compare('O', rows, str(DAY), list(history)), [r.get('was') for r in rows]

    def scan_on(self, days_ago, a, b, rules=scan.RULES):
        day = DAY - timedelta(days_ago)
        return [line(day, 'R', total=rules), line(day, 'O', 'a', 'a', a), line(day, 'O', 'b', 'b', b)]

    def test_compares_with_the_scan_before(self):
        self.assertEqual(self.was(*self.scan_on(7, 2, 1), *self.scan_on(1, 1, 2)), (str(DAY - timedelta(1)), [2, 1]))
        self.assertEqual(self.was(*self.scan_on(3, 1, 2), *self.scan_on(0, 2, 1)), (str(DAY - timedelta(3)), [2, 1]))  # no scan for two days

    def test_never_compares_across_a_change_of_rules(self):
        self.assertEqual(self.was(*self.scan_on(7, 1, 2, scan.RULES - 1)), (None, [None, None]))
        unmarked = [r for r in self.scan_on(7, 1, 2) if r[1] != 'R']  # scans from before the rules had a number
        self.assertEqual(self.was(*unmarked), (None, [None, None]))


class Cities(unittest.TestCase):
    def cities(self, *totals, city='Riyadh'):
        people = [dict(login=f'p{i}', total=t, private=0, city=city) for i, t in enumerate(totals)]
        return scan.by_city(people, {p['login']: [p['total']] + [0] * 364 for p in people}, {p['login']: [p['total']] for p in people})

    def test_a_city_never_describes_a_few_people(self):
        self.assertEqual(self.cities(*[5] * 9), [])
        self.assertEqual(self.cities(*[5] * 10, 1000), [])  # one person makes most of it
        self.assertEqual(self.cities(*[5] * 10, city=None), [])
        row, = self.cities(*[5] * 10)
        self.assertEqual((row['name'], row['ar'], row['size'], row['total'], row['each'], row['rank'], row['months']), ('Riyadh', 'الرياض', 10, 50, 5, 1, [50]))


class Published(unittest.TestCase):
    """A small scan, published for real into a temporary folder."""
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls.folder.name)
        with patch.object(build, 'STORE', root):
            db = scan.open_db()
            people = [('p1', 'sara-private-login', 'Sara Fullname', 4, 1000), ('p2', 'omar-private-login', 'Omar Fullname', 4, 0),
                      ('p3', 'noura-private-login', 'Noura Fullname', 9, 0), ('p4', 'huda-private-login', 'Huda Fullname', 1, 0), ('p5', 'alone-private-login', 'Alone Fullname', 2, 0)]
            with db:
                for i, login, name, each, private in people:
                    days = {str(DAY - timedelta(n)): each + n % 3 for n in range(364, -1, -1)}
                    removed = sum(days.values()) // 2 if i == 'p5' else 0
                    db.execute('insert into people(id, login, name, avatar, saudi, raw, private, removed, org_count, days, city) values(?,?,?,?,1,?,?,?,1,?,?)',
                               (i, login, name, f'https://avatars/{login}?s=80', sum(days.values()), private, removed, json.dumps(days), 'Riyadh'))
                db.executemany('insert into orgs(id, login, name, avatar) values(?,?,?,?)', [('o1', 'even', 'Even', 'e?s=80'), ('o2', 'uneven', 'Uneven', 'u?s=80'), ('o3', 'lonely', 'Lonely Org', 'l?s=80')])
                db.executemany('insert into links values(?,?,?,1)', [('o1', 'p1', 'member'), ('o1', 'p2', 'member'), ('o2', 'p3', 'member'), ('o2', 'p4', 'profile'), ('o3', 'p5', 'member')])
                db.executemany('insert into meta values(?, ?)', [('updated', f'{DAY}T12:00:00Z'), ('rules', '7')])
            (root / 'public/rank').mkdir(parents=True)
            (root / 'public/rank/gone.svg').touch()  # ranked last time
            with patch('builtins.print'), patch.object(scan, 'MIN_CITY_PEOPLE', 2):
                scan.publish()
                with db:
                    db.execute("delete from meta where key = 'rules'")  # a scan from before the rules had a number, published again
                scan.record(str(DAY), scan.summarize().orgs, root / 'again.csv.xz')
            db.close()
        cls.public = root / 'public'
        cls.history = [lzma.open(root / f'{name}.csv.xz', 'rt').read().splitlines() for name in ('history', 'again')]
        cls.data = build.read_data(root / 'public/data.js')

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    @contextmanager
    def copy(self):
        """The same scan in a folder of its own, to change and publish again."""
        with tempfile.TemporaryDirectory() as folder, patch.object(build, 'STORE', Path(folder)), patch('builtins.print'):
            shutil.copytree(self.root, folder, dirs_exist_ok=True)
            yield Path(folder)

    def test_no_person_on_the_public_pages(self):
        self.assertNotIn('people', self.data)
        for page in [p for p in self.public.rglob('*') if p.suffix in ('.html', '.js', '.svg', '.txt')] + [*(self.root / 'data').iterdir()]:
            text = page.read_text(encoding='utf-8')
            for word in ('private-login', 'Fullname', 'members'):
                self.assertFalse(word in text and (word != 'members' or page.name in ('data.js', 'orgs.json')), (page.name, word))

    def test_the_public_data_has_only_these_fields(self):
        self.assertEqual(set(self.data), {'meta', 'orgs', 'cities', 'badges'})
        self.assertEqual(set(self.data['meta']), {'orgs', 'updated', 'since', 'badges', 'first', 'last', 'placed'})
        shown = {'rank', 'login', 'name', 'avatar', 'total', 'each', 'private', 'months', 'recent', 'active', 'days', 'badges', 'linked', 'removed', 'size'}
        self.assertEqual({k for o in self.data['orgs'] for k in o}, shown)

    def test_an_opted_out_account_is_nowhere(self):
        """Not even right after it is added to optout.txt, before the next scan, and not in the history of earlier days."""
        out = 'omar-private-login'
        with self.copy() as folder, \
                patch.object(scan, 'OPTOUT', {hashlib.sha256(f'saudi-leaderboard:{out}'.encode()).hexdigest()}):
            path = folder / 'history.csv.xz'
            lines = lzma.open(path, 'rt').read()
            self.assertIn(out, lines)
            with lzma.open(path, 'wt') as f:
                f.write(lines.replace(str(DAY), str(DAY - timedelta(1))))  # as if from the day before
            scan.publish()
            self.assertNotIn(out, lzma.open(path, 'rt').read())
            for page in (p for p in folder.rglob('*') if p.suffix in ('.html', '.js', '.json', '.svg', '.csv', '.txt')):
                self.assertNotIn(out, page.read_text(encoding='utf-8'), page.name)
            self.assertNotIn('even', [o['login'] for o in build.read_data(folder / 'public/data.js')['orgs']])  # one person is left in it

    def test_a_renamed_account_stays_out(self):
        with self.copy() as folder:
            (folder / 'optout.txt').write_text('# hashes\n')
            scan.remove('Omar-Private-Login')
            with patch.object(scan, 'OPTOUT', scan.load_optouts()):
                self.assertTrue(scan.opted_out('omar-private-login', 'another id') and scan.opted_out('a-new-name', 'p2'))
                self.assertFalse(scan.opted_out('sara-private-login', 'p1'))
                db = scan.open_db()
                with db:
                    db.execute("update people set login = 'a-new-name' where id = 'p2'")
                    db.execute("insert into people select 'p6', 'third', 'Third', avatar, saudi, raw, private, 0, 1, days, checked, city from people where id = 'p1'")
                    db.execute("insert into links values('o1', 'p6', 'member', 1)")
                db.close()
                scan.publish()
            self.assertNotIn('a-new-name', lzma.open(folder / 'history.csv.xz', 'rt').read())
            even = next(o for o in build.read_data(folder / 'public/data.js')['orgs'] if o['login'] == 'even')
            self.assertEqual((even['size'], even['linked']), (2, 2))  # not "2 of 3"

    def test_an_organization_with_one_person_is_never_named_in_public(self):
        self.assertNotIn('Lonely', (self.public / 'data.js').read_text(encoding='utf-8'))

    def test_the_history_keeps_the_rules_of_the_scan(self):
        first, again = self.history
        self.assertIn(f'{DAY},R,,,7', first)
        self.assertEqual([l for l in again if ',R,' in l], [])
        self.assertEqual(len(again), len(first) - 1)

    def test_public_pages_have_every_file_they_load(self):
        for page in ('index.html', 'join.html', 'how.html'):
            text = (self.public / page).read_text(encoding='utf-8')
            self.assertEqual({h for h in re.findall(r'href="([\w-]+\.html)', text) if not (self.public / h).exists()}, {'insights.html'}, page)  # five people are too few for the charts
            for src in re.findall(r'<script src="([^"]+)"', (self.public / page).read_text(encoding='utf-8')):
                self.assertTrue((self.public / src).exists(), (page, src))

    def test_a_scan_that_ends_after_midnight_keeps_its_last_day(self):
        after = str(DAY + timedelta(1))
        with self.copy() as folder:
            db = scan.open_db()
            with db:
                db.execute("update meta set value = ? where key = 'updated'", (f'{after}T00:10:00Z',))
            db.close()
            scan.publish()
            meta = build.read_data(folder / 'public/data.js')['meta']
            self.assertEqual((meta['last'], meta['updated'][:10]), (str(DAY), after))
            self.assertEqual({l.split(',')[0] for l in lzma.open(folder / 'history.csv.xz', 'rt').read().splitlines()}, {str(DAY)})

    def test_every_ranked_organization_has_a_rank_picture(self):
        self.assertEqual({p.stem for p in (self.public / 'rank').iterdir()}, {o['login'].lower() for o in self.data['orgs']})
        first = next(o['login'] for o in self.data['orgs'] if o['rank'] == 1)
        self.assertIn(f'#1 of {len(self.data["orgs"])}<', (self.public / f'rank/{first}.svg').read_text(encoding='utf-8'))

    @unittest.skipUnless(shutil.which('node'), 'needs Node')
    def test_the_profile_check_knows_the_leaderboard(self):
        page = (self.public / 'join.html').read_text(encoding='utf-8')
        code = page[page.index('let RULES'):page.index("document.getElementById('check')")]
        first = self.data['orgs'][0]
        accounts = {'users/someone': {'type': 'User', 'location': 'Riyadh', 'company': '@' + first['login'].upper()}, 'orgs/' + first['login'].lower(): {'login': first['login'], 'location': 'Riyadh'},
                    'users/other': {'type': 'User', 'location': 'Riyadh', 'company': '@tiny'}, 'orgs/tiny': {'login': 'tiny', 'location': 'Riyadh'},
                    'users/' + first['login']: {'type': 'Organization', 'login': first['login'], 'location': 'Riyadh'}, 'users/tiny': {'type': 'Organization', 'login': 'tiny', 'location': 'Riyadh'}}
        run = 'const [code,accounts,data,names]=JSON.parse(require("fs").readFileSync(0));global.window=global;const said=(...parts)=>parts.flat().join("");' \
              'const document={createElement:()=>({}),head:{append(s){if(data)global.DATA=data;setTimeout(data?s.onload:s.onerror)}}};' \
              'const check=eval(code.replace("function line(","function drawn(")+";const line=said;look");' \
              'global.fetch=async url=>{const a=accounts[url.split(".com/")[1]];return {status:a?200:404,ok:!!a,json:async()=>a}};(async()=>{const all=[];for(const n of names)all.push(await check(n));console.log(JSON.stringify(all))})()'
        ask = lambda data: json.loads(subprocess.run(['node', '-e', run], input=json.dumps([code, accounts, data, ['someone', 'other', first['login'], 'tiny']]), stdout=subprocess.PIPE, text=True, check=True, timeout=60).stdout)
        listed = f"@{first['login']} is number 1 of {len(self.data['orgs'])} on the leaderboard."
        someone, other, org, small = ask(self.data)
        self.assertEqual(someone[1], 'okYour organization ' + listed)
        self.assertIn('asYour organization is @tiny. It isn’t on the leaderboard yet.', other[1])
        self.assertEqual(org[1], 'ok' + listed)
        self.assertIn('This organization isn’t on the leaderboard yet.', small[1])
        someone, other, org, small = ask(None)  # the numbers could not be loaded
        self.assertEqual((someone[1], other[1]), (f"okYour organization is @{first['login']}.", 'okYour organization is @tiny.'))
        self.assertEqual(org[1], small[1])

    @unittest.skipUnless(shutil.which('node'), 'needs Node')
    def test_a_late_update_is_said(self):
        home = (self.public / 'index.html').read_text(encoding='utf-8')
        code = re.search(r'id="late" hidden></p><script>(.*?)</script>', home, re.S)[1]
        run = 'const [code,head,now]=JSON.parse(require("fs").readFileSync(0)),p={hidden:true},document={head:{innerHTML:head},getElementById:()=>p};Date.now=()=>now;eval(code);console.log(JSON.stringify(p))'
        for after, late in ((0, False), (3, False), (5, True)):
            now = (DAY - date(1970, 1, 1)).days + after
            p = json.loads(subprocess.run(['node', '-e', run], input=json.dumps([code, home, now * 864e5]), stdout=subprocess.PIPE, text=True, check=True, timeout=60).stdout)
            self.assertEqual(p['hidden'], not late, after)
        self.assertEqual(p['textContent'], f'The daily update is late. These numbers are from {DAY.day} {DAY:%B}.')

    def test_what_a_row_says(self):
        rows = {o['login']: o for o in self.data['orgs']}
        self.assertEqual(rows['even']['private'], 1000)
        self.assertEqual(rows['even']['active'], [30, 90, 365])
        self.assertTrue(all(o['days'] for o in rows.values()))
        self.assertEqual(rows['even']['recent'][0], 300)  # two people at 4, 5 and 6 a day for 30 days

    def test_the_public_history(self):
        lines = (self.root / 'data/history.csv').read_text().splitlines()
        self.assertEqual(lines[0], 'date,organization,rank,contributions,people')
        self.assertEqual(lines[1:], [f"{DAY},{o['login']},{o['rank']},{o['total']},{o['size']}" for o in self.data['orgs']])

    def test_the_text_version(self):
        text = (self.public / 'llms.txt').read_text(encoding='utf-8')
        for o in self.data['orgs']:
            self.assertIn(f"{o['rank']}. [{o['name']}](https://github.com/{o['login']}): {o['total']:,} contributions, 2 people", text)
        self.assertIn('1. Riyadh: ', text)

    def test_search_engines_find_every_page_and_the_ranking(self):
        home = (self.public / 'index.html').read_text(encoding='utf-8')
        plain = re.search(r'<noscript><style>.*?</noscript>', home, re.S)[0]
        for r in self.data['orgs'] + self.data['cities']:
            self.assertIn(f"<bdi>{r['name']}</bdi>: {r['total']:,} contributions", plain)
        site, numbers = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', home, re.S)[1])['@graph']
        self.assertEqual((site['url'], numbers['dateModified']), (build.URL, str(DAY)))
        self.assertTrue(all((build.ROOT / 'data' / d['contentUrl'].rsplit('/', 1)[1]).exists() for d in numbers['distribution']))
        listed = re.findall(r'<loc>(.*?)</loc>', (self.public / 'sitemap.xml').read_text())
        for name in ('index', 'how', 'join'):
            text = (self.public / f'{name}.html').read_text(encoding='utf-8')
            self.assertIn(re.search(r'<link rel="canonical" href="(.*?)">', text)[1], listed)
            self.assertTrue(50 < len(re.search(r'<meta name="description" content="(.*?)">', text)[1]) < 165, name)
            self.assertNotIn('noindex', text)

    def test_short_links(self):
        self.assertEqual(build.short_links('<a href="index.html"><a href="index.html#cities"><a href="how.html#note"><a href="https://a.com/x.html">'),
                         '<a href="/"><a href="/#cities"><a href="/how#note"><a href="https://a.com/x.html">')

    def test_every_page_ends_with_what_to_know(self):
        for name in ('index', 'join', 'how', '404'):
            text = (self.public / f'{name}.html').read_text(encoding='utf-8')
            note = re.search(r'<aside class="dn".*?</aside>', text, re.S)[0]
            self.assertEqual(note.count('<li>'), int(re.search(r'(\d+) things to know', note)[1]))
            self.assertTrue(text.index('<h2>Contributors</h2>') < text.index('<aside') < text.index('<footer class="wrap ft">'))
            self.assertFalse(re.search(r'<!--slot|{{(rules|updated)}}|<!--(TOP|FOOT)-->', text), name)

    def test_slots_can_be_filled(self):
        self.assertEqual(build.fill('a<!--slot x-->b<!--/slot-->c<!--slot y--><!--/slot-->', {'y': 'd'}), 'abcd')

    def test_a_podium_counts_only_the_people_in_the_city(self):
        cities = [dict(login='Riyadh'), dict(login='Abha')]
        people = [dict(login='a', city='Riyadh', total=5), dict(login='b', city='Jeddah', total=90), dict(login='c', city='Riyadh', total=7), dict(login='d', total=50)]
        scan.add_podiums(cities, people, [dict(login='big', members=['a', 'b', 'd']), dict(login='small', members=['c', 'abroad']), dict(login='away', members=['b'])])
        self.assertEqual(cities, [dict(login='Riyadh', top=[['small', 7], ['big', 5]]), dict(login='Abha')])


if __name__ == '__main__':
    unittest.main()
