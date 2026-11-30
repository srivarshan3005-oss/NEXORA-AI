"""Strict outbound URL policy with DNS resolution suitable for pinned retrieval."""
from __future__ import annotations
import ipaddress
import re
import socket
import concurrent.futures
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

_DNS_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="nexora-dns")

class UnsafeURL(ValueError):
    """A URL cannot safely be fetched from the public internet."""

@dataclass(frozen=True)
class ResolvedTarget:
    url: str
    scheme: str
    host: str
    port: int
    path: str
    addresses: tuple[str, ...]


def _public_ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    try:
        ip = ipaddress.ip_address(value.split('%', 1)[0])
    except ValueError as exc:
        raise UnsafeURL('invalid IP address in DNS response') from exc
    # Explicit mapped-v4 handling avoids treating ::ffff:127.0.0.1 as public.
    # Do not rely on is_global alone: Python versions can classify multicast
    # ranges as global, so reject special-use flags independently.
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if (not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_multicast or ip.is_reserved or ip.is_unspecified):
        raise UnsafeURL('private, loopback, link-local, reserved or non-public address blocked')
    return ip


def resolve_public_target(url: str, resolver=socket.getaddrinfo) -> ResolvedTarget:
    if not isinstance(url, str) or not url or len(url) > 4096 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        raise UnsafeURL('malformed URL')
    try:
        p = urlsplit(url)
        if p.scheme.lower() not in ('http', 'https') or not p.hostname:
            raise UnsafeURL('only absolute HTTP(S) URLs are allowed')
        if p.username is not None or p.password is not None:
            raise UnsafeURL('credentials in URLs are not allowed')
        if p.fragment:
            # Fragments are not sent to the server; strip them from canonical URL.
            url = urlunsplit((p.scheme, p.netloc, p.path, p.query, ''))
            p = urlsplit(url)
        expected_port = 443 if p.scheme.lower() == 'https' else 80
        if p.port not in (None, expected_port):
            raise UnsafeURL('only the default HTTP/HTTPS ports are allowed')
        host = p.hostname.rstrip('.').lower()
        if not host or '%' in host or any(ch.isspace() for ch in host) or host in {'localhost', 'localhost.localdomain'} or host.endswith(('.localhost', '.local', '.internal', '.test', '.invalid')):
            raise UnsafeURL('local or malformed hostname is not allowed')
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            literal = None
        if literal is None:
            try:host=host.encode('idna').decode('ascii')
            except UnicodeError as exc:raise UnsafeURL('malformed international hostname') from exc
            if len(host)>253 or not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*', host):
                raise UnsafeURL('malformed hostname')
        if literal is not None:
            ips = [_public_ip(str(literal))]
        else:
            try:
                ascii_host = host
                if resolver is socket.getaddrinfo:
                    future = _DNS_POOL.submit(resolver, ascii_host, p.port or expected_port, type=socket.SOCK_STREAM)
                    answers = future.result(timeout=4)
                else:
                    answers = resolver(ascii_host, p.port or expected_port, type=socket.SOCK_STREAM)
            except (OSError, UnicodeError, concurrent.futures.TimeoutError) as exc:
                raise UnsafeURL('hostname could not be resolved within the DNS timeout') from exc
            raw = []
            for answer in answers:
                raw.append(_public_ip(answer[4][0]))
            ips = list(dict.fromkeys(raw))
        if not ips:
            raise UnsafeURL('hostname has no address')
        port = p.port or (443 if p.scheme.lower() == 'https' else 80)
        path = p.path or '/'
        if p.query:
            path += '?' + p.query
        return ResolvedTarget(url=url, scheme=p.scheme.lower(), host=host, port=port, path=path, addresses=tuple(str(x) for x in ips))
    except UnsafeURL:
        raise
    except (ValueError, TypeError) as exc:
        raise UnsafeURL('invalid URL') from exc


def validate_url(url: str) -> str:
    """Compatibility validation API; network callers should use pinned target."""
    return resolve_public_target(url).url
