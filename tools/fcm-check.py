#!/usr/bin/env python3
"""FCM 连通性一键诊断（只用标准库，Debian / Termux 均可跑）。

用法（关 VPN、关代理，和手机用同一网络时跑）:
    python3 fcm-check.py

它对比系统 DNS / 阿里 DNS / 腾讯 DNS / 境外 DoH 对 mtalk.google.com
的解析结果，再对拿到的 IP 测 TCP 5228/5229/5230/443 和 5228 的
TLS 握手（带 SNI + 证书校验）。把完整输出贴回聊天即可。
"""
import json
import os
import socket
import ssl
import struct
import time
import urllib.request

HOST = "mtalk.google.com"
PORTS = (5228, 5229, 5230, 443)
TIMEOUT = 4.0


def dns_query(server, host):
    """向指定 DNS 服务器发一个 A 记录查询，返回 IP 列表。"""
    txid = os.urandom(2)
    qname = b"".join(bytes([len(p)]) + p.encode() for p in host.split(".")) + b"\x00"
    packet = txid + b"\x01\x00" + struct.pack(">HHHH", 1, 0, 0, 0) + qname + struct.pack(">HH", 1, 1)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(TIMEOUT)
    try:
        sock.sendto(packet, (server, 53))
        data, _ = sock.recvfrom(4096)
    finally:
        sock.close()
    if data[:2] != txid:
        raise ValueError("txid mismatch")
    return parse_dns_answers(data)


def skip_name(data, pos):
    while True:
        length = data[pos]
        if length >= 0xC0:
            return pos + 2
        pos += length + 1
        if length == 0:
            return pos


def parse_dns_answers(data):
    qd, an = struct.unpack(">HH", data[4:8])
    pos = 12
    for _ in range(qd):
        pos = skip_name(data, pos) + 4
    ips = []
    for _ in range(an):
        pos = skip_name(data, pos)
        rtype, _cls, _ttl, rdlen = struct.unpack(">HHIH", data[pos:pos + 10])
        pos += 10
        rdata = data[pos:pos + rdlen]
        pos += rdlen
        if rtype == 1 and rdlen == 4:
            ips.append(socket.inet_ntoa(rdata))
    return ips


def doh(url):
    """境外 DoH（JSON 格式），强制直连不走环境代理。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"Accept": "application/dns-json"})
    with opener.open(req, timeout=TIMEOUT) as resp:
        payload = json.load(resp)
    return [a["data"] for a in payload.get("Answer", []) if a.get("type") == 1]


def tcp_test(ip, port):
    start = time.monotonic()
    try:
        with socket.create_connection((ip, port), timeout=TIMEOUT):
            return f"OPEN ({(time.monotonic() - start) * 1000:.0f}ms)"
    except Exception as exc:  # noqa: BLE001 - 诊断脚本，什么错误都报
        return f"{type(exc).__name__}: {exc}"


def tls_test(ip):
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((ip, 5228), timeout=TIMEOUT) as raw:
            with ctx.wrap_socket(raw, server_hostname=HOST) as tls:
                cert = tls.getpeercert()
                subject = dict(x[0] for x in cert.get("subject", ()))
                return f"OK, cert CN={subject.get('commonName', '?')}, {tls.version()}"
    except Exception as exc:  # noqa: BLE001
        return f"{type(exc).__name__}: {exc}"


def main():
    proxies = {
        k: v
        for k, v in os.environ.items()
        if k.lower() in ("http_proxy", "https_proxy", "all_proxy") and v
    }
    if proxies:
        print(f"⚠️ 检测到代理环境变量 {sorted(proxies)}，结果可能不代表直连；建议 unset 后重跑\n")

    sources = {}
    try:
        infos = socket.getaddrinfo(HOST, 5228, socket.AF_INET, socket.SOCK_STREAM)
        sources["系统DNS"] = sorted({i[4][0] for i in infos})
    except Exception as exc:  # noqa: BLE001
        sources["系统DNS"] = []
        print(f"系统DNS 解析失败: {exc}")
    for label, server in (("阿里223.5.5.5", "223.5.5.5"), ("腾讯119.29.29.29", "119.29.29.29")):
        try:
            sources[label] = dns_query(server, HOST)
        except Exception as exc:  # noqa: BLE001
            sources[label] = []
            print(f"{label} 查询失败: {exc}")
    for label, url in (
        ("GoogleDoH", f"https://dns.google/resolve?name={HOST}&type=A"),
        ("CloudflareDoH", f"https://cloudflare-dns.com/dns-query?name={HOST}&type=A"),
    ):
        try:
            sources[label] = doh(url)
        except Exception as exc:  # noqa: BLE001
            sources[label] = []
            print(f"{label} 查询失败: {exc}")

    print(f"== {HOST} 解析结果 ==")
    for label, ips in sources.items():
        print(f"{label}: {', '.join(ips) if ips else '(无)'}")

    # 每个来源最多测 2 个 IP，去重但保留来源标注
    targets = {}
    for label, ips in sources.items():
        for ip in ips[:2]:
            targets.setdefault(ip, []).append(label)

    print("\n== TCP / TLS 测试 ==")
    for ip, labels in targets.items():
        print(f"\n{ip}  [{'+'.join(labels)}]")
        for port in PORTS:
            print(f"  TCP {port}: {tcp_test(ip, port)}")
        print(f"  TLS 5228 (SNI={HOST}): {tls_test(ip)}")

    print(
        "\n判读: 系统/阿里 IP 的 TLS 能过=解析没被污染；只有 DoH 的 IP 能通=DNS 问题；"
        "两边 TCP 都不通=连接层被掐（分流/中继）；两边都通=网络层没问题，"
        "问题在 ColorOS/GMS 拦截（fcmfix 对症）。注意不同来源 IP 不一致本身"
        "不算污染，Google anycast 本来就会给不同地址，TLS 校验才是硬证据。"
    )


if __name__ == "__main__":
    main()
