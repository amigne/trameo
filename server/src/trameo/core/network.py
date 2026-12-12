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

import ipaddress
import socket
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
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


def public(address: Address) -> bool:
    """Loopback, private, link-local (cloud metadata), unique-local, shared, reserved and
    multicast addresses are not public."""
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


@dataclass(frozen=True, slots=True)
class AddressPolicy:
    """Which addresses a request may reach. `open` lets everything through (administrator
    URLs)."""

    open: bool = False
    networks: Sequence[Network] = field(default_factory=tuple)
    hosts: Sequence[str] = field(default_factory=tuple)

    @classmethod
    def restricted(cls, allowed: Iterable[str]) -> AddressPolicy:
        networks, hosts = parse_networks(allowed)
        return cls(open=False, networks=tuple(networks), hosts=tuple(hosts))

    def host_allowed(self, host: str) -> bool:
        return self.open or host.lower().rstrip(".") in self.hosts

    def allows(self, address: Address) -> bool:
        if self.open or public(address):
            return True
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        return any(address in network for network in self.networks)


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
        if self._policy.host_allowed(host):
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
        if not addresses or not all(self._policy.allows(a) for a in addresses):
            raise BlockedAddress(host)
        return await self._inner.connect_tcp(
            str(addresses[0]), port, timeout, local_address, socket_options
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


def client_for(
    policy: AddressPolicy, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """An HTTP client for one request to an outside service. `transport` replaces the network in
    tests."""
    if transport is None:
        transport = httpx.AsyncHTTPTransport() if policy.open else GuardedTransport(policy)
    # Proxies of the environment only for administrator URLs: a proxy would connect to an
    # address that was not checked.
    return httpx.AsyncClient(
        transport=transport, timeout=TIMEOUT, follow_redirects=False, trust_env=policy.open
    )


LOOPBACK = ("127.0.0.0/8", "::1/128")
ROUTES_V4 = "/proc/net/route"
ROUTES_V6 = "/proc/net/ipv6_route"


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
                found.append(ipaddress.IPv4Network(f"{destination}/{mask}", strict=False))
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
                if not (network.is_link_local or network.is_multicast or network.is_loopback):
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
