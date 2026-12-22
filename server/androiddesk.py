"""AndroidDesk - programme PC.

Sert l'interface à la tablette (via le tunnel USB `adb reverse`), lance les
jeux Steam et joue les sons de la soundboard sur le PC.
N'écoute que sur 127.0.0.1 : rien n'est exposé sur le réseau.
"""
import json
import logging
import logging.handlers
import os
import queue
import re
import subprocess
import threading
import time
import winreg
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf

from perf import monitor

PORT = 8765
ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
SOUNDS = ROOT.parent / "sounds"
CONFIG = ROOT / "config.json"
ADB = ROOT.parent / "tools" / "platform-tools" / "adb.exe"
SOUND_EXT = {".mp3", ".wav", ".ogg", ".flac"}
CABLE = "VB-Audio Virtual Cable"
NOT_GAMES = {228980}  # Steamworks Common Redistributables
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/perf.js": ("perf.js", "application/javascript; charset=utf-8"),
}
NO_WINDOW = subprocess.CREATE_NO_WINDOW

log = logging.getLogger("androiddesk")


# ---------------------------------------------------------------- config
_cfg_lock = threading.Lock()
_cfg = {"games": [], "volume": 70, "theme": "dark"}


def load_config():
    try:
        _cfg.update(json.loads(CONFIG.read_text("utf-8")))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        log.warning("config illisible, valeurs par défaut : %s", e)


def save_config():
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(_cfg, indent=2), "utf-8")
    tmp.replace(CONFIG)


# ---------------------------------------------------------------- steam
def steam_root():
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
        return Path(winreg.QueryValueEx(k, "SteamPath")[0])


def running_appid():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return int(winreg.QueryValueEx(k, "RunningAppID")[0])
    except OSError:
        return 0


_games_lock = threading.Lock()
_games = {"at": 0.0, "list": []}


def scan_games():
    root = steam_root()
    libs = [root]
    try:
        vdf = (root / "steamapps" / "libraryfolders.vdf").read_text("utf-8", "replace")
        libs += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf)]
    except OSError:
        pass
    games = {}
    for lib in libs:
        try:
            manifests = list((lib / "steamapps").glob("appmanifest_*.acf"))
        except OSError:
            continue
        for m in manifests:
            try:
                txt = m.read_text("utf-8", "replace")
            except OSError:
                continue
            kv = dict(re.findall(r'^\s*"(appid|name|LastPlayed)"\s+"([^"]*)"', txt, re.M))
            if "appid" not in kv or "name" not in kv:
                continue
            appid = int(kv["appid"])
            if appid in NOT_GAMES:
                continue
            games[appid] = {"appid": appid, "name": kv["name"],
                            "last": int(kv.get("LastPlayed") or 0)}
    return sorted(games.values(), key=lambda g: (-g["last"], g["name"].lower()))


def games(force=False):
    with _games_lock:
        if force or time.time() - _games["at"] > 60:
            try:
                _games["list"] = scan_games()
            except OSError as e:
                log.warning("lecture Steam impossible : %s", e)
            _games["at"] = time.time()
        return _games["list"]


def cover_path(appid):
    d = steam_root() / "appcache" / "librarycache" / str(appid)
    # Jaquette verticale d'abord (deux noms selon l'âge du cache Steam), bannière sinon.
    for name in ("library_600x900.jpg", "library_capsule.jpg", "library_header.jpg", "header.jpg"):
        hit = next(d.rglob(name), None) if d.is_dir() else None
        if hit:
            return hit
    return None


# ---------------------------------------------------------------- audio
class Voice:
    """Un son en cours de lecture sur une sortie audio."""

    def __init__(self, name, data, rate, device):
        self.name, self.data, self.pos, self.done = name, data, 0, False
        self.stream = sd.OutputStream(
            samplerate=rate, device=device, channels=2, dtype="float32",
            callback=self.fill, finished_callback=self.finish,
            extra_settings=sd.WasapiSettings(auto_convert=True))  # Windows adapte la fréquence
        self.stream.start()

    def fill(self, out, frames, _time, _status):
        chunk = self.data[self.pos:self.pos + frames]
        n = len(chunk)
        out[:n] = chunk * (_cfg["volume"] / 100)
        self.pos += n
        if n < frames:
            out[n:] = 0
            raise sd.CallbackStop

    def finish(self):
        self.done = True


