#!/usr/bin/env python3
"""Build the website in public/ from the pages in site/ and the numbers in data/. No GitHub token or scan is needed.

python3 build.py    then: python3 -m http.server 8000 --bind 127.0.0.1 --directory public
"""
import json, os, re, shutil, sys
from datetime import date
from html import escape
from pathlib import Path

import search
from places import ALONE, CITY, CLAIM, ELSEWHERE, SURE, for_browsers

ROOT = Path(__file__).resolve().parent  # the code and the pages
STORE = Path(os.environ.get('LEADERBOARD_STORE') or ROOT / 'local')  # what scan.py saves: state.db, history.csv.xz, optout.txt, data/ and public/
URL = 'https://gh-leaderboard.com/'  # also in the heads of the pages in site/
NAME = 'Saudi Arabia GitHub Leaderboard'
REPOSITORY = 'Faisal-Alaloola/saudi-leaderboard'
RAW = f'https://raw.githubusercontent.com/{REPOSITORY}/main/data/'
SIDE_PAGES = 'how', 'join'  # each has a template in site/
FILES = 'favicon.ico', 'favicon.svg', 'apple-touch-icon.png', 'site.webmanifest', 'icon-192.png', 'icon-512.png', 'icon-maskable-512.png', 'og.png', '_headers'
SLOT = re.compile(r'<!--slot ([\w-]+)-->(.*?)<!--/slot-->', re.S)


def fill(page, slots):
    """Parts of a page between <!--slot name--> and <!--/slot--> can be replaced. By default they stay as written."""
    return SLOT.sub(lambda m: slots.get(m[1], m[2]), page)


def side_page(name, home, updated):
    """A page with its own text, and the styles, header, footer and light mode button of `home`, the leaderboard page."""
    top = home[home.index('<div class="top">'):home.index('<div class="open"')].strip()
    top = top.replace(' aria-current="page"', '').replace(f'href="{name}.html"', f'href="{name}.html" aria-current="page"')
    top = re.sub(r'(<p class="site say-fig">)(.*?)(</p>)', r'\1<a href="index.html">\2</a>\3', top)
    day = date.fromisoformat(updated[:10])
    rules = dict(sure=SURE, city=CITY, alone=ALONE, elsewhere=ELSEWHERE, claim=CLAIM)  # for the profile check on the join page
    page = (ROOT / f'site/{name}.template.html').read_text(encoding='utf-8')
    for mark, text in (('/*HOME CSS*/', re.search(r'<style>\n(.*?)\n</style>', home, re.S)[1]), ('<!--TOP-->', top),
                       ('<!--FOOT-->', re.search(r'<!--foot-->(.*?)<!--end foot-->', home, re.S)[1]),
                       ('/*SUN JS*/', re.search(r'/\*sun\*/\n(.*?)\n/\*end sun\*/', home, re.S)[1]),
                       ('{{rules}}', json.dumps({k: for_browsers(p) for k, p in rules.items()}, ensure_ascii=False)),
                       ('{{updated}}', f'<time datetime="{day}">{day.day} {day:%B %Y}</time>')):
        page = page.replace(mark, text)
    return page


def from_the_root(page):
    """The page for missing addresses is shown at any depth, so its links start with a slash."""
    return re.sub(r'((?:href|src)=")(?![a-z]+:|[/#])', r'\1/', page).replace('url(fonts/', 'url(/fonts/')


def rank_picture(rank, of):
    """A small picture with an organization's rank, for its README."""
    text, say = f'#{rank} of {of}', NAME
    left, right = 206, 22 + 7 * len(text)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{left + right}" height="24" role="img" aria-label="{say}: {text}"><title>{say}: {text}</title>
