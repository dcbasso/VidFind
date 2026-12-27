"""Narration service: POST /tts {text, voice, lang} -> WAV. GET /health. One synthesis at a time."""
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import soundfile
from kokoro_onnx import Kokoro

MAX_TEXT = 3000
kokoro = Kokoro("kokoro-v1.0.onnx", "voices-v1.0.bin")
lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(200 if self.path == "/health" else 404, b"{}")

    def do_POST(self):
        if self.path != "/tts":
            return self._send(404, b"{}")
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 4 * MAX_TEXT:
                return self._send(413, b'{"error":"too_long"}')
            d = json.loads(self.rfile.read(size))
            text = str(d["text"]).strip()[:MAX_TEXT]
            with lock:
                samples, rate = kokoro.create(text, voice=str(d["voice"]), speed=1.0, lang=str(d["lang"]))
            out = io.BytesIO()
            soundfile.write(out, samples, rate, format="WAV")
        except Exception as e:          # a bad request does not bring the service down
            return self._send(400, json.dumps({"error": str(e)[:200]}).encode())
        self._send(200, out.getvalue(), "audio/wav")


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9200), Handler).serve_forever()
