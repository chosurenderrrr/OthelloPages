#!/usr/bin/env python3
"""Reads the list of coming tournaments from the site of the Japan Othello Association
(https://www.othello.gr.jp/competition_guide) and writes it as JSON for the tab "大会" of
Othello10.html.

    python3 joa_events.py docs/joa/events.json

Runs once a day in GitHub Actions of the OthelloPages repository
(.github/workflows/joa-events.yml).
Only the Python standard library is used.

What is kept of a tournament: its date, block, title, the address of its page, and three
short pieces of the announcement when they can be found: when, where, fee. Everything else
stays on the association's page, which the tab links to.

The site is asked slowly (a pause between requests), and the page of a tournament is asked
again only when its title changed or the copy is older than three days.
"""
import datetime
import html
import json
import os
import re
import sys
import time
import urllib.request

BASE = 'https://www.othello.gr.jp/competition_guide'
AGENT = 'Mozilla/5.0 (compatible; OthelloPages-schedule/1.0; +https://chosurenderrrr.github.io/OthelloPages/)'
PAUSE = 1.5            # seconds between requests
MAX_PAGES = 30         # list pages of ten
KEEP_DAYS = 3          # a tournament page is read again after this many days
FIELD_MAX = 400        # characters kept of one piece

# class of the "area" mark in the list -> name of the block
BLOCKS = [
    ('hokkaido', '北海道'), ('touhoku', '東北'), ('kita_kantou', '北関東'), ('higashi_kantou', '東関東'),
    ('ibaraki', '茨城'), ('tokyo', '東京'), ('kanagawa', '神奈川'), ('niigata', '新潟'),
    ('toukai', '東海'), ('chubu', '中部'), ('hokuriku', '北陸'), ('hokuriku_kinki', '近畿'),
    ('hyogo', '兵庫'), ('chu_shikoku', '中四国'), ('kyushu', '九州'),
]

# words a heading starts with -> the piece it opens
HEADS = [
    ('when', ('日時', '日程', '開催日時', '開催日', '期日', 'とき', '時間', 'スケジュール', 'タイムスケジュール')),
    ('venue', ('会場', '場所', '開催場所', '開催地', 'ところ')),
    ('fee', ('参加費', '参加料', '会費', '料金', '費用')),
]
# spaces: the plain one, the tab and the wide one of Japanese text
WIDE = chr(0x3000)
SPACES = ' \t' + WIDE
# characters that may stand in front of a heading word, and the ones that end it
MARKS = '【［[〔《<＜「『■□◆◇●○〇◯◎▼▽★☆・※＊*-－―—'
LEAD = MARKS + SPACES + '0123456789０１２３４５６７８９.．)）(（①②③④⑤⑥⑦⑧⑨⑩'
TAIL = '】］]〕》>＞」』:：/／' + SPACES
SP = '[' + SPACES + ']'


def fetch(url):
    req = urllib.request.Request(url, headers={'User-Agent': AGENT, 'Accept-Language': 'ja'})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode('utf-8', 'replace')


def text_of(fragment):
    """HTML of an announcement -> plain lines. Paragraphs are separated by an empty line."""
    s = re.sub(r'(?is)<(script|style)\b.*?</\1>', '', fragment)
    s = re.sub(r'(?i)<br\s*/?>', '\n', s)
    s = re.sub(r'(?i)</(p|div|li|tr|h[1-6]|table|ul|ol|dl|dt|dd)>', '\n\n', s)
    s = re.sub(r'(?i)</t[dh]>', ' ', s)
    s = re.sub(r'(?s)<[^>]+>', '', s)
    s = html.unescape(s).replace('\r', '').replace(chr(0xA0), ' ')
    out = []
    for ln in s.split('\n'):
        ln = re.sub(SP + '{2,}', WIDE, ln.strip(SPACES))      # runs of spaces (indentation, tables) -> one
        if ln == '':
            if out and out[-1] != '':
                out.append('')
        else:
            out.append(ln)
    while out and out[-1] == '':
        out.pop()
    return out


# the heading words as patterns: "日時" is also written "日　時" or "開 催 日"
HEAD_RE = sorted(((key, w, re.compile((SP + '*').join(re.escape(c) for c in w)))
                  for key, words in HEADS for w in words), key=lambda kwr: -len(kwr[1]))
# a line that starts with a short label and a colon: 方式：..., 交通: ...
NOT_LABEL = r'[^\s:：、。,.()（）0-9０-９]'
LABEL_COLON = re.compile('^' + NOT_LABEL + '{1,5}' + SP + '{0,2}' + NOT_LABEL + '{0,5}' + SP + '*[:：]')
MARK_FIRST = re.compile('^[【■□◆◇●○〇◯◎▼▽★☆＊*]')
NUMBERED = re.compile(r'^[（(]?[0-9０-９①-⑩]+[.．)）]\s*\S{1,10}[:：]')
RULE = re.compile(r'^[-－―—ー=＝_＿*＊~〜]{6,}$')


def heading(line):
    """(piece, rest of the line, style) when the line opens one of the pieces, else None.
    A heading is a known word at the start of the line, after marks such as 【 ■ 1. and
    followed by a closing mark, a colon, a space or the end of the line. style is 'mark'
    when a mark stood in front of the word (【日時】, ■日時), else 'plain' (日時：)."""
    body = line.lstrip(LEAD)
    style = 'mark' if len(body) < len(line) else 'plain'
    for key, word, pattern in HEAD_RE:
        m = pattern.match(body)
        if not m:
            continue
        rest = body[m.end():]
        if rest == '' or rest[0] in TAIL:
            return key, rest.lstrip(TAIL), style
        # 【日時・会場】 and the like: the first word decides
        m2 = re.match(r'[・／/＆&と、,][^】］\]:：]{1,8}[】］\]:：]', rest)
        if m2:
            return key, rest[m2.end():].lstrip(TAIL), style
    return None


