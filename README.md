# Mihomo Web

A macOS service and browser dashboard for running [Mihomo](https://github.com/MetaCubeX/mihomo) without a desktop proxy client. Includes a privileged process supervisor, a user-level FastAPI server and a build-free JavaScript UI. The upstream proxy engine is installed separately.

面向需要远程管理的 Mac。系统服务负责代理内核与 TUN，用户登录后启动 Web 服务，关闭浏览器不影响代理。界面参考 FlClash。仅面向可信单用户环境，没有用户账号、角色隔离或公网访问防护。

## 从源码安装

准备 macOS、Command Line Tools（含 /usr/bin/python3）、[uv](https://docs.astral.sh/uv/) 和可信的 Mihomo 可执行文件。先检查源码和二进制来源，避免同时运行其他代理或 VPN。首次启用 TUN 前确保有本地恢复手段。

```sh
command -v mihomo
sudo /usr/bin/python3 -I install-daemon.py --binary "$(command -v mihomo)"
bash install.sh
```

打开 <http://127.0.0.1:9787>，在配置页导入可信的 Clash/Mihomo YAML 或订阅，选择配置后在仪表盘启动内核。全新安装默认停机。混合代理端口 7891，控制接口仅监听回环 19090。系统代理、TUN 和局域网共享分别控制。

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
.venv/bin/python -m unittest -v test_mihomo
```

测试使用临时状态和模拟接口。PATH 中有 mihomo 时也会启动独立的非 TUN 内核。测试不覆盖真实系统路由变更、重启恢复或浏览器端渲染。
