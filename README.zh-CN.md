<p align="center"><img src="ui/assets/app-icon-128.png" width="96" alt="agentbus"></p>

<h1 align="center">agentbus</h1>

<p align="center"><b>让电脑上的 AI agent 组成一支队伍。</b><br>
你只跟其中一个说话，它把活分给其他人。谁在干、干到哪、花了多少，一眼看清。</p>

<p align="center"><a href="README.md">English</a> · <b>中文</b></p>

<p align="center"><a href="#安装">安装</a> · <a href="#快速上手">快速上手</a> · <a href="#支持的-agent">支持的 agent</a> · <a href="#数据和隐私">数据和隐私</a> · <a href="app/CHANGELOG.md">更新日志</a></p>

<p align="center"><img src="docs/screenshots/zh/hero.jpg" width="960" alt="悬浮窗停在屏幕顶部，下方是基地页面"></p>

agentbus 支持 Codex、Antigravity、ZCode、OpenCode、WorkBuddy，以及任何兼容 OpenAI 的 API。你在哪个 agent 里开口，哪个就是**主位**。主位拆活、派活，队员用各自的本地能力同时开工，做完自动把结果送回来。

## 悬浮窗

停在屏幕边上，随时看到谁在干活。干活时玻璃里有一层淡淡的光在流动；有人开工、交付、出错或停下时，一道光波从那个人那里漾开。

<p align="center"><img src="docs/screenshots/zh/wave.gif" width="720" alt="交付时光波漾过悬浮窗"></p>

- **办公室**：主位和它派出去的队员叠在一起，主位带淡金边。单独干活的 agent 坐在右侧条里。
- **状态**：圆点环绕是在干活，静止灰点是待机。遇到限流或服务错误，对应的点变色并弹出错误码。
- **停靠**：拖到屏幕上、下、左、右任意一边，或者自由悬浮。
- **材质**：液态玻璃、清透、磨砂、石墨、纯黑。

### 点开就是工作台

每一单的公开回复、命令和输出都在这里。可以插话、打断后调整、暂停，也可以接着原来的会话继续。

<p align="center"><img src="docs/screenshots/zh/workbench.jpg" width="760" alt="悬浮窗展开的工作台"></p>

## 主窗口

### 基地

所有队员一人一张卡。换模型、调思考强度、增加分身，都在卡上完成。

<p align="center"><img src="docs/screenshots/zh/base.jpg" width="900" alt="基地：队员人物卡"></p>

### 消耗

按时间、项目、队员和岗位查看每一单。订阅额度、金额和 token 分开统计，拿不到的数据如实标出来。

<p align="center"><img src="docs/screenshots/zh/usage.jpg" width="900" alt="消耗页"></p>

### 专注

一天的时间给了谁、被打断几次、最长连续干了多久。默认关闭，开启后数据只存在本机。

<p align="center"><img src="docs/screenshots/zh/focus.jpg" width="900" alt="专注页"></p>

### 记忆

队员可以提议记住一条，你点了才生效，之后所有队员都能读到。「问一下」可以就记忆、进度和消耗直接提问。

<p align="center"><img src="docs/screenshots/zh/memory.jpg" width="900" alt="记忆页"></p>

## 派活

- **按岗位派**：给队员分好岗位和主力、替补，派活时写岗位名，agentbus 自动挑人。
- **同时开工**：几位队员并行，同一位还能开分身。录屏、操控电脑这类独占屏幕的活自动排队。
- **做完回报**：结果送回主位。长任务和大批任务会在中途汇报进度。
- **额度保护**：GPT 订阅额度用完就停下，不会自动去扣付费 credits。
- **卡住重试**：队员长时间没动静，会开新会话重来，并带上你中途补充的要求。
- **手机指挥**：接入飞书后可以在手机上选项目、派活、收结果。出门模式让电脑保持唤醒。

## 安装

到 [Releases](../../releases) 下载对应平台的安装包：

| 平台 | 文件 |
|---|---|
| macOS（Apple 芯片 / Intel） | `.dmg` |
| Windows 10/11 | `.exe`，装在当前用户下，不需要管理员权限 |
| Linux | `.deb` 或 `.AppImage` |

从 0.7.0 或更早版本升级，请先手动安装一次。自 0.7.1 起，桌面版可在 **设置 → 关于 → 立即更新** 下载并验证后续版本。应用会等工单结束再安装并重启。deb 版可能需要管理员授权。自动更新使用的 `latest.json` 和 `.app.tar.gz` 无需手动下载。

> macOS 版未经 Apple 公证。第一次打开时在访达里右键 agentbus → 打开，或者运行
> `xattr -dr com.apple.quarantine /Applications/agentbus.app`

液态玻璃和清透需要 macOS 26，较早的 macOS 可以用磨砂。Windows 和 Linux 使用不透明背景。

**从源码运行**（Python 3.9+，核心服务不需要额外依赖）：

