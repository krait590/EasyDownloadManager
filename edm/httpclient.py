"""底层 HTTP 客户端：支持 HTTP/HTTPS 代理、SOCKS5 代理、TLS、Range 请求、流式读取。

不依赖 requests，全部基于 socket + http.client，便于精确控制超时、限速与线程。
"""
import socket, ssl, base64, http.client, urllib.parse, re
from typing import Optional, Tuple, Dict

class DownloadError(Exception):
    def __init__(self, message, status_code: Optional[int] = None, permanent: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.permanent = permanent

class _RawHTTPConnection(http.client.HTTPConnection):
    """使用预先建立的 socket 的 HTTP 连接。"""
    def __init__(self, sock, host):
        super().__init__(host, timeout=30)
        self.sock = sock
    def connect(self):
        pass

class _RawHTTPSConnection(http.client.HTTPSConnection):
    """使用预先建立的（已 TLS 包裹）socket 的 HTTPS 连接。"""
    def __init__(self, sock, host, context):
        super().__init__(host, timeout=30, context=context)
        self.sock = sock
    def connect(self):
        pass

def _parse_proxy(proxy: str) -> Optional[Tuple[str, str, str, int]]:
    """返回 (scheme, host, port, auth_header) 或 None。"""
    if not proxy:
        return None
    if "://" not in proxy:
        proxy = "http://" + proxy
    u = urllib.parse.urlsplit(proxy)
    scheme = u.scheme.lower()
    if scheme not in ("http", "https", "socks5", "socks5h", "socks4"):
        raise DownloadError(f"不支持的代理协议: {scheme}")
    port = u.port or (443 if scheme == "https" else 1080 if scheme.startswith("socks") else 8080)
    auth = ""
    if u.username:
        token = base64.b64encode(f"{urllib.parse.unquote(u.username)}:{urllib.parse.unquote(u.password or '')}".encode()).decode()
        auth = f"Basic {token}"
    return scheme, u.hostname, port, auth

def _socks5_connect(proxy_host, proxy_port, target_host, target_port, username, password, timeout) -> socket.socket:
    """SOCKS5 握手并返回已连接的 socket。"""
    sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    try:
        if username:
            sock.sendall(bytes([0x05, 0x02, 0x00, 0x02]))  # 无认证 + 用户名密码
        else:
            sock.sendall(bytes([0x05, 0x01, 0x00]))
        resp = sock.recv(2)
        if len(resp) < 2 or resp[0] != 0x05:
            raise DownloadError("SOCKS5 代理响应无效")
        if resp[1] == 0x02:  # 用户名密码认证
            if not username:
                raise DownloadError("SOCKS5 代理需要认证")
            u = username.encode(); p = (password or "").encode()
            sock.sendall(bytes([0x01, len(u)]) + u + bytes([len(p)]) + p)
            auth = sock.recv(2)
            if len(auth) < 2 or auth[1] != 0x00:
                raise DownloadError("SOCKS5 代理认证失败")
        elif resp[1] != 0x00:
            raise DownloadError(f"SOCKS5 握手失败: code={resp[1]}")
        # 连接目标
        try:
            ip = socket.inet_pton(socket.AF_INET, target_host)
            addr = b"\x01" + ip
        except OSError:
            try:
                ip = socket.inet_pton(socket.AF_INET6, target_host)
                addr = b"\x04" + ip
            except OSError:
                host_bytes = target_host.encode()
                addr = b"\x03" + bytes([len(host_bytes)]) + host_bytes
        sock.sendall(bytes([0x05, 0x01, 0x00]) + addr + target_port.to_bytes(2, "big"))
        resp = sock.recv(10)
        if len(resp) < 2 or resp[0] != 0x05 or resp[1] != 0x00:
            raise DownloadError(f"SOCKS5 连接目标失败: code={resp[1] if len(resp)>1 else '?'}")
        return sock
    except Exception:
        sock.close()
        raise

def _connect(target_host: str, target_port: int, tls: bool, proxy: Optional[Tuple], timeout: float,
             proxy_user: str = "", proxy_pass: str = "") -> socket.socket:
    """建立到目标的底层连接（支持 HTTP CONNECT 代理与 SOCKS5）。"""
    if not proxy:
        raw = socket.create_connection((target_host, target_port), timeout=timeout)
    else:
        scheme, phost, pport, pauth = proxy
        if scheme.startswith("socks"):
            raw = _socks5_connect(phost, pport, target_host, target_port, proxy_user or None, proxy_pass, timeout)
        else:
            raw = socket.create_connection((phost, pport), timeout=timeout)
            if tls:
                # HTTP 代理 + HTTPS 目标 → CONNECT 隧道
                connect_request = (
                    f"CONNECT {target_host}:{target_port} HTTP/1.1\r\n"
                    f"Host: {target_host}:{target_port}\r\n"
                    f"{f'Proxy-Authorization: {pauth}\r\n' if pauth else ''}"
                    "\r\n"
                )
                raw.sendall(connect_request.encode())
                buf = b""
                while b"\r\n\r\n" not in buf:
                    chunk = raw.recv(4096)
                    if not chunk: raise DownloadError("代理 CONNECT 连接被关闭")
                    buf += chunk
                head = buf.split(b"\r\n", 1)[0]
                if b" 200" not in head:
                    raise DownloadError(f"代理 CONNECT 失败: {head.decode(errors='ignore')}")
    if tls:
        ctx = ssl.create_default_context()
        try:
            return ctx.wrap_socket(raw, server_hostname=target_host)
        except Exception:
            raw.close(); raise
    return raw

def _open_http_once(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 30,
                    proxy: str = "", proxy_user: str = "", proxy_pass: str = "",
                    method: str = "GET", body: Optional[bytes] = None) -> http.client.HTTPResponse:
    """发起单跳请求并返回 HTTPResponse（调用方负责 resp.close()）。"""
    u = urllib.parse.urlsplit(url)
    scheme = u.scheme.lower()
    if scheme not in ("http", "https", "ftp"):
        raise DownloadError(f"不支持的协议: {scheme}", permanent=True)
    tls = scheme == "https"
    host = u.hostname or ""
    port = u.port or (443 if tls else 80)
    path = u.path or "/"
    if u.query: path += "?" + u.query

    p = _parse_proxy(proxy)
    sock = _connect(host, port, tls, p, timeout, proxy_user, proxy_pass)
    try:
        if tls:
            conn = _RawHTTPSConnection(sock, host, ssl.create_default_context())
        else:
            conn = _RawHTTPConnection(sock, host)
        conn.timeout = timeout
        hdrs = dict(headers or {})
        hdrs.setdefault("Host", host + (f":{port}" if port not in (80, 443) else ""))
        hdrs.setdefault("User-Agent", "EasyDownloadManager/2.0")
        hdrs.setdefault("Accept", "*/*")
        hdrs.setdefault("Connection", "close")
        if p and p[0].startswith("http") and not tls:
            hdrs["Proxy-Authorization"] = p[3]
        conn.request(method, path, body=body, headers=hdrs)
        resp = conn.getresponse()
        return resp
    except Exception:
        try: sock.close()
        except Exception: pass
        raise

def open_http(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 30,
              proxy: str = "", proxy_user: str = "", proxy_pass: str = "",
              method: str = "GET", body: Optional[bytes] = None,
              follow_redirects: bool = False,
              max_redirects: int = 10) -> http.client.HTTPResponse:
    """发起请求并返回 HTTPResponse（调用方负责 resp.close()）。

    follow_redirects=True 时逐跳跟随 301/302/303/307/308（最多 max_redirects 跳），
    并把原请求的 method/headers（含 Range）带到最终地址；超过上限抛 DownloadError。
    """
    current = url
    last = None
    for _ in range(max_redirects + 1):
        resp = _open_http_once(current, headers, timeout, proxy,
                               proxy_user, proxy_pass, method, body)
        last = resp
        if follow_redirects and resp.status in (301, 302, 303, 307, 308):
            loc = resp.getheader("location")
            if loc:
                resp.close()
                current = urllib.parse.urljoin(current, loc)
                continue
        return resp
    raise DownloadError("重定向次数过多", status_code=getattr(last, "status", None))

def probe_url(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 30,
              proxy: str = "", proxy_user: str = "", proxy_pass: str = "",
              method: str = "HEAD", max_redirects: int = 10) -> Tuple[Dict[str, str], int, str]:
    """探测 URL，返回 (headers, status_code, final_url)。失败抛 DownloadError。"""
    resp = None
    try:
        resp = open_http(url, headers=headers, timeout=timeout, proxy=proxy,
                         proxy_user=proxy_user, proxy_pass=proxy_pass, method=method)
        hdrs = {k.lower(): v for k, v in resp.getheaders()}
        code = resp.status
        loc = hdrs.get("location")
        final_url = url
        if code in (301, 302, 303, 307, 308) and loc and loc != url:
            if max_redirects <= 0:
                raise DownloadError("重定向次数过多", status_code=code)
            new_url = urllib.parse.urljoin(url, loc)
            resp.close()
            return probe_url(new_url, headers=headers, timeout=timeout, proxy=proxy,
                             proxy_user=proxy_user, proxy_pass=proxy_pass, method=method,
                             max_redirects=max_redirects - 1)
        return hdrs, code, final_url
    except DownloadError:
        raise
    except Exception as e:
        raise DownloadError(f"连接失败: {e}") from e
    finally:
        if resp: resp.close()

def probe_download(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 30,
                   proxy: str = "", proxy_user: str = "", proxy_pass: str = "",
                   max_redirects: int = 10) -> Tuple[Dict[str, str], int, str]:
    """探测可下载资源的真实大小/Range 能力。

    有些 CDN（例如 ModelScope 的文件解析接口）HEAD 返回 200 但没有 Content-Length、
    也没有 Accept-Ranges，直接按 HEAD 结果下载会退化成 0 字节单流且无法续传。
    这里在 HEAD 信息不足时用 `GET Range: bytes=0-0` 只取 1 字节补探，随后立即关闭连接。
    """
    hdrs, code, final_url = probe_url(
        url, headers=headers, timeout=timeout, proxy=proxy,
        proxy_user=proxy_user, proxy_pass=proxy_pass, method="HEAD",
        max_redirects=max_redirects)
    total = int(hdrs.get("content-length") or 0)
    ranges = "bytes" in hdrs.get("accept-ranges", "").lower()
    if code < 400 and total > 0 and ranges:
        return hdrs, code, final_url

    probe_headers = dict(headers or {})
    probe_headers["Range"] = "bytes=0-0"
    resp = None
    try:
        resp = open_http(final_url, headers=probe_headers, timeout=timeout,
                         proxy=proxy, proxy_user=proxy_user, proxy_pass=proxy_pass,
                         follow_redirects=True, max_redirects=max_redirects)
        if resp.status >= 400:
            return hdrs, code, final_url
        extra = {k.lower(): v for k, v in resp.getheaders()}
        try:
            resp.read(1)  # 只消费 1 字节，不把整个文件读进内存
        except Exception:
            pass
        merged = dict(hdrs) if code < 400 else {}
        if code >= 400:
            merged.update(extra)
        total2 = 0
        content_range = extra.get("content-range", "")
        m = re.match(r"bytes\s+\d+-\d+/(\d+|\*)", content_range, re.I)
        if m and m.group(1) != "*":
            total2 = int(m.group(1))
        if resp.status == 206:
            merged["accept-ranges"] = "bytes"
        if total2 > total:
            merged["content-length"] = str(total2)
        for key in ("content-type", "content-disposition", "etag", "last-modified"):
            if extra.get(key) and not merged.get(key):
                merged[key] = extra[key]
        return merged, 200, final_url
    except DownloadError:
        return hdrs, code, final_url
    except Exception as exc:
        raise DownloadError(f"连接失败: {exc}") from exc
    finally:
        if resp:
            resp.close()


def tcp_latency(host: str, port: int = 443, timeout: float = 10, tls: bool = True,
                proxy: str = "", proxy_user: str = "", proxy_pass: str = "") -> float:
    """测试到目标的连接延迟（秒），失败抛 DownloadError。"""
    import time
    t0 = time.perf_counter()
    sock = _connect(host, port, tls, _parse_proxy(proxy), timeout, proxy_user, proxy_pass)
    sock.close()
    return time.perf_counter() - t0

def guess_filename_from_url(url: str) -> str:
    u = urllib.parse.urlsplit(url)
    name = u.path.rstrip("/").split("/")[-1]
    if not name:
        name = u.hostname or "download"
    name = urllib.parse.unquote(name)
    return name[:200]
