"""Peers whose forwarded headers the API believes (#294)."""

from pathlib import Path

import pytest

from trameo.core.config import Settings
from trameo.core.network import connected_networks, wide_networks

ROUTES_V4 = """Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
eth0\t00000000\t010015AC\t0003\t0\t0\t0\t00000000\t0\t0\t0
eth0\t000015AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0
"""
ROUTES_V6 = (
    "00000000000000000000000000000000 00 00000000000000000000000000000000 00 "
    "fd000000000000000000000000000001 00000000 00000001 00000000 00000003 eth0\n"
    "fd000000000000000000000000000000 40 00000000000000000000000000000000 00 "
    "00000000000000000000000000000000 00000100 00000001 00000000 00000001 eth0\n"
    "fe800000000000000000000000000000 40 00000000000000000000000000000000 00 "
    "00000000000000000000000000000000 00000100 00000001 00000000 00000001 eth0\n"
    "00000000000000000000000000000001 80 00000000000000000000000000000000 00 "
    "00000000000000000000000000000000 00000000 00000004 00000000 80200001 lo\n"
)


def test_the_compose_network_is_found(tmp_path: Path) -> None:
    v4, v6 = tmp_path / "route", tmp_path / "ipv6_route"
    v4.write_text(ROUTES_V4)
    v6.write_text(ROUTES_V6)
    found = [str(network) for network in connected_networks(str(v4), str(v6))]
    assert found == ["172.21.0.0/16", "fd00::/64"]


# A host on a hosting provider's shared networks: public IPv4 /24 and IPv6 /64 on the link.
PUBLIC_V4 = """Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
eth0\t00000000\t01CA0B5F\t0003\t0\t0\t0\t00000000\t0\t0\t0
eth0\t00CA0B5F\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0
"""
PUBLIC_V6 = (
    "2a0104f8000000000000000000000000 40 00000000000000000000000000000000 00 "
    "00000000000000000000000000000000 00000100 00000001 00000000 00000001 eth0\n"
)


def test_public_networks_on_the_link_are_not_trusted(tmp_path: Path) -> None:
    """#473: a public network on the link is shared with other customers."""
    v4, v6 = tmp_path / "route", tmp_path / "ipv6_route"
    v4.write_text(PUBLIC_V4)
    v6.write_text(PUBLIC_V6)
    assert connected_networks(str(v4), str(v6)) == []


def test_outside_a_container_only_the_loopback_is_trusted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#473: `trameo serve` on a host does not believe its neighbours."""
    v4, v6 = tmp_path / "route", tmp_path / "ipv6_route"
    v4.write_text(ROUTES_V4)
    v6.write_text(ROUTES_V6)
    monkeypatch.setattr("trameo.core.network.ROUTES_V4", str(v4))
    monkeypatch.setattr("trameo.core.network.ROUTES_V6", str(v6))
    monkeypatch.setattr("trameo.core.network.CONTAINER_MARKS", (str(tmp_path / "none"),))
    assert Settings(_env_file=None).trusted_forwarders == "127.0.0.0/8,::1/128"  # type: ignore[call-arg]
    mark = tmp_path / ".dockerenv"
    mark.write_text("")
    monkeypatch.setattr("trameo.core.network.CONTAINER_MARKS", (str(mark),))
    assert Settings(_env_file=None).trusted_forwarders == (  # type: ignore[call-arg]
        "127.0.0.0/8,::1/128,172.21.0.0/16,fd00::/64"
    )


def test_no_routing_table_means_loopback_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = str(tmp_path / "none")
    monkeypatch.setattr("trameo.core.network.ROUTES_V4", missing)
    monkeypatch.setattr("trameo.core.network.ROUTES_V6", missing)
    assert Settings(_env_file=None).trusted_forwarders == "127.0.0.0/8,::1/128"  # type: ignore[call-arg]
    explicit = Settings(_env_file=None, forwarded_allow_ips="10.1.2.3")  # type: ignore[call-arg]
    assert explicit.trusted_forwarders == "10.1.2.3"


def test_wide_ranges_are_reported() -> None:
    assert wide_networks("127.0.0.0/8,::1/128,172.21.0.0/16,fd00::/64,10.1.2.3") == []
    assert wide_networks("*") == ["*"]
    assert wide_networks("10.0.0.0/8, 192.168.0.0/16, fc00::/7") == ["10.0.0.0/8", "fc00::/7"]
