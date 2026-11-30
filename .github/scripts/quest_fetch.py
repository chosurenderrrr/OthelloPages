#!/usr/bin/env python3
"""Reads profiles and game records of Othello Quest players and keeps them as JSON for the
tab "クエスト" of Othello10.html.

    python3 quest_fetch.py docs/quest/users.json docs/quest/data.json

Runs in GitHub Actions of the OthelloPages repository (.github/workflows/quest.yml). Only the Python
standard library is used.

It talks to the game server the way the web page of the game (http://questgames.net/reversi)
does: socket.io 0.9 over plain HTTP long polling, and only with messages that this web page
itself sends to show a player's page and a game. This is not a published interface: it can
stop working whenever the game changes, and then this script fails without harming the data.

What the web page can show, and so what this script can get:
  * the page of a player: rating, totals, and the id of the game the player played last;
  * a game, when its id is known.
There is no list of a player's past games. The history here therefore grows by one game per
run and player at most (the last one played); other games are added by their id (the list
"want" in users.json, filled from the tab).

users.json (written by the tab):   {"users": ["id", ...], "want": ["game id", ...], "refresh": "..."}
data.json (written here):          {"fetched", "users", "profiles": {id: {...}}, "games": [...]}
                                   ("fetched" is the time of the last run that changed something)
"""
import datetime
import json
import os
import re
import sys
import time
import urllib.request

HOST = 'http://questgames.net:3002/socket.io/1/'
AGENT = 'Mozilla/5.0 (compatible; OthelloPages-quest/1.0; +https://chosurenderrrr.github.io/OthelloPages/)'
GTYPE = 'reversi'          # the five-minute game
MAX_USERS = 5
MAX_WANT = 20
MAX_GAMES = 600            # games kept in data.json
PAUSE = 1.0                # seconds between questions
WAIT = 25                  # seconds to wait for an answer
FRAME = chr(0xFFFD)

# names of the messages, as the web page uses them
MSG_HELLO = 'efa2bd1b'     # sent after connecting
MSG_USER = 'd4b6e7ef'      # the page of a player
MSG_GAME = 'ba276087'      # a game
MSG_LEAVE = '35fb6f17'     # leaving the page of a game

USER_ID = re.compile(r'^[0-9A-Za-z_:]{3,15}$')
GAME_ID = re.compile(r'^[0-9a-z]{6,24}$')
SQUARE = re.compile(r'^[a-h][1-8]$')


def http(url, data=None, timeout=40):
    headers = {'User-Agent': AGENT}
    if data is not None:
        headers['Content-Type'] = 'text/plain;charset=UTF-8'
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode('utf-8', 'replace')


class Client:
    """socket.io 0.9 with the transport "xhr-polling"."""

    def __init__(self):
        self.sid = http(HOST + '?t=%d' % (time.time() * 1000)).split(':')[0]
        self.url = HOST + 'xhr-polling/' + self.sid
        self.poll()        # the connect packet

    def send(self, packet):
        http(self.url + '?t=%d' % (time.time() * 1000), packet.encode('utf-8'))

    def emit(self, name, arg):
        self.send('5:::' + json.dumps({'name': name, 'args': [arg]}, ensure_ascii=False))

    def poll(self):
        raw = http(self.url + '?t=%d' % (time.time() * 1000), timeout=70)
        out = []
        if raw.startswith(FRAME):
            i = 0
            while i < len(raw) and raw[i] == FRAME:
                j = raw.index(FRAME, i + 1)
                n = int(raw[i + 1:j])
                out.append(raw[j + 1:j + 1 + n])
                i = j + 1 + n
        elif raw:
            out.append(raw)
        return out

    def ask(self, name, arg, accept):
        """Sends a message and returns the first answer of the same name that accept() takes."""
        self.emit(name, arg)
        end = time.time() + WAIT
        while time.time() < end:
            for p in self.poll():
                kind = p.split(':', 1)[0]
                if kind == '2':
                    self.send('2::')              # heartbeat
                elif kind in ('0', '7'):
                    raise IOError('the server closed the connection')
                elif kind == '5':
                    body = json.loads(p.split(':', 3)[3])
                    arg0 = (body.get('args') or [None])[0]
                    if body.get('name') == name and isinstance(arg0, dict) and accept(arg0):
                        return arg0
        return None

    def close(self):
        try:
            self.send('0::')
        except Exception:
            pass


def number(v, digits=0):
    try:
        return round(float(v), digits) if digits else int(round(float(v)))
    except (TypeError, ValueError):
        return None


def profile_of(u):
    """The part of a player's page that the tab shows."""
    p = {'id': u.get('id'), 'name': u.get('name') or u.get('id')}
    for k in ('rating', 'high', 'dan', 'win', 'loss', 'draw', 'played', 'maxStreak'):
        n = number(u.get(k))
        if n is not None:
            p[k] = n
    if isinstance(u.get('last'), str):
        p['last'] = u['last']
    if isinstance(u.get('lastGame'), str):
        p['lastGame'] = u['lastGame']
    return p


