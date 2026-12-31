# AgentBus 更新日志

日常改动记在「未发布」下。发版前，将本次要发布的条目归入 `## [版本号] - YYYY-MM-DD`，例如 `## [0.6.1] - 2026-11-21`。版本号与 Git 标签一致，标题里省略 `v`。正文首行用一句话概括本次更新，供 App 的更新横幅展示，后面列出具体变化。

带版本标签的构建会把对应版本的正文写入 GitHub Release 草稿。App 从已发布的 GitHub Release 获取更新内容。

## [未发布]

## [0.7.2] - 2026-12-31

降低悬浮窗长时间运行时的内存占用，保留工作绿圈、计时和光波效果。

- 任务频繁切换时，悬浮窗会及时释放被打断的动画，重复开工时复用微光图层。
- 秒数变化时只更新计时器的显示位置，减少重复绘制。工单没有变化时，悬浮窗只接收一个版本标记，打开工作台仍可查看完整记录。
- 已安装 0.7.1 的用户可以在「设置 → 关于」点「立即更新」。首次安装或从更早版本升级，请选择对应平台的 DMG、EXE、DEB 或 AppImage。

### English

This update reduces memory use during long sessions while keeping the floating window’s activity rings, timer and wave effects.

- Interrupted resize animations now release their resources promptly. The window reuses the glow layer when work resumes.
- The timer reuses existing digits. When job details stay the same, the window receives only a revision identifier. Full records remain available in the workbench.
- On 0.7.1, choose **Settings → About → Update now**. For a new installation or an upgrade from an earlier version, download the DMG, EXE, DEB or AppImage for your platform.

