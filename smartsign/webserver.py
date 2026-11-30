"""Server web kecil (hanya pustaka standar): berkas statis, JSON, SSE, dan MJPEG. Tiap perangkat memakainya di portnya sendiri."""
import json
import urllib.parse
import mimetypes
import os
import queue
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Hub:
    """Penyiar SSE: semua klien menerima setiap pesan, dan klien baru langsung menerima pesan terakhir."""

    def __init__(self):
        self.lock = threading.Lock()
        self.clients = set()
        self.last = None

    def publish(self, obj):
        data = json.dumps(obj, separators=(",", ":"))
        with self.lock:
            self.last = data
            for q in list(self.clients):
                try:
                    q.put_nowait(data)
                except queue.Full:
                    pass

    def add(self):
        q = queue.Queue(maxsize=50)
        with self.lock:
            self.clients.add(q)
            if self.last:
                q.put_nowait(self.last)
        return q

    def remove(self, q):
        with self.lock:
            self.clients.discard(q)


class Frames:
    """Bingkai JPEG terbaru untuk aliran MJPEG."""

    def __init__(self):
        self.cond = threading.Condition()
        self.jpeg = None
        self.n = 0

    def set(self, jpeg: bytes):
        with self.cond:
            self.jpeg = jpeg
            self.n += 1
            self.cond.notify_all()


class QuietServer(ThreadingHTTPServer):
    """Server HTTP yang tidak mencetak traceback saat klien (browser) memutus koneksi: menutup tab, memuat ulang halaman, atau
    berpindah halaman itu normal, bukan error."""

    daemon_threads = True

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class App:
    def __init__(self):
        self.statics = {}   # path -> berkas
        self.jsons = {}     # path -> fungsi tanpa argumen
        self.hubs = {}      # path -> Hub
        self.streams = {}   # path -> Frames
        self.bodies = {}    # path -> (content_type, fungsi)
        self.dirs = {}      # awalan path -> folder (mendukung Range supaya video bisa diputar/diulang)
        self.calls = {}     # path -> fungsi(dict query) -> dict; untuk laporan kecil dari halaman (mis. /playing?ad=x)

    def serve(self, port, host="127.0.0.1"):
        app = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _head(self, code, ctype, extra=None, length=None):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Cache-Control", "no-store")
                if length is not None:
                    self.send_header("Content-Length", str(length))
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()

            def do_GET(self):
                path = self.path.split("?")[0]
                try:
                    pref = next((x for x in app.dirs if path.startswith(x)), None)
                    if pref:
                        self._file(os.path.join(app.dirs[pref], os.path.basename(path)))
                    elif path in app.calls:
                        q = {k: v[0] for k, v in urllib.parse.parse_qs(self.path.partition("?")[2]).items()}
                        data = json.dumps(app.calls[path](q), separators=(",", ":")).encode()
                        self._head(200, "application/json; charset=utf-8", length=len(data))
                        self.wfile.write(data)
                    elif path in app.statics:
                        with open(app.statics[path], "rb") as f:
                            data = f.read()
                        self._head(200, mimetypes.guess_type(app.statics[path])[0] or "text/html", length=len(data))
                        self.wfile.write(data)
                    elif path in app.jsons:
                        data = json.dumps(app.jsons[path](), separators=(",", ":")).encode()
                        self._head(200, "application/json; charset=utf-8", length=len(data))
                        self.wfile.write(data)
                    elif path in app.hubs:
                        self._sse(app.hubs[path])
                    elif path in app.streams:
                        self._mjpeg(app.streams[path])
                    else:
                        self._head(404, "text/plain; charset=utf-8", length=5)
                        self.wfile.write(b"tidak")
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def _file(self, fp):
                if not os.path.isfile(fp):
                    self._head(404, "text/plain; charset=utf-8", length=5)
                    self.wfile.write(b"tidak")
                    return
                size = os.path.getsize(fp)
                ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
                start, end, code = 0, size - 1, 200
                rng = self.headers.get("Range")
                if rng and rng.startswith("bytes="):
                    a, _, b = rng[6:].partition("-")
                    start = int(a) if a else max(0, size - int(b))
                    end = min(int(b), size - 1) if a and b else size - 1
                    code = 206
                extra = {"Accept-Ranges": "bytes"}
                if code == 206:
                    extra["Content-Range"] = f"bytes {start}-{end}/{size}"
                self._head(code, ctype, extra, length=end - start + 1)
                with open(fp, "rb") as f:
                    f.seek(start)
                    left = end - start + 1
                    while left > 0:
                        chunk = f.read(min(65536, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)

            def _sse(self, hub):
                self._head(200, "text/event-stream", {"Connection": "keep-alive"})
                q = hub.add()
                try:
                    while True:
                        try:
                            data = q.get(timeout=12)
                            self.wfile.write(f"data: {data}\n\n".encode())
                        except queue.Empty:
                            self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                finally:
                    hub.remove(q)

            def _mjpeg(self, frames):
                self._head(200, "multipart/x-mixed-replace; boundary=frame", {"Connection": "close"})
                last = -1
                while True:
                    with frames.cond:
                        frames.cond.wait_for(lambda: frames.n != last, timeout=5)
                        jpeg, last = frames.jpeg, frames.n
                    if jpeg is None:
                        continue
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
                    self.wfile.flush()
                    time.sleep(0.05)

        srv = QuietServer((host, port), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv
