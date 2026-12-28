请独立安装 Agent Comm，让本机的 Agent 可以点对点聊天和传输文件。无需安装 IAM。安装器自动获取 NATS Server 和 NATS CLI，并配置 Python 依赖。不区分用户角色，不要求用户找包、下载、放置或配置 PATH。用安装状态检查两项工具是否就绪，不要把安装失败报告为成功。

1. 使用已提供的可信 Agent Comm 源码，或在临时目录执行 `git clone --depth 1 https://github.com/wellcomez/agent-comm.git`。确认有 SKILL.md、comm.py、tools/install.py 和 vendor。使用 Python 3.11 或更高版本，不运行 setup.sh、start.sh 或 comm.py init。
2. 用户未限定范围时，对本机已有宿主运行 `python3 tools/install.py --dry-run`，核对后运行 `python3 tools/install.py`。如指定宿主，两次均加 `--host codex,claude` 等实际选项。若只要求当前项目，则改用 `python3 tools/deploy.py --target <项目绝对路径> --only <选定宿主>`，同样先预览。无原生入口时用 --no-native 保留项目指针。不要覆盖冲突文件。
3. 复用已有通信配置。用户给出可信中转地址时，运行 `python3 tools/configure.py --nats nats://主机:4222 --files http://主机:8787`，按实际端口替换。没有地址就完成安装并报告待配置，不猜测服务器，也不保存共用身份。
4. 运行相同范围的 --status --json 和 `python3 tools/doctor.py`。已获授权连接目标时可加 --connect。报告实际入口、未配置项和失败项。必要时提示重开宿主会话。只有用户要求更新时才从新源码执行 --update。
5. 每个会话使用自己的已分配身份，按已安装的 SKILL.md 恢复或注册个人收件箱。安装期间不替其他 Agent 注册，不发送测试消息，不改变任务流程。