def looks_like_heading(line, style):
    """Any heading, also one we do not keep (【定員】, ■賞品, 方式：...), or a ruled line: it
    ends the piece before it. After a heading without a mark (日時：), every "word：" line
    counts as one; after a heading with a mark only lines with a mark do, so that
    【参加費】 / 一般：1,500円 / 高校生：1,000円 stays together."""
    if MARK_FIRST.match(line) or NUMBERED.match(line) or RULE.match(line):
        return True
    return style == 'plain' and bool(LABEL_COLON.match(line))


def pieces(lines):
    """The three pieces of an announcement, each a few lines of text; missing ones are left out."""
    found = {}
    i = 0
    while i < len(lines):
        h = heading(lines[i]) if lines[i] else None
        if not h or h[0] in found:
            i += 1
            continue
        key, rest, style = h
        got = [rest] if rest else []
        i += 1
        # the lines of the same paragraph; when the heading stood alone, the next paragraph too
        while i < len(lines):
            ln = lines[i]
            if ln == '':
                if got:
                    break
                i += 1
                continue
            # the first line under a heading that stood alone is taken as it is
            if heading(ln) or (got and looks_like_heading(ln, style)):
                break
            got.append(ln)
            i += 1
            if len(got) >= 8:
                break
        # contact lines stay on the association's page
        got = [ln for ln in got if '@' not in ln and '＠' not in ln]
        text = '\n'.join(got).strip()
        if text:
            found[key] = text[:FIELD_MAX].rstrip() + ('…' if len(text) > FIELD_MAX else '')
    return found


def read_list():
    """Every tournament of the list "coming tournaments", in the order of the site."""
    events, seen = [], set()
    url = BASE
    for _ in range(MAX_PAGES):
        page = fetch(url)
        m = re.search(r'(?s)<ul class="list">(.*?)</ul>', page)
        block = m.group(1) if m else ''
        for item in re.finditer(r'(?s)<li>\s*<a href="([^"]+/competition_guide/(\d+))"[^>]*>(.*?)</a>\s*</li>', block):
            link, number, inner = item.group(1), int(item.group(2)), item.group(3)
            area = re.search(r'class="area\s*([A-Za-z0-9_\-]*)"', inner)
            date = re.search(r'(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日', inner)
            title = re.search(r'(?s)<dd>(.*?)</dd>', inner)
            if not date or number in seen:
                continue
            seen.add(number)
            events.append({
                'id': number,
                'url': link,
                'block': area.group(1) if area else '',
                'date': '%04d-%02d-%02d' % tuple(int(x) for x in date.groups()),
                'title': ' '.join(text_of(title.group(1))) if title else '',
            })
        nxt = re.search(r'<li class="next">\s*<a href="([^"]+)"', page)
        if not nxt or nxt.group(1) == url:
            break
        url = html.unescape(nxt.group(1))
        time.sleep(PAUSE)
    return events


def read_detail(url):
    page = fetch(url)
    m = re.search(r'(?s)<div class="articleBody"[^>]*>(.*?)</div>\s*</article>', page)
    if not m:
        m = re.search(r'(?s)<div class="articleBody"[^>]*>(.*?)</div>', page)
    return pieces(text_of(m.group(1))) if m else {}


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else 'events.json'
    old = {}
    try:
        with open(out, encoding='utf-8') as f:
            old = {e['id']: e for e in json.load(f).get('events', [])}
    except (OSError, ValueError, KeyError, TypeError):
        pass

    now = datetime.datetime.now(datetime.timezone.utc)
    today = (now + datetime.timedelta(hours=9)).strftime('%Y-%m-%d')      # the date in Japan
    events = [e for e in read_list() if e['date'] >= today]
    if not events and old:
        # the site answered, but nothing could be read: keep what there is rather than empty the tab
        sys.exit('no tournaments found on the site: the file is left as it is')
    asked = 0
    for e in events:
        prev = old.get(e['id'])
        fresh = False
        if prev and prev.get('title') == e['title'] and prev.get('read'):
            try:
                age = now - datetime.datetime.fromisoformat(prev['read'])
                fresh = age < datetime.timedelta(days=KEEP_DAYS)
            except ValueError:
                fresh = False
        if fresh:
            for k in ('when', 'venue', 'fee', 'read'):
                if k in prev:
                    e[k] = prev[k]
            continue
        time.sleep(PAUSE)
        try:
            e.update(read_detail(e['url']))
            e['read'] = now.isoformat(timespec='seconds')
            asked += 1
        except Exception as err:        # one page that fails does not stop the rest
            print('could not read %s: %s' % (e['url'], err), file=sys.stderr)
            if prev:
                for k in ('when', 'venue', 'fee', 'read'):
                    if k in prev:
                        e[k] = prev[k]
    events.sort(key=lambda e: (e['date'], e['id']))
    data = {
        'source': BASE,
        'fetched': now.isoformat(timespec='seconds'),
        'blocks': [{'id': k, 'name': v} for k, v in BLOCKS],
        'events': events,
    }
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print('%d tournaments from %s on, %d pages read' % (len(events), today, asked))


if __name__ == '__main__':
    main()