class Audio(threading.Thread):
    """Joue chaque son sur la sortie par défaut de Windows (pour l'entendre) et,
    s'il est installé, sur le câble virtuel VB-CABLE (pour l'envoyer dans le micro).
    Tous les appels audio partent de ce thread."""

    def __init__(self):
        super().__init__(daemon=True)
        self.q = queue.Queue()
        self.lock = threading.Lock()
        self.voices = []
        self.outputs = []
        self.cable = False

    def scan(self):
        # PortAudio fige la liste des périphériques à l'initialisation : on la relit.
        sd._terminate()
        sd._initialize()
        host = next(a for a in sd.query_hostapis() if "WASAPI" in a["name"])
        cable = next((i for i in host["devices"]
                      if CABLE in (d := sd.query_devices(i))["name"]
                      and "16" not in d["name"] and d["max_output_channels"] >= 2), None)
        outs = [host["default_output_device"], cable]
        self.outputs = list(dict.fromkeys(i for i in outs if i is not None and i >= 0))
        if (cable is not None) != self.cable:
            log.info("câble virtuel (micro) : %s", "trouvé" if cable is not None else "absent")
        self.cable = cable is not None

    def playing(self):
        with self.lock:
            return sorted({v.name for v in self.voices if not v.done})

    def run(self):
        idle_since = 0.0
        while True:
            try:
                op, arg = self.q.get(timeout=0.25)
            except queue.Empty:
                op = None
            try:
                self._close([v for v in self.voices if v.done])
                if not self.voices and time.time() - idle_since > 10:
                    self.scan()
                    idle_since = time.time()
                if op == "play":
                    self._play(arg)
                elif op == "stop":
                    self._close(self.voices)
            except Exception:  # le thread audio ne doit jamais mourir
                log.exception("erreur audio")
                idle_since = time.time()

    def _play(self, path):
        data, rate = sf.read(str(path), dtype="float32", always_2d=True)
        data = np.repeat(data, 2, axis=1) if data.shape[1] == 1 else np.ascontiguousarray(data[:, :2])
        log.info("son %s sur les sorties %s", path.name, self.outputs)
        for device in self.outputs:
            try:
                voice = Voice(path.name, data, rate, device)
            except sd.PortAudioError as e:
                log.warning("sortie %s indisponible : %s", device, e)
                continue
            with self.lock:
                self.voices.append(voice)

    def _close(self, voices):
        for v in list(voices):
            v.stream.close()
            with self.lock:
                self.voices.remove(v)


audio = Audio()


def sounds():
    try:
        files = [p for p in SOUNDS.iterdir() if p.suffix.lower() in SOUND_EXT and p.is_file()]
    except OSError:
        return []
    return sorted(files, key=lambda p: p.name.lower())


