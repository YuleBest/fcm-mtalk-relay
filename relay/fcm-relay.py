#!/usr/bin/env python3
"""TCP relay for FCM mtalk: listen on 5228-5230, forward to mtalk.google.com.

Why this exists
---------------
On some networks (notably mainland-China DNS answers for mtalk.google.com)
the IP addresses a phone gets for Google's FCM push endpoint are dead ends:
GMS connects, times out, and push notifications silently stop arriving
unless a VPN is on. The fix used here is deliberately boring:

  phone (hosts entry) -> your relay server -> mtalk.google.com

TLS stays end-to-end between GMS on the phone and Google; the relay only
moves bytes and cannot read or forge push traffic. The upstream name is
resolved per connection so anycast changes are picked up automatically.

Configuration (environment variables)
-------------------------------------
  FCM_RELAY_BIND       listen address        (default 0.0.0.0)
  FCM_RELAY_PORTS      comma-separated ports (default 5228,5229,5230)
  FCM_RELAY_UPSTREAM   upstream hostname     (default mtalk.google.com)
  FCM_RELAY_ALLOW      comma-separated CIDRs allowed to connect
                       (default: allow everyone — set this! An open relay
                       on 5228 is not very abusable since it only forwards
                       to Google, but there is no reason to serve strangers.
                       Note mobile IPs rotate, so a /24 or your carrier's
                       ranges may be more practical than a single /32.)
"""

import asyncio
import ipaddress
import logging
import os

BIND = os.environ.get("FCM_RELAY_BIND", "0.0.0.0")
PORTS = tuple(int(p) for p in os.environ.get("FCM_RELAY_PORTS", "5228,5229,5230").split(","))
UPSTREAM_HOST = os.environ.get("FCM_RELAY_UPSTREAM", "mtalk.google.com")
ALLOW = [
    ipaddress.ip_network(c.strip())
    for c in os.environ.get("FCM_RELAY_ALLOW", "").split(",")
    if c.strip()
]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("fcm-relay")


def allowed(peer) -> bool:
    if not ALLOW:
        return True
    try:
        addr = ipaddress.ip_address(peer[0])
    except (ValueError, TypeError, IndexError):
        return False
    return any(addr in net for net in ALLOW)


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def handle(client_reader, client_writer, port: int) -> None:
    peer = client_writer.get_extra_info("peername")
    if not allowed(peer):
        log.warning("rejected peer=%s port=%s (not in FCM_RELAY_ALLOW)", peer, port)
        client_writer.close()
        return
    try:
        up_reader, up_writer = await asyncio.wait_for(
            asyncio.open_connection(UPSTREAM_HOST, port), timeout=15
        )
    except Exception as exc:
        log.warning("upstream connect failed port=%s peer=%s err=%s", port, peer, exc)
        client_writer.close()
        return
    log.info("relay open port=%s peer=%s", port, peer)
    await asyncio.gather(
        pipe(client_reader, up_writer),
        pipe(up_reader, client_writer),
    )
    log.info("relay close port=%s peer=%s", port, peer)


async def main() -> None:
    servers = []
    for port in PORTS:
        server = await asyncio.start_server(
            lambda r, w, p=port: handle(r, w, p), BIND, port
        )
        servers.append(server)
        log.info("listening on %s:%s -> %s:%s", BIND, port, UPSTREAM_HOST, port)
    if ALLOW:
        log.info("allowlist: %s", ", ".join(str(n) for n in ALLOW))
    else:
        log.warning("FCM_RELAY_ALLOW is empty: relay is open to everyone")
    await asyncio.gather(*(s.serve_forever() for s in servers))


if __name__ == "__main__":
    asyncio.run(main())
