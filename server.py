"""Kopru Lazer Yazi - local server.

Serves the files in this folder and runs the show:
  index.html  = the game screen (OBS browser source, or any browser)
  panel.html  = the admin panel

The server owns the line of texts ("stage"): what is on the bridge now, what waits, and when to move on.
Every game screen just shows what the stage says, so the panel's skip / write-now / approve act at once,
a reloaded or second game window shows the same thing, and nothing stalls when a window is in the background.
"""
import json
import os
import random
import re
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from tiktok_bridge import Bridge

import sys
for _s in (sys.stdout, sys.stderr):      # a Windows console can't print every name (♥, emoji): never crash on a log line
    try:
        _s.reconfigure(errors='replace')
    except (AttributeError, ValueError):
        pass

PORT = 8765
ROOT = os.path.dirname(os.path.abspath(__file__))
STORE_FILE = os.path.join(ROOT, 'ayarlar.json')
LAST_FILE = os.path.join(ROOT, 'son_yazi.json')
UPLOADS = os.path.join(ROOT, 'uploads')
KAYIT = os.path.join(ROOT, 'kayitlar')      # photos and videos of the texts, named after the text
VIDEO_SEC = 10                              # how long a text is filmed
VIDEO_FPS = 60                              # frames per second of the film (the game screen draws far more)
VIDEO_MATRIX = 'bt709'                      # how the browser's encoder turned RGB into YUV
KEEP_HAM = False                            # keep the browser's master in _ham (for checking)

lock = threading.Lock()
cmds = []            # [(id, cmd)]  one-off commands for the game (settings, video, background)
next_id = int(time.time() * 10)
status = {'data': None, 'at': 0.0}
obs_seen = {'at': 0.0}
try:
    with open(STORE_FILE, encoding='utf-8') as f:
        store = f.read()
except OSError:
    store = '{}'


def push_cmd(cmd):
    global next_id
    with lock:
        cmds.append((next_id, cmd))
        next_id += 1
        del cmds[:-500]


tt = Bridge(push_cmd)


