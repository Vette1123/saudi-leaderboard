import hashlib, json, lzma, re, shutil, tempfile, unittest
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
import build
import search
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
        self.assertEqual(build.short_links('<a href="/org/my-team.html"><a href="/city/al-ahsa.html"><a href="/all.html"><a href="/index.html#@a">'),
                         '<a href="/org/my-team"><a href="/city/al-ahsa"><a href="/all"><a href="/#@a">')

    def test_every_page_ends_with_what_to_know(self):
        for name in ('index', 'join', 'how', '404'):
            text = (self.public / f'{name}.html').read_text(encoding='utf-8')
            note = re.search(r'<aside class="dn".*?</aside>', text, re.S)[0]
            self.assertEqual(note.count('<li>'), int(re.search(r'(\d+) things to know', note)[1]))
            self.assertTrue(text.index('<h2>Contributors</h2>') < text.index('<aside') < text.index('<footer class="wrap ft">'))
            self.assertFalse(re.search(r'<!--slot|{{(rules|updated)}}|<!--(TOP|FOOT)-->', text), name)

    def test_slots_can_be_filled(self):
        self.assertEqual(build.fill('a<!--slot x-->b<!--/slot-->c<!--slot y--><!--/slot-->', {'y': 'd'}), 'abcd')

    def test_every_organization_and_city_has_a_page(self):
        rows = [('org', o) for o in self.data['orgs']] + [('city', c) for c in self.data['cities']]
        self.assertEqual({f'{p.parent.name}/{p.stem}' for p in self.public.glob('*/*.html')}, {f"{kind}/{r['login'].lower()}" for kind, r in rows})  # and the one ranked last time is gone
        listed = re.findall(r'<loc>(.*?)</loc>', (self.public / 'sitemap.xml').read_text())
        every, machines = ((self.public / name).read_text(encoding='utf-8') for name in ('all.html', 'llms.txt'))
        for kind, r in rows:
            where = f"{kind}/{r['login'].lower()}"
            page = (self.public / f'{where}.html').read_text(encoding='utf-8')
            said = search.summary(r, len(self.data['orgs' if kind == 'org' else 'cities']))
            self.assertIn(f"{r['total']:,}", said)
            self.assertIn(f'<p class="lede">{said}</p>', page)  # without running any script
            self.assertIn(f'<meta name="description" content="{said}">', page)
            self.assertIn(f'<link rel="canonical" href="{build.URL}{where}">', page)
            self.assertEqual(page.count('h8v8h-8z'), 365)  # a square for every day
            crumbs, about = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)[1])['@graph']
            self.assertEqual((len(crumbs['itemListElement']), about['about']['name'], about['url']), (3, r['name'], build.URL + where))
            self.assertIn(build.URL + where, listed)
            self.assertIn(f'href="/{where}.html"', every)
            self.assertIn(f'({build.URL}{where})', machines)
            self.assertFalse(re.search(r'{{|<!--(TOP|FOOT|BODY|linked data|all pages)', page))
            self.assertEqual({h for h in re.findall(r'(?:href|src)="/([\w/.-]+?)(?:\?\d+)?(?:#[^"]*)?"', page) if not (self.public / h).exists()} - {'insights.html'}, set())

    def test_the_months_of_a_page_are_right_on_any_day(self):
        data = {'meta': {}, 'badges': {}, 'orgs': [], 'cities': []}
        for end in (date(2026, 12, 28) + timedelta(5 * k) for k in range(150)):
            for count in (12, 13):
                begin = date(end.year - 1, end.month, 1) if count == 13 else end - timedelta(364)
                data['meta'] = {'first': str(begin), 'last': str(end)}
                org = dict(login='team', name='Team', avatar='', rank=1, total=365, size=2, each=182, recent=[30], active=[30, 90, 365], badges=[], days=' '.join(['1'] * 365), months=[*range(1, count + 1)])
                data['orgs'] = [org]
                page = search.one_page(org, data, 'KEY')
                bars = re.findall(r'<li><span>(.*?)</span>', page)
                self.assertEqual((len(bars), bars[-1][:3], bars[-2][:3]), (count, f'{end:%b}', f'{end.replace(day=1) - timedelta(1):%b}'), end)
                self.assertEqual(len(set(bars)), count)
                self.assertIn(f'{bars[-1]} runs to {end.day} ', page)
                self.assertEqual('add up to more' in page, count == 13, end)
                left, right = ([int(x) for x in re.findall(r'grid-column-start:(\d+)', half)] for half in page.split('class="cal-m"')[1:])
                for places in (left, right):
                    self.assertTrue(all(b - a > 2 for a, b in zip(places, places[1:])), (end, places))  # no two names over each other
                self.assertEqual(page.count('h8v8h-8z'), 365)

        data['meta'], org['months'] = {'first': '2025-12-25', 'last': '2026-12-28'}, [*range(1, 13)]
        self.assertIn('January includes the days since 25 December 2025, so the months can add up to more', search.one_page(org, data, 'KEY'))

    def test_a_shared_link_says_the_rank(self):
        for kind, r in [('organizations', self.data['orgs'][0]), ('cities', self.data['cities'][0])]:
            page = (self.public / f'{search.path(r)}.html').read_text(encoding='utf-8')
            self.assertIn(f"<meta property=\"og:title\" content=\"{r['name']} is #{r['rank']} of {len(self.data['orgs' if kind == 'organizations' else 'cities'])} {kind} in Saudi Arabia\">", page)
            self.assertEqual('Is this your organization?' in page, kind == 'organizations')
        home = (self.public / 'index.html').read_text(encoding='utf-8')
        self.assertIn("r.login.toLowerCase().replace(/[^a-z0-9]+/g,'-')", home)  # the same address as `path` in search.py

    def test_a_page_says_how_far_an_organization_moved_in_a_week(self):
        last, org = date(2027, 1, 20), dict(login='Team', rank=3)
        rows = lambda **ranks: [[day.replace('d', '2027-01-'), 'team', str(rank), '9', '2'] for day, rank in ranks.items()]
        self.assertEqual(search.moved(org, rows(d14=9, d19=8), last), '')  # nothing is a week old yet
        self.assertEqual(search.moved(org, rows(d10=9, d13=5, d14=1), last), '<span class="ch ch-up">Up 2 places</span> since 13 January 2027')
        self.assertEqual(search.moved(org, rows(d11=2), last), '<span class="ch ch-down">Down 1 place</span> since 11 January 2027')  # no scan on the 12th and 13th
        self.assertEqual(search.moved(org, rows(d13=3), last), 'Same rank as on 13 January 2027')
        self.assertEqual(search.moved(org, [['2027-01-13', 'other', '1', '9', '2']], last), 'New since 13 January 2027')
        self.assertEqual(search.moved(org | {'ar': 'x'}, rows(d13=5), last), '')
        with patch.object(search, 'RULES', (4, '2027-01-14')):
            self.assertEqual(search.moved(org, rows(d13=5), last), '')  # other rules then
        self.assertEqual(search.RULES[0], scan.RULES, 'the rules changed: write the new number and the day of the first scan with them in search.py')

    def test_names_are_safe_in_the_new_pages(self):
        with self.copy() as folder:
            data = json.loads((folder / 'data/orgs.json').read_text(encoding='utf-8'))
            data['orgs'][0]['name'] = '</script><b>"Tricky" & | co</b> {{address}}'
            (folder / 'data/orgs.json').write_text(json.dumps(data), encoding='utf-8')
            build.build(folder)
            page = (folder / f"public/org/{data['orgs'][0]['login'].lower()}.html").read_text(encoding='utf-8')
            self.assertNotIn('<b>"Tricky"', page)
            self.assertIn('&lt;b&gt;&quot;Tricky&quot; &amp; co', page)
            for found in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
                json.loads(found)

    def test_a_podium_counts_only_the_people_in_the_city(self):
        cities = [dict(login='Riyadh'), dict(login='Abha')]
        people = [dict(login='a', city='Riyadh', total=5), dict(login='b', city='Jeddah', total=90), dict(login='c', city='Riyadh', total=7), dict(login='d', total=50)]
        scan.add_podiums(cities, people, [dict(login='big', members=['a', 'b', 'd']), dict(login='small', members=['c', 'abroad']), dict(login='away', members=['b'])])
        self.assertEqual(cities, [dict(login='Riyadh', top=[['small', 7], ['big', 5]]), dict(login='Abha')])


if __name__ == '__main__':
    unittest.main()
