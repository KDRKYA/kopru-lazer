"""TikTok live -> panel bridge.

Every coin a viewer sends is counted. Each full `coinsPerRight` coins (default 50) is one "write right":
50 coins = 1 right, 100 coins = 2 rights, 120 coins = 2 rights + 20 towards the next one.
While a viewer has rights, their comments land in the admin panel (at most one per right).
Approving one writes it on the bridge and uses up that right.

The live connection uses the unofficial TikTokLive library (pip install TikTokLive).
Without it, everything still works with the panel's test buttons.
"""
import asyncio
import collections
import csv
import io
import json
import os
import random
import re
import threading
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
CFG_FILE = os.path.join(ROOT, 'tiktok_ayar.json')
PEOPLE_FILE = os.path.join(ROOT, 'kisiler.json')

DEFAULT_CFG = {
    'username': '',
    'auto': False,             # write qualifying comments straight away (no click)
    'maxLen': 30,
    'mode': 'gift',            # 'gift' = only viewers with rights, 'all' = every comment
    'cooldown': 20,            # 'all' mode: seconds before the same viewer can be written again
    'maxQueue': 8,             # 'all' mode: don't auto-write while this many are already waiting
    'blocked': '',             # comma separated words: comments containing them are never written
    'coinsPerRight': 50,       # every this many coins = 1 write right
    'showSec': 15,             # seconds each text stays on the bridge (when something is waiting)
    'busySec': 8,              # ... when the live has at least busyViewers viewers
    'busyViewers': 20,
    'fastWindow': 5,           # long line: everyone waiting is written within this many minutes (0 = off)
    'minSec': 5,               # ... but a text never stays shorter than this
    'nameFallback': True,      # gifted but wrote nothing: offer their name in the panel
    'nameDelay': 20,
    'freeOn': False,           # free turn: every freeEvery minutes one watcher who never paid gets 1 write right
    'freeEvery': 10,
    'freeMinWatch': 5,         # ... only someone who has been in the live at least this many minutes
    'songOn': True,            # each Rosa (a single gift worth exactly songCoins coins, 10) = a song request; 10 small 1-coin Roses don't count
    'songCoins': 10,
}
ACTIVE_SEC = 25 * 60           # a watcher with no sign of life (join, like, comment...) for this long counts as gone
CFG_KEYS = tuple(DEFAULT_CFG)


def norm(s):
    return (s or '').strip().casefold()


# love-type emoji become a heart the laser font can draw; every other emoji/symbol is dropped
HEARTS = set('❤♥♡❣💕💖💗💓💞💘💝💟💌😍🥰😘😻💋🫶🤍🖤💜💙💚💛🧡🤎🩷🩵🩶💑💏')
KEEP = set(" .,!?-'&+:")


def clean_text(raw):
    t = re.sub(r'@\S+', ' ', raw or '')                   # @mentions
    t = re.sub(r'(https?://|www\.)\S+', ' ', t)          # links
    out = []
    for ch in t:
        if ch in HEARTS:
            out.append(' ♡ ')
        elif ch.isalnum() or ch in KEEP:
            out.append(ch)
        else:
            out.append(' ')
    s = ''.join(out)
    s = re.sub(r'(♡\s*){2,}', '♡ ', s)                     # ❤️❤️❤️ -> one heart
    s = re.sub(r'([^\W\d_])\1{3,}', r'\1\1\1', s)        # aaaaaa -> aaa
    s = re.sub(r'([!?.,:\-])\1+', r'\1', s)                # !!!!! -> !
    s = re.sub(r'\s+', ' ', s).strip(' ,.-:')
    return s


def key_of(text):
    # what counts as "the same message": case, spaces, punctuation and hearts don't matter
    return re.sub(r'[^\w]', '', norm(text))


