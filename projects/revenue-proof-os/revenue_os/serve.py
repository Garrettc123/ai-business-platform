"""The local web server: the only file that opens a network socket.

It listens on this device only (127.0.0.1), so nothing on the Wi-Fi or the internet can reach it.
It only answers: it never connects to anything. Every rule about who may ask, and every page, is in
web.py. It stops by itself when it hasn't been used for a while.
"""
from __future__ import annotations

import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

from .web import MAX_BODY, App

HOST = "127.0.0.1"


class Server(ThreadingHTTPServer):
    daemon_threads = True
    timeout = 1  # how often the idle clock is checked

    def __init__(self, home, port: int, **options):
        super().__init__((HOST, port), Handler)
        self.app = App(home, port=self.server_address[1], **options)
        self.one_at_a_time = threading.Lock()  # browsers open spare connections; the work itself is never parallel

    def server_bind(self):
        # HTTPServer would look this machine's name up in DNS. Nothing here asks the network anything.
        super(HTTPServer, self).server_bind()
        self.server_name, self.server_port = HOST, self.server_address[1]

    def run(self, idle_minutes: float):
        while time.monotonic() - self.app.last_used < idle_minutes * 60:
            self.handle_request()


class Handler(BaseHTTPRequestHandler):
    timeout = 15
    server_version, sys_version = "revenue-os", ""

    def do_GET(self):
        self._answer()

    def do_POST(self):
        self._answer()

    def log_message(self, *args):
        """Addresses can hold a client's name. Nothing is logged."""

    def _answer(self):
        app = self.server.app
        headers = {k.lower(): v for k, v in self.headers.items()}
        with self.server.one_at_a_time:
            answer = app.refuse(self.command, self.path, headers)
        if answer is None:
            body = b""
            if self.command == "POST":
                size = headers.get("content-length", "")
                if not (size.isascii() and size.isdigit()) or int(size) > MAX_BODY:
                    answer = app.error(413, "That file is over 10 MB. Export a shorter date range.")
                else:
                    body = self.rfile.read(int(size))
            if answer is None:
                with self.server.one_at_a_time:
                    try:
                        answer = app.handle(self.command, self.path, headers, body)
                    except Exception as e:  # a page must never show a traceback, or leave the browser waiting
                        print("revenue-os: %s: %s" % (type(e).__name__, e), file=sys.stderr)
                        answer = app.error(500, "Something went wrong. The terminal says what.")
        status, sent, content = answer
        self.send_response(status)
        for name, value in sent:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)
