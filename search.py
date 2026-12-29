"""A page for every listed organization and city, one with all of them, and what search engines and language models read:
schema.org data. Everything is in the HTML itself, because most of these readers don't run scripts."""
import re
from datetime import date, timedelta
from html import escape
from urllib.parse import quote

RULES = 3, '2026-12-27'  # RULES in scan.py, and the first day in history.csv that was scanned with them
MONTHS = 'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'


def clean(text):
    return re.sub(r'[\s\[\]|]+', ' ', text).strip()


def title(r):
    return clean(r['name'] or r['login'])


def path(r):
    """/org/salla or /city/al-ahsa. Only cities have an Arabic name."""
    return f"{'city' if 'ar' in r else 'org'}/{re.sub(r'[^a-z0-9]+', '-', r['login'].lower())}"


def say(day):
    d = date.fromisoformat(day)
    return f'{d.day} {MONTHS[d.month - 1]} {d.year}'


def total(r):
    return f"{r['total']:,} contributions, {r['size']:,} people"


def headline(r, of):
    """The title of a shared link."""
    return f"{title(r)} is #{r['rank']} of {of} {'cities' if 'ar' in r else 'organizations'} in Saudi Arabia"


def summary(r, of):
    """One sentence that also makes sense on its own, in search results and in answers of language models."""
    if 'ar' in r:
        return (f"{r['name']} is #{r['rank']} of {of} cities in Saudi Arabia by GitHub contributions: "
                f"{r['total']:,} in the last 365 days, by {r['size']:,} people.")
    return (f"{title(r)} is #{r['rank']} of {of} organizations in Saudi Arabia by GitHub contributions: "
            f"{r['total']:,} in the last 365 days, by {r['size']:,} people.")


