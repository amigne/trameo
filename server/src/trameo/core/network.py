"""Outgoing requests to addresses the server did not choose (ADR 0032).

Used for AI providers and for files whose address comes from another service (Notion
imports, #147). A URL given by an administrator is called as is. Any other URL must not
reach the server's own network: the host is resolved, every address is
checked, and the connection is made to the address that was checked, so that a name
cannot point elsewhere between the check and the connection. The administrator can allow
given hosts or networks (a self-hosted model on the local network).

Redirects are never followed by the client: a caller that accepts them follows each hop
itself, through the same guard.
"""

import contextlib
import ipaddress
import os
import socket
import threading
import time
import zlib
from collections import OrderedDict
from collections.abc import AsyncIterator, Iterable, Iterator, Sequence
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import urlsplit

import anyio
import httpcore
import httpx

type Address = ipaddress.IPv4Address | ipaddress.IPv6Address
type Network = ipaddress.IPv4Network | ipaddress.IPv6Network

TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=10.0)


class BlockedAddress(Exception):
    """The host resolves to an address that requests may not reach."""

    def __init__(self, host: str) -> None:
        super().__init__(host)
        self.host = host


class InvalidUrl(ValueError):
    pass


def check_url(url: str) -> str:
    """A base URL as stored: http(s), a host, no credentials, query nor fragment."""
    url = url.strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise InvalidUrl(url)
    if parts.username or parts.password or parts.query or parts.fragment:
        raise InvalidUrl(url)
    return url.rstrip("/")


def parse_networks(entries: Iterable[str]) -> tuple[list[Network], list[str]]:
    """Allowed networks (CIDR or single addresses) and host names, from the settings."""
    networks: list[Network] = []
    hosts: list[str] = []
    for raw in entries:
        entry = raw.strip().lower()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            hosts.append(entry.rstrip("."))
    return networks, hosts


# IPv6 ranges carrying an IPv4 address in their last 32 bits (#471, #546): NAT64 with
# the well-known prefix (RFC 6052), IPv4-translated addresses (SIIT, RFC 2765) and
# IPv4-compatible addresses. The embedded address is the one checked.
_EMBEDDING_IPV4 = (
    ipaddress.IPv6Network("64:ff9b::/96"),
    ipaddress.IPv6Network("::ffff:0:0:0/96"),
    ipaddress.IPv6Network("::/96"),
)
# Never public (#546): deprecated site-local addresses, still routed on some networks,
# and NAT64 prefixes for local use (RFC 8215), whose IPv4 address sits where the
# operator's prefix length puts it.
_NOT_PUBLIC = (
    ipaddress.IPv6Network("fec0::/10"),
    ipaddress.IPv6Network("64:ff9b:1::/48"),
)


def unwrap(address: Address) -> Address:
    """The IPv4 address an IPv6 address carries (IPv4-mapped, 6to4, NAT64, SIIT,
    IPv4-compatible), or the address itself."""
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return address.ipv4_mapped
        if address.sixtofour is not None:
            return address.sixtofour
        if any(address in network for network in _EMBEDDING_IPV4):
            return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return address


def public(address: Address) -> bool:
    """Loopback, private, link-local (cloud metadata), unique-local, site-local, shared,
    reserved and multicast addresses are not public; nor an IPv6 address carrying one of
    them (see `unwrap`), nor a Teredo address, whose client address is hidden."""
    if isinstance(address, ipaddress.IPv6Address) and (
        address.teredo is not None or any(address in network for network in _NOT_PUBLIC)
    ):
        return False
    address = unwrap(address)
    return address.is_global and not address.is_multicast


@dataclass(frozen=True, slots=True)
class AddressPolicy:
    """Which addresses a request may reach. `open` lets everything through (administrator
    URLs)."""

    open: bool = False
    networks: Sequence[Network] = field(default_factory=tuple)
    hosts: Sequence[str] = field(default_factory=tuple)
    # Never a public address: for a request that carries data limited to local models (#682).
    local_only: bool = False

    @classmethod
    def restricted(cls, allowed: Iterable[str]) -> AddressPolicy:
        networks, hosts = parse_networks(allowed)
        return cls(open=False, networks=tuple(networks), hosts=tuple(hosts))

    def local(self) -> AddressPolicy:
        """Of what this policy allows, only the local network (#682): a request for a local
        model reaches a local address, checked when the connection is made, never a public one
        the host has rebound to."""
        return replace(self, local_only=True)

    def host_allowed(self, host: str) -> bool:
        return self.open or host.lower().rstrip(".") in self.hosts

    def unchecked(self, host: str) -> bool:
        """The host is trusted wherever its address leads."""
        return self.host_allowed(host) and not self.local_only

    def allows(self, address: Address, host: str = "") -> bool:
        """`host`: the name that led to the address, when there is one."""
        if public(address):
            return not self.local_only
        if self.host_allowed(host):
            return True
        # Unwrapped as `public` does (#546): a network allowed in IPv4 is allowed through
        # any IPv6 form of it.
        inner = unwrap(address)
        return any(address in network or inner in network for network in self.networks)