[Compare v0.7.1 with v0.7.2](https://github.com/baitongren166-hub/agentbus/compare/v0.7.1...v0.7.2)

## [0.7.1] - 2026-12-30

这次请手动安装 0.7.1。以后有新版本时，在「设置 → 关于」点「立即更新」就能升级。

- 桌面版自动选择适合这台电脑的更新包，显示下载进度，核对签名和版本号。
- 有工单正在执行或排队时，会等它们结束再安装。等待期间可以选「稍后再说」。
- 安装完成后自动重启。Linux 的 deb 版可能需要输入管理员密码。
- 首次安装或从旧版升级，请选 Mac 的 dmg、Windows 的 exe，或 Linux 的 deb、AppImage。Mac 的 tar.gz 和 latest.json 供应用自动更新使用。

### English

Install 0.7.1 manually once. For future releases, choose **Settings → About → Update now** in the desktop app.

- The app downloads the matching package, shows progress and verifies the signature and version.
- It waits for running and queued jobs before installing and restarting. Choose **Later** to postpone. Debian packages may require administrator authorization.
- For manual installation, choose the DMG, EXE, DEB or AppImage. The app uses the tar.gz archives and latest.json for updates.

[Compare v0.7.0 with v0.7.1](https://github.com/baitongren166-hub/agentbus/compare/v0.7.0...v0.7.1)

## [0.7.0] - 2026-12-30

悬浮窗和主窗口全部重做，新增工作台、消耗、专注、共享记忆、「问一下」和飞书接入。

### 悬浮窗

- 液态玻璃外观，共五种材质：液态玻璃、清透、磨砂、石墨、纯黑。
- 清透是一圈透明玻璃包着深黑的中间：边缘会折射背后的画面，字始终清楚。
- 有人开工、交付、失败或停下时，一道折射光波从那个人那里漾开；干活期间玻璃里有一层很淡的光慢慢流动，没人干活时是干净的玻璃。
- 每位主位和它的队员合成一间办公室，头像叠放，主位带淡金边。单独干活的 agent 坐在右侧条里。
- 在干活的头像旁有圆点环绕，待机是静止灰点。遇到限流或服务错误时，对应的点变色并弹出错误码。
- 点开是工作台：看每一单的公开回复、命令和输出，可以插话、打断后调整、暂停和继续。

### 主窗口

- 左栏改为记录、基地、消耗、专注、记忆和设置。
- 基地用人物卡展示全部队员，直接在卡上换模型、调思考强度、增加分身。
- 消耗按时间、项目、队员和岗位查看，订阅额度、金额和 token 分开统计。
- 专注统计有效工作时间和被打断的情况。默认关闭，数据只存在本机。
- 共享记忆由队员提议，你点了才生效。「问一下」可以就记忆、进度和消耗直接提问。

### 派活

- 工单支持分组和进度汇报，可以批量派发，也可以临时调整谁负责哪个岗位。
- Codex 队员使用独立的会话存储，派活不会在你的 Codex 桌面端里多出聊天。
- 同一批次、同一岗位接着上次的会话干，换了批次或会话太长时开新的。
- 飞书接入支持助理、派活和群聊模式。出门模式让电脑保持唤醒，方便在手机上继续指挥。

### 资源占用和修复

- 状态没有变化时不再重算和推送，头像动画交给系统合成。
- 修复英特尔 Mac 上悬浮窗闪一下就消失的问题，尚未在英特尔机器上实测。
- 修复 macOS 后台状态采样让 Python 图标在程序坞反复弹跳。
- 只装了 ZCode 桌面版时，可以从桌面版接上命令行，不用另装 Node.js。
- 补齐英文界面漏译。

### English

The floating island and the main window are redesigned, with a new workbench, usage, focus, shared memory, Ask and a Feishu integration.

- Floating island: liquid glass with five materials. Clear is a ring of refracting glass around a deep black center. A faint light drifts inside the glass while agents work, and a refracted wave spreads when someone starts, delivers, fails or stops. Each lead and its teammates share one office block. The workbench shows replies, commands and output for every job, and lets you add a message, interrupt, pause or resume.
- Main window: Record, Base, Usage, Focus, Memory and Settings. Change a teammate's model, effort and clones right on its card in the Base.
- Usage keeps subscription quota, money and tokens separate. Focus is off by default and stays on this computer. Shared memory needs your approval before it takes effect.
- Dispatch: job groups with progress, batch dispatch, temporary role assignments, and separate session storage for Codex teammates.
- Feishu remote control and an away mode that keeps the computer awake.
- Lower resource usage. Fixes for the island flickering on Intel Macs (not yet tested on Intel hardware) and the Python icon bouncing in the Dock.

[Compare v0.6.1 with v0.7.0](https://github.com/baitongren166-hub/agentbus/compare/v0.6.1...v0.7.0)

## [0.6.1] - 2026-11-22

修复派活、模型选择和任务恢复，聊天室提供可读的失败原因和解决入口。

### 相比 v0.6.0

- 派活默认走命令行。CLI 未登录时可以直接打开对应登录入口。只有 CLI 无法启动时才提供桌面端选项，并由用户确认。
- 反重力离线或退出登录时仍保留模型列表和已保存的选择。下次派活使用保存的模型，也支持从自定义安装目录刷新模型。
- WorkBuddy 通过 CodeBuddy CLI 执行，悬浮窗可查看回复、工具调用和结果。修复阶段汇报误判、打断后丢失会话，以及并发补充指令丢失。
- 豆包通过 Headless CLI 执行。Bus 保留已受理任务的会话和任务编号，等待超时、中止或服务重启后可用它们在豆包核对原任务。
- 聊天室遇到登录、并发上限、模型不可用、限流或网络错误时，会说明原因并提供登录、设置、用量或任务记录入口。悬浮窗保留未派出的草稿。
- 看门狗只读取与工单匹配的会话日志。重试会带上用户在工单里已发的补充。修复失败后误用上轮回复、终端打不开却停止后台任务，以及任务记录串项目的问题。
- Claude 及其分身永久封印。AgentBus 关闭了它们的派活、登录、探测和桌面端、CLI 启动入口。

已有用户可在「设置 → 关于 → 现在检查」查看更新，下载安装包后覆盖安装。启动新版后，App 会更新仍在运行的旧版后台服务，并继续使用原来的本机项目和任务数据。

### English

- CLI-first dispatch with sign-in actions and explicit confirmation before a desktop fallback.
- Antigravity keeps saved models and the last known catalog offline. WorkBuddy shows live progress and resumes its CLI session after interruption. Doubao uses its Headless CLI and preserves accepted job IDs.
- Chat explains common failures and links to the relevant next step. Failed submissions keep the draft in the floating island.
- The watchdog follows the assigned session and retains follow-up instructions on retry. The app replaces an older running bundled service during upgrade. Claude and its clones are permanently sealed against launch and dispatch by AgentBus.

[Compare v0.6.0 with v0.6.1](https://github.com/baitongren166-hub/agentbus/compare/v0.6.0...v0.6.1)

已作为 GitHub 最新稳定版发布，覆盖 Apple 芯片 Mac、Intel Mac、Windows 和 Linux。[发布页](https://github.com/baitongren166-hub/agentbus/releases/tag/v0.6.1)
