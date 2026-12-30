# Omarchy IM Auto Switch

An [Omarchy](https://omarchy.org) shell plugin (`leat_lk.im-auto-switch`) that automatically switches **Fcitx5** to English when entering terminal editors/TUIs (`vim`, `nvim`, `yazi`, `lazygit`, etc.), terminal password prompts (`sudo`, `ssh`, `passwd`, `gpg`), lock screen, polkit/pinentry overlays, and configured apps — and restores your previous Chinese input method when you leave.

一款面向 [Omarchy](https://omarchy.org) 桌面的 **Fcitx5 输入法自动切换**插件：在进入 `vim` / `nvim` / `yazi` 等终端工具、终端密码输入提示、锁屏、安全认证弹窗及自定义应用时自动切换为英文，离开后自动恢复先前的中文输入法，并原生支持多输入法（如拼音 + Rime / 五笔）的精准选择与固定目标。

## Features / 功能特性

- **Event-Driven Hyprland Integration / 事件驱动，低占用**
  - Connects directly to Hyprland's native UNIX sockets (`.socket.sock` & `.socket2.sock`), consuming **0% CPU** when outside terminals.
- **Multi-Input-Method Control / 多输入法精准控制**
  - Reads all configured input methods in the active Fcitx5 group via D-Bus (`FullInputMethodGroupInfo`, with `~/.config/fcitx5/profile` fallback).
  - When 2+ Chinese/non-English input methods (e.g., `pinyin` + `rime` / `wbx`) or 2+ keyboard layouts are configured:
    - The bar displays each IM's concise label (`拼`, `ㄓ`, `五`, …) so you always know which one is active.
    - The popup lists all input methods for **one-click direct switching** (`fcitx5-remote -s <im>`).
    - Click the **pin icon** on any input method to lock it as your default switch/restore target (`preferredIm` / `englishIm`), or leave unpinned to automatically follow & restore whichever IM you used last.
    - Restoring switches directly to the target IM without flashing Fcitx5's default IM first.
- **Per-Tab / Per-Pane Terminal Isolation / Kitty、Herdr 与 tmux 独立输入法**
  - Tracks active tabs/panes across Kitty (`kitty:<osw>:<tab>:<win>`), **Herdr** (direct local `~/.config/herdr/herdr.sock` `pane.process_info` in ~0.6 ms plus remote `herdr --remote` tab tracking), and `tmux` (`tmux:<pane>`): switching from a Chinese tab to a new or English tab switches to English immediately without leaking Chinese, and switching back restores that exact tab's IM (`pinyin` / `rime` / etc.).
  - Uses persistent `Gio` D-Bus calls (~0.14 ms, with `fcitx5-remote` fallback) and 80 ms Kitty/Herdr polling + instant `windowtitlev2` event reaction.
- **Accurate Terminal Process & Password Prompt Detection / 精准进程与本地/远程密码提示识别**
  - Detects foreground processes inside Kitty, Herdr panes, `tmux` panes, and `/proc` terminal trees.
  - Detects local password prompts via `termios` (`ICANON && !ECHO`) on the real pane PTY (`sudo`, `su`, `ssh`, `passwd`, `gpg`, `read -s`) without false positives on raw-mode TUIs, and detects remote CLI password prompts inside remote `herdr` / `ssh` sessions via a strictly anchored bottom-line prompt check.
- **Per-Window & Modal Restore / 离开后自动恢复**
  - Remembers your active input method per window or overlay and restores it automatically when leaving the matched rule.
- **Top-Bar Widget & Quick Popup / 状态栏图标与快捷面板**
  - **Left-click**: Open quick panel to switch/pin input methods, inspect active window / terminal process / matched rule, toggle Auto-Switch, restore-on-leave, password-prompt detection, or add/remove the current app or process rule with one click.
  - **Right-click**: Toggle between English and your pinned / last-used input method.
  - **Middle-click**: Pause / resume automatic switching.
- **Native Theme & Live i18n / 原生主题与多语言**
  - Follows the active Omarchy theme and language live (`en`, `zh-CN`, `zh-TW`).

## Requirements / 依赖

- **Omarchy** desktop shell (`omarchy-shell` / Quickshell)
- **Hyprland**
- **Fcitx5** (`fcitx5-remote`)
- **Python 3** (`/usr/bin/python3`, standard library only — no third-party packages required)

## Install / 安装

```bash
omarchy plugin add https://github.com/Nimbly8836/omarchy-im-auto-switch.git --enable
```

## Update / 更新

```bash
omarchy plugin update leat_lk.im-auto-switch
```

## Uninstall / 卸载

```bash
omarchy plugin remove leat_lk.im-auto-switch
```

Optionally remove the saved user configuration:

```bash
rm -f ~/.config/omarchy/im-auto-switch.json
```

## Configuration / 配置

User rules and toggles are saved automatically to `~/.config/omarchy/im-auto-switch.json`:

| Key | Description |
| --- | --- |
| `enabled` | Master switch for automatic IM switching |
| `restoreOnLeave` | Restore the previous (or pinned) IM when leaving a matched rule |
| `detectPasswordPrompt` | Switch to English on terminal `ICANON && !ECHO` password prompts |
| `isolateTerminalTabs` | Keep independent IM state per Kitty tab/split and tmux pane inside the same OS window |
| `preferredIm` | Optional pinned non-English IM ID (e.g. `"rime"`, `"pinyin"`); empty `""` follows last used IM |
| `englishIm` | Optional pinned direct-input English IM ID (e.g. `"keyboard-us"`); empty `""` uses Fcitx5 default inactive |
| `englishProcesses` | Foreground terminal process names forced to English (`vim`, `nvim`, `yazi`, `lazygit`, `sudo`, `ssh`, …) |
| `englishClasses` | Window classes forced to English (`Bitwarden`, `1Password`, `KeePassXC`, `pinentry*`, `polkit`, …) |
| `englishTitlePatterns` | Case-insensitive window title substrings forced to English |
| `englishLayers` | Wayland layer-shell namespaces forced to English (`omarchy-polkit`, `pinentry`, …) |

You can edit the JSON file directly or manage rules and pinned input methods right from the bar popup.

## Shell IPC & Optional Keybindings / IPC 与快捷键

The background service exposes `ShellIpc` methods under `leat_lk.im-auto-switch`:

```bash
omarchy-shell leat_lk.im-auto-switch status
omarchy-shell leat_lk.im-auto-switch toggleAuto
omarchy-shell leat_lk.im-auto-switch enable
omarchy-shell leat_lk.im-auto-switch disable
omarchy-shell leat_lk.im-auto-switch toggleIm
omarchy-shell leat_lk.im-auto-switch setIm rime
omarchy-shell leat_lk.im-auto-switch cycleIm
omarchy-shell leat_lk.im-auto-switch setPreferredIm rime
omarchy-shell leat_lk.im-auto-switch setPreferredIm ""
omarchy-shell leat_lk.im-auto-switch setEnglishIm keyboard-us
omarchy-shell leat_lk.im-auto-switch refresh
```

## Security & Permissions / 安全说明

- Makes **zero network requests** and requires **no elevated privileges**.
- Only talks to local Hyprland/Kitty UNIX sockets, local Fcitx5 D-Bus (`busctl`), `/proc`, `fcitx5-remote`, and optional `tmux`.
- Uses `Text.PlainText` across plugin UI elements and neutralizes markup/control characters via `SafeText.js` before passing dynamic strings to shared tooltip or button components.

## License

[MIT](LICENSE)
