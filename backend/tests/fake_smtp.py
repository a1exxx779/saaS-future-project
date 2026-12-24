"""A mail server for tests: speaks enough SMTP for smtplib on a real socket, and keeps what it is given."""

import re
import socketserver
import threading
from email import message_from_bytes, policy


class _Session(socketserver.StreamRequestHandler):
    def _say(self, line: str) -> None:
        self.wfile.write(line.encode() + b"\r\n")

    def handle(self) -> None:
        self._say("220 test")
        while line := self.rfile.readline():
            verb = line.strip().upper()
            if verb.startswith(b"RCPT") and self.server.refuses:
                self._say("550 no such mailbox")
            elif verb == b"DATA":
                self._say("354 go on")
                data = b""
                while (part := self.rfile.readline()) not in (b".\r\n", b""):
                    data += part[1:] if part.startswith(b"..") else part
                self.server.inbox.append(message_from_bytes(data, policy=policy.default))
                self._say("250 ok")
            elif verb == b"QUIT":
                self._say("221 bye")
                return
            else:
                self._say("250 ok")


class FakeSmtp(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, port: int = 0):
        super().__init__(("127.0.0.1", port), _Session)
        self.inbox: list = []
        self.refuses = False  # True: every recipient is turned down
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def env(self) -> dict[str, str]:
        return {
            "SMTP_HOST": "127.0.0.1",
            "SMTP_PORT": str(self.server_address[1]),
            "SMTP_SECURITY": "none",
            "SMTP_FROM": "ZELQORA <no-reply@zelqora.test>",
            "SMTP_USERNAME": "",
        }

    def to(self, address: str) -> list:
        return [m for m in self.inbox if m["To"] == address]


def link_in(message) -> str:
    """The one link in the message."""
    links = re.findall(r"https?://\S+", message.get_content())
    assert len(links) == 1, links
    return links[0]