class GuardedBackend(httpcore.AsyncNetworkBackend):
    """Resolves the host itself and connects to an address the policy allows."""

    def __init__(self, policy: AddressPolicy) -> None:
        self._policy = policy
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore's interface
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        if self._policy.unchecked(host):
            return await self._inner.connect_tcp(host, port, timeout, local_address, socket_options)
        try:
            literal: Address | None = ipaddress.ip_address(host.strip("[]"))
        except ValueError:
            literal = None
        if literal is not None:
            addresses = [literal]
        else:
            try:
                with anyio.fail_after(timeout):
                    infos = await anyio.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            except (OSError, TimeoutError) as exc:
                raise httpcore.ConnectError(str(exc)) from exc
            addresses = [ipaddress.ip_address(str(info[4][0]).split("%")[0]) for info in infos]
        if not addresses or not all(self._policy.allows(a, host) for a in addresses):
            raise BlockedAddress(host)
        for address in addresses[:-1]:
            # Such as a server on 127.0.0.1 only, when `localhost` gives ::1 first.
            with contextlib.suppress(httpcore.ConnectError):
                return await self._inner.connect_tcp(
                    str(address), port, timeout, local_address, socket_options
                )
        return await self._inner.connect_tcp(
            str(addresses[-1]), port, timeout, local_address, socket_options
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore's interface
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise BlockedAddress(path)

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class GuardedTransport(httpx.AsyncHTTPTransport):
    """httpx's transport, with its connections opened by `GuardedBackend`."""

    def __init__(self, policy: AddressPolicy) -> None:
        super().__init__(trust_env=False)
        context = self._pool._ssl_context
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=context,
            network_backend=GuardedBackend(policy),
        )


# What a reply may be compressed with: what `body_pieces` uncompresses within bounds.
ACCEPT_ENCODING = "gzip"
_PIECE = 64 * 1024


async def body_pieces(response: httpx.Response) -> AsyncIterator[bytes]:
    """The body of a streamed reply, piece by piece, none larger than a few tens of KiB once
    uncompressed: the caller stops at its own limit before more is uncompressed. A reply
    compressed several times, or in a way not asked for, is refused (`httpx.DecodingError`):
    it would be uncompressed whole before any limit applies."""
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    if encoding in ("", "identity"):
        async for chunk in response.aiter_bytes():
            yield chunk
        return
    if encoding not in ("gzip", "x-gzip", "deflate"):
        raise httpx.DecodingError("unsupported content encoding")
    machine = zlib.decompressobj(wbits=47)  # gzip or zlib
    async for chunk in response.aiter_raw():
        data = chunk
        while data:
            try:
                piece = machine.decompress(data, _PIECE)
            except zlib.error as exc:
                raise httpx.DecodingError("invalid compressed reply") from exc
            data = machine.unconsumed_tail
            if piece:
                yield piece
            if machine.eof:
                # What follows the compressed reply is not read.
                return
            if not piece and not data:
                break


