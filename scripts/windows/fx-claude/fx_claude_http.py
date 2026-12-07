"""Host one fx launch's authenticated, loopback-only Claude connection."""

import hmac
import ipaddress
import json
import select
import socket
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fx_claude_protocol import ClaudeError, complete


MAX_BODY = 24 * 1024 * 1024
IO_TIMEOUT = 15
TURN_TIMEOUT = 600
FIRST_HEARTBEAT = 2
HEARTBEAT_INTERVAL = 5


def json_bytes(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def error_body(code, message):
    kind = {
        400: "invalid_request_error", 401: "authentication_error",
        413: "invalid_request_error", 429: "rate_limit_error",
    }.get(code, "server_error" if code >= 500 else "invalid_request_error")
    return {"error": {"message": message, "type": kind, "code": str(code)}}


def message_deltas(message):
    content = message.get("content") or ""
    for offset in range(0, len(content), 4096):
        yield {"content": content[offset:offset + 4096]}
    for index, call in enumerate(message.get("tool_calls") or []):
        function = call["function"]
        yield {"tool_calls": [{"index": index, "id": call["id"], "type": "function",
                               "function": {"name": function["name"], "arguments": ""}}]}
        arguments = function["arguments"]
        for offset in range(0, len(arguments), 4096):
            yield {"tool_calls": [{"index": index, "function": {"arguments": arguments[offset:offset + 4096]}}]}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "fx-lab-claude"
    sys_version = ""
    timeout = IO_TIMEOUT

    def handle(self):
        self.started_stream = False
        self.close_connection = True
        try:
            self.handle_one_request()
        except OSError:
            pass

    def log_message(self, fmt, *args):
        # Request targets, headers and upstream messages can contain user input.
        pass

    def send_error(self, code, message=None, explain=None):
        self.close_connection = True
        self.json_response(code, error_body(code, self.responses.get(code, ("Request rejected",))[0]))

    def json_response(self, code, payload):
        body = json_bytes(payload)
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def begin_stream(self, base):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", "close")
        self.end_headers()
        self.started_stream = True
        self.event({**base, "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]})

    def chunk(self, data):
        self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")

    def event(self, obj):
        self.chunk(b"data: " + json_bytes(obj) + b"\n\n")

    def finish_stream(self):
        self.chunk(b"data: [DONE]\n\n")
        self.chunk(b"")

    def fail(self, code, message):
        payload = error_body(code, message)
        if self.started_stream:
            self.event(payload)
            self.finish_stream()
        else:
            self.json_response(code, payload)

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            return self.send_error(404)
        if not ipaddress.ip_address(self.client_address[0]).is_loopback:
            return self.send_error(403)
        key = self.server.key
        credentials = self.headers.get_all("Authorization", [])
        if len(credentials) != 1 or not hmac.compare_digest(credentials[0].encode("latin-1"), b"Bearer " + key):
            return self.send_error(401)
        if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
            return self.fail(400, "A length-delimited JSON request is required.")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
            return self.send_error(411)
        digits = lengths[0].lstrip("0") or "0"
        if len(digits) > len(str(MAX_BODY)) or int(digits) > MAX_BODY:
            return self.send_error(413)
        size = int(digits)
        try:
            body = self.rfile.read(size)
            if len(body) != size:
                return self.fail(400, "Incomplete request body.")
            request = json.loads(body)
        except (ValueError, RecursionError):
            return self.fail(400, "Invalid JSON request.")
        if (not isinstance(request, dict) or not isinstance(request.get("model"), str)
                or not isinstance(request.get("stream", False), bool)
                or not isinstance(request.get("stream_options") or {}, dict)):
            return self.fail(400, "Invalid chat completion request.")
        self.run_completion(request)

    def run_completion(self, request):
        identity = {"id": "chatcmpl-" + uuid.uuid4().hex, "created": int(time.time()), "model": request["model"]}
        base = {**identity, "object": "chat.completion.chunk"}
        cancelled = threading.Event()
        ready = threading.Event()
        result = None
        problem = None

        def run():
            nonlocal result, problem
            try:
                result = complete(request, self.server.claude_path,
                                  lambda: cancelled.is_set() or self.server.stopping.is_set())
            except ClaudeError as err:
                problem = (err.status_code, err.public_message)
            except Exception:
                problem = (502, "The local Claude process could not complete this request.")
            finally:
                ready.set()

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        start = time.monotonic()
        heartbeat = start + FIRST_HEARTBEAT
        try:
            while not ready.wait(0.1):
                if self.server.stopping.is_set():
                    return
                if select.select([self.connection], [], [], 0)[0] and not self.connection.recv(1, socket.MSG_PEEK):
                    return
                now = time.monotonic()
                if now - start >= TURN_TIMEOUT:
                    return self.fail(504, "The local Claude request timed out.")
                if request.get("stream") and now >= heartbeat:
                    if not self.started_stream:
                        self.begin_stream(base)
                    else:
                        # fx resets its stall timer on data events. SSE comments are ignored.
                        self.event({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": None}]})
                    heartbeat = now + HEARTBEAT_INTERVAL
            if problem:
                return self.fail(*problem)
            self.send_completion(request, base, *result)
        finally:
            cancelled.set()
            worker.join(timeout=5)

    def send_completion(self, request, base, message, usage):
        reason = "tool_calls" if message.get("tool_calls") else "stop"
        if not request.get("stream"):
            return self.json_response(200, {
                **base, "object": "chat.completion", "usage": usage,
                "choices": [{"index": 0, "message": message, "finish_reason": reason}],
            })
        if not self.started_stream:
            self.begin_stream(base)
        for delta in message_deltas(message):
            self.event({**base, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]})
        self.event({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": reason}]})
        if (request.get("stream_options") or {}).get("include_usage"):
            self.event({**base, "choices": [], "usage": usage})
        self.finish_stream()


class Bridge(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, claude_path, key):
        self.claude_path = str(claude_path)
        self.key = key.encode("ascii")
        self.stopping = threading.Event()
        self.slots = threading.BoundedSemaphore(32)
        self.active = set()
        self.changed = threading.Condition()
        super().__init__(("127.0.0.1", 0), Handler)

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        with self.changed:
            self.active.add(request)
        try:
            super().process_request(request, client_address)
        except BaseException:
            with self.changed:
                self.active.discard(request)
                self.changed.notify_all()
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self.changed:
                self.active.discard(request)
                self.changed.notify_all()
            self.slots.release()

    def handle_error(self, request, client_address):
        pass

    def serve(self):
        worker = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        worker.start()
        return worker

    def stop(self):
        self.stopping.set()
        self.shutdown()
        self.server_close()
        with self.changed:
            for connection in self.active:
                try:
                    connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            self.changed.wait_for(lambda: not self.active, timeout=7)