class Stage:
    """The line of texts for the bridge. One text is on screen; it stays until the next one is due.

    A text that has been up for its time (see seconds()) gives way the moment something new arrives;
    with nothing waiting it simply stays.
    """

    def __init__(self):
        self.lock = threading.RLock()
        self.waiting = []
        self.cur = None
        self.seq = int(time.time())          # bigger than before a restart, so game screens notice a new text
        self.ids = 1
        self.history = []
        self.jobs = {}                       # seq -> what to record of that text (one game screen claims it)
        self.saved = []                      # the latest photos / videos written
        self.making = set()                  # video files still being encoded
        try:
            with open(LAST_FILE, encoding='utf-8') as f:
                last = json.load(f)
            self.cur = {'id': 0, 'text': last['text'], 'by': last.get('by', ''), 'at': 0, 'seq': self.seq}
        except (OSError, ValueError, KeyError):
            pass

    def seconds(self):
        base, busy = tt.base_seconds()
        n = len(self.waiting)
        win = float(tt.cfg.get('fastWindow') or 0) * 60
        if win > 0 and n:
            base = min(base, max(float(tt.cfg.get('minSec') or 5), win / n))
        return base, busy

    def add(self, text, by='', uid=None, now=False, cap=None):
        text = re.sub(r'\s+', ' ', str(text or '')).strip()[:60]
        if not text:
            return None
        cap = {'foto': bool((cap or {}).get('foto')), 'video': bool((cap or {}).get('video'))}
        with self.lock:
            it = {'id': self.ids, 'text': text, 'by': by or '', 'uid': uid, 't': time.time()}
            if cap['foto'] or cap['video']:
                it['cap'] = cap
            self.ids += 1
            if now:
                self.waiting.insert(0, it)
                self._next()
            else:
                self.waiting.append(it)
                self.tick()
            return it

    def tick(self):
        with self.lock:
            if not self.waiting:
                return
            up = time.time() - self.cur['at'] if self.cur else 0
            if self.cur and (self.cur.get('cap') or {}).get('video') and up < VIDEO_SEC + 1.5:
                return                               # being filmed: it stays until the video is done
            if self.cur is None or up >= self.seconds()[0]:
                self._next()

    def _next(self):
        it = self.waiting.pop(0)
        self.seq += 1
        it['at'], it['seq'] = time.time(), self.seq
        self.cur = it
        if it.get('cap'):
            self.jobs[it['seq']] = {'text': it['text'], 'cap': it['cap'], 'claimed': False}
            for k in sorted(self.jobs)[:-40]:
                del self.jobs[k]
        self.history.append({'text': it['text'], 'by': it['by'], 'at': it['at']})
        del self.history[:-30]
        try:
            with open(LAST_FILE, 'w', encoding='utf-8') as f:
                json.dump({'text': it['text'], 'by': it['by']}, f, ensure_ascii=False)
        except OSError:
            pass

    def skip(self):
        with self.lock:
            if self.waiting:
                self._next()
                return True
            return False

    def now(self, iid):
        with self.lock:
            k = next((i for i, it in enumerate(self.waiting) if it['id'] == iid), -1)
            if k < 0:
                return False
            self.waiting.insert(0, self.waiting.pop(k))
            self._next()
            return True

    def remove(self, iid):
        with self.lock:
            self.waiting = [it for it in self.waiting if it['id'] != iid]

    def move(self, iid, d):
        with self.lock:
            k = next((i for i, it in enumerate(self.waiting) if it['id'] == iid), -1)
            j = k + d
            if k >= 0 and 0 <= j < len(self.waiting):
                self.waiting[k], self.waiting[j] = self.waiting[j], self.waiting[k]

    def clear(self):
        with self.lock:
            self.waiting.clear()

    def show(self):
        with self.lock:
            c = self.cur
            if not c:
                return None
            out = {'seq': c['seq'], 'text': c['text'], 'by': c['by']}
            if c.get('cap'):
                out['cap'] = c['cap']
            return out

    def state(self):
        with self.lock:
            sec, busy = self.seconds()
            c = self.cur
            cur = None
            if c:
                up = time.time() - c['at'] if c['at'] else None
                cur = {'id': c['id'], 'text': c['text'], 'by': c['by'], 'up': up,
                       'left': max(0.0, sec - up) if up is not None else 0.0, 'cap': c.get('cap')}
            return {'cur': cur, 'waiting': [{'id': it['id'], 'text': it['text'], 'by': it['by'], 'cap': it.get('cap')} for it in self.waiting],
                    'sec': round(sec, 1), 'busy': busy, 'history': self.history[-8:][::-1], 'saved': self.saved[-8:][::-1]}

    def claim(self, seq):
        """The first game screen that asks records this text; the others don't (no double files)."""
        with self.lock:
            j = self.jobs.get(seq)
            if not j or j['claimed']:
                return None
            j['claimed'] = True
            return j

    def store_file(self, seq, kind, ext, data):
        with self.lock:
            j = self.jobs.get(seq)
        if not j:
            raise ValueError('no such recording')
        day = os.path.join(KAYIT, time.strftime('%Y-%m-%d'))
        os.makedirs(day, exist_ok=True)
        base = safe_name(j['text'])
        final_ext = '.mp4' if kind == 'video' else ext
        with self.lock:                      # pick a free name (also against videos still being made)
            fn = base + final_ext
            n = 2
            while os.path.exists(os.path.join(day, fn)) or os.path.join(day, fn) in self.making:
                fn = '%s (%d)%s' % (base, n, final_ext)
                n += 1
            self.making.add(os.path.join(day, fn))
        if kind == 'video':
            # the browser's film is only a master: it waits in _ham, the finished HD MP4 appears under the name when it's ready
            ham = os.path.join(day, '_ham')
            os.makedirs(ham, exist_ok=True)
            master = os.path.join(ham, '%d%s' % (int(time.time() * 1000), ext))
            with open(master, 'wb') as f:
                f.write(data)
            threading.Thread(target=make_video, args=(master, os.path.join(day, fn), self.making), daemon=True).start()
        else:
            with open(os.path.join(day, fn), 'wb') as f:
                f.write(data)
            self.making.discard(os.path.join(day, fn))
        with self.lock:
            self.saved.append({'text': j['text'], 'kind': kind, 'file': os.path.join(os.path.basename(day), fn), 'at': time.time()})
            del self.saved[:-30]
        return os.path.join(day, fn)