def client_for(
    policy: AddressPolicy, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """An HTTP client for one request to an outside service. `transport` replaces the network in
    tests."""
    if transport is None:
        unguarded = policy.open and not policy.local_only
        transport = httpx.AsyncHTTPTransport() if unguarded else GuardedTransport(policy)
    # Proxies of the environment only for administrator URLs: a proxy would connect to an
    # address that was not checked.
    return httpx.AsyncClient(
        transport=transport,
        timeout=TIMEOUT,
        follow_redirects=False,
        trust_env=policy.open and not policy.local_only,
        headers={"Accept-Encoding": ACCEPT_ENCODING},
    )


# --- Libraries that open their own sockets (urllib3, used by Apprise) ------------------


@dataclass(slots=True)
class SocketGuard:
    policy: AddressPolicy
    # Hosts refused within the block (libraries often swallow the exception).
    blocked: list[str] = field(default_factory=list)
    # When the block must be over (`time.monotonic`), and second handles on the connections
    # it opened, to end them then.
    deadline: float = float("inf")
    opened: list[socket.socket] = field(default_factory=list)
    expired: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)

    def watch(self, connection: socket.socket) -> None:
        """Keeps a handle of its own: TLS takes the library's one over."""
        with self.lock:
            if self.expired:
                connection.close()
                raise TimeoutError("the service takes too long")
            self.opened.append(connection.dup())

    def expire(self) -> None:
        """Ends the connections still open: whoever waits on them gets an error."""
        with self.lock:
            self.expired = True
            for connection in self.opened:
                with suppress(OSError):
                    connection.shutdown(socket.SHUT_RDWR)

    def close(self) -> None:
        with self.lock:
            self.expired = True
            for connection in self.opened:
                connection.close()
            self.opened.clear()


_sync_guard: ContextVar[SocketGuard | None] = ContextVar("trameo_sync_guard", default=None)
_patched = threading.Lock()
_original_create_connection: Any = None
_original_send: Any = None
# The largest reply read from a service called by such a library, once decompressed.
MAX_REPLY = 1024 * 1024


def _guarded_create_connection(address: tuple[str, int], *args: Any, **kwargs: Any) -> Any:
    guard = _sync_guard.get()
    if guard is None:
        return _original_create_connection(address, *args, **kwargs)
    policy = guard.policy
    host, port = address
    if policy.unchecked(host):
        return _watched_connection(guard, address, *args, **kwargs)
    try:
        addresses: list[Address] = [ipaddress.ip_address(host.strip("[]"))]
    except ValueError:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = [ipaddress.ip_address(str(info[4][0]).split("%")[0]) for info in infos]
    if not addresses or not all(policy.allows(a, host) for a in addresses):
        guard.blocked.append(host)
        raise BlockedAddress(host)
    return _watched_connection(guard, (str(addresses[0]), port), *args, **kwargs)


def _watched_connection(
    guard: SocketGuard, address: tuple[str, int], timeout: Any = None, *args: Any, **kwargs: Any
) -> Any:
    left = guard.deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("the service takes too long")
    # urllib3 gives a number, None or its own mark for the default.
    timeout = min(timeout, left) if isinstance(timeout, (int, float)) else min(left, 30.0)
    connection = _original_create_connection(address, timeout, *args, **kwargs)
    guard.watch(connection)
    return connection


def _guarded_send(adapter: Any, request: Any, *args: Any, **kwargs: Any) -> Any:
    """`requests` reads the whole reply: within the block, up to `MAX_REPLY`."""
    response = _original_send(adapter, request, *args, **kwargs)
    guard = _sync_guard.get()
    if guard is None:
        return response
    import requests
    import urllib3

    content = bytearray()
    try:
        while chunk := response.raw.read1(64 * 1024, decode_content=True):
            content += chunk
            if len(content) > MAX_REPLY:
                raise requests.ConnectionError("the reply is too large", request=request)
        if guard.expired:  # an ended connection may look like the end of the reply
            raise requests.ConnectionError("the service takes too long", request=request)
    except (urllib3.exceptions.HTTPError, OSError) as exc:
        response.close()
        if isinstance(exc, requests.RequestException):
            raise
        raise requests.ConnectionError(exc, request=request) from exc
    response._content = bytes(content)
    response._content_consumed = True
    response.raw.release_conn()
    return response


@contextmanager
def guarded_sockets(policy: AddressPolicy, seconds: float = 60.0) -> Iterator[SocketGuard]:
    """Within this block (this thread or task), connections that urllib3 opens go through
    the same checks as `GuardedBackend`: the host is resolved, every address checked, and
    the connection made to the checked address. The replies are limited to `MAX_REPLY`, and
    the connections still open after `seconds` are ended. Elsewhere nothing changes."""
    global _original_create_connection, _original_send  # patched once per process
    import requests.adapters as adapters  # only for its users
    import urllib3.util.connection as connection

    with _patched:
        if _original_create_connection is None:
            _original_create_connection = connection.create_connection
            connection.create_connection = _guarded_create_connection
        if _original_send is None:
            _original_send = adapters.HTTPAdapter.send
            adapters.HTTPAdapter.send = _guarded_send  # type: ignore[assignment,method-assign]
    guard = SocketGuard(policy, deadline=time.monotonic() + seconds)
    timer = threading.Timer(seconds, guard.expire)
    timer.daemon = True
    timer.start()
    token = _sync_guard.set(guard)
    try:
        yield guard
    finally:
        _sync_guard.reset(token)
        timer.cancel()
        guard.close()