<clipPath id="r"><rect width="{left + right}" height="24" rx="5"/></clipPath><g clip-path="url(#r)"><path fill="#14171c" d="M0 0h{left}v24H0z"/><path fill="#23713a" d="M{left} 0h{right}v24H{left}z"/></g>
<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11"><text x="11" y="16" textLength="{left - 22}">{say}</text><text x="{left + 11}" y="16" font-weight="700" textLength="{right - 22}">{text}</text></g></svg>
'''


def as_script(data):
    """JSON that is safe inside a <script>."""
    return json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')


def write_data(path, data):
    """A script rather than plain JSON, so index.html also works when opened straight from disk."""
    path.write_text(f'window.DATA={as_script(data)};\n', encoding='utf-8')


def read_data(path):
    return json.loads(path.read_text(encoding='utf-8')[len('window.DATA='):].rstrip(';\n'))


def charts_as_text(charts):
    """What every chart shows and who it covers, for browsers and search engines that don't run the script of the page."""
    return f"<p>{escape(charts['lede'])}</p>" + ''.join(
        f'<h2 style="font-size:20px;margin-top:24px">{escape(title)}</h2><p>{escape(line)} {escape(who)}. {escape(about)}</p>' for title, about, _, line, who in charts['findings'].values())


def insights_page(home, charts):
    """The charts, with their numbers inside the page. The fonts, light mode button and footer come from `home`, the leaderboard page."""
    css, code = re.findall(r'/\*sun.*?\*/\n(.*?)\n/\*end sun\*/', home, re.S)
    page = (ROOT / 'site/insights.template.html').read_text(encoding='utf-8')
    for mark, text in (('/*FONTS*/', '\n'.join(re.findall(r'^@font-face.*$', home, re.M))), ('/*SUN CSS*/', css), ('/*SUN JS*/', code),
                       ('<!--SUN-->', re.search(r'<!--sun-->(.*?)<!--end sun-->', home, re.S)[1]),
                       ('/*NOTE CSS*/', re.search(r'/\*note.*?\*/\n(.*?)\n/\*end note\*/', home, re.S)[1]),
                       ('<!--FOOT-->', re.search(r'<!--foot-->(.*?)<!--end foot-->', home, re.S)[1]),
                       ('<!--charts as text-->', charts_as_text(charts)),
                       ('/*DATA*/null', as_script(charts))):  # last, so no name in it can be taken for a marker
        page = page.replace(mark, text)
    return page


def write_pages(out, folder, updated, slots={}):
    """The pages with their icons, fonts and badges, in the folder `out`. They load their numbers from data.js, except the charts, whose
    numbers are in folder/data/insights.json. A small trial has none, and then there is no such page."""
    out.mkdir(parents=True, exist_ok=True)
    home = (ROOT / 'site/index.html').read_text(encoding='utf-8')
    pages, charts = {'index': home} | {k: side_page(k, home, updated) for k in (*SIDE_PAGES, '404')}, folder / 'data/insights.json'
    if charts.exists():
        pages['insights'] = insights_page(home, json.loads(charts.read_text(encoding='utf-8')))
    for name, page in pages.items():
        page = fill(page, slots)
        (out / f'{name}.html').write_text(from_the_root(page) if name == '404' else page, encoding='utf-8')
    for name in FILES:
        shutil.copy(ROOT / 'site' / name, out)
    for folder in ('fonts', 'badges'):
        shutil.copytree(ROOT / 'site' / folder, out / folder, dirs_exist_ok=True)


def for_machines(data, charts=None):
    """llms.txt: the rankings as plain text, for language models and anyone who prefers text."""
    clean, total = search.clean, search.total
    lines = [f'# {NAME}', '',
             '> Organizations and cities in Saudi Arabia, ranked by the GitHub contributions of their people over the last 365 days, public and private.', '',
             f"Updated {data['meta']['updated'][:10]}. An organization's score is the sum of the people who count for it: public members with no other organization, "
             'and people whose profile names it with @ in the company field. It needs at least 2 people and is not listed while one of them makes 95% or more of its score. '
             'Steady automated activity is subtracted. Contributions measure activity, not quality, and private ones cannot be verified. '
             'This is an independent project, not affiliated with GitHub or any government body.', '',
             '## Pages', '', *(f'- [{title}]({URL}{page}): {what}' for title, page, what in (
                 ('Leaderboard', '', 'the full ranking, with charts and badges'), ('All organizations and cities', 'all', 'links to a page for each one'), ('Insights', 'insights', 'the year in charts'), ('How it works', 'how', 'the ranking rules'),
                 ('Get on the list', 'join', 'what to change on a GitHub profile'))),
             '', '## Data', '', f'- [orgs.json]({RAW}orgs.json): every number on the leaderboard', f'- [history.csv]({RAW}history.csv): the rank, total and people of each organization, day by day',
             '', '## Common questions', '', *(f'- {line}' for line in search.answers(data)),
             *(['', '## The year in charts', '', charts['lede'], '', *(f"- {title}: {line.replace('Each block is one person. ', '')} ({who})" for title, _, _, line, who in charts['findings'].values() if line)] if charts else []),
             '', '## Organizations', '', *(f"{o['rank']}. [{clean(o['name'] or o['login'])}](https://github.com/{o['login']}): {total(o)}. [Page]({URL}{search.path(o)})" for o in data['orgs']),
             '', '## Cities', '', *(f"{c['rank']}. {c['name']}: {total(c)}. Arabic name: {c['ar']}. [Page]({URL}{search.path(c)})" for c in data['cities']), '']
    return '\n'.join(lines)


def as_text(data):
    """The rankings for browsers and search engines that don't run the script of the page."""
    def rows(kind):
        return ''.join(f'<li><a class="lk" href="{search.path(r)}.html"><bdi>{escape((r["name"] or r["login"]).strip())}</bdi>: '
                       f"{r['total']:,} contributions</a>, {r['size']:,} people</li>" for r in data[kind])
    return ('<noscript><style>main{display:none}.plain ol{list-style:decimal;margin:16px 0 48px;padding-inline-start:40px;line-height:1.9}</style><div class="wrap plain">'
            f"<h2>Organizations</h2><ol>{rows('orgs')}</ol><h2>Cities</h2><ol>{rows('cities')}</ol></div></noscript>")


def structured(data):
    """What the site is and where its data can be downloaded, for search engines (schema.org)."""
    meta, raw = data['meta'], RAW
    files = [('application/json', 'orgs.json'), ('text/csv', 'history.csv')]
    site = {'@type': 'WebSite', '@id': URL + '#site', 'name': NAME, 'url': URL, 'inLanguage': 'en'}
    numbers = {'@type': 'Dataset', 'name': f'{NAME}: organizations and cities', 'url': URL, 'isPartOf': {'@id': URL + '#site'},
               'description': 'Organizations and cities in Saudi Arabia, ranked by the GitHub contributions of their people over the last 365 days: totals, people counted, '
                              'months and ranks. It names organizations, never people, and is updated once a day.',
               'dateModified': meta['updated'][:10], 'temporalCoverage': f"{meta['first']}/{meta['last']}", 'spatialCoverage': 'Saudi Arabia', 'isAccessibleForFree': True,
               'license': f'https://github.com/{REPOSITORY}/blob/main/LICENSE', 'creator': {'@type': 'Person', 'name': 'Faisal Alaloola', 'url': 'https://github.com/Faisal-Alaloola'},
               'distribution': [{'@type': 'DataDownload', 'encodingFormat': kind, 'contentUrl': raw + name} for kind, name in files],
               'keywords': ['GitHub', 'Saudi Arabia', 'open source', 'software developers', 'contributions', 'ranking'], 'sameAs': f'https://github.com/{REPOSITORY}',
               'variableMeasured': ['GitHub contributions in 365 days', 'People counted', 'Contributions per person', 'Contributions by month', 'Active days', 'Rank'], 'image': URL + 'og.png'}
    return linked_data(site, numbers) + '\n' + linked_data(search.ranking('orgs', URL, data), search.ranking('cities', URL, data))


def linked_data(*graph):
    return f"<script type=\"application/ld+json\">{as_script({'@context': 'https://schema.org', '@graph': graph})}</script>"


def search_pages(out, home, data, history):
    """A page for every listed organization and city, and one that links to them all. Returns their addresses."""
    page, badge = side_page('page', home, data['meta']['updated']), '/' + re.search(r'badges/\$\{k\}\.svg\?\d+', home)[0].replace('${k}', 'KEY')
    every, done = 'All organizations and cities', []
    for folder in ('org', 'city'):  # someone who left the list has no page
        shutil.rmtree(out / folder, ignore_errors=True)
        (out / folder).mkdir()
    for r in (None, *data['orgs'], *data['cities']):
        where, name = (search.path(r), search.title(r)) if r else ('all', every)
        line = search.summary(r, len(data['cities' if 'ar' in r else 'orgs'])) if r else \
            f"All {len(data['orgs'])} organizations and {len(data['cities'])} cities on the leaderboard, with their rank, GitHub contributions and number of people. Updated every day."
        steps = [('Leaderboard', ''), (every, 'all'), *([(name, where)] if r else [])]
        graph = [search.crumbs(URL, *steps), *(search.about(r, URL, data) if r else [])]
        body = search.one_page(r, data, badge, history) if r else search.all_page(data)
        if r and 'ar' not in r:
            body += search.for_owners(r, rank_picture(r['rank'], len(data['orgs'])).strip(), URL, REPOSITORY)
        text = page
        for mark, value in (('{{title}}', escape(name + (' on GitHub' if r else ''))), ('{{name}}', escape(name)), ('{{headline}}', escape(search.headline(r, len(data['cities' if 'ar' in r else 'orgs'])) if r else name)), ('{{description}}', escape(line)), ('{{address}}', URL + where),
                            ('<!--linked data-->', linked_data(*graph)), ('<!--BODY-->', body)):
            text = text.replace(mark, value)
        (out / f'{where}.html').write_text(from_the_root(text), encoding='utf-8')
        done.append(where)
    return done


def short_links(page):
    """Links between the pages as Cloudflare serves them, /insights instead of insights.html, which it would answer with a redirect."""
    return re.sub(r'(href="|replace\(\')/?((?:org/|city/)?[a-z0-9-]+)\.html', lambda m: m[1] + '/' + ('' if m[2] == 'index' else m[2]), page)


def build(folder):
    """From folder/data/ to folder/public/."""
    data, out = json.loads((folder / 'data/orgs.json').read_text(encoding='utf-8')), folder / 'public'
    updated = data['meta']['updated']
    write_pages(out, folder, updated)
    home = (out / 'index.html').read_text(encoding='utf-8')
    home = home.replace('<!--structured data-->', structured(data)).replace('<!--ranking as text-->', as_text(data))
    (out / 'index.html').write_text(home, encoding='utf-8')
    past = folder / 'data/history.csv'
    found = search_pages(out, home, data, [line.split(',') for line in past.read_text(encoding='utf-8').splitlines()[1:]] if past.exists() else [])
    steps = dict(insights='Insights', how='How it works', join='Get on the list')
    for file in out.rglob('*.html'):
        text = file.read_text(encoding='utf-8').replace('<!--all pages-->', f'<a class="lk" href="{"" if file.stem in ("index", *steps) else "/"}all.html">All organizations and cities</a> · ')
        if file.stem in steps and file.parent == out:
            text = text.replace('</head>', linked_data(search.crumbs(URL, ('Leaderboard', ''), (steps[file.stem], file.stem))) + '\n</head>')
        file.write_text(text, encoding='utf-8')
    charts = folder / 'data/insights.json'
    write_data(out / 'data.js', data)
    ranks = out / 'rank'
    ranks.mkdir(exist_ok=True)
    for old in ranks.glob('*.svg'):
        old.unlink()
    for o in data['orgs']:
        (ranks / f"{o['login'].lower()}.svg").write_text(rank_picture(o['rank'], len(data['orgs'])), encoding='utf-8')
    (out / 'llms.txt').write_text(for_machines(data, json.loads(charts.read_text(encoding='utf-8')) if charts.exists() else None), encoding='utf-8')
    (out / 'robots.txt').write_text(f'# The rankings as plain text, for language models: {URL}llms.txt\n' + 'User-agent: *\nAllow: /\n' + f'Sitemap: {URL}sitemap.xml\n', encoding='utf-8')
    pages = ''.join(f'<url><loc>{URL}{p}</loc></url>' for p in ('', 'insights', *found, *SIDE_PAGES)).replace('</loc>', f'</loc><lastmod>{updated[:10]}</lastmod>', 2 + len(found))
    (out / 'sitemap.xml').write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{pages}</urlset>\n', encoding='utf-8')
    print(f"built {out}: {len(data['orgs'])} organizations, {len(data['cities'])} cities")


if __name__ == '__main__':
    build(ROOT)
    if '--short-links' in sys.argv:  # for Cloudflare only: a simple local server can't open /insights
        for file in (ROOT / 'public').rglob('*.html'):
            file.write_text(short_links(file.read_text(encoding='utf-8')), encoding='utf-8')
