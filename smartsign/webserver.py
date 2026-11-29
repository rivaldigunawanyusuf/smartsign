"""Server web kecil (hanya pustaka standar): berkas statis, JSON, SSE, dan MJPEG. Tiap perangkat memakainya di portnya sendiri."""
import json
import mimetypes
import os
import queue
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


class App:
    def __init__(self):
        self.statics = {}   # path -> berkas
        self.jsons = {}     # path -> fungsi tanpa argumen
        self.hubs = {}      # path -> Hub
        self.streams = {}   # path -> Frames
        self.bodies = {}    # path -> (content_type, fungsi)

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
                    if path in app.statics:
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

        srv = ThreadingHTTPServer((host, port), H)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv
