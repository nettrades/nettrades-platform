"""A chat engine for tests: a real HTTP server on a port of its own that
answers /v1/chat/completions, and remembers what it was asked."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class ChatEngine:
    """``says`` is the answer: a text, or a function of the request's
    messages. ``does`` is "answers", "loads" (503, as llama.cpp says while it
    loads a model), "breaks" (the connection ends without an answer), or the
    HTTP status with which it refuses."""

    def __init__(self, says="hello"):
        self.says, self.does, self.asked = says, "answers", []
        engine = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                engine.asked.append(body)
                if engine.does == "breaks":
                    self.close_connection = True
                    return
                status = {"answers": 200, "loads": 503}.get(engine.does, engine.does)
                if status == 200:
                    answer = engine._completion(body)
                else:
                    answer = {"error": {"message": "refused", "code": status}}
                raw = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def _completion(self, body):
        says = self.says(body["messages"]) if callable(self.says) else self.says
        message = {"role": "assistant", "content": says}
        return {
            "id": "x",
            "object": "chat.completion",
            "created": 1,
            "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
        }

    def close(self):
        self._server.shutdown()
        self._server.server_close()
