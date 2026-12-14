# fcm-mtalk-relay

在不挂 VPN 的情况下，修复国行安卓手机上 FCM 推送收不到的问题。

方案很土，但很稳：**自己的一台境外服务器做 TCP 中继 + 手机 hosts 把 `mtalk.google.com` 指过去**。TLS 仍然是手机 GMS 与 Google 之间的端到端加密，中继只搬运字节，看不到也伪造不了推送内容。

## 问题背景

FCM 推送靠 GMS 与 `mtalk.google.com:5228–5230` 之间的一条长连接。在某些网络环境下（典型场景：中国大陆的 DNS 解析），手机拿到的 mtalk IP 是死路：连接超时，推送静默失效，开 VPN 才正常。

我们实测时的情况：

- 用 8.8.8.8 解析能拿到可用的 mtalk IP（5228 端口通），用国内 DNS（223.5.5.5）拿到的是连不上的节点；
- 但把手机全局 DNS 改成 8.8.8.8 会拖慢日常上网，不可接受；
- ColorOS 国行 ROM 还会在系统层拦截 FCM 广播（那是另一个问题，见下文 fcmfix）。

所以需要一个**只影响 mtalk 这一个域名**的修复，且不改变手机的日常网络行为。

## 方案

```
┌─────────────┐   hosts: mtalk.google.com     ┌──────────────┐
│  手机 (GMS)  │ ──────► 你的服务器 IP ──────► │  fcm-relay   │ ──► mtalk.google.com:5228-5230
└─────────────┘        TCP 5228-5230           └──────────────┘        (服务器用正常 DNS 解析)
```

1. **服务器端**（`relay/`）：一个零依赖的 Python asyncio TCP 中继，监听 5228/5229/5230，逐连接解析 `mtalk.google.com` 并转发。带 systemd unit（DynamicUser 等沙箱加固）和可选的来源 IP 白名单。
2. **手机端**（`magisk-module/`）：一个 Magisk/KernelSU 模块，只做一件事——把 `mtalk.google.com` 和 `alt1`–`alt8-mtalk.google.com` 写进 hosts 指向你的服务器。删掉模块即完全还原。
3. **诊断工具**（`tools/fcm-check.py`）：对比系统 DNS / 阿里 / 腾讯 / 境外 DoH 的解析结果，并对每个 IP 做 TCP + TLS（带 SNI 和证书校验）测试，先确认你的问题到底是不是 DNS 层面的。

为什么不用私有 DNS（AdGuard Home 之类）？那会让手机的**全部** DNS 解析都绕你的服务器，侵入性大、单点故障影响面也大。hosts 方案只动 mtalk 一个域名，其余一切如常——透明、最小影响面。

## 快速开始

### 1. 先诊断（可选但推荐）

关掉 VPN，在与手机相同的网络下跑：

```bash
python3 tools/fcm-check.py
```

如果结论是「只有 DoH 给的 IP 能通」或「国内 DNS 给的 IP 连不上」，这个方案对症。如果网络层全通、只是收不到通知，那问题在 ROM 拦截层（见下文），中继帮不了你。

### 2. 服务器端

需要一台能正常访问 Google 的服务器（境外 VPS 即可，配置要求极低，内存占用约 15 MB）：

```bash
cd relay
sudo ./install.sh                # 或带白名单: sudo ./install.sh 203.0.113.0/24
```

然后在云厂商安全组 / 防火墙放行 **TCP 5228–5230** 入站。建议设置 `FCM_RELAY_ALLOW` 白名单（手机 IP 会变，用运营商网段或 /24 更实际）；不设的话中继对所有人开放——它只能转发到 Google，滥用空间很小，但没必要替陌生人服务。

验证：`journalctl -u fcm-relay -f`，手机连上后能看到 `relay open` 日志。

### 3. 手机端

需要 root（Magisk / KernelSU 均可）：

```bash
cd magisk-module
./build.sh <你的服务器公网IP>
```

把生成的 `fcm-mtalk-relay-hosts.zip` 在 Magisk/KernelSU 里刷入，重启。关掉 VPN，等几分钟让 GMS 重连，然后找个 App 发条推送测试（或看服务器日志里有没有你的连接）。

## ColorOS 用户注意

国行 ColorOS 还会在系统层拦截 FCM 广播和 GMS 联网，光修网络层不够，还需要
[ByteJuno/fcmfix-coloros](https://github.com/ByteJuno/fcmfix-coloros)（LSPosed 模块）
把拦截拆掉。两者配合：fcmfix 管系统层，本项目管网络层。其他 ROM 一般不需要这一步。

## 常见问题

**中继能看到我的推送内容吗？**
不能。GMS 与 Google 之间是 TLS，中继只转发密文字节，连 SNI 之外的内容都看不到（实际上它连 SNI 都不解析）。

**费电吗？流量大吗？**
FCM 长连接本身就是 GMS 的正常行为，中继只是换了条路。推送流量极小，服务器每月几 MB 级别。

**服务器挂了会怎样？**
推送回到「收不到」的状态，不影响手机其他功能。删掉 hosts 模块即恢复原样。systemd unit 带 `Restart=always`。

**为什么 alt1–alt8 也要指？**
GMS 会在主域名和 alt 域名之间切换，漏掉任何一个都可能让它绕回坏 IP。

**没有 root 怎么办？**
可以改用私有 DNS 方案（在服务器上跑 AdGuard Home 之类，只覆写 mtalk 域名，手机填 DoT 地址），但那会接管全部 DNS 解析，取舍见上文。本仓库只提供 hosts 方案。

## 实测记录

OnePlus Ace 6T（ColorOS 国行，KernelSU + LSPosed）+ 香港云服务器：刷入 hosts 模块并装好 fcmfix 后，移动数据、不开 VPN，GMS 经中继连接成功，App 后台时推送正常弹出（含 GitHub App 等其他走 FCM 的应用）。已稳定运行。

## License

MIT
