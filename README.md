# Mihomo Web

[![Cross-platform tests](https://github.com/AaronChou313/mihomo-web/actions/workflows/test.yml/badge.svg)](https://github.com/AaronChou313/mihomo-web/actions/workflows/test.yml) · [Apache-2.0](LICENSE)

Run a local Mihomo instance or connect to an existing controller from a browser. Python 3.11+ on macOS, Windows and Linux. No Electron or frontend build required. Install [Mihomo](https://github.com/MetaCubeX/mihomo) separately.

## 快速开始

在已安装 Python 和 Git 的终端执行。建议使用独立环境，或用 pipx install 替代下面的 pip install。

```sh
python -m pip install git+https://github.com/AaronChou313/mihomo-web.git
mihomo-web
```

打开 <http://127.0.0.1:9787>。仅安装了内核时，确保 mihomo 或 mihomo.exe 在 PATH 中，或运行 `mihomo-web --binary "内核完整路径"`。在「配置」添加可信订阅或 YAML，选择配置后在仪表盘启动。应用程序可使用 127.0.0.1:7890 作为 HTTP 或 SOCKS 代理。不要与已有客户端争用端口。

| 场景 | 启动方式 | 权限和数据 |
|---|---|---|
| 独立托管 | `mihomo-web` | 普通用户运行，管理独立进程、订阅、刷新、校验和配置切换。关闭 Web 服务时停止子进程，保留上次启用状态 |
| 已有内核 | `mihomo-web --attach 9090 --secret-file "密钥文件路径"` | 使用已有 external-controller 的回环端口。文件仅放密钥原文。无密钥时省略该参数。读取代理提供方、连接和规则，允许测速、切换策略和断开连接。保留原服务的配置和生命周期管理权 |
| Mac 系统 TUN | 见下方独立安装步骤 | 专用特权守护程序，不与上面两种方式同时占用同一端口 |

通用模式只监听回环，不修改系统代理、TUN 或防火墙。已有内核无法通过标准控制接口还原原始订阅链接，外部模式仅展示内核报告的提供方。控制器应绑定 127.0.0.1 并设置密钥。远程访问推荐使用 SSH 本地端口转发。请勿将控制台直接公开。

默认配置目录为 `~/.config/mihomo-web/portable`。用 `--state` 指定独立目录，`--port` 修改网页端口，托管模式可用 `--mixed-port`、`--controller-port` 修改默认 7890、19090。每个实例使用单独目录和端口。不要分享状态目录。运行 `mihomo-web --help` 查看参数。

## 登录后后台运行

确认前台运行正常后，先用 Ctrl+C 退出，再将同一组启动参数附在 `mihomo-web --install-login` 后。使用 `mihomo-web --remove-login` 取消。保留 Python 环境、内核和密钥文件的安装路径。不要使用管理员账号运行通用模式。

- macOS 使用用户 LaunchAgent，Linux 使用 systemd 用户服务，注册后立即启动。Linux 可用 `journalctl --user -u mihomo-web` 查看日志。
- Windows 在当前用户启动文件夹创建快捷方式，使用 pythonw.exe，下次登录生效。删除快捷方式不会终止当前进程。
- 这些是登录启动项，未登录的服务器需自行配置用户服务的持久化。Mac 系统 TUN 安装请使用下节的专用方案。

## macOS 专用系统服务

面向需要远程管理的 Mac。系统服务负责代理内核与 TUN，用户登录后启动 Web 服务，关闭浏览器不影响代理。界面参考 FlClash。仅面向可信单用户环境，没有用户账号、角色隔离或公网访问防护。

### 从源码安装

准备 macOS、Command Line Tools（含 /usr/bin/python3）、[uv](https://docs.astral.sh/uv/) 和可信的 Mihomo 可执行文件。先检查源码和二进制来源，避免同时运行其他代理或 VPN。首次启用 TUN 前确保有本地恢复手段。

```sh
command -v mihomo
sudo /usr/bin/python3 -I install-daemon.py --binary "$(command -v mihomo)"
bash install.sh
```

打开 <http://127.0.0.1:9787>，在配置页导入可信的 Clash/Mihomo YAML 或订阅，选择配置后在仪表盘启动内核。全新安装默认停机。此模式混合代理端口 7891，控制接口仅监听回环 19090。系统代理、TUN 和局域网共享分别控制。

- 系统服务默认名为 `local.mihomo-web.daemon`，将程序和内核复制到 `/Library/Application Support/MihomoWeb`。升级时重新执行安装命令，可省略 `--binary` 保留内核。每次都要带上原有定制参数。用 `--exclude` 指定额外绕过 TUN 的 CIDR，用 `--lan` 明确允许共享的网段，多个值用逗号分隔。远程管理地址应先加入绕过列表。
- 用户服务默认名为 `local.mihomo-web`，直接使用检出目录及其 .venv。更新 Python 或依赖后重新运行 `bash install.sh`。配置库默认在 `~/.config/mihomo-web`，可通过 `MIHOMO_WEB_STATE` 更改。订阅、导出文件、日志和系统服务目录可能含有敏感数据，请勿分享。
- Web 默认只监听回环。如需可信反向代理，在执行 install.sh 时设置 `MIHOMO_WEB_HOSTS`（保留 127.0.0.1，逗号分隔）、`MIHOMO_WEB_GATEWAY`（实际连接来源 IP）和 `MIHOMO_WEB_HOST`（精确 Host）。`MIHOMO_WEB_PORT` 设置端口，`MIHOMO_WEB_LAN_HOST` 设置展示地址，`MIHOMO_WEB_PRIVATE_DOMAINS` 指定订阅直连域名后缀。请在上游限制访问。能够访问的人可导出凭据、操作网络及关闭连接。
- 测速会请求 Google 204，外网信息和连通性探测涉及 ipinfo.io、Google、GitHub、OpenAI 和 Gemini。延迟不表示吞吐量或账号可用性。

## 代码导读

| 关注点 | 实现 |
|---|---|
| 特权边界 | [daemon.py](daemon.py) 负责校验配置、启动及停止上游进程、管理 TUN 和控制接口。[broker.py](broker.py) 经权限 0600 的 Unix socket 访问限定接口 |
| 部署 | [install-daemon.py](install-daemon.py) 管理系统 LaunchDaemon，[install.sh](install.sh) 管理用户 LaunchAgent |
| Web API | [server.py](server.py) 校验来源和写请求头，并处理策略、测速、连接与日志 |
| 配置管理 | [profiles.py](profiles.py) 维护本地配置库、下载与刷新订阅。[system_proxy.py](system_proxy.py) 保存和恢复系统代理 |
| 可观测性 | [telemetry.py](telemetry.py) 采集流量、出口与连通性。[static](static/) 实现仪表盘、请求和配置等页面 |
| 节点交互 | [view-proxies.js](static/view-proxies.js) 支持单节点、本组、全部测速，按实际节点去重，逐卡显示等待动画和结果 |

比较其他项目时可分别检查内核生命周期、特权边界、断开桌面后的行为、订阅更新失败处理、接口权限和测速交互。协议、转发和规则匹配由上游 Mihomo 实现。此仓库不含上游二进制、订阅或部署实例。

## 测试

```sh
uv venv --python '>=3.11' .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m unittest -v test_mihomo test_portable
```

测试使用临时状态和模拟接口。PATH 中有 mihomo 时也会启动独立的非 TUN 内核。测试不覆盖真实系统路由变更、重启恢复或浏览器端渲染。


## 许可

本项目使用 [Apache License 2.0](LICENSE)。上游 Mihomo 由用户另行安装，遵循其自身许可证。测试流程只在临时目录下载并验证上游内核，发布包不包含该二进制。