def game_of(g):
    """A game as the tab needs it, or None when the record has no moves or is not finished.
    The first player has the black discs. Entries of the move list alternate strictly
    between the two players; a pass is the entry "-". The last entry carries the result:
    SCORE:n (black minus white), or WIN / LOSE / DRAW of the player who made that entry,
    with the reason after a colon (RESIGN, TIMEUP, DISCONNECT)."""
    moves = ((g.get('position') or {}).get('moves')) or []
    players = g.get('players') or []
    if not g.get('finished') or not moves or len(players) != 2:
        return None
    kifu = ''.join(m['m'] for m in moves if isinstance(m.get('m'), str) and SQUARE.match(m['m']))
    status = str(moves[-1].get('s') or '')
    last = (len(moves) - 1) & 1               # who made the last entry: 0 = black
    winner, diff, how = None, None, ''
    m = re.match(r'^SCORE:(-?[0-9.]+)', status)
    if m:
        diff = number(m.group(1))
        winner = 'b' if diff > 0 else 'w' if diff < 0 else 'd'
    elif status.startswith('WIN'):
        winner = 'bw'[last]
    elif status.startswith('LOSE'):
        winner = 'bw'[last ^ 1]
    elif status.startswith('DRAW'):
        winner = 'd'
    if ':' in status and not m:
        how = status.split(':', 1)[1]

    def side(p):
        s = {'id': p.get('id'), 'name': p.get('name') or p.get('id')}
        for src, dst in (('oldR', 'r0'), ('newR', 'r1')):
            n = number(p.get(src))
            if n is not None:
                s[dst] = n
        return s

    out = {'id': g.get('id'), 'created': g.get('created'), 'black': side(players[0]), 'white': side(players[1]),
           'kifu': kifu, 'winner': winner}
    if diff is not None:
        out['diff'] = diff
    if how:
        out['how'] = how
    if g.get('gtype') and g.get('gtype') != GTYPE:
        out['gtype'] = g['gtype']
    return out


def main():
    users_file = sys.argv[1] if len(sys.argv) > 1 else 'users.json'
    data_file = sys.argv[2] if len(sys.argv) > 2 else 'data.json'
    try:
        with open(users_file, encoding='utf-8') as f:
            conf = json.load(f)
    except (OSError, ValueError):
        conf = {}
    users = [u.lower() for u in conf.get('users', []) if isinstance(u, str) and USER_ID.match(u)][:MAX_USERS]
    want = [w for w in conf.get('want', []) if isinstance(w, str) and GAME_ID.match(w)][-MAX_WANT:]
    try:
        with open(data_file, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    games = [g for g in data.get('games', []) if isinstance(g, dict) and g.get('id')]
    known = {g['id'] for g in games}
    profiles = {k: v for k, v in (data.get('profiles') or {}).items() if k in users}
    missing = set(data.get('missing') or [])           # game ids the server did not have
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')

    if users or [w for w in want if w not in known and w not in missing]:
        c = Client()
        try:
            c.emit(MSG_HELLO, {'env': 'WEB', 'handicapV': '1', 'gtype': GTYPE})
            todo = [w for w in want if w not in known and w not in missing]
            for u in users:
                time.sleep(PAUSE)
                page = c.ask(MSG_USER, {'id': u, 'gtype': GTYPE}, lambda a, u=u: str(a.get('id', '')).lower() == u or 'error' in a)
                if page is None or 'error' in page or not page.get('id'):
                    profiles[u] = {'id': u, 'error': 'not found' if page else 'no answer', 'asked': now}
                    continue
                profiles[u] = dict(profile_of(page), asked=now)
                last = profiles[u].get('lastGame')
                if last and GAME_ID.match(last) and last not in known and last not in todo:
                    todo.append(last)
            for gid in todo:
                time.sleep(PAUSE)
                g = c.ask(MSG_GAME, {'id': gid}, lambda a, gid=gid: a.get('id') == gid or 'error' in a)
                try:
                    c.emit(MSG_LEAVE, {'id': gid})
                except Exception:
                    pass
                rec = game_of(g) if g and 'error' not in g else None
                if rec:
                    games.append(rec)
                    known.add(gid)
                elif g is not None and gid in want:
                    missing.add(gid)       # asked for by id, but there is no such finished game
        finally:
            c.close()

    games.sort(key=lambda g: str(g.get('created') or ''), reverse=True)
    out = {
        'fetched': now,
        'users': users,
        'profiles': profiles,
        'games': games[:MAX_GAMES],
        'missing': sorted(missing & set(want)),
    }

    # nothing but the times changed: the file stays as it is (no commit every hour)
    def plain(d):
        return json.dumps({
            'users': d.get('users'),
            'profiles': {k: {a: b for a, b in v.items() if a != 'asked'} for k, v in (d.get('profiles') or {}).items()},
            'games': d.get('games'),
            'missing': d.get('missing') or [],
        }, sort_keys=True, ensure_ascii=False)

    if data and plain(data) == plain(out):
        print('%d players, %d games kept: no change' % (len(users), len(out['games'])))
        return
    os.makedirs(os.path.dirname(os.path.abspath(data_file)), exist_ok=True)
    with open(data_file, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print('%d players, %d games kept' % (len(users), len(out['games'])))


if __name__ == '__main__':
    main()