```bash
git clone https://github.com/baitongren166-hub/agentbus.git ~/agentbus
python3 ~/agentbus/core/service.py                        # 本地服务，界面在 http://127.0.0.1:8790
ln -s ~/agentbus/core/agentbus.py ~/.local/bin/agentbus   # 命令行（可选）
```

桌面应用用 Tauri 构建：`cd app && npm ci && npx tauri build`。

## 快速上手

1. 打开 agentbus。它会查看你装了哪些 agent，配好阵容。
2. 在常用的 agent 里开个对话，发一句话。悬浮窗问要不要接入时，点**接入**。
3. 用大白话跟它说：
   - “办公室里都有谁？额度还剩多少？”
   - “同时安排：GPT 画三张插画，Antigravity 写文案，两个都做完告诉我。”
   - “这一批花了多少额度和钱？”

也可以用命令行：

```bash
agentbus ask opencode "把 docs/ 里的会议记录整理成表格" --tag 调研
agentbus ask 录屏 "录一段 30 秒的设置页演示"   # 写岗位名，自动挑人
agentbus wait --smart                         # 等这个窗口派出去的活
agentbus bill                                 # 这一批的真实花费
```

运行 `agentbus --help` 查看全部命令。

## 支持的 agent

| agent | 派活方式 | 能看到的额度或花费 |
|---|---|---|
| Codex（GPT） | 命令行 | 5 小时和每周订阅额度 |
| Antigravity | 命令行 | 各模型额度 |
| OpenCode、ZCode、DeepSeek Harness | 命令行 | DeepSeek 余额 |
| WorkBuddy / CodeBuddy | 命令行 | 本机积分用量 |
| Qwen Code、Kimi CLI、Cursor Agent | 命令行 | 用时 |
| 豆包 | 命令行（需另装 doubao-cli） | 用时 |
| 兼容 OpenAI 的 API（DeepSeek、GLM、Kimi、Qwen、OpenRouter 等） | 内置，能读写项目文件 | 服务商提供余额接口时显示余额 |

还没装的 agent 可以在基地里点**招募**安装，或打开官方下载页。

## 数据和隐私

- 数据保存在本机 `~/.agentbus/`（可以用 `AGENTBUS_HOME` 改位置），不收集遥测。
- 会联网的地方：队员访问各自的模型服务，余额查询访问对应的服务商，更新检查访问 GitHub Releases。「问一下」会把问题和查到的相关内容发给你选的模型。
- 飞书需要手动启用。启用后，飞书聊天中用到的项目名、卡片、消息和附件会发送给飞书。
- 专注统计默认关闭。开启后在本机采样，默认保留 14 天，不记录输入内容和窗口标题。
- API key 存进 macOS 钥匙串、Windows DPAPI 或 Linux 上只有自己能读的文件，界面和日志只显示指纹。
- 本地服务只监听 `127.0.0.1`，拒绝网页的跨站请求。
- 安装钩子前会备份对应 agent 的配置，只改 agentbus 自己的条目，卸载时还原。

## 视频

以下视频录制于 v0.6.0，界面和现在不同，协作方式一致。点封面下载观看。

<table><tr>
<td align="center" width="33%"><a href="https://github.com/baitongren166-hub/agentbus/releases/download/v0.6.0/agentbus-concept.mp4"><img src="docs/videos/concept.jpg" alt="概念片"></a><br><b>概念片</b> · 1:32</td>
<td align="center" width="33%"><a href="https://github.com/baitongren166-hub/agentbus/releases/download/v0.6.0/agentbus-launch.mp4"><img src="docs/videos/launch.jpg" alt="发布视频"></a><br><b>发布视频</b> · 0:58</td>
<td align="center" width="33%"><a href="https://github.com/baitongren166-hub/agentbus/releases/download/v0.6.0/agentbus-demo.mp4"><img src="docs/videos/demo.jpg" alt="操作演示"></a><br><b>操作演示</b> · 1:48</td>
</tr></table>

## 参与开发

| 路径 | 内容 |
|---|---|
| `core/` | 本地服务、命令行、MCP 服务、派活和记账 |
| `ui/` | 主窗口和悬浮窗，`ui/i18n/` 是英文词典 |
| `app/` | Tauri 桌面壳 |
| `tests/` | `python3 -m unittest discover -s tests` |

欢迎提 Issue 和 PR。改界面请检查浅色和深色，以及悬浮窗的顶部和侧边停靠。改后端请真实派一单。

界面文字在源码里用中文写，运行时翻译。改过文字后运行 `python3 scripts/i18n-extract.py`，把 `ui/i18n/missing.json` 里的条目译好写进 `ui/i18n/extra.en.json`，再运行 `python3 scripts/i18n-build.py`。

## 致谢和许可

悬浮窗的光波改编自 Jakub Antalik 的 [distortion-waves](https://github.com/Jakubantalik/Libraries.dev)（MIT）。聊天功能的设计借鉴了 agentchattr（MIT）。

agentbus 使用 [MIT](LICENSE) 许可证。