class Bridge:
    def __init__(self, push_cmd):
        self.push_cmd = push_cmd          # function(cmd_dict) -> sends a command to the game (only used by old callers)
        self.write = None                 # set by the server: function(text, by, uid, now) puts a text in the bridge line
        self.queue_len = lambda: 0        # set by the server: how many texts are waiting
        self.lock = threading.RLock()
        self.cfg = dict(DEFAULT_CFG)
        try:
            with open(CFG_FILE, encoding='utf-8') as f:
                saved = json.load(f)
            for k in CFG_KEYS:
                if k in saved:
                    self.cfg[k] = saved[k]
            # older settings files: an "elmas N" rule becomes coinsPerRight
            if 'coinsPerRight' not in saved:
                for r in saved.get('rules') or []:
                    if norm(r.get('gift')) in ('elmas', 'diamond', 'jeton'):
                        self.cfg['coinsPerRight'] = int(r.get('count') or 50)
        except (OSError, ValueError):
            pass
        self.users = {}                   # uid -> person record (see _user)
        self.requests = []                # {id, uid, nick, text, t, state, name?}
        self.feed = []                    # recent events for the panel
        self.next_req = 1
        self.status = 'Bağlı değil'
        self.connected = False
        self.client = None
        self.loop = None
        self.thread = None
        self.want = None                  # the account we should stay connected to (retries while it's offline)
        self.seen_gifts = {}              # gift name -> coin value
        self.last_written = {}            # uid -> time their comment was last queued ('all' mode cooldown)
        self.recent = []                  # (time, key) of texts recently written: no repeats in 'all' mode
        self.viewers = 0
        self.seen_msgs = collections.OrderedDict()   # TikTok message ids already handled (reconnects replay them)
        self.dirty = False
        self.watch = {}                   # uid -> {nick, handle, first, last}: who is in this live and since when
        self.free_next = 0                # when the next free turn is given (0 = not scheduled yet)
        self.free_log = []                # recent free-turn winners
        self.songs = []                   # song requests {id, uid, nick, handle, text, t, coins}
        self.next_song = 1
        self.song_wait = {}               # uid -> time they paid for a song but haven't written it yet
        self._load_people()
        threading.Thread(target=self._saver, daemon=True).start()
        threading.Thread(target=self._free_loop, daemon=True).start()

    # ---------- config ----------
    def save_cfg(self):
        try:
            with open(CFG_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=1)
        except OSError:
            pass

    def set_cfg(self, data):
        with self.lock:
            for k in CFG_KEYS:
                if k in data:
                    self.cfg[k] = data[k]
            try:
                self.cfg['coinsPerRight'] = max(1, int(self.cfg.get('coinsPerRight') or 50))
            except (TypeError, ValueError):
                self.cfg['coinsPerRight'] = 50
            if 'freeEvery' in data or 'freeOn' in data:
                self.free_next = 0                       # the new interval starts counting now
            self.save_cfg()

    # ---------- people (kept in kisiler.json, so a restart loses nobody's rights) ----------
    def _load_people(self):
        try:
            with open(PEOPLE_FILE, encoding='utf-8') as f:
                self.users = json.load(f).get('users', {})
        except (OSError, ValueError):
            self.users = {}

    def _saver(self):
        while True:
            time.sleep(2)
            if not self.dirty:
                continue
            with self.lock:
                self.dirty = False
                data = json.dumps({'users': self.users}, ensure_ascii=False)
            try:
                tmp = PEOPLE_FILE + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    f.write(data)
                os.replace(tmp, PEOPLE_FILE)
            except OSError:
                pass

    def _user(self, uid, nick, handle=None):
        u = self.users.get(uid)
        now = time.time()
        if not u:
            u = self.users[uid] = {'nick': nick or uid, 'handle': handle or uid, 'coins': 0, 'carry': 0, 'credits': 0,
                                   'earned': 0, 'used': 0, 'gifts': {}, 'comments': [], 'first': now, 'last': now,
                                   'written': []}
        if nick:
            u['nick'] = nick
        if handle:
            u['handle'] = handle
        u['last'] = now
        self.dirty = True
        return u

    def _log(self, kind, uid, nick, text):
        self.feed.append({'t': time.time(), 'kind': kind, 'uid': uid, 'nick': nick, 'text': text})
        del self.feed[:-120]

    def _seen(self, msg_id):
        # TikTok re-sends recent messages after a reconnect: handle each message once
        if not msg_id:
            return False
        if msg_id in self.seen_msgs:
            return True
        self.seen_msgs[msg_id] = 1
        while len(self.seen_msgs) > 5000:
            self.seen_msgs.popitem(last=False)
        return False

    def _watch(self, uid, nick, handle=None, ago=0):
        now = time.time()
        w = self.watch.get(uid)
        if not w:
            w = self.watch[uid] = {'nick': nick or uid, 'handle': handle or uid, 'first': now - ago, 'last': now}
        w['last'] = now
        if nick:
            w['nick'] = nick
        if handle:
            w['handle'] = handle
        return w

    def on_seen(self, uid, nick, handle=None, ago=0):
        # join / like / share / follow: only tells us this person is watching
        with self.lock:
            self._watch(uid, nick, handle, ago)

    # ---------- free turn ----------
    def free_candidates(self):
        now = time.time()
        me = norm(self.cfg.get('username'))
        need = float(self.cfg.get('freeMinWatch') or 5) * 60
        out = []
        for uid, w in self.watch.items():
            if now - w['first'] < need or now - w['last'] > ACTIVE_SEC:
                continue
            if me and norm(w.get('handle')) == me:
                continue                                 # not the streamer
            u = self.users.get(uid)
            if u and (u.get('coins') or u.get('earned') or u.get('free') or u.get('gifts')):
                continue                                 # paid before, or already had a right / a free turn
            out.append(uid)
        return out

    def pick_free(self, manual=False):
        with self.lock:
            cands = self.free_candidates()
            if not cands:
                if manual:
                    self._log('info', '?', 'ücretsiz', 'uygun izleyici yok (hiç hediye atmamış, en az '
                              f'{self.cfg.get("freeMinWatch")} dk izleyen)')
                return None
            uid = random.choice(cands)
            w = self.watch[uid]
            u = self._user(uid, w['nick'], w['handle'])
            u['credits'] += 1
            u['earned'] += 1
            u['free'] = u.get('free', 0) + 1
            self.free_log.append({'t': time.time(), 'uid': uid, 'nick': u['nick'], 'handle': u.get('handle', uid),
                                  'pool': len(cands)})
            del self.free_log[:-20]
            self._log('free', uid, u['nick'], f'🎁 ücretsiz yazı hakkı kazandı ({len(cands)} kişi arasından)')
            if self.cfg.get('nameFallback', True):
                timer = threading.Timer(max(30.0, float(self.cfg.get('nameDelay') or 20)), self._name_fallback,
                                        args=(uid, time.time()))
                timer.daemon = True
                timer.start()
            return {'uid': uid, 'nick': u['nick'], 'handle': u.get('handle', uid), 'pool': len(cands)}

    def _free_loop(self):
        while True:
            time.sleep(1)
            try:
                if not self.cfg.get('freeOn'):
                    self.free_next = 0
                    continue
                now = time.time()
                every = max(1.0, float(self.cfg.get('freeEvery') or 10)) * 60
                if not self.free_next:
                    self.free_next = now + every
                if now >= self.free_next:
                    won = self.pick_free()
                    self.free_next = now + (every if won else 30)    # nobody fits yet: look again in 30 s
            except Exception:
                pass

    def reset_free(self):
        with self.lock:
            for u in self.users.values():
                u.pop('free', None)
            self.free_log = []
            self.dirty = True

    # ---------- song requests ----------
    def _song_add(self, uid, u, text, coins):
        self.songs.append({'id': self.next_song, 'uid': uid, 'nick': u['nick'], 'handle': u.get('handle', uid),
                           'text': text, 't': time.time(), 'coins': coins})
        self.next_song += 1
        del self.songs[:-30]

    def song_done(self, sid):
        with self.lock:
            self.songs = [x for x in self.songs if x['id'] != sid]

    def song_clear(self):
        with self.lock:
            self.songs = []
            self.song_wait = {}

    def _pending(self, uid):
        return [r for r in self.requests if r['uid'] == uid and r['state'] == 'new']

    # ---------- events (from TikTok or from the test buttons) ----------
    def on_gift(self, uid, nick, gift, count, coins_each=0, handle=None, msg_id=None):
        with self.lock:
            if self._seen(msg_id):
                return
            u = self._user(uid, nick, handle)
            self._watch(uid, nick, handle)
            count = max(1, int(count or 1))
            coins = max(0, int(coins_each or 0)) * count
            u['gifts'][gift] = u['gifts'].get(gift, 0) + count
            u['coins'] += coins
            if gift:
                self.seen_gifts[gift] = int(coins_each or 0)
            per = max(1, int(self.cfg.get('coinsPerRight') or 50))
            total = u['carry'] + coins
            gained, u['carry'] = divmod(total, per)
            u['credits'] += gained
            u['earned'] += gained
            note = f'{gift} x{count} = {coins} jeton'
            if gained:
                note += f'  → +{gained} yazı hakkı (toplam {u["credits"]})'
            elif coins:
                note += f'  ({u["carry"]}/{per})'
            self._log('gift', uid, u['nick'], note)
            if self.cfg.get('songOn', True) and int(coins_each or 0) == int(self.cfg.get('songCoins') or 10):
              # song request (Rosa): the comment they just wrote, or the next one they write; one song per Rosa
              for _ in range(min(count, 5)):
                now = time.time()
                # a comment that already became their tea (write) request isn't reused as the song: wait for the next one
                used = [r['t'] for r in self.requests if r['uid'] == uid and not r.get('name')]
                recent = [c for c in u['comments'] if now - c[0] < 90 and not any(abs(t - c[0]) < 1.5 for t in used)
                          and not any(x['uid'] == uid and x['text'] == c[1][:80] for x in self.songs)]
                if recent:
                    self._song_add(uid, u, recent[-1][1][:80], int(coins_each))
                    self._log('song', uid, u['nick'], f'🎵 şarkı isteği: {recent[-1][1][:80]}')
                else:
                    self._song_add(uid, u, '', int(coins_each))
                    self.song_wait[uid] = now
                    self._log('song', uid, u['nick'], '🎵 şarkı isteği · yorumunu bekliyor')
            if gained and self.cfg.get('nameFallback', True):
                timer = threading.Timer(float(self.cfg.get('nameDelay') or 20), self._name_fallback, args=(uid, time.time()))
                timer.daemon = True
                timer.start()

    def on_comment(self, uid, nick, text, handle=None, msg_id=None):
        raw = (text or '').strip()
        text = clean_text(raw)
        with self.lock:
            if self._seen(msg_id):
                return
            u = self._user(uid, nick, handle)
            self._watch(uid, nick, handle)
            u['comments'].append([time.time(), raw])
            del u['comments'][:-8]
            st = self.song_wait.get(uid)
            if st and time.time() - st < 300 and raw:
                song = next((x for x in self.songs if x['uid'] == uid and not x['text']), None)   # oldest Rosa first
                if not any(x['uid'] == uid and not x['text'] and x is not song for x in self.songs):
                    del self.song_wait[uid]                  # every Rosa has its song now
                if song:
                    song['text'] = raw[:80]
                    self._log('song', uid, u['nick'], f'🎵 şarkı: {raw[:80]}')
                    return                               # this comment was the song, not a text for the bridge
            ok = self._allowed(text)
            self._log('comment', uid, u['nick'], raw if (raw == text or not ok) else f'{raw}  →  {text}')
            if not ok:
                return
            if self.cfg.get('mode') == 'all':
                self._all_mode(uid, text)
                return
            if u['credits'] <= 0:
                return
            pend = self._pending(uid)
            if any(key_of(r['text']) == key_of(text) for r in pend):
                return                                   # same comment sent twice: once is enough
            name_req = next((r for r in pend if r.get('name')), None)
            if name_req:                                  # they wrote after all: their comment replaces the name
                name_req['state'] = 'replaced'
            elif len(pend) >= u['credits']:
                return                                   # one waiting comment per right
            self._request(uid, text)

    def _name_fallback(self, uid, t_gift):
        with self.lock:
            u = self.users.get(uid)
            if not u or u['credits'] <= 0:
                return
            if any(r['uid'] == uid and r['t'] >= t_gift for r in self.requests):
                return                                   # they commented since the gift
            if self._pending(uid):
                return
            name = clean_text(u['nick']) or clean_text(u.get('handle', '')) or uid
            self._log('info', uid, u['nick'], f'yorum yazmadı → adı önerildi: {name}')
            self._request(uid, name, name=True)

    def _allowed(self, text):
        t = norm(text)
        if not t or 'http' in t or 'www.' in t:
            return False
        if sum(ch.isalnum() for ch in t) < 2:
            return False
        for w in str(self.cfg.get('blocked') or '').split(','):
            if norm(w) and norm(w) in t:
                return False
        return True

    def _all_mode(self, uid, text):
        now = time.time()
        if now - self.last_written.get(uid, 0) < float(self.cfg.get('cooldown') or 0):
            return
        if self._pending(uid):
            return
        k = key_of(text)
        self.recent = [(t, x) for t, x in self.recent if now - t < 300][-60:]
        if any(x == k for _, x in self.recent):
            return
        self.recent.append((now, k))
        self.last_written[uid] = now
        full = self.queue_len() >= int(self.cfg.get('maxQueue') or 8)
        self._request(uid, text, auto=not full)

    def _request(self, uid, text, auto=None, name=False):
        u = self.users[uid]
        text = text[: int(self.cfg.get('maxLen') or 30)].strip()
        req = {'id': self.next_req, 'uid': uid, 'nick': u['nick'], 'handle': u.get('handle', uid), 'text': text,
               't': time.time(), 'state': 'new', 'name': name, 'credits': u['credits']}
        self.next_req += 1
        self.requests.append(req)
        del self.requests[:-300]
        if (self.cfg.get('auto') if auto is None else (auto and self.cfg.get('auto'))) and not name:
            self.use(req['id'])

    # ---------- panel actions ----------
    def use(self, rid, text=None, now=False, cap=None):
        with self.lock:
            r = next((r for r in self.requests if r['id'] == rid and r['state'] == 'new'), None)
            if not r:
                return False
            u = self.users.get(r['uid'])
            if text:
                r['text'] = text.strip()[:60]
            r['state'] = 'done'
            r['done'] = time.time()
            if u:
                if u['credits'] > 0 and self.cfg.get('mode') != 'all':
                    u['credits'] -= 1
                    u['used'] += 1
                u['written'].append([time.time(), r['text']])
                del u['written'][:-20]
                self.dirty = True
                if u['credits'] <= 0 and self.cfg.get('mode') != 'all':
                    for o in self._pending(r['uid']):    # no rights left: their other comments no longer qualify
                        o['state'] = 'expired'
            by = '@' + (r.get('handle') or r['nick'])
        if self.write:
            self.write(r['text'], by, r['uid'], now, cap)
        return True

    def dismiss(self, rid):
        with self.lock:
            for r in self.requests:
                if r['id'] == rid and r['state'] == 'new':
                    r['state'] = 'dismissed'

    def clear(self):
        with self.lock:
            for r in self.requests:
                if r['state'] == 'new':
                    r['state'] = 'dismissed'

    def adjust(self, uid, delta):
        # panel: give / take a right by hand
        with self.lock:
            u = self.users.get(uid)
            if not u:
                return
            u['credits'] = max(0, u['credits'] + int(delta))
            if delta > 0:
                u['earned'] += int(delta)
            if u['credits'] <= 0:
                for o in self._pending(uid):
                    o['state'] = 'expired'
            self.dirty = True

    def reset_users(self):
        with self.lock:
            self.users.clear()
            self.clear()
            self.dirty = True

    def people(self):
        with self.lock:
            out = []
            for k, v in self.users.items():
                if not v['coins'] and not v['earned']:
                    continue
                out.append({'uid': k, 'nick': v['nick'], 'handle': v.get('handle', k), 'coins': v['coins'],
                            'carry': v['carry'], 'credits': v['credits'], 'earned': v['earned'], 'used': v['used'],
                            'gifts': v['gifts'], 'last': v['last'],
                            'lastComment': v['comments'][-1][1] if v['comments'] else '',
                            'written': [w[1] for w in v['written'][-3:]]})
            out.sort(key=lambda p: (-p['credits'], -p['coins']))
            return out

    def people_csv(self):
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=';')
        w.writerow(['kullanici', 'isim', 'toplam jeton', 'kalan hak', 'kazandigi hak', 'kullandigi hak',
                    'hediyeler', 'son yorum', 'yazilanlar', 'son gorulme'])
        for p in self.people():
            w.writerow(['@' + p['handle'], p['nick'], p['coins'], p['credits'], p['earned'], p['used'],
                        ', '.join(f'{g} x{n}' for g, n in p['gifts'].items()), p['lastComment'],
                        ' | '.join(p['written']), time.strftime('%d.%m.%Y %H:%M', time.localtime(p['last']))])
        return '﻿' + buf.getvalue()           # BOM: Excel opens Turkish letters correctly

    def state(self):
        with self.lock:
            per = int(self.cfg.get('coinsPerRight') or 50)
            reqs = []
            for r in self.requests:
                if r['state'] != 'new':
                    continue
                u = self.users.get(r['uid'], {})
                reqs.append(dict(r, credits=u.get('credits', 0), coins=u.get('coins', 0)))
            return {
                'status': self.status, 'connected': self.connected, 'cfg': self.cfg,
                'requests': reqs,
                'done': [r for r in self.requests if r['state'] == 'done'][-12:],
                'feed': self.feed[-60:], 'people': self.people()[:80], 'per': per,
                'gifts': self.seen_gifts,
                'viewers': self.viewers,
                'lib': self.lib_ok(),
                'free': {'on': bool(self.cfg.get('freeOn')),
                         'next': max(0, self.free_next - time.time()) if self.cfg.get('freeOn') and self.free_next else None,
                         'eligible': len(self.free_candidates()), 'watching': len(self.watch),
                         'log': self.free_log[-6:]},
                'songs': self.songs[-30:],
            }

    def base_seconds(self):
        busy = self.viewers >= int(self.cfg.get('busyViewers') or 20)
        return float(self.cfg.get('busySec' if busy else 'showSec') or 15), busy

    # ---------- the live connection ----------
    @staticmethod
    def lib_ok():
        try:
            import TikTokLive  # noqa: F401
            return True
        except Exception:
            return False

    def connect(self, username):
        username = (username or '').strip().lstrip('@')
        self.disconnect()
        if not username:
            self.status = 'Kullanıcı adı boş'
            return
        if norm(username) != norm(self.cfg.get('username')) or not self.watch:
            self.watch = {}
        self.cfg['username'] = username
        self.save_cfg()
        if not self.lib_ok():
            self.status = 'TikTokLive kütüphanesi kurulu değil (TIKTOK_KUR.bat çalıştır)'
            return
        self.status = f'@{username} yayınına bağlanıyor…'
        token = self.want = object()
        self.thread = threading.Thread(target=self._keep, args=(username, token), daemon=True)
        self.thread.start()

    def _keep(self, username, token):
        # stay on this account: if it's not live yet (or the live drops), try again
        while self.want is token:
            again = self._run(username)
            if not again or self.want is not token:
                return
            wait = 5 if 'koptu' in self.status or 'bitti' in self.status else 20
            self.status += f' · {wait} sn içinde tekrar denenecek'
            for _ in range(wait):
                if self.want is not token:
                    return
                time.sleep(1)
            if self.want is token:
                self.status = f'@{username} yayınına bağlanıyor…'

    def _run(self, username):
        from TikTokLive import TikTokLiveClient
        from TikTokLive.events import CommentEvent, ConnectEvent, DisconnectEvent, GiftEvent
        try:
            from TikTokLive.events import RoomUserSeqEvent
        except ImportError:
            RoomUserSeqEvent = None
        import TikTokLive.events as EV
        presence = [getattr(EV, n, None) for n in ('JoinEvent', 'LikeEvent', 'ShareEvent', 'FollowEvent', 'SocialEvent')]
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        client = TikTokLiveClient(unique_id='@' + username)
        self.client, self.loop = client, loop

        def who(ev):
            user = getattr(ev, 'user', None)
            handle = getattr(user, 'display_id', None) or getattr(user, 'unique_id', None)
            uid = handle or str(getattr(user, 'id', '') or '?')
            nick = getattr(user, 'nickname', None) or handle or uid
            return str(uid), str(nick), str(handle or uid)

        def mid(ev):
            c = getattr(ev, 'common', None)
            m = getattr(c, 'msg_id', None)
            return str(m) if m else None

        @client.on(ConnectEvent)
        async def _c(ev):
            self.connected = True
            self.status = f'✓ @{username} canlı yayınına bağlı'

        @client.on(DisconnectEvent)
        async def _d(ev):
            self.connected = False
            self.status = 'Bağlantı koptu'

        if RoomUserSeqEvent is not None:
            @client.on(RoomUserSeqEvent)
            async def _v(ev):
                n = getattr(ev, 'total', None)
                if n:
                    self.viewers = int(n)

        for E in presence:
            if E is None:
                continue

            @client.on(E)
            async def _p(ev):
                try:
                    uid, nick, handle = who(ev)
                    if uid and uid != '?':
                        self.on_seen(uid, nick, handle)
                except Exception:
                    pass

        @client.on(CommentEvent)
        async def _m(ev):
            try:
                uid, nick, handle = who(ev)
                self.on_comment(uid, nick, getattr(ev, 'comment', None) or getattr(ev, 'content', '') or '', handle, mid(ev))
            except Exception as e:                       # one odd message must never stop the reader
                self._log('info', '?', 'sistem', f'yorum okunamadı: {type(e).__name__}')

        @client.on(GiftEvent)
        async def _g(ev):
            try:
                if getattr(ev, 'streaking', False):
                    return                               # a combo is still going: count it once it ends
                gift = getattr(ev, 'gift', None)
                uid, nick, handle = who(ev)
                name = getattr(gift, 'name', None) or str(getattr(gift, 'id', 'Hediye'))
                coins = getattr(gift, 'diamond_count', None) or 0
                count = getattr(ev, 'repeat_count', None) or 1
                self.on_gift(uid, nick, str(name), int(count), int(coins), handle, mid(ev))
            except Exception as e:
                self._log('info', '?', 'sistem', f'hediye okunamadı: {type(e).__name__}')

        again = True
        try:
            loop.run_until_complete(client.connect())
            self.status = f'@{username} yayını bitti / bağlantı kapandı'
        except Exception as e:
            msg = type(e).__name__
            if 'Offline' in msg:
                self.status = f'@{username} şu an canlı yayında değil'
            elif 'NotFound' in msg:
                self.status = f'@{username} bulunamadı'
                again = False
            else:
                self.status = f'Bağlanamadı: {msg} {e}'[:160]
        finally:
            self.connected = False
            if self.client is client:
                self.client = None
            try:
                loop.close()
            except Exception:
                pass
        return again

    def disconnect(self):
        c, loop = self.client, self.loop
        self.want = None
        self.client = None
        self.connected = False
        if c and loop and loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(c.disconnect(), loop)
            except Exception:
                pass
        self.status = 'Bağlı değil'