def calendar(r, last):
    """The year of days as on the leaderboard, in two halves that stand next to each other, or below each other on a phone."""
    days = [d for t in map(int, r['days'].split()) for d in ([0] * -t if t < 0 else [t])]
    seen = sorted(set(days) - {0})
    level = {v: -(-4 * (i + 1) // len(seen)) for i, v in enumerate(seen)} | {0: 0}
    first = last - timedelta(len(days) - 1)
    shift = (first.weekday() + 1) % 7  # Sunday at the top
    wide = -(-(shift + len(days)) // 14)  # weeks in each half
    paths, names = [[''] * 5, [''] * 5], ['', '']
    for i, v in enumerate(days):
        week, day, on = *divmod(i + shift, 7), first + timedelta(i)
        half, x = divmod(week, wide)
        paths[half][level[v]] += f'M{10 * x} {10 * day}h8v8h-8z'
        if on.day == 1 and not (half and x > wide - 3):
            if x > wide - 2:  # no room at the end of the first half: the name starts the second
                half, x = 1, 0
            names[half] += f'<span style="grid-column-start:{x + 1}">{MONTHS[on.month - 1][:3]}</span>'
    top = first + timedelta(len(days) - 1 - days[::-1].index(max(days)))
    halves = ''.join(f'<div><div class="cal-m" style="grid-template-columns:repeat({wide},minmax(0,1fr))">{n}</div><svg viewBox="0 0 {10 * wide - 2} 68">'
                     + ''.join(f'<path class="c{c}" d="{d}"/>' for c, d in enumerate(p) if d) + '</svg></div>' for n, p in zip(names, paths))
    return f'<div class="cal yr" role="img" aria-label="Contributions by day. Busiest: {say(str(top))}, {max(days):,}.">{halves}</div>'


def moved(r, history, last):
    """How far an organization has moved since the last scan that is at least a week old. history: the rows of history.csv.
    Only days with today's rules count, so a change of rules never looks like a climb or a fall."""
    day = max((h[0] for h in history if RULES[1] <= h[0] <= str(last - timedelta(7))), default=None)
    if 'ar' in r or not day:
        return ''
    was = next((int(h[2]) for h in history if h[0] == day and h[1].lower() == r['login'].lower()), None)
    if was is None:
        return f'New since {say(day)}'
    up = was - r['rank']
    return f"<span class=\"ch ch-{'up' if up > 0 else 'down'}\">{'Up' if up > 0 else 'Down'} {abs(up)} {'place' if abs(up) == 1 else 'places'}</span> since {say(day)}" if up else f'Same rank as on {say(day)}'


def for_owners(r, picture, url, repository):
    """What the people of an organization can do with its page. picture: its rank for a README, as an SVG."""
    text = f"[![Rank on the Saudi Arabia GitHub Leaderboard]({url}rank/{r['login'].lower()}.svg)]({url}#@{r['login']})"
    wrong = f"https://github.com/{repository}/issues/new?template=1-wrong-or-missing.yml&amp;what={quote('@' + r['login'])}"
    return (f'<section class="lead own"><h2>Is this your organization?</h2><div class="rp">{picture}<button type="button" class="tl" id="readme" data-text="{escape(text)}"><span aria-live="polite">Copy this rank picture for a README</span></button></div>'
            f'<p>The picture always shows the latest rank. If someone from your team isn’t counted, send them to <a class="lk" href="join.html">Get on the list</a>. '
            f'If a number looks wrong, <a class="lk" href="{wrong}" target="_blank" rel="noopener">report it on GitHub</a>.</p></section>')


def one_page(r, data, badge, history=()):
    """The text of the page of one organization or city."""
    is_city = 'ar' in r
    rows = data['cities' if is_city else 'orgs']
    here, first, last = rows.index(r), *(date.fromisoformat(data['meta'][k]) for k in ('first', 'last'))
    link = lambda o: f'<a class="lk" href="{path(o)}.html"><bdi>{escape(title(o))}</bdi></a>'
    figures = [(f"{r['total']:,}", 'contributions in the last 365 days, public and private'), (f"{r['recent'][0]:,}", 'of them in the last 30 days'),
               (f"{r['each']:,}", 'contributions per person'), (f"{r['active'][2]}", 'days of the 365 with at least one contribution')]
    most = max(*r['months'], 1)
    count = len(r['months'])  # 12, or 13 when the oldest month is held in full
    ends = [divmod(last.year * 12 + last.month - count + i, 12) for i in range(count)]
    names = [MONTHS[m] if count <= 12 else f'{MONTHS[m][:3]} {y}' for y, m in ends]  # with 13, the first and the last have the same name
    months = ''.join(f'<li><span>{names[i]}</span><i{" class=peak" if v == most else ""} style="--w:{v / most:.3f}"></i><b class="fig">{v:,}</b></li>' for i, v in enumerate(r['months']))
    note = f'{names[-1]} runs to {say(str(last))}.'
    if first < last - timedelta(364):
        begin = f'{names[0]} includes the days since' if (first.year, first.month - 1) != ends[0] else 'The months begin on'
        note = f'{begin} {say(str(first))}, so the months can add up to more than the 365 days. ' + note
    if is_city:
        orgs = {o['login']: o for o in data['orgs']}
        top = [orgs[t[0]] for t in r.get('top', ()) if t[0] in orgs]
        side = f'<h2>Top organizations</h2><ol class="near">{"".join(f"<li>{link(o)}</li>" for o in top)}</ol>' if top else ''
        picture, second = '', f'<p class="small"><bdi lang="ar">{escape(r["ar"])}</bdi></p>'
    else:
        badges = [(data['badges'][k], k, n) for k, n in r['badges']]
        side = '<h2>Badges</h2><ul class="won">' + ''.join(
            f'<li><img src="{badge.replace("KEY", k)}" alt="" width="48" height="48" loading="lazy"><span><b>{escape(b["name"])}</b>{f" ×{n}" if n > 1 else ""}<br>{escape(b["rule"])}</span></li>'
            for b, k, n in badges) + '</ul>' if badges else ''
        picture = f'<span class="av av-o"><img src="{escape(r["avatar"])}" alt="" width="48" height="48"></span>'
        second = f'<p class="small">@{escape(r["login"])}</p>'
    change = moved(r, history, last)
    second += f'<p class="small">{change}</p>' if change else ''
    # As on the leaderboard, a line is as long as the score next to the first one's
    def bar(o):
        part = o['total'] / max(rows[0]['total'], 1)
        return f'<i class="bl{" cr-" + str(o["rank"]) if o["rank"] < 4 else ""}" style="--w:{part if part >= .01 else 0:.4f}"></i>'  # less would look like a stray dot

    from_here = max(0, min(here - 2, len(rows) - 5))
    near = ''.join(f'<li{" class=me" if o is r else ""}><b class="fig">{o["rank"]}</b><span>{link(o) if o is not r else f"<b><bdi>{escape(title(o))}</bdi></b>"}</span><b class="fig">{o["total"]:,}</b>{bar(o)}</li>'
                   for o in rows[from_here:from_here + 5])
    see = f'index.html#@{r["login"]}' if not is_city else f'index.html#cities?q={quote(r["name"])}'
    return (f'<nav class="small" aria-label="Breadcrumb"><a class="lk" href="index.html">Leaderboard</a> / <a class="lk" href="all.html">All organizations and cities</a></nav>'
            f'<section class="lead hero"><p class="no say-fig{" cr-" + str(r["rank"]) if r["rank"] < 4 else ""}" aria-hidden="true">#{r["rank"]}</p><div class="nm1">{picture}<div><h1><bdi>{escape(title(r))}</bdi></h1>{second}</div></div>'
            f'<p class="lede">{escape(summary(r, len(rows)))}</p><p class="go"><a class="btn btn-solid" href="{see}">See it on the leaderboard</a>'
            + ('' if is_city else f'<a class="btn" href="https://github.com/{r["login"]}" target="_blank" rel="noopener">GitHub profile</a>') + f'</p>{bar(r)}</section>'
            '<ul class="bs4">' + ''.join(f'<li><p class="bn say-fig">{big}</p><p>{what}</p></li>' for big, what in figures) + '</ul>'
            f'<section class="lead"><h2>Contributions by day</h2>{calendar(r, last)}</section>'
            f'<div class="hg"><section><h2>Contributions by month</h2><ol class="mo">{months}</ol><p class="small">{note}</p></section>{f"<section>{side}</section>" if side else ""}</div>'
            f'<section class="lead"><h2>Around it in the ranking</h2><ol class="rows">{near}</ol></section>')


def all_page(data):
    """The text of the page that links to all the others."""
    rows = lambda kind: ''.join(f'<li value="{r["rank"]}"><a class="lk" href="{path(r)}.html"><bdi>{escape(title(r))}</bdi></a>: {total(r)}</li>' for r in data[kind])
    return ('<nav class="small" aria-label="Breadcrumb"><a class="lk" href="index.html">Leaderboard</a></nav>'
            '<section class="lead"><h1>All organizations and cities</h1><p class="lede">Every organization and city in Saudi Arabia on the leaderboard, ranked by GitHub contributions over the last 365 days.</p></section>'
            f'<div class="hg"><section><h2>Organizations</h2><ol class="all">{rows("orgs")}</ol></section><section><h2>Cities</h2><ol class="all">{rows("cities")}</ol></section></div>')


def crumbs(url, *steps):
    return {'@type': 'BreadcrumbList', 'itemListElement': [{'@type': 'ListItem', 'position': i, 'name': name, 'item': url + where} for i, (name, where) in enumerate(steps, 1)]}


def about(r, url, data):
    """What the page of one organization or city says, for search engines (schema.org)."""
    country, here = {'@type': 'Country', 'name': 'Saudi Arabia'}, url + path(r)
    thing = {'@type': 'City', 'name': r['name'], 'alternateName': r['ar'], 'containedInPlace': country} if 'ar' in r else \
        {'@type': 'Organization', 'name': title(r), 'sameAs': f"https://github.com/{r['login']}", 'logo': r['avatar'], 'areaServed': country}
    return [{'@type': 'WebPage', '@id': here, 'url': here, 'name': title(r), 'description': summary(r, len(data['cities' if 'ar' in r else 'orgs'])), 'inLanguage': 'en',
             'dateModified': data['meta']['updated'][:10], 'isPartOf': {'@id': url + '#site'}, 'about': thing}]


def ranking(kind, url, data):
    names = {'orgs': 'Organizations in Saudi Arabia by GitHub contributions', 'cities': 'Cities in Saudi Arabia by GitHub contributions'}
    return {'@type': 'ItemList', '@id': f'{url}all#{kind}', 'name': names[kind], 'numberOfItems': len(data[kind]), 'itemListOrder': 'https://schema.org/ItemListOrderDescending',
            'itemListElement': [{'@type': 'ListItem', 'position': i, 'name': title(r), 'url': url + path(r)} for i, r in enumerate(data[kind], 1)]}


def answers(data):
    """Common questions with today's answers, for llms.txt."""
    orgs, cities = data['orgs'], data['cities']
    first = lambda rows: ', '.join(f"{i}. {title(r)} ({r['total']:,})" for i, r in enumerate(rows[:5], 1))
    got = []
    if orgs:
        each = max(orgs, key=lambda o: o['each'])
        got += [f'Which organization in Saudi Arabia has the most GitHub contributions? {summary(orgs[0], len(orgs))} The first five: {first(orgs)}.',
                f"Which one has the most contributions per person? {title(each)}: {each['each']:,} per person, from {each['size']:,} people."]
    if cities:
        got += [f'Which city in Saudi Arabia has the most GitHub contributions? {summary(cities[0], len(cities))} The first five: {first(cities)}.']
    return got
