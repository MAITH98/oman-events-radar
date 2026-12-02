"""Polite, defensive HTTP fetching.

* honours robots.txt and per-host crawl delays (capped at MAX_CRAWL_DELAY seconds)
* only http/https, only public IP addresses (SSRF guard), re-checked on every redirect, and the connection is made
  to the very address that passed the check (no second DNS lookup a rebinding server could answer differently)
* response size cap, cookies kept per run (some sites redirect through a cookie check)
* TLS is always verified; intermediates that some sites leave out of the handshake are supplied from
  certs/intermediates.pem (they only complete a chain to a system root — see that file)
"""

import http.client
import http.cookiejar
import ipaddress
import os
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

from . import __version__

USER_AGENT = f"OmanEventsRadar/{__version__} (+https://github.com/MAITH98/oman-events-radar)"
MAX_BYTES = 5 * 1024 * 1024
# a robots.txt may ask for any Crawl-delay; one asking for an hour must not stall the whole daily run
MAX_CRAWL_DELAY = 30


INTERMEDIATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "certs", "intermediates.pem")


def tls_context():
    ctx = ssl.create_default_context()
    if os.path.exists(INTERMEDIATES):
        ctx.load_verify_locations(cafile=INTERMEDIATES)
        # a supplied intermediate must chain up to a system root; it is never a trust anchor by itself
        ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0)
    return ctx


class Blocked(Exception):
    """Raised when robots.txt does not allow a URL."""


class UnsafeURL(Exception):
    """Raised for non-http(s) URLs or hosts that resolve to private/internal addresses."""


def check_public(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeURL(url)
    if parts.username or parts.password:
        raise UnsafeURL(url)
    public_addresses(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))


def public_addresses(host, port):
    """Resolve `host` once; every answer must be a public address, else UnsafeURL. Returns the getaddrinfo answers."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise urllib.error.URLError(exc)
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise UnsafeURL(f"{host} resolves to non-public address {ip}")
    return infos


def _connect_public(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None, **_):
    """socket.create_connection, but it connects only to an address that has just passed the public check."""
    host, port = address
    error = None
    for family, kind, proto, _name, sockaddr in public_addresses(host, port):
        sock = socket.socket(family, kind, proto)
        try:
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            error = exc
            sock.close()
    raise error or OSError(f"could not connect to {host}")


class _PublicHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _connect_public


class _PublicHTTPSConnection(http.client.HTTPSConnection):
    # TLS is wrapped by the parent with server_hostname=the real host name, so certificate and hostname checks hold
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _connect_public


class _PublicHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_PublicHTTPConnection, req)


class _PublicHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PublicHTTPSConnection, req, context=self._context)


def _ascii_url(url):
    """Percent-encode non-ASCII paths (e.g. Arabic event slugs) so urllib can send them."""
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(parts._replace(
        netloc=parts.netloc.encode("idna").decode(),
        path=urllib.parse.quote(parts.path, safe="/%:@!$&'()*+,;="),
        query=urllib.parse.quote(parts.query, safe="=&%+/:,;@!$'()*")))


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        newurl = _ascii_url(urllib.parse.urljoin(req.full_url, newurl))
        check_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Fetcher:
    def __init__(self, min_delay=2.0, timeout=25):
        self.min_delay = min_delay
        self.timeout = timeout
        self._robots = {}
        self._last_hit = {}
        self._opener = urllib.request.build_opener(
            _SafeRedirect(), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            _PublicHTTPHandler(), _PublicHTTPSHandler(context=tls_context()))

    def _robots_for(self, url):
        parts = urllib.parse.urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                rp.parse(self._raw_get(host + "/robots.txt").splitlines())
            except urllib.error.HTTPError as exc:
                # Same convention as Python's robotparser: 401/403 = disallow all, other errors = allow.
                rp.parse(["User-agent: *", "Disallow: /"] if exc.code in (401, 403) else [])
            except UnsafeURL:
                raise
            except Exception:
                rp.parse([])
            self._robots[host] = rp
        return host, self._robots[host]

    def _raw_get(self, url):
        url = _ascii_url(url)
        check_public(url)
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/json,text/calendar,application/rss+xml,*/*",
            "Accept-Language": "en,ar;q=0.8",
        })
        # `timeout` limits each socket wait; the deadline limits the whole download (a site that trickles bytes
        # slowly must not hold the run until the job's own time limit)
        deadline = time.monotonic() + self.timeout * 3
        with self._opener.open(req, timeout=self.timeout) as resp:
            chunks, size = [], 0
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError(f"response larger than {MAX_BYTES} bytes")
                if time.monotonic() > deadline:
                    raise TimeoutError(f"download slower than {self.timeout * 3} s")
                chunks.append(chunk)
            body = b"".join(chunks)
            charset = resp.headers.get_content_charset() or "utf-8"
            return body.decode(charset, errors="replace")

    def get(self, url):
        host, rp = self._robots_for(url)
        if not rp.can_fetch(USER_AGENT, url):
            raise Blocked(url)
        delay = max(self.min_delay, min(MAX_CRAWL_DELAY, float(rp.crawl_delay(USER_AGENT) or 0)))
        wait = self._last_hit.get(host, 0) + delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            try:
                return self._raw_get(url)
            except (TimeoutError, socket.timeout):
                # Slow sites (seen with OCEC from overseas runners): one retry with double the timeout.
                self.timeout, original = self.timeout * 2, self.timeout
                try:
                    return self._raw_get(url)
                finally:
                    self.timeout = original
        finally:
            self._last_hit[host] = time.monotonic()