# ---------------------------------------------------------------- tunnel USB
def usb_watch():
    adb = str(ADB) if ADB.exists() else "adb"
    rule = f"tcp:{PORT}"
    was = None
    while True:
        ok = False
        try:
            # Le démon adb doit être lancé sans tuyaux hérités : sinon il les garde
            # ouverts et les lectures de sortie ci-dessous ne se terminent jamais.
            subprocess.run([adb, "start-server"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=30, creationflags=NO_WINDOW)
            r = subprocess.run([adb, "reverse", "--list"], capture_output=True, text=True,
                               timeout=15, creationflags=NO_WINDOW)
            ok = r.returncode == 0 and rule in r.stdout
            if r.returncode == 0 and not ok:
                ok = subprocess.run([adb, "reverse", rule, rule], capture_output=True,
                                    timeout=15, creationflags=NO_WINDOW).returncode == 0
        except (OSError, subprocess.TimeoutExpired) as e:
            log.warning("adb : %s", e)
        if ok != was:
            log.info("tablette USB : %s", "connectée" if ok else "absente")
            was = ok
        time.sleep(3)


# ---------------------------------------------------------------- HTTP
START = int(time.time())


def state():
    sel = set(_cfg["games"])
    shown = [g for g in games() if not sel or g["appid"] in sel]
    return {
        "version": START,
        "games": [{"appid": g["appid"], "name": g["name"]} for g in shown],
        "running": running_appid(),
        "sounds": [{"file": p.name, "name": p.stem} for p in sounds()],
        "playing": audio.playing(),
        "cable": audio.cable,
        "volume": _cfg["volume"],
        "theme": _cfg["theme"],
        "perf": monitor.summary(),
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code, body=b"", ctype="application/json", cache="no-store"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def host_ok(self):
        # Refuse les noms d'hôte étrangers (DNS rebinding).
        return self.headers.get("Host", "") in (f"localhost:{PORT}", f"127.0.0.1:{PORT}")

    def do_GET(self):
        if not self.host_ok():
            return self.send(403, {"error": "host"})
        path = self.path.split("?", 1)[0]
        if path in STATIC:
            name, ctype = STATIC[path]
            return self.send(200, (WEB / name).read_bytes(), ctype)
        if path == "/api/state":
            return self.send(200, state())
        if path == "/api/perf":
            return self.send(200, monitor.full())
        if path == "/api/games/all":
            sel = set(_cfg["games"])
            return self.send(200, [{"appid": g["appid"], "name": g["name"],
                                    "selected": g["appid"] in sel} for g in games(force=True)])
        m = re.fullmatch(r"/api/cover/(\d{1,10})", path)
        if m:
            p = cover_path(int(m.group(1)))
            if p:
                return self.send(200, p.read_bytes(), "image/jpeg", "max-age=86400")
        self.send(404, {"error": "introuvable"})

    def do_POST(self):
        # L'en-tête maison bloque les pages web tierces ouvertes sur le PC.
        if not self.host_ok() or self.headers.get("X-AndroidDesk") != "1":
            return self.send(403, {"error": "refusé"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(n) or b"{}") if n <= 65536 else None
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return self.send(400, {"error": "requête invalide"})
        try:
            self.send(200, self.action(self.path, data))
        except (KeyError, ValueError, TypeError) as e:
            self.send(400, {"error": str(e)})

    def action(self, path, d):
        if path == "/api/launch":
            appid = int(d["appid"])
            if appid not in {g["appid"] for g in games()}:
                raise ValueError("jeu inconnu")
            os.startfile(f"steam://rungameid/{appid}")
            log.info("lancement du jeu %s", appid)
        elif path == "/api/selection":
            known = {g["appid"] for g in games()}
            with _cfg_lock:
                _cfg["games"] = [a for a in map(int, d["appids"]) if a in known]
                save_config()
        elif path == "/api/sound/play":
            p = next((s for s in sounds() if s.name == d["file"]), None)
            if p is None:
                raise ValueError("son inconnu")
            audio.q.put(("play", p))
        elif path == "/api/sound/stop":
            audio.q.put(("stop", None))
        elif path == "/api/volume":
            v = max(0, min(100, int(d["volume"])))
            with _cfg_lock:
                _cfg["volume"] = v  # lu en direct par les sons en cours
                save_config()
        elif path == "/api/theme":
            if d["theme"] not in ("dark", "light"):
                raise ValueError("thème inconnu")
            with _cfg_lock:
                _cfg["theme"] = d["theme"]
                save_config()
        elif path == "/api/sounds/open-folder":
            os.startfile(SOUNDS)
        else:
            raise ValueError("action inconnue")
        return {"ok": True}


def main():
    handler = logging.handlers.RotatingFileHandler(
        ROOT / "androiddesk.log", maxBytes=500_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler, logging.StreamHandler()],
                        format="%(asctime)s %(levelname)s %(message)s")
    SOUNDS.mkdir(exist_ok=True)
    load_config()
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError as e:
        log.error("port %s déjà pris (AndroidDesk tourne déjà ?) : %s", PORT, e)
        raise SystemExit(1)
    srv.daemon_threads = True
    audio.start()
    monitor.start()
    threading.Thread(target=usb_watch, daemon=True).start()
    log.info("AndroidDesk écoute sur http://localhost:%s", PORT)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