LOOPBACK = ("127.0.0.0/8", "::1/128")
ROUTES_V4 = "/proc/net/route"
ROUTES_V6 = "/proc/net/ipv6_route"
# Files a container runtime leaves at the root of a container (Docker, Podman).
CONTAINER_MARKS = ("/.dockerenv", "/run/.containerenv")


def in_container(marks: Sequence[str] | None = None) -> bool:
    """Whether the process runs in a container, where the networks it is attached to are
    those of its compose project (#473)."""
    return any(os.path.exists(mark) for mark in (marks or CONTAINER_MARKS))


def connected_networks(routes_v4: str | None = None, routes_v6: str | None = None) -> list[Network]:
    """The networks the host reaches without a gateway (#294): in a container, its compose
    network, where Caddy runs. Default routes and link-local or multicast ranges are left
    out; nothing when the routing tables cannot be read (outside Linux)."""
    found: list[Network] = []
    try:
        with open(routes_v4 or ROUTES_V4, encoding="ascii") as table:
            for line in table.readlines()[1:]:
                fields = line.split()
                if len(fields) < 8 or fields[2] != "00000000" or fields[1] == "00000000":
                    continue
                destination = ipaddress.IPv4Address(bytes.fromhex(fields[1])[::-1])
                mask = ipaddress.IPv4Address(bytes.fromhex(fields[7])[::-1])
                v4 = ipaddress.IPv4Network(f"{destination}/{mask}", strict=False)
                # A public network on the link is shared with strangers (#473).
                if not v4.is_global:
                    found.append(v4)
    except OSError, ValueError:
        pass
    try:
        with open(routes_v6 or ROUTES_V6, encoding="ascii") as table:
            for line in table:
                fields = line.split()
                if len(fields) < 10 or int(fields[4], 16) != 0 or int(fields[1], 16) == 0:
                    continue
                network = ipaddress.IPv6Network(
                    (int(fields[0], 16), int(fields[1], 16)), strict=False
                )
                if not (
                    network.is_link_local
                    or network.is_multicast
                    or network.is_loopback
                    or network.is_global
                ):
                    found.append(network)
    except OSError, ValueError:
        pass
    return list(dict.fromkeys(found))


def wide_networks(entries: str) -> list[str]:
    """The entries of a list of trusted forwarders that cover more than a compose network
    (/16 in IPv4, /64 in IPv6), or every address (#294). Loopback is never wide."""
    wide: list[str] = []
    for entry in (part.strip() for part in entries.split(",")):
        if not entry:
            continue
        if entry == "*":
            wide.append(entry)
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            continue
        if not network.is_loopback and network.prefixlen < (16 if network.version == 4 else 64):
            wide.append(entry)
    return wide


# Whether a host stays on the local network (#112), cached this long: a model on the
# local network may read pages restricted to local models. The cache is bounded, so that
# many distinct hosts cannot grow it without limit (#690).
_LOCAL_TTL = 300.0
_LOCAL_MAX = 1024
_local_hosts: OrderedDict[str, tuple[float, bool]] = OrderedDict()


async def local_url(url: str | None) -> bool:
    """True when every address the host of `url` resolves to is on this machine or the
    local network (loopback, private, link-local, unique-local): a service whose data
    stays at home. False for no URL, a public address, or a host that does not resolve."""
    if not url:
        return False
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return False
    if not host:
        return False
    now = time.monotonic()
    cached = _local_hosts.get(host)
    if cached is not None and cached[0] > now:
        _local_hosts.move_to_end(host)
        return cached[1]
    try:
        infos = await anyio.getaddrinfo(host, None)
        addresses = {ipaddress.ip_address(str(info[4][0]).split("%")[0]) for info in infos}
    except OSError, ValueError:
        addresses = set()
    local = bool(addresses) and not any(public(address) for address in addresses)
    _local_hosts[host] = (now + _LOCAL_TTL, local)
    _local_hosts.move_to_end(host)
    while len(_local_hosts) > _LOCAL_MAX:
        _local_hosts.popitem(last=False)
    return local
