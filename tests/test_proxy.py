# -*- coding: utf-8 -*-
"""HTTP proxy CONNECT handshake regression tests."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class _ProxySocket:
    def __init__(self):
        self.sent = []

    def sendall(self, data):
        self.sent.append(data)

    def recv(self, _size):
        return b"HTTP/1.1 200 Connection established\r\n\r\n"

    def close(self):
        pass


class _TLSContext:
    def __init__(self, wrapped):
        self.wrapped = wrapped

    def wrap_socket(self, _raw, server_hostname):
        assert server_hostname == "example.com"
        return self.wrapped


def test_https_proxy_connect_sends_bytes(monkeypatch):
    import edm.httpclient as httpclient

    raw = _ProxySocket()
    wrapped = object()
    monkeypatch.setattr(
        httpclient.socket, "create_connection",
        lambda address, timeout: raw if address == ("127.0.0.1", 7897) else None,
    )
    monkeypatch.setattr(
        httpclient.ssl, "create_default_context",
        lambda: _TLSContext(wrapped),
    )

    result = httpclient._connect(
        "example.com", 443, True, ("http", "127.0.0.1", 7897, ""), 5
    )

    assert result is wrapped
    assert raw.sent == [
        b"CONNECT example.com:443 HTTP/1.1\r\n"
        b"Host: example.com:443\r\n\r\n"
    ]
