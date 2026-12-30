<p align="center"><img src="ui/assets/app-icon-128.png" width="96" alt="agentbus"></p>

<h1 align="center">agentbus</h1>

<p align="center"><b>Turn the AI agents on your computer into one team.</b><br>
Talk to one of them and it hands work to the rest. See who is working, how far along they are and what it costs.</p>

<p align="center"><b>English</b> · <a href="README.zh-CN.md">中文</a></p>

<p align="center"><a href="#install">Install</a> · <a href="#quick-start">Quick start</a> · <a href="#supported-agents">Supported agents</a> · <a href="#data-and-privacy">Data and privacy</a> · <a href="app/CHANGELOG.md">Changelog</a></p>

<p align="center"><img src="docs/screenshots/en/hero.jpg" width="960" alt="The floating island at the top of the screen, above the Base page"></p>

agentbus works with Codex, Antigravity, ZCode, OpenCode, WorkBuddy and any OpenAI-compatible API. Whichever agent you talk to becomes the **lead**. It splits the work and dispatches it, teammates run in parallel with their own local abilities, and results come back on their own.

## The floating island

It sits at the edge of your screen and shows who is working. While agents work, a faint light drifts inside the glass. When someone starts, delivers, fails or stops, a wave of light spreads from them.

<p align="center"><img src="docs/screenshots/en/wave.gif" width="720" alt="A wave of light crossing the island on delivery"></p>

- **Offices**: a lead and the teammates it dispatched are stacked together, and the lead has a soft gold ring. Agents working alone sit in the bar on the right.
- **Status**: an orbiting dot means working, a still gray dot means idle. On rate limits or service errors the dot changes color and the error code pops out.
- **Docking**: drag it to any edge of the screen, or let it float.
- **Materials**: liquid glass, clear, frosted, graphite and black.

### Click it to open the workbench

Every job's public replies, commands and output are here. Add a message, interrupt and adjust, pause, or continue in the same session.

<p align="center"><img src="docs/screenshots/en/workbench.jpg" width="760" alt="The workbench inside the expanded island"></p>

## The main window

### Base

One card per teammate. Change the model, set the effort level and add clones right on the card.

<p align="center"><img src="docs/screenshots/en/base.jpg" width="900" alt="Base: teammate cards"></p>

### Usage

Every job by time, project, teammate and role. Subscription quota, money and tokens are counted separately, and missing data is marked as missing.

<p align="center"><img src="docs/screenshots/en/usage.jpg" width="900" alt="The Usage page"></p>

### Focus

Where your day went, how often you were interrupted and your longest unbroken stretch. Off by default. When on, the data stays on this computer.

<p align="center"><img src="docs/screenshots/en/focus.jpg" width="900" alt="The Focus page"></p>

### Memory

Teammates can suggest something to remember. It takes effect only after you approve it, and then the whole team can read it. Use **Ask** to ask about memory, progress and usage.

<p align="center"><img src="docs/screenshots/en/memory.jpg" width="900" alt="The Memory page"></p>

## Dispatching work

- **By role**: assign roles with a primary and backups. Dispatch to a role and agentbus picks the teammate.
- **In parallel**: several teammates work at once, and one teammate can be cloned. Jobs that need the screen, such as recording, queue up automatically.
- **Reports back**: results return to the lead. Long jobs and large batches report progress along the way.
- **Quota guard**: when your GPT subscription quota runs out, dispatch stops instead of spending paid credits.
- **Retries**: a teammate that goes quiet is restarted in a new session, along with anything you added midway.
- **From your phone**: connect Feishu to pick projects, dispatch work and receive results. Away mode keeps the computer awake.

## Install

Download the installer for your platform from [Releases](../../releases):

| Platform | File |
|---|---|
| macOS (Apple silicon / Intel) | `.dmg` |
| Windows 10/11 | `.exe`, installs per user, no admin rights needed |
| Linux | `.deb` or `.AppImage` |

If you use 0.7.0 or earlier, install the new version manually once. Starting with 0.7.1, choose **Settings → About → Update now** for future releases. The desktop app verifies the download and waits for jobs to finish before installing and restarting. Debian packages may require administrator authorization. The app handles `latest.json` and `.app.tar.gz` automatically.

> The macOS build is not notarized by Apple. On first launch, right-click agentbus in Finder → Open, or run
> `xattr -dr com.apple.quarantine /Applications/agentbus.app`

Liquid glass and clear need macOS 26. Earlier macOS versions can use frosted. Windows and Linux use an opaque background.

**Run from source** (Python 3.9+, no extra dependencies for the core service):

