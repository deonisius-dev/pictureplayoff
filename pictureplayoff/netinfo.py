"""Find the addresses other devices on the network can use to reach this computer."""

from __future__ import annotations

import ipaddress
import socket
from functools import lru_cache


def _primary_ipv4() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))  # no packet is sent; picks the default interface
            return sock.getsockname()[0]
    except OSError:
        return None


def lan_addresses() -> list[str]:
    """IPv4 addresses that look reachable from the local network, best first."""
    found: list[str] = []
    primary = _primary_ipv4()
    if primary:
        found.append(primary)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = info[4][0]
            if address not in found:
                found.append(address)
    except OSError:
        pass
    usable = []
    for address in found:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            continue
        usable.append(address)
    usable.sort(key=lambda a: (not ipaddress.ip_address(a).is_private, a != primary))
    return usable


@lru_cache(maxsize=1)
def own_addresses() -> frozenset[str]:
    """Every address of this machine, used to recognize requests from the host computer."""
    addresses = {"127.0.0.1", "::1", "localhost"}
    addresses.update(lan_addresses())
    return frozenset(addresses)


def is_own_address(host: str | None) -> bool:
    if not host:
        return False
    if host.startswith("::ffff:"):
        host = host[7:]
    if host in own_addresses():
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
