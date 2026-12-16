"""Deterministic HTTP providers for disposable native agent tests."""

from contextlib import contextmanager, ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import threading
import uuid


class FixtureProvider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        transport_requests = getattr(self.server, "transport_requests", None)
        if transport_requests is not None:
            transport_requests.append((body, self.headers.get("X-Claudexx-Fixture-Transport")))
        self.server.received.append(body)
        hold_request = getattr(self.server, "hold_request", None)
        if hold_request and "Synthetic in-flight turn 88." in json.dumps(body):
            self.server.request_held.set()
            hold_request.wait(timeout=15)
        ix = len(self.server.received)
        request_id = f"synthetic-response-{ix}"
        item = {"id": f"msg_synthetic_{ix}", "type": "message", "role": "assistant", "status": "completed",
                "content": [{"type": "output_text", "text": "Fixture native runner verified the test response.",
                             "annotations": []}]}
        response = {"id": request_id, "object": "response", "model": "fixture",
                    "status": "completed", "output": [item],
                    "usage": {"input_tokens": 300, "output_tokens": 12, "total_tokens": 312,
                              "input_tokens_details": {"cached_tokens": 0},
                              "output_tokens_details": {"reasoning_tokens": 0}}}
        packets = [
            {"type": "response.created", "response": dict(response, status="in_progress", output=[])},
            {"type": "response.output_item.added", "output_index": 0,
             "item": dict(item, status="in_progress", content=[])},
            {"type": "response.output_text.delta", "output_index": 0, "content_index": 0,
             "item_id": item["id"], "delta": item["content"][0]["text"]},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": response},
        ]
        data = "".join(f"data: {json.dumps(packet)}\n\n" for packet in packets).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ClaudeProvider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send_data(self, payload, content_type="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self.send_data(b"{}")

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not self.path.startswith("/v1/messages") or "count_tokens" in self.path:
            self.send_data(b'{"input_tokens":100}')
            return
        self.server.captured.append(data)
        messages = json.dumps(data.get("messages", []))
        prompts = re.findall(
            r"Native Claude fixture question (\d+)|New decision: (Claude-new-\d+-[a-f0-9]{24})|Independent follow up (\d+)",
            messages,
        )
        question, decision, _ = prompts[-1] if prompts else ("", "", "")
        text = f"Mock independent reply {decision.split('-')[2]}." if decision else "Mock reply."
        if question:
            markers = re.findall(fr"Codex-cycle-{question}-[a-f0-9]{{24}}", messages)
            if markers:
                text = markers[-1]
        message = {
            "id": "msg_" + uuid.uuid4().hex,
            "type": "message",
            "role": "assistant",
            "content": [],
            "model": data["model"],
            "stop_reason": None,
            "usage": {"input_tokens": 10, "output_tokens": 1},
        }
        events = [
            ("message_start", {"message": message}),
            ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": text}}),
            ("content_block_stop", {"index": 0}),
            ("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None},
                               "usage": {"output_tokens": 8}}),
            ("message_stop", {}),
        ]
        if not data.get("stream"):
            message.update(content=[{"type": "text", "text": text}], stop_reason="end_turn")
            self.send_data(json.dumps(message).encode())
            return
        payload = "".join(f"event: {event}\ndata: {json.dumps(dict(value, type=event))}\n\n"
                          for event, value in events)
        self.send_data(payload.encode(), "text/event-stream")


@contextmanager
def loopback_pair():
    with (ThreadingHTTPServer(("127.0.0.1", 0), ClaudeProvider) as anthropic,
          ThreadingHTTPServer(("127.0.0.1", 0), FixtureProvider) as openai, ExitStack() as running):
        anthropic.captured, openai.received = [], []
        for server in (anthropic, openai):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            running.callback(server.shutdown)
        yield anthropic, openai