```bash
git clone https://github.com/baitongren166-hub/agentbus.git ~/agentbus
python3 ~/agentbus/core/service.py                        # local service, UI at http://127.0.0.1:8790
ln -s ~/agentbus/core/agentbus.py ~/.local/bin/agentbus   # CLI (optional)
```

The desktop app is built with Tauri: `cd app && npm ci && npx tauri build`.

## Quick start

1. Open agentbus. It checks which agents you have and sets up a lineup.
2. Start a conversation in an agent you already use and send a message. When the island asks whether to join, click **Connect**.
3. Talk to it in plain language:
   - "Who's in the office and how much quota is left?"
   - "At the same time, have GPT make three illustrations and Antigravity write the copy. Tell me when both are done."
   - "How much quota and money did this batch use?"

Or use the command line:

```bash
agentbus ask opencode "Turn the meeting notes in docs/ into a table" --tag research
agentbus ask recording "Record a 30-second demo of the settings page"   # a role name picks the teammate
agentbus wait --smart                                                  # wait for jobs from this window
agentbus bill                                                          # real cost of this batch
```

Run `agentbus --help` for all commands.

## Supported agents

| Agent | Dispatch | Quota or cost shown |
|---|---|---|
| Codex (GPT) | CLI | 5-hour and weekly subscription quota |
| Antigravity | CLI | Quota per model |
| OpenCode, ZCode, DeepSeek Harness | CLI | DeepSeek balance |
| WorkBuddy / CodeBuddy | CLI | Local credit usage |
| Qwen Code, Kimi CLI, Cursor Agent | CLI | Time |
| Doubao | CLI (install doubao-cli separately) | Time |
| OpenAI-compatible APIs (DeepSeek, GLM, Kimi, Qwen, OpenRouter and more) | Built in, can read and write project files | Balance, if the provider has a balance API |

For agents you don't have yet, click **Recruit** in the Base to install them or open the official download page.

## Data and privacy

- Data is stored in `~/.agentbus/` on your computer (override with `AGENTBUS_HOME`). There is no telemetry.
- Network access: teammates use their own model services, balance checks contact the matching provider, and update checks contact GitHub Releases. Ask sends your question and the relevant records it finds to the model you choose.
- Feishu is opt-in. When enabled, project names, cards, messages and attachments used in Feishu chats are sent to Feishu.
- Focus is off by default. When on, it samples locally, keeps 14 days by default, and does not record what you type or window titles.
- API keys go to the macOS Keychain, Windows DPAPI, or a user-only file on Linux. The UI and logs only show fingerprints.
- The service listens on `127.0.0.1` only and rejects cross-site browser requests.
- Installing hooks backs up the agent's config first and only changes agentbus's own entries. Uninstalling restores it.

## Videos

Recorded with v0.6.0 and in Chinese. The interface has changed since, but the way the team works is the same. Click a cover to download.

<table><tr>
<td align="center" width="33%"><a href="https://github.com/baitongren166-hub/agentbus/releases/download/v0.6.0/agentbus-concept.mp4"><img src="docs/videos/concept.jpg" alt="Concept film"></a><br><b>Concept film</b> · 1:32</td>
<td align="center" width="33%"><a href="https://github.com/baitongren166-hub/agentbus/releases/download/v0.6.0/agentbus-launch.mp4"><img src="docs/videos/launch.jpg" alt="Launch video"></a><br><b>Launch video</b> · 0:58</td>
<td align="center" width="33%"><a href="https://github.com/baitongren166-hub/agentbus/releases/download/v0.6.0/agentbus-demo.mp4"><img src="docs/videos/demo.jpg" alt="Walkthrough"></a><br><b>Walkthrough</b> · 1:48</td>
</tr></table>

## Development

| Path | What |
|---|---|
| `core/` | Local service, CLI, MCP server, dispatch and billing |
| `ui/` | Main window and island. `ui/i18n/` holds the English dictionary |
| `app/` | Tauri desktop shell |
| `tests/` | `python3 -m unittest discover -s tests` |

Issues and pull requests are welcome. For UI changes, check light and dark, and the island docked at the top and on a side. For backend changes, dispatch a real job.

UI strings are written in Chinese in the source and translated at runtime. After changing text, run `python3 scripts/i18n-extract.py`, translate the entries in `ui/i18n/missing.json` into `ui/i18n/extra.en.json`, then run `python3 scripts/i18n-build.py`.

## Credits and license

The island's wave is adapted from [distortion-waves](https://github.com/Jakubantalik/Libraries.dev) by Jakub Antalik (MIT). The chat design is inspired by agentchattr (MIT).

agentbus is released under the [MIT](LICENSE) license.