def safe_name(text):
    """The text as a Windows file name: forbidden characters out, nothing that ends in a dot or a space."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', str(text or ''))
    s = re.sub(r'\s+', ' ', s).strip(' .')[:80].strip(' .')
    if not s or s.upper() in ('CON', 'PRN', 'AUX', 'NUL') or re.fullmatch(r'(?i)(COM|LPT)\d', s):
        s = 'yazi'
    return s


stage = Stage()
tt.write = lambda text, by, uid=None, now=False, cap=None: stage.add(text, by, uid, now, cap)
tt.queue_len = lambda: len(stage.waiting)


def ticker():
    while True:
        time.sleep(0.1)
        try:
            stage.tick()
        except Exception as e:                  # the show must go on
            print('ticker:', e)



def make_video(master, out, making):
    """The finished video from the browser's master: full HD 1080x1920, a steady 60 fps, about 40 Mbps
    (around 50 MB for 10 s), standard TV colours, starts at once on phones and TikTok.
    The WebCodecs master carries the canvas in full-range colour without saying so: read as TV range, its blacks are
    crushed and the picture goes dark and flat. It is converted properly here.
    Written under a temporary name and renamed when complete, so a half-made file is never opened."""
    import shutil
    import subprocess
    ff = shutil.which('ffmpeg')
    tmp = out[:-4] + '.yapiliyor.mp4'
    try:
        if not ff:
            shutil.move(master, out)
            return
        if master.endswith('.h264'):     # raw stream: no clock (one frame per slot) and full-range colour
            pre = ['-r', str(VIDEO_FPS)]
            conv = 'scale=1080:1920:flags=lanczos+accurate_rnd+full_chroma_int:in_range=full:out_range=tv:in_color_matrix=%s:out_color_matrix=bt709' % VIDEO_MATRIX
        else:
            pre = []
            conv = 'scale=1080:1920:flags=lanczos+accurate_rnd+full_chroma_int:out_range=tv:out_color_matrix=bt709'
        vf = 'fps=%d,%s,format=yuv420p' % (VIDEO_FPS, conv)
        subprocess.run([ff, '-y', '-loglevel', 'error'] + pre + ['-i', master, '-vf', vf, '-c:v', 'libx264', '-preset', 'slow',
                        '-b:v', '40M', '-maxrate', '55M', '-bufsize', '80M', '-profile:v', 'high', '-level', '4.2',
                        '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
                        '-an', '-movflags', '+faststart', tmp],
                       check=True, timeout=600, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        mb = os.path.getsize(master) / 1e6
        os.replace(tmp, out)
        if not KEEP_HAM:
            os.remove(master)
        print('video hazir: %s (ham %s %.1f MB -> %.1f MB)' % (out, os.path.splitext(master)[1], mb, os.path.getsize(out) / 1e6), flush=True)
    except (OSError, subprocess.SubprocessError) as ex:
        print('video yapilamadi:', ex, flush=True)
        try:
            if os.path.exists(master) and not os.path.exists(out):
                shutil.copyfile(master, out)       # better the raw film than nothing
        except OSError:
            pass
    finally:
        making.discard(out)


NAMES = ['Aykut', 'Rukiye', 'Zilan', 'Aytuğ', 'Elif', 'Mert', 'Zeynep', 'Emre', 'Ayşe', 'Burak', 'İrem', 'Can']


def compose(kind, a, b):
    a, b = (a or '').strip(), (b or '').strip()
    if kind == 'hello':
        return 'MERHABA ' + a if a else None
    if kind == 'double':
        return f'{a} ♡ {b}' if a and b else None
    return a or None


def game_info():
    with lock:
        d = status['data']
        age = time.time() - status['at'] if status['at'] else None
    return {'on': d is not None and age is not None and age < 2.5, 'obs': time.time() - obs_seen['at'] < 3,
            'scene': (d or {}).get('scene'), 'cal': (d or {}).get('cal'),
            'fit': (d or {}).get('fit'), 'motion': (d or {}).get('motion'), 'mesh': bool((d or {}).get('mesh'))}


def live_state():
    s = tt.state()
    s['stage'] = stage.state()
    s['game'] = game_info()
    return s


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        if self.path.startswith('/api/') or self.path.split('?')[0].endswith(('.html', '.js')) or self.path == '/':
            self.send_header('Cache-Control', 'no-store')
        elif not self.path.startswith('/uploads/'):
            self.send_header('Cache-Control', 'no-cache')     # pictures: always check for a newer copy (edited photos show at once)
        if not self.path.startswith('/api/'):
            self.send_header('Accept-Ranges', 'bytes')
        super().end_headers()

    # byte ranges: the game asks for pieces of the long videos (looping, seeking, the camera-turn clips)
    # instead of fetching the whole file again every time
    def send_head(self):
        self._rng = None
        rng = self.headers.get('Range')
        path = self.translate_path(self.path)
        if not rng or not rng.startswith('bytes=') or self.path.startswith('/api/') or os.path.isdir(path):
            return super().send_head()
        try:
            f = open(path, 'rb')
        except OSError:
            self.send_error(404, 'File not found')
            return None
        size = os.fstat(f.fileno()).st_size
        try:
            a, _, b = rng[6:].split(',')[0].strip().partition('-')
            if a == '':
                start, end = max(0, size - int(b)), size - 1
            else:
                start, end = int(a), (int(b) if b else size - 1)
            end = min(end, size - 1)
            if start > end:
                raise ValueError
        except ValueError:
            f.close()
            self.send_response(416)
            self.send_header('Content-Range', 'bytes */%d' % size)
            self.end_headers()
            return None
        self.send_response(206)
        self.send_header('Content-Type', self.guess_type(path))
        self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, size))
        self.send_header('Content-Length', str(end - start + 1))
        self.end_headers()
        f.seek(start)
        self._rng = end - start + 1
        return f

    def copyfile(self, source, outputfile):
        n = getattr(self, '_rng', None)
        try:
            if n is None:
                return super().copyfile(source, outputfile)
            while n > 0:
                buf = source.read(min(1 << 16, n))
                if not buf:
                    break
                outputfile.write(buf)
                n -= len(buf)
        except (ConnectionError, OSError):
            pass      # the browser stopped reading (normal for video)

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_body(self, limit):
        n = int(self.headers.get('Content-Length') or 0)
        if n > limit:
            raise ValueError('too large')
        return self.rfile.read(n)

    def do_GET(self):
        path, _, query = self.path.partition('?')
        if path == '/api/cmds':
            m = re.search(r'since=(-?\d+)', query)
            since = int(m.group(1)) if m else None
            with lock:
                out = [c for i, c in cmds if i > since] if since is not None else []
                last = next_id - 1
            return self.send_json({'last': last, 'cmds': out, 'show': stage.show()})
        if path == '/api/status':
            with lock:
                return self.send_json({'status': status['data'], 'age': time.time() - status['at'] if status['at'] else None})
        if path in ('/api/tt', '/api/live'):
            return self.send_json(live_state())
        if path == '/api/kisiler.csv':
            body = tt.people_csv().encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/csv; charset=utf-8')
            self.send_header('Content-Disposition', 'attachment; filename="kisiler_%s.csv"' % time.strftime('%Y%m%d_%H%M'))
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == '/api/store':
            with lock:
                body = store.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        return super().do_GET()

    def do_POST(self):
        global store
        path, _, query = self.path.partition('?')
        try:
            if path == '/api/cmd':
                c = json.loads(self.read_body(100_000))
                ty = c.get('type')
                if ty == 'act':                              # a text from the panel goes in the line
                    stage.add(compose(c.get('kind'), c.get('a'), c.get('b')), c.get('by', ''), now=bool(c.get('now')), cap=c.get('cap'))
                elif ty == 'skip':
                    stage.skip()
                elif ty == 'clear':
                    stage.clear()
                elif ty == 'test':
                    p = lambda: random.choice(NAMES)
                    stage.add(f'{p()} ♡ {p()}', '@test')
                else:
                    push_cmd(c)
                return self.send_json(live_state())
            if path.startswith('/api/stage/'):
                d = json.loads(self.read_body(100_000) or b'{}')
                act = path[11:]
                iid = int(d.get('id', -1))
                if act == 'skip':
                    stage.skip()
                elif act == 'now':
                    stage.now(iid)
                elif act == 'remove':
                    stage.remove(iid)
                elif act == 'up':
                    stage.move(iid, -1)
                elif act == 'down':
                    stage.move(iid, 1)
                elif act == 'clear':
                    stage.clear()
                elif act == 'add':
                    stage.add(d.get('text', ''), d.get('by', ''), now=bool(d.get('now')), cap=d.get('cap'))
                else:
                    return self.send_json({'error': 'not found'}, 404)
                return self.send_json(live_state())
            if path.startswith('/api/tt/'):
                d = json.loads(self.read_body(100_000) or b'{}')
                act = path[8:]
                if act == 'connect':
                    tt.connect(d.get('username', ''))
                elif act == 'disconnect':
                    tt.disconnect()
                elif act == 'cfg':
                    tt.set_cfg(d)
                    stage.tick()                             # a shorter time applies right away
                elif act == 'use':
                    tt.use(int(d['id']), d.get('text'), bool(d.get('now')), d.get('cap'))
                elif act == 'dismiss':
                    tt.dismiss(int(d['id']))
                elif act == 'clear':
                    tt.clear()
                elif act == 'reset':
                    tt.reset_users()
                elif act == 'adjust':
                    tt.adjust(str(d.get('uid')), int(d.get('delta') or 0))
                elif act == 'free':
                    won = tt.pick_free(manual=True)
                    out = live_state()
                    out['won'] = won
                    return self.send_json(out)
                elif act == 'freeReset':
                    tt.reset_free()
                elif act == 'songDone':
                    tt.song_done(int(d.get('id', -1)))
                elif act == 'songClear':
                    tt.song_clear()
                elif act == 'sim':
                    nick = str(d.get('nick') or 'test_izleyici')[:40]
                    if d.get('kind') == 'join':
                        tt.on_seen(nick, nick, nick, ago=float(d.get('ago') or 0) * 60)
                    elif d.get('kind') == 'gift':
                        tt.on_gift(nick, nick, str(d.get('gift') or 'Rose'), int(d.get('count') or 1), int(d.get('diamonds') or 1))
                    else:
                        tt.on_comment(nick, nick, str(d.get('text') or ''))
                else:
                    return self.send_json({'error': 'not found'}, 404)
                return self.send_json(live_state())
            if path == '/api/status':
                data = json.loads(self.read_body(200_000))
                from_obs = 'OBS/' in (self.headers.get('User-Agent') or '')
                with lock:
                    if from_obs:
                        obs_seen['at'] = time.time()
                    if from_obs or time.time() - obs_seen['at'] > 3:
                        status['data'] = data
                        status['at'] = time.time()
                return self.send_json({'ok': True})
            if path == '/api/store':
                raw = self.read_body(500_000).decode('utf-8')
                json.loads(raw)
                with lock:
                    store = raw
                    with open(STORE_FILE, 'w', encoding='utf-8') as f:
                        f.write(raw)
                return self.send_json({'ok': True})
            if path == '/api/capture/claim':
                d = json.loads(self.read_body(10_000) or b'{}')
                j = stage.claim(int(d.get('seq', -1)))
                return self.send_json({'ok': bool(j), 'cap': j and j['cap'], 'sec': VIDEO_SEC})
            if path == '/api/capture/save':
                m = re.search(r'seq=(-?\d+)', query)
                k = re.search(r'kind=(foto|video)', query)
                e = re.search(r'ext=(jpg|png|mp4|webm|h264|ivf)', query)
                if not (m and k and e):
                    return self.send_json({'error': 'bad request'}, 400)
                data = self.read_body(300 * 1024 * 1024)
                fn = stage.store_file(int(m.group(1)), k.group(1), '.' + e.group(1), data)
                hw = re.search(r'how=([\w-]+)', query)
                print('kayit:', fn, hw.group(1) if hw else '', flush=True)
                return self.send_json({'ok': True, 'file': os.path.relpath(fn, ROOT)})
            if path == '/api/capture/open':
                os.makedirs(KAYIT, exist_ok=True)
                day = os.path.join(KAYIT, time.strftime('%Y-%m-%d'))
                try:
                    os.startfile(day if os.path.isdir(day) else KAYIT)
                except (AttributeError, OSError) as ex:
                    return self.send_json({'error': str(ex)}, 500)
                return self.send_json({'ok': True})
            if path == '/api/olay':                  # a game screen had to recover (black screen, lost GPU surface...)
                d = json.loads(self.read_body(20_000) or b'{}')
                line = '%s  %s' % (time.strftime('%Y-%m-%d %H:%M:%S'), json.dumps(d, ensure_ascii=False))
                print('OYUN EKRANI:', line, flush=True)
                with open(os.path.join(ROOT, 'olaylar.txt'), 'a', encoding='utf-8') as f:
                    f.write(line + '\n')
                return self.send_json({'ok': True})
            if path == '/api/upload':
                m = re.search(r'name=([^&]*)', query)
                name = m.group(1) if m else 'dosya'
                ext = os.path.splitext(name)[1].lower()
                if not re.fullmatch(r'\.[a-z0-9]{1,5}', ext):
                    ext = ''
                data = self.read_body(500 * 1024 * 1024)
                os.makedirs(UPLOADS, exist_ok=True)
                fn = 'yukleme_%d%s' % (int(time.time() * 1000), ext)
                with open(os.path.join(UPLOADS, fn), 'wb') as f:
                    f.write(data)
                return self.send_json({'url': 'uploads/' + fn})
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
            return self.send_json({'error': str(e)}, 400)
        self.send_json({'error': 'not found'}, 404)


if __name__ == '__main__':
    print('Kopru Lazer Yazi sunucusu calisiyor.')
    print('  Oyun ekrani : http://localhost:%d/' % PORT)
    print('  Admin panel : http://localhost:%d/panel.html' % PORT)
    print('Bu pencere acik kaldigi surece calisir.')
    threading.Thread(target=ticker, daemon=True).start()
    if tt.cfg.get('username'):
        print('  TikTok: @%s yayinina baglaniliyor...' % tt.cfg['username'])
        tt.connect(tt.cfg['username'])
    import socket

    class V6Server(ThreadingHTTPServer):
        address_family = socket.AF_INET6
        daemon_threads = True

    ThreadingHTTPServer.daemon_threads = True
    try:
        v6 = V6Server(('::1', PORT), Handler)
        threading.Thread(target=v6.serve_forever, daemon=True).start()
    except OSError:
        pass
    ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
