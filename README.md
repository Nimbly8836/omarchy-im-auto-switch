# Omarchy IM Auto Switch

An [Omarchy](https://omarchy.org) shell plugin (`leat_lk.im-auto-switch`) that automatically switches **Fcitx5** to English when entering terminal editors/TUIs (`vim`, `nvim`, `yazi`, `lazygit`, etc.), terminal password prompts (`sudo`, `ssh`, `passwd`, `gpg`), lock screen, polkit/pinentry overlays, and configured apps — and restores your previous Chinese input method when you leave.

一款面向 [Omarchy](https://omarchy.org) 桌面的 **Fcitx5 输入法自动切换**插件：在进入 `vim` / `nvim` / `yazi` 等终端工具、终端密码输入提示、锁屏、安全认证弹窗及自定义应用时自动切换为英文，离开后自动恢复先前的中文输入法。

## Features / 功能特性

- **Event-Driven Hyprland Integration / 事件驱动，低占用**
  - Connects directly to Hyprland's native UNIX sockets (`.socket.sock` & `.socket2.sock`), consuming **0% CPU** when outside terminals.
- **Accurate Terminal Process Detection / 精准终端前台进程识别**
  - Queries Kitty's remote-control UNIX socket for the exact active tab & split pane, with automatic `/proc` process-tree and `tmux` fallbacks for other terminals (`foot`, `alacritty`, `ghostty`, `wezterm`, `konsole`, etc.).
- **Terminal Password Prompt Detection / 终端密码输入自动切英文**
  - Detects cooked no-echo prompts (`ICANON && !ECHO`) via `termios` (`sudo`, `su`, `ssh`, `passwd`, `gpg`, `read -s`), without false positives on full-screen raw-mode TUIs.
- **Per-Window & Modal Restore / 离开后自动恢复**
  - Remembers your active Chinese input method (e.g. `pinyin`, `rime`) per window or overlay and restores it automatically when leaving the matched rule.
- **Top-Bar Widget & Quick Popup / 状态栏图标与快捷面板**
  - **Left-click**: Open quick panel to inspect active window / terminal process / matched rule, toggle Auto-Switch, restore-on-leave, password-prompt detection, or add/remove the current app or process rule with one click.
  - **Right-click**: Toggle Chinese / English input method immediately.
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
| `restoreOnLeave` | Restore the previous Chinese IM when leaving a matched rule |
| `detectPasswordPrompt` | Switch to English on terminal `ICANON && !ECHO` password prompts |
| `englishProcesses` | Foreground terminal process names forced to English (`vim`, `nvim`, `yazi`, `lazygit`, `sudo`, `ssh`, …) |
| `englishClasses` | Window classes forced to English (`Bitwarden`, `1Password`, `KeePassXC`, `pinentry*`, `polkit`, …) |
| `englishTitlePatterns` | Case-insensitive window title substrings forced to English |
| `englishLayers` | Wayland layer-shell namespaces forced to English (`omarchy-polkit`, `pinentry`, …) |

You can edit the JSON file directly or add/remove the current app or terminal process right from the bar popup.

## Shell IPC & Optional Keybindings / IPC 与快捷键

The background service exposes `ShellIpc` methods under `leat_lk.im-auto-switch`:

```bash
omarchy-shell leat_lk.im-auto-switch status
omarchy-shell leat_lk.im-auto-switch toggleAuto
omarchy-shell leat_lk.im-auto-switch enable
omarchy-shell leat_lk.im-auto-switch disable
omarchy-shell leat_lk.im-auto-switch toggleIm
omarchy-shell leat_lk.im-auto-switch refresh
```

## Security & Permissions / 安全说明

- Makes **zero network requests** and requires **no elevated privileges**.
- Only talks to local Hyprland/Kitty UNIX sockets, `/proc`, `fcitx5-remote`, and optional `tmux`.
- Uses `Text.PlainText` across plugin UI elements and neutralizes markup/control characters via `SafeText.js` before passing dynamic strings to shared tooltip or button components.

## License

[MIT](LICENSE)
