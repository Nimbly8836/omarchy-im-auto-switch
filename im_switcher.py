#!/usr/bin/env python3
"""Lightweight Hyprland + Fcitx5 auto-switcher daemon for leat_lk.im-auto-switch.

Uses Hyprland's native UNIX sockets (0% CPU when outside terminals), Kitty's
remote-control socket and Herdr's local socket API for exact active tab/pane
process & context ID detection, /proc + tmux fallback for other terminals,
termios ICANON && !ECHO detection for local password prompts (plus strict
prompt-line detection for remote herdr/ssh sessions), per-tab/pane IM
isolation, and direct Fcitx5 D-Bus control (with fcitx5-remote fallback).
"""

from __future__ import annotations

import glob
import json
import os
import re
import select
import signal
import socket
import subprocess
import sys
import termios
import time
from typing import Any

try:
    from gi.repository import Gio, GLib  # type: ignore[import-not-found]
except Exception:
    Gio = None  # type: ignore[assignment]
    GLib = None  # type: ignore[assignment]

CONFIG_PATH = os.path.expanduser("~/.config/omarchy/im-auto-switch.json")
MAX_CONFIG_BYTES = 65536
MAX_RULES_PER_LIST = 120
MAX_IMS = 32
MAX_TRACKED_CONTEXTS = 200
MAX_STRING_LEN = 80
KITTY_POLL_SECONDS = 0.08
TERMINAL_POLL_SECONDS = 0.15
FOCUS_SETTLE_SECONDS = 0.05

FCITX_BUS = "org.fcitx.Fcitx5"
FCITX_PATH = "/controller"
FCITX_IFACE = "org.fcitx.Fcitx.Controller1"

LOCAL_HOSTNAME = (socket.gethostname() or "").strip().lower()

TERMINAL_CLASSES = {
    "kitty",
    "org.omarchy.herdr",
    "org.omarchy.agent",
    "foot",
    "footclient",
    "org.codeberg.dnkl.foot",
    "alacritty",
    "ghostty",
    "com.mitchellh.ghostty",
    "wezterm",
    "org.wezfurlong.wezterm",
    "st",
    "st-256color",
    "xterm",
    "urxvt",
    "konsole",
    "org.kde.konsole",
    "gnome-terminal",
    "org.gnome.console",
    "rio",
}

# Browsers and general content viewers whose page titles frequently contain
# technical terms like "polkit" or "pinentry" — exclude from title rules.
TITLE_RULE_EXCLUDED_CLASSES = {
    "chromium",
    "google-chrome",
    "chrome",
    "firefox",
    "firefox-esr",
    "librewolf",
    "zen",
    "zen-browser",
    "brave-browser",
    "vivaldi-stable",
    "microsoft-edge",
    "epiphany",
    "org.gnome.epiphany",
    "code",
    "code-oss",
    "cursor",
    "windsurf",
    "zed",
    "dev.zed.zed",
    "obsidian",
    "slack",
    "discord",
    "telegram-desktop",
    "org.telegram.desktop",
}

SHELL_NAMES = {
    "bash",
    "zsh",
    "fish",
    "sh",
    "dash",
    "ash",
    "ksh",
    "nu",
    "nushell",
    "elvish",
    "pwsh",
    "xonsh",
    "login",
}

REMOTE_SESSION_PROCS = {
    "ssh",
    "mosh",
    "mosh-client",
    "slogin",
    "sftp",
    "scp",
    "telnet",
}

# Strictly anchored CLI password prompt matcher used ONLY inside remote
# terminal sessions (e.g. `herdr --remote` or `ssh`) where local termios
# cannot inspect the remote PTY's ECHO flag.
REMOTE_PASSWORD_PROMPT_RE = re.compile(
    r"^(?:"
    r"\[sudo\]\s+password\s+for\s+[^:\n]{1,64}"
    r"|password(?:\s+for\s+[^:\n]{1,64})?"
    r"|[^\s@:\n]{1,64}@[^\s:\n]{1,128}'s\s+password"
    r"|(?:enter\s+)?passphrase(?:\s+for\s+(?:key\s+)?[^:\n]{1,128})?"
    r"|(?:current|new|retype\s+new|old)\s+(?:unix\s+)?password"
    r"|enter\s+pin(?:\s+for\s+[^:\n]{1,64})?"
    r"|(?:verification|one-time|2fa)\s+code"
    r"|(?:\[sudo\]\s*)?(?:[^\s:\n]{1,32}\s+的\s*)?密码"
    r")\s*[:：]\s*$",
    re.IGNORECASE,
)

# Lines belonging to terminal multiplexer status/tab chrome (e.g. herdr/tmux bar)
# that appear below the active prompt in raw screen dumps.
CHROME_LINE_RE = re.compile(r"^[\s─━═│┃┌┐└┘├┤┬┴┼╭╮╯╰]+$")

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "restoreOnLeave": True,
    "detectPasswordPrompt": True,
    "isolateTerminalTabs": True,
    "preferredIm": "",
    "englishIm": "",
    "englishProcesses": [
        "vim",
        "nvim",
        "vi",
        "nano",
        "hx",
        "helix",
        "yazi",
        "ranger",
        "lf",
        "nnn",
        "mc",
        "lazygit",
        "tig",
        "btop",
        "htop",
        "top",
        "nvtop",
        "fzf",
        "less",
        "man",
        "gdb",
        "lldb",
        "sudo",
        "su",
        "passwd",
        "doas",
        "pkexec",
        "ssh",
        "gpg",
        "age",
        "cryptsetup",
        "ssh-add",
        "pinentry",
        "pinentry-curses",
        "pinentry-tty",
    ],
    "englishClasses": [
        "pinentry",
        "pinentry-gtk",
        "pinentry-gtk-2",
        "pinentry-qt",
        "pinentry-gnome3",
        "gcr-prompter",
        "polkit",
        "Bitwarden",
        "1Password",
        "org.keepassxc.KeePassXC",
        "KeePassXC",
    ],
    "englishTitlePatterns": [
        "pinentry",
        "authentication required",
        "polkit",
        "gpg-agent",
    ],
    "englishLayers": [
        "omarchy-polkit",
        "omarchy-lock-preview",
        "polkit",
        "pinentry",
    ],
}


def clean_str(value: Any, max_len: int = MAX_STRING_LEN) -> str:
    if value is None:
        return ""
    text = str(value)
    text = "".join(ch if ord(ch) >= 32 and ord(ch) != 127 else " " for ch in text)
    text = " ".join(text.split())
    if len(text) > max_len:
        text = text[: max(1, max_len - 1)].rstrip() + "\u2026"
    return text


def clean_im_id(value: Any) -> str:
    raw = clean_str(value, 48)
    if not raw or " " in raw or raw.startswith("-"):
        return ""
    return raw


def normalize_rule_list(raw: Any, fallback: list[str]) -> list[str]:
    if not isinstance(raw, list):
        return list(fallback)
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        cleaned = clean_str(item, 64)
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
        if len(out) >= MAX_RULES_PER_LIST:
            break
    return out


def load_config(path: str = CONFIG_PATH) -> dict[str, Any]:
    cfg = {
        "enabled": bool(DEFAULT_CONFIG["enabled"]),
        "restoreOnLeave": bool(DEFAULT_CONFIG["restoreOnLeave"]),
        "detectPasswordPrompt": bool(DEFAULT_CONFIG["detectPasswordPrompt"]),
        "isolateTerminalTabs": bool(DEFAULT_CONFIG["isolateTerminalTabs"]),
        "preferredIm": str(DEFAULT_CONFIG["preferredIm"]),
        "englishIm": str(DEFAULT_CONFIG["englishIm"]),
        "englishProcesses": list(DEFAULT_CONFIG["englishProcesses"]),
        "englishClasses": list(DEFAULT_CONFIG["englishClasses"]),
        "englishTitlePatterns": list(DEFAULT_CONFIG["englishTitlePatterns"]),
        "englishLayers": list(DEFAULT_CONFIG["englishLayers"]),
    }
    try:
        if not os.path.isfile(path):
            save_config(cfg, path)
            return cfg
        if os.path.getsize(path) > MAX_CONFIG_BYTES:
            return cfg
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return cfg
        if isinstance(data.get("enabled"), bool):
            cfg["enabled"] = data["enabled"]
        if isinstance(data.get("restoreOnLeave"), bool):
            cfg["restoreOnLeave"] = data["restoreOnLeave"]
        if isinstance(data.get("detectPasswordPrompt"), bool):
            cfg["detectPasswordPrompt"] = data["detectPasswordPrompt"]
        if isinstance(data.get("isolateTerminalTabs"), bool):
            cfg["isolateTerminalTabs"] = data["isolateTerminalTabs"]
        if isinstance(data.get("preferredIm"), str):
            pref = clean_im_id(data["preferredIm"])
            cfg["preferredIm"] = pref if pref and not is_direct_english_im(pref) else ""
        if isinstance(data.get("englishIm"), str):
            eng = clean_im_id(data["englishIm"])
            cfg["englishIm"] = eng if eng and is_direct_english_im(eng) else ""
        cfg["englishProcesses"] = normalize_rule_list(
            data.get("englishProcesses"), DEFAULT_CONFIG["englishProcesses"]
        )
        cfg["englishClasses"] = normalize_rule_list(
            data.get("englishClasses"), DEFAULT_CONFIG["englishClasses"]
        )
        cfg["englishTitlePatterns"] = normalize_rule_list(
            data.get("englishTitlePatterns"), DEFAULT_CONFIG["englishTitlePatterns"]
        )
        cfg["englishLayers"] = normalize_rule_list(
            data.get("englishLayers"), DEFAULT_CONFIG["englishLayers"]
        )
    except Exception:
        pass
    return cfg


def save_config(cfg: dict[str, Any], path: str = CONFIG_PATH) -> None:
    try:
        parent = os.path.dirname(path)
        os.makedirs(parent, exist_ok=True)
        tmp_path = f"{path}.{os.getpid()}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_path, path)
    except Exception:
        pass


def is_direct_english_im(im_name: str) -> bool:
    name = (im_name or "").strip().lower()
    return not name or name.startswith("keyboard-")


def short_im_label(im_id: str, label: str, display_name: str) -> str:
    cleaned_label = clean_str(label, 6)
    if is_direct_english_im(im_id):
        if cleaned_label and len(cleaned_label) <= 4:
            return cleaned_label.upper()
        suffix = im_id.split("-", 1)[1] if "-" in im_id else "EN"
        return clean_str(suffix, 4).upper() or "EN"
    if cleaned_label and len(cleaned_label) <= 4:
        return cleaned_label
    fallback = clean_str(display_name or im_id, 4)
    return fallback[:2] if len(fallback) > 2 else fallback


def parse_full_group_info(data: Any) -> tuple[str, list[dict[str, Any]]]:
    """Parses Fcitx5 Controller1 FullInputMethodGroupInfo tuple/list data."""
    if not isinstance(data, (list, tuple)) or len(data) < 5:
        return ("", [])
    default_im = clean_im_id(data[1])
    raw_items = data[4]
    if not isinstance(raw_items, (list, tuple)):
        return (default_im, [])

    seen: set[str] = set()
    ims: list[dict[str, Any]] = []
    for entry in raw_items:
        if not isinstance(entry, (list, tuple)) or len(entry) < 6:
            continue
        im_id = clean_im_id(entry[0])
        if not im_id or im_id in seen:
            continue
        seen.add(im_id)
        name = clean_str(entry[1], 48)
        native_name = clean_str(entry[2], 48)
        label = clean_str(entry[4], 12)
        lang = clean_str(entry[5], 16)
        display_name = native_name or name or im_id
        ims.append(
            {
                "id": im_id,
                "name": display_name,
                "label": short_im_label(im_id, label, display_name),
                "lang": lang,
                "isEnglish": is_direct_english_im(im_id),
            }
        )
        if len(ims) >= MAX_IMS:
            break
    return (default_im, ims)


def parse_fcitx_profile_text(raw: str, group_name: str = "") -> tuple[str, list[dict[str, Any]]]:
    """Fallback parser for ~/.config/fcitx5/profile when D-Bus info is unavailable."""
    groups: dict[str, dict[str, Any]] = {}
    group_order: list[str] = []
    section = ""
    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if section == "GroupOrder":
            if val:
                group_order.append(val)
        elif section.startswith("Groups/"):
            parts = section.split("/")
            grp_idx = parts[1] if len(parts) >= 2 else ""
            if not grp_idx:
                continue
            grp = groups.setdefault(grp_idx, {"name": "", "default": "", "items": []})
            if len(parts) == 2:
                if key == "Name":
                    grp["name"] = val
                elif key == "DefaultIM":
                    grp["default"] = clean_im_id(val)
            elif len(parts) == 4 and parts[2] == "Items" and key == "Name":
                try:
                    item_idx = int(parts[3])
                except ValueError:
                    item_idx = len(grp["items"])
                im_id = clean_im_id(val)
                if im_id:
                    grp["items"].append((item_idx, im_id))

    selected: dict[str, Any] | None = None
    target_name = group_name or (group_order[0] if group_order else "")
    if target_name:
        for grp in groups.values():
            if grp["name"] == target_name:
                selected = grp
                break
    if selected is None and groups:
        first_key = sorted(groups.keys(), key=lambda x: int(x) if x.isdigit() else 9999)[0]
        selected = groups[first_key]
    if selected is None:
        return ("", [])

    seen: set[str] = set()
    ims: list[dict[str, Any]] = []
    for _idx, im_id in sorted(selected["items"], key=lambda x: x[0]):
        if im_id in seen:
            continue
        seen.add(im_id)
        ims.append(
            {
                "id": im_id,
                "name": im_id,
                "label": short_im_label(im_id, "", im_id),
                "lang": "",
                "isEnglish": is_direct_english_im(im_id),
            }
        )
        if len(ims) >= MAX_IMS:
            break
    return (selected["default"], ims)


def default_fcitx_profile_path() -> str:
    fcitx_home = os.environ.get("FCITX_CONFIG_HOME", "").strip()
    if fcitx_home:
        return os.path.join(os.path.expanduser(fcitx_home), "profile")
    xdg_home = os.environ.get("XDG_CONFIG_HOME", "").strip() or os.path.expanduser("~/.config")
    return os.path.join(os.path.expanduser(xdg_home), "fcitx5", "profile")


def is_terminal_window(win: dict[str, Any]) -> bool:
    tags = win.get("tags") or []
    if isinstance(tags, list):
        for tag in tags:
            if str(tag).lower().startswith("terminal"):
                return True
    wclass = str(win.get("class") or "").strip().lower()
    iclass = str(win.get("initialClass") or "").strip().lower()
    return wclass in TERMINAL_CLASSES or iclass in TERMINAL_CLASSES


def layer_matches_rules(layer_name: str, rules: list[str]) -> bool:
    ll = (layer_name or "").strip().lower()
    if not ll:
        return False
    for rule in rules:
        rl = rule.lower()
        if rl and (ll == rl or ll.startswith(rl)):
            return True
    return False


def match_rule(
    cfg: dict[str, Any],
    *,
    session_locked: bool,
    active_layers: set[str],
    window_class: str,
    window_title: str,
    terminal_process: str,
    password_prompt: bool,
    is_terminal: bool = False,
) -> tuple[str, str]:
    """Returns (rule_type, rule_detail) or ("", "") if no rule matches."""
    if session_locked:
        return ("session_lock", "session")

    layer_rules = cfg.get("englishLayers", [])
    for layer in sorted(active_layers):
        if layer_matches_rules(layer, layer_rules):
            return ("layer", clean_str(layer, 48))

    if cfg.get("detectPasswordPrompt", True) and password_prompt:
        return ("password_prompt", clean_str(terminal_process or "tty", 48))

    proc_l = terminal_process.strip().lower()
    if proc_l:
        for rule in cfg.get("englishProcesses", []):
            if proc_l == rule.lower():
                return ("process", clean_str(terminal_process, 48))

    class_l = window_class.strip().lower()
    if class_l:
        for rule in cfg.get("englishClasses", []):
            rl = rule.lower()
            if class_l == rl or (rl == "pinentry" and class_l.startswith("pinentry")):
                return ("class", clean_str(window_class, 48))

    # Avoid hijacking web browsers, editors, chat apps, or terminals whose page
    # or document titles happen to mention "polkit" / "pinentry" / etc.
    title_l = window_title.strip().lower()
    if title_l and not is_terminal and class_l not in TITLE_RULE_EXCLUDED_CLASSES:
        for rule in cfg.get("englishTitlePatterns", []):
            rl = rule.lower()
            if rl and rl in title_l:
                return ("title", clean_str(rule, 48))

    return ("", "")


def tty_path_from_nr(tty_nr: int) -> str:
    if tty_nr <= 0:
        return ""
    major = (tty_nr >> 8) & 0xFFF
    minor = (tty_nr & 0xFF) | ((tty_nr >> 12) & 0xFFF00)
    if major == 136:
        return f"/dev/pts/{minor}"
    return ""


def is_tty_password_prompt(tty_path: str) -> bool:
    """Detects cooked/canonical no-echo password prompts (ICANON && !ECHO).

    Full-screen TUIs (nvim, yazi, agy, zsh, bash readline) run in raw mode
    with ICANON=False and ECHO=False, so requiring ICANON=True avoids false
    positives while accurately detecting sudo, su, passwd, ssh, gpg, read -s.
    """
    if not tty_path or not tty_path.startswith("/dev/pts/"):
        return False
    fd = -1
    try:
        fd = os.open(tty_path, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
        attrs = termios.tcgetattr(fd)
        lflag = attrs[3]
        return bool(lflag & termios.ICANON) and not bool(lflag & termios.ECHO)
    except Exception:
        return False
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except Exception:
                pass


def text_ends_with_password_prompt(screen_text: str, *, skip_chrome: bool = False) -> bool:
    """Checks whether the active prompt line at the bottom of a remote terminal
    matches a strict CLI password prompt (e.g. `[sudo] password for user:`)."""
    if not screen_text:
        return False
    lines = [line.strip() for line in screen_text.splitlines() if line.strip()]
    if not lines:
        return False

    # Inspect from bottom up, skipping optional bottom multiplexer status/chrome
    # rows (at most 2 rows) and checking at most 2 candidate prompt lines.
    checked = 0
    skipped_chrome = 0
    for line in reversed(lines[-8:]):
        if skip_chrome and skipped_chrome < 2:
            if CHROME_LINE_RE.match(line) or (
                line.startswith("[") and "] " in line and not line.lower().startswith("[sudo]")
            ):
                skipped_chrome += 1
                continue
            # Split pane chrome lines often contain vertical box-drawing borders.
            if "│" in line or "┃" in line:
                # Extract the rightmost or active segment only if it matches strictly.
                segments = [seg.strip() for seg in re.split(r"[│┃]", line) if seg.strip()]
                if any(REMOTE_PASSWORD_PROMPT_RE.match(seg) for seg in segments):
                    return True
                skipped_chrome += 1
                continue
        if REMOTE_PASSWORD_PROMPT_RE.match(line):
            return True
        checked += 1
        if checked >= 2:
            break
    return False


def read_proc_stat(pid: int) -> tuple[str, int, int, int, int] | None:
    """Returns (comm, ppid, pgrp, tty_nr, tpgid) for a PID."""
    try:
        with open(f"/proc/{pid}/stat", "r", encoding="utf-8", errors="replace") as fh:
            st = fh.read()
        lp = st.find("(")
        rp = st.rfind(")")
        if lp < 0 or rp < 0:
            return None
        comm = st[lp + 1 : rp]
        rest = st[rp + 2 :].split()
        if len(rest) < 6:
            return None
        ppid = int(rest[1])
        pgrp = int(rest[2])
        tty_nr = int(rest[4])
        tpgid = int(rest[5])
        return (comm, ppid, pgrp, tty_nr, tpgid)
    except Exception:
        return None


def read_proc_cmdline(pid: int) -> list[str]:
    if pid <= 0:
        return []
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            return [p.decode("utf-8", "replace") for p in fh.read(1024).split(b"\x00") if p]
    except Exception:
        return []


def normalize_proc_name(raw_name: str, pid: int = 0, argv: list[str] | None = None) -> str:
    name = clean_str(os.path.basename(raw_name.strip().lstrip("-")), 48)
    if name in ("python", "python3", "node", "ruby", "perl"):
        parts = argv if argv is not None else read_proc_cmdline(pid)
        if len(parts) >= 2 and not parts[1].startswith("-"):
            script = clean_str(os.path.basename(parts[1]), 48)
            if script:
                return script
    return name


def kitty_socket_path(terminal_pid: int) -> str:
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "")
    if not runtime_dir or terminal_pid <= 0:
        return ""
    for candidate in (
        os.path.join(runtime_dir, f"omarchy-kitty-{terminal_pid}"),
        os.path.join(runtime_dir, f"kitty-{terminal_pid}"),
    ):
        if os.path.exists(candidate):
            return candidate
    return ""


def _kitty_rpc(sock_path: str, cmd: str, payload: dict[str, Any] | None = None) -> Any:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(0.15)
    try:
        sock.connect(sock_path)
        body: dict[str, Any] = {"cmd": cmd, "version": [0, 26, 0]}
        if payload is not None:
            body["payload"] = payload
        req = json.dumps(body).encode("utf-8")
        sock.sendall(b"\x1bP@kitty-cmd" + req + b"\x1b\\")
        chunks: list[bytes] = []
        total = 0
        while total < 524288:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if chunk.endswith(b"\x1b\\") or b"\x1b\\" in chunk:
                break
        buf = b"".join(chunks)
        prefix = b"\x1bP@kitty-cmd"
        start = buf.find(prefix)
        end = buf.rfind(b"\x1b\\")
        if start < 0 or end <= start:
            return None
        resp = json.loads(buf[start + len(prefix) : end].decode("utf-8", "replace"))
        if not resp.get("ok"):
            return None
        return resp.get("data")
    except Exception:
        return None
    finally:
        try:
            sock.close()
        except Exception:
            pass


def query_kitty_active(terminal_pid: int) -> tuple[str, str, str, int, list[str], str] | None:
    """Queries Kitty's UNIX socket for (proc_name, tty_path, context_id, fg_pid, argv, win_title)."""
    sock_path = kitty_socket_path(terminal_pid)
    if not sock_path:
        return None
    raw_data = _kitty_rpc(sock_path, "ls")
    if not isinstance(raw_data, str):
        return None
    try:
        data = json.loads(raw_data)
    except Exception:
        return None
    if not isinstance(data, list) or not data:
        return None

    osw = next((w for w in data if w.get("is_focused")), None) or next(
        (w for w in data if w.get("is_active")), data[0]
    )
    tabs = osw.get("tabs") or []
    if not tabs:
        return None
    tab = next((t for t in tabs if t.get("is_focused")), None) or next(
        (t for t in tabs if t.get("is_active")), tabs[0]
    )
    wins = tab.get("windows") or []
    if not wins:
        return None
    win = next((w for w in wins if w.get("is_focused")), None) or next(
        (w for w in wins if w.get("is_active")), wins[0]
    )

    osw_id = osw.get("id", 0)
    tab_id = tab.get("id", 0)
    win_id = win.get("id", 0)
    context_id = f"kitty:{osw_id}:{tab_id}:{win_id}"
    win_title = clean_str(win.get("title") or tab.get("title") or "", 80)

    fg_list = win.get("foreground_processes") or []
    fg_pid = int(win.get("pid") or 0)
    proc_name = ""
    argv: list[str] = []
    if isinstance(fg_list, list) and fg_list:
        fg = fg_list[-1]
        fg_pid = int(fg.get("pid") or fg_pid)
        cmdline = fg.get("cmdline") or []
        if isinstance(cmdline, list) and cmdline:
            argv = [str(x) for x in cmdline]
            proc_name = normalize_proc_name(argv[0], fg_pid, argv)

    tty_path = ""
    if fg_pid > 0:
        st = read_proc_stat(fg_pid)
        if st:
            if not proc_name:
                proc_name = normalize_proc_name(st[0], fg_pid)
            tty_path = tty_path_from_nr(st[3])
    return (proc_name, tty_path, context_id, fg_pid, argv, win_title)


def query_kitty_screen_text(terminal_pid: int) -> str:
    sock_path = kitty_socket_path(terminal_pid)
    if not sock_path:
        return ""
    data = _kitty_rpc(sock_path, "get-text", {"extent": "screen", "ansi": False})
    return data if isinstance(data, str) else ""


def herdr_socket_path() -> str:
    cfg_path = os.environ.get("HERDR_CONFIG_PATH", "").strip()
    if cfg_path:
        candidate = os.path.join(os.path.dirname(os.path.expanduser(cfg_path)), "herdr.sock")
        if os.path.exists(candidate):
            return candidate
    candidate = os.path.expanduser("~/.config/herdr/herdr.sock")
    return candidate if os.path.exists(candidate) else ""


def _herdr_rpc(sock_path: str, method: str, params: dict[str, Any], timeout: float = 0.15) -> Any:
    if not sock_path or not os.path.exists(sock_path):
        return None
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(sock_path)
        req = json.dumps({"id": "im", "method": method, "params": params}) + "\n"
        sock.sendall(req.encode("utf-8"))
        chunks: list[bytes] = []
        total = 0
        while total < 262144:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if b"\n" in chunk:
                break
        if not chunks:
            return None
        first_line = b"".join(chunks).decode("utf-8", "replace").splitlines()[0]
        resp = json.loads(first_line)
        if not isinstance(resp, dict) or "error" in resp:
            return None
        return resp.get("result")
    except Exception:
        return None
    finally:
        try:
            sock.close()
        except Exception:
            pass


def is_remote_herdr_client(argv: list[str], win_title: str) -> bool:
    for arg in argv[1:]:
        if arg in ("--remote", "--machine") or arg.startswith(("--remote=", "--machine=")):
            return True
    # Herdr prefixes the terminal title with `<hostname>: [<idx>] <workspace>`.
    if ": [" in win_title and LOCAL_HOSTNAME:
        host_prefix = win_title.split(": [", 1)[0].strip().lower()
        if host_prefix and host_prefix != LOCAL_HOSTNAME:
            return True
    return False


def query_herdr_active(
    fg_pid: int, argv: list[str], win_title: str
) -> tuple[str, str, str, bool, str, str] | None:
    """Queries Herdr's UNIX socket API for the active pane.

    Returns (proc_name, tty_path, context_id, is_remote, herdr_sock, pane_id)
    or None if Herdr API is unavailable.
    """
    remote = is_remote_herdr_client(argv, win_title)
    sock_candidates: list[str] = []
    if remote and fg_pid > 0:
        sock_candidates.extend(sorted(glob.glob(f"/tmp/herdr-remote-{fg_pid}-*.sock")))
    elif not remote:
        local_sock = herdr_socket_path()
        if local_sock:
            sock_candidates.append(local_sock)

    for sock_path in sock_candidates:
        result = _herdr_rpc(sock_path, "pane.process_info", {})
        if not isinstance(result, dict):
            continue
        pinfo = result.get("process_info")
        if not isinstance(pinfo, dict):
            continue
        pane_id = clean_str(pinfo.get("pane_id") or "", 32)
        shell_pid = int(pinfo.get("shell_pid") or 0)
        fg_list = pinfo.get("foreground_processes") or []

        proc_name = ""
        target_pid = shell_pid
        if isinstance(fg_list, list) and fg_list:
            fg = fg_list[-1]
            if isinstance(fg, dict):
                target_pid = int(fg.get("pid") or shell_pid)
                fg_argv = fg.get("argv") if isinstance(fg.get("argv"), list) else None
                raw_name = str(fg.get("name") or (fg_argv[0] if fg_argv else ""))
                proc_name = normalize_proc_name(
                    raw_name,
                    0 if remote else target_pid,
                    [str(x) for x in fg_argv] if fg_argv else None,
                )

        tty_path = ""
        if not remote and target_pid > 0:
            st = read_proc_stat(target_pid)
            if st is None and shell_pid > 0 and shell_pid != target_pid:
                st = read_proc_stat(shell_pid)
            if st is not None:
                if not proc_name:
                    proc_name = normalize_proc_name(st[0], target_pid)
                tty_path = tty_path_from_nr(st[3])

        ctx_prefix = "herdr-remote" if remote else "herdr"
        ctx_id = f"{ctx_prefix}:{pane_id}" if pane_id else ""
        return (proc_name, tty_path, ctx_id, remote, sock_path, pane_id)

    return None


def query_herdr_pane_text(sock_path: str, pane_id: str) -> str:
    if not sock_path or not pane_id:
        return ""
    res = _herdr_rpc(
        sock_path,
        "pane.read",
        {"pane_id": pane_id, "source": "visible", "lines": 6},
    )
    if isinstance(res, dict):
        read_obj = res.get("read")
        if isinstance(read_obj, dict) and isinstance(read_obj.get("text"), str):
            return read_obj["text"]
    return ""


def query_proc_tree_active(terminal_pid: int) -> tuple[str, str, str, int]:
    """Walks /proc children of terminal_pid to find (proc_name, tty_path, context_id, fg_pid)."""
    if terminal_pid <= 0:
        return ("", "", "", 0)
    children: dict[int, list[int]] = {}
    procs: dict[int, tuple[str, int, int, int, int]] = {}
    try:
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            pid = int(entry)
            st = read_proc_stat(pid)
            if st is None:
                continue
            procs[pid] = st
            children.setdefault(st[1], []).append(pid)
    except Exception:
        return ("", "", "", 0)

    candidates: list[tuple[int, int, int, str, str, int]] = []

    def walk(pid: int, depth: int) -> None:
        st = procs.get(pid)
        if st is None:
            return
        comm, _ppid, pgrp, tty_nr, tpgid = st
        tty_path = tty_path_from_nr(tty_nr)
        if depth > 0 and tty_path:
            is_fg = 1 if (tpgid > 0 and pgrp == tpgid) else 0
            name = normalize_proc_name(comm, pid)
            not_shell = 0 if name.lower() in SHELL_NAMES else 1
            candidates.append((is_fg, not_shell, depth, name, tty_path, pid))
        for child in children.get(pid, ()):
            walk(child, depth + 1)

    walk(terminal_pid, 0)
    if not candidates:
        return ("", "", "", 0)
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    best = candidates[-1]
    ctx = f"tty:{best[4]}" if best[4] else ""
    return (best[3], best[4], ctx, best[5])


def query_tmux_active() -> tuple[str, str, str] | None:
    try:
        res = subprocess.run(
            ["tmux", "display-message", "-p", "#{pane_current_command}\t#{pane_tty}\t#{pane_id}"],
            capture_output=True,
            text=True,
            timeout=0.2,
            check=False,
        )
        if res.returncode != 0:
            return None
        parts = res.stdout.strip().split("\t")
        if not parts or not parts[0]:
            return None
        cmd = clean_str(parts[0], 48)
        tty = parts[1].strip() if len(parts) > 1 else ""
        pane_id = clean_str(parts[2], 32) if len(parts) > 2 else ""
        ctx = f"tmux:{pane_id}" if pane_id else (f"tty:{tty}" if tty else "")
        return (cmd, tty, ctx)
    except Exception:
        return None


def inspect_terminal(
    terminal_pid: int,
    *,
    window_title: str = "",
    detect_password_prompt: bool = True,
) -> tuple[str, bool, str, bool]:
    """Returns (foreground_process_name, is_password_prompt, context_id, is_kitty)."""
    kitty_info = query_kitty_active(terminal_pid)
    is_kitty = kitty_info is not None
    fg_pid = 0
    fg_argv: list[str] = []
    effective_title = window_title

    if kitty_info is not None:
        proc_name, tty_path, context_id, fg_pid, fg_argv, kitty_title = kitty_info
        if kitty_title:
            effective_title = kitty_title
    else:
        proc_name, tty_path, context_id, fg_pid = query_proc_tree_active(terminal_pid)
        if fg_pid > 0:
            fg_argv = read_proc_cmdline(fg_pid)

    is_remote = False
    herdr_sock = ""
    herdr_pane_id = ""

    if proc_name.lower() == "herdr":
        herdr_info = query_herdr_active(fg_pid, fg_argv, effective_title)
        if herdr_info is not None:
            h_proc, h_tty, h_ctx, h_remote, herdr_sock, herdr_pane_id = herdr_info
            if h_proc:
                proc_name = h_proc
            tty_path = h_tty
            if h_ctx:
                context_id = f"{context_id}|{h_ctx}" if context_id else h_ctx
            is_remote = h_remote
        elif is_remote_herdr_client(fg_argv, effective_title):
            is_remote = True
            # Remote herdr without local API access: distinguish tabs via title.
            if effective_title:
                context_id = (
                    f"{context_id}|herdr-remote:{clean_str(effective_title, 48)}"
                    if context_id
                    else f"herdr-remote:{clean_str(effective_title, 48)}"
                )

    if proc_name.lower() == "tmux" or proc_name.lower().startswith("tmux:"):
        tmux_info = query_tmux_active()
        if tmux_info is not None:
            tmux_cmd, tmux_tty, tmux_ctx = tmux_info
            proc_name = tmux_cmd
            tty_path = tmux_tty
            if tmux_ctx:
                context_id = f"{context_id}|{tmux_ctx}" if context_id else tmux_ctx

    if proc_name.lower() in REMOTE_SESSION_PROCS:
        is_remote = True

    is_pw = is_tty_password_prompt(tty_path) if (detect_password_prompt and tty_path) else False

    # For remote terminal sessions (`herdr --remote`, `ssh`, etc.) where local
    # termios cannot observe the remote PTY's ECHO flag, check whether the
    # active bottom prompt line matches a strict CLI password prompt.
    if detect_password_prompt and not is_pw and is_remote:
        if herdr_sock and herdr_pane_id:
            pane_text = query_herdr_pane_text(herdr_sock, herdr_pane_id)
            if text_ends_with_password_prompt(pane_text, skip_chrome=False):
                is_pw = True
        elif is_kitty:
            screen_text = query_kitty_screen_text(terminal_pid)
            if text_ends_with_password_prompt(screen_text, skip_chrome=True):
                is_pw = True

    return (clean_str(proc_name, 48), is_pw, clean_str(context_id, 96), is_kitty)


class HyprlandClient:
    def __init__(self) -> None:
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
        runtime = os.environ.get("XDG_RUNTIME_DIR", "")
        base = os.path.join(runtime, "hypr", sig) if sig and runtime else ""
        self.cmd_sock_path = os.path.join(base, ".socket.sock") if base else ""
        self.ev_sock_path = os.path.join(base, ".socket2.sock") if base else ""
        self.ev_sock: socket.socket | None = None
        self._ev_buf = ""

    def connect_events(self) -> bool:
        self.close_events()
        if not self.ev_sock_path or not os.path.exists(self.ev_sock_path):
            return False
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(1.0)
            sock.connect(self.ev_sock_path)
            sock.setblocking(False)
            self.ev_sock = sock
            self._ev_buf = ""
            return True
        except Exception:
            self.close_events()
            return False

    def close_events(self) -> None:
        if self.ev_sock is not None:
            try:
                self.ev_sock.close()
            except Exception:
                pass
            self.ev_sock = None

    def read_events(self) -> list[tuple[str, str]]:
        if self.ev_sock is None:
            return []
        try:
            chunk = self.ev_sock.recv(65536)
            if not chunk:
                self.close_events()
                return []
            self._ev_buf += chunk.decode("utf-8", "replace")
        except BlockingIOError:
            return []
        except Exception:
            self.close_events()
            return []

        events: list[tuple[str, str]] = []
        while "\n" in self._ev_buf:
            line, self._ev_buf = self._ev_buf.split("\n", 1)
            if ">>" in line:
                name, payload = line.split(">>", 1)
                events.append((name.strip(), payload))
        return events

    def query_json(self, command: str) -> Any:
        if not self.cmd_sock_path or not os.path.exists(self.cmd_sock_path):
            return None
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(0.3)
        try:
            sock.connect(self.cmd_sock_path)
            sock.sendall(command.encode("utf-8"))
            chunks: list[bytes] = []
            total = 0
            while total < 1048576:
                data = sock.recv(65536)
                if not data:
                    break
                chunks.append(data)
                total += len(data)
            return json.loads(b"".join(chunks).decode("utf-8", "replace"))
        except Exception:
            return None
        finally:
            try:
                sock.close()
            except Exception:
                pass

    def active_window(self) -> dict[str, Any]:
        data = self.query_json("j/activewindow")
        return data if isinstance(data, dict) else {}

    def active_layers(self) -> set[str]:
        data = self.query_json("j/layers")
        layers: set[str] = set()
        if not isinstance(data, dict):
            return layers
        for monitor in data.values():
            if not isinstance(monitor, dict):
                continue
            levels = monitor.get("levels") or {}
            if not isinstance(levels, dict):
                continue
            for items in levels.values():
                if not isinstance(items, list):
                    continue
                for item in items:
                    ns = str(item.get("namespace") or "").strip() if isinstance(item, dict) else ""
                    if ns:
                        layers.add(ns)
        return layers


class FcitxController:
    """Controls Fcitx5 via persistent Gio D-Bus (<0.2ms) with CLI fallback."""

    def __init__(self) -> None:
        self._bus: Any = None
        if Gio is not None:
            try:
                self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            except Exception:
                self._bus = None

    def _dbus_call(self, method: str, args: Any = None, timeout_ms: int = 250) -> Any:
        if self._bus is None or Gio is None:
            return None
        try:
            res = self._bus.call_sync(
                FCITX_BUS,
                FCITX_PATH,
                FCITX_IFACE,
                method,
                args,
                None,
                Gio.DBusCallFlags.NO_AUTO_START,
                timeout_ms,
                None,
            )
            return res.unpack()
        except Exception:
            return None

    def query(self) -> tuple[bool, int, str]:
        """Returns (available, state_int, current_im_name)."""
        if self._bus is not None:
            st = self._dbus_call("State")
            if st is not None:
                state = int(st[0])
                cur = self._dbus_call("CurrentInputMethod")
                im_name = clean_im_id(cur[0]) if cur else ""
                return (True, state, im_name)
        try:
            r_state = subprocess.run(
                ["fcitx5-remote"],
                capture_output=True,
                text=True,
                timeout=0.4,
                check=False,
            )
            if r_state.returncode != 0:
                return (False, 0, "")
            state = int((r_state.stdout or "0").strip() or "0")
            r_name = subprocess.run(
                ["fcitx5-remote", "-n"],
                capture_output=True,
                text=True,
                timeout=0.4,
                check=False,
            )
            im_name = clean_im_id(r_name.stdout.strip()) if r_name.returncode == 0 else ""
            return (True, state, im_name)
        except Exception:
            return (False, 0, "")

    def list_group_ims(self) -> tuple[str, list[dict[str, Any]]]:
        """Returns (group_default_im, available_ims) for the active Fcitx5 group."""
        group_name = ""
        if self._bus is not None and GLib is not None:
            grp = self._dbus_call("CurrentInputMethodGroup")
            if grp and isinstance(grp[0], str):
                group_name = clean_str(grp[0], 64)
            if group_name:
                info = self._dbus_call(
                    "FullInputMethodGroupInfo",
                    GLib.Variant("(s)", (group_name,)),
                )
                if info is not None:
                    parsed = parse_full_group_info(info)
                    if parsed[1]:
                        return parsed

        try:
            if not group_name:
                r_grp = subprocess.run(
                    [
                        "busctl",
                        "--user",
                        "--timeout=0.4s",
                        "--json=short",
                        "call",
                        FCITX_BUS,
                        FCITX_PATH,
                        FCITX_IFACE,
                        "CurrentInputMethodGroup",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=0.5,
                    check=False,
                )
                if r_grp.returncode == 0 and r_grp.stdout.strip():
                    grp_data = json.loads(r_grp.stdout).get("data")
                    if isinstance(grp_data, list) and grp_data and isinstance(grp_data[0], str):
                        group_name = clean_str(grp_data[0], 64)
            if group_name:
                r_info = subprocess.run(
                    [
                        "busctl",
                        "--user",
                        "--timeout=0.4s",
                        "--json=short",
                        "call",
                        FCITX_BUS,
                        FCITX_PATH,
                        FCITX_IFACE,
                        "FullInputMethodGroupInfo",
                        "s",
                        group_name,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=0.5,
                    check=False,
                )
                if r_info.returncode == 0 and r_info.stdout.strip():
                    parsed = parse_full_group_info(json.loads(r_info.stdout).get("data"))
                    if parsed[1]:
                        return parsed
        except Exception:
            pass

        try:
            profile_path = default_fcitx_profile_path()
            if os.path.isfile(profile_path) and os.path.getsize(profile_path) <= MAX_CONFIG_BYTES:
                with open(profile_path, "r", encoding="utf-8", errors="replace") as fh:
                    return parse_fcitx_profile_text(fh.read(), group_name)
        except Exception:
            pass
        return ("", [])

    def set_im(self, im_name: str) -> None:
        target = clean_im_id(im_name)
        if not target:
            return
        if self._bus is not None and GLib is not None:
            if self._dbus_call("SetCurrentIM", GLib.Variant("(s)", (target,))) is not None:
                return
        try:
            subprocess.run(
                ["fcitx5-remote", "-s", target],
                capture_output=True,
                timeout=0.4,
                check=False,
            )
        except Exception:
            pass

    def _deactivate(self) -> None:
        if self._bus is not None:
            if self._dbus_call("Deactivate") is not None:
                return
        try:
            subprocess.run(["fcitx5-remote", "-c"], capture_output=True, timeout=0.4, check=False)
        except Exception:
            pass

    def _activate(self) -> None:
        if self._bus is not None:
            if self._dbus_call("Activate") is not None:
                return
        try:
            subprocess.run(["fcitx5-remote", "-o"], capture_output=True, timeout=0.4, check=False)
        except Exception:
            pass

    def set_english(self, english_im: str = "") -> None:
        target = clean_im_id(english_im)
        if target and is_direct_english_im(target):
            self.set_im(target)
            avail, _state, cur = self.query()
            if avail and cur == target:
                return
        self._deactivate()

    def restore_im(self, im_name: str) -> None:
        target = clean_im_id(im_name)
        if target and not is_direct_english_im(target):
            # Switch directly via SetCurrentIM first so multi-Chinese-IM setups
            # don't flash Fcitx5's DefaultIM before landing on the desired IM.
            self.set_im(target)
            avail, state, cur = self.query()
            if avail and state in (1, 2) and cur == target:
                return
        self._activate()
        if target and not is_direct_english_im(target):
            avail, _state, cur = self.query()
            if avail and cur and cur != target:
                self.set_im(target)

    def toggle(self) -> None:
        if self._bus is not None:
            if self._dbus_call("Toggle") is not None:
                return
        try:
            subprocess.run(["fcitx5-remote", "-t"], capture_output=True, timeout=0.4, check=False)
        except Exception:
            pass


def _lru_set(mapping: dict[str, str], key: str, value: str, limit: int = MAX_TRACKED_CONTEXTS) -> None:
    if not key:
        return
    if key in mapping:
        del mapping[key]
    mapping[key] = value
    while len(mapping) > limit:
        oldest = next(iter(mapping))
        del mapping[oldest]


class AutoSwitchDaemon:
    def __init__(self) -> None:
        self.cfg = load_config()
        self.hypr = HyprlandClient()
        self.fcitx = FcitxController()
        self.running = True

        self.session_locked = False
        self.active_layers: set[str] = set()
        self.window: dict[str, Any] = {}
        self.window_addr = ""
        self.window_class = ""
        self.window_title = ""
        self.window_pid = 0
        self.is_terminal = False
        self.is_kitty = False
        self.terminal_process = ""
        self.terminal_context_id = ""
        self.password_prompt = False

        self.fcitx_available = False
        self.fcitx_state = 0
        self.current_im = ""
        self.available_ims: list[dict[str, Any]] = []
        self.group_default_im = ""
        self.last_non_english_im = ""

        self.matched_rule_type = ""
        self.matched_rule_detail = ""
        self.active_rule_key = ""
        self.last_switch_reason = ""

        # Track the last active OS window & terminal tab/pane context so switches
        # between Kitty/Herdr tabs or tmux panes inside the same OS window isolate IMs.
        self.last_window_addr = ""
        self.last_context_key = ""

        # Map context_key (window_addr or window_addr|terminal_context_id) ->
        # saved non-English IM to restore when an English rule clears.
        self.restore_per_context: dict[str, str] = {}
        # Map context_key -> per-tab/pane user IM state (e.g. "pinyin", "rime",
        # or "keyboard-us") for Kitty/Herdr tabs & tmux panes sharing one Fcitx5 IC.
        self.pane_im_state: dict[str, str] = {}
        # Modal/overlay restore (for polkit/lock overlays).
        self.modal_restore_im = ""
        self.pending_settle_at = 0.0
        self._last_emitted_json = ""
        self._stdin_buf = ""

    def current_context_key(self) -> str:
        if not self.window_addr:
            return ""
        if self.is_terminal and self.terminal_context_id:
            return f"{self.window_addr}|{self.terminal_context_id}"
        return self.window_addr

    def _im_ids(self) -> set[str]:
        return {str(item.get("id") or "") for item in self.available_ims if item.get("id")}

    def _im_entry(self, im_id: str) -> dict[str, Any] | None:
        for item in self.available_ims:
            if item.get("id") == im_id:
                return item
        return None

    def _is_known_or_unlisted(self, im_id: str) -> bool:
        if not im_id:
            return False
        ids = self._im_ids()
        return not ids or im_id in ids

    def resolve_english_im(self) -> str:
        pinned = clean_im_id(self.cfg.get("englishIm", ""))
        if pinned and is_direct_english_im(pinned) and self._is_known_or_unlisted(pinned):
            return pinned
        return ""

    def resolve_active_im(self, saved_im: str = "") -> str:
        """Determines which non-English IM to switch to or restore."""
        pinned = clean_im_id(self.cfg.get("preferredIm", ""))
        if pinned and not is_direct_english_im(pinned) and self._is_known_or_unlisted(pinned):
            return pinned

        saved = clean_im_id(saved_im)
        if saved and not is_direct_english_im(saved) and self._is_known_or_unlisted(saved):
            return saved

        last = clean_im_id(self.last_non_english_im)
        if last and not is_direct_english_im(last) and self._is_known_or_unlisted(last):
            return last

        grp_def = clean_im_id(self.group_default_im)
        if grp_def and not is_direct_english_im(grp_def) and self._is_known_or_unlisted(grp_def):
            return grp_def

        for item in self.available_ims:
            im_id = str(item.get("id") or "")
            if im_id and not is_direct_english_im(im_id):
                return im_id
        return ""

    def _record_current_im(self, im_name: str, *, record_pane: bool = False) -> None:
        cleaned = clean_im_id(im_name)
        if cleaned and not is_direct_english_im(cleaned):
            self.last_non_english_im = cleaned
        if (
            record_pane
            and self.is_terminal
            and self.terminal_context_id
            and not self.active_rule_key
            and self.pending_settle_at == 0.0
            and cleaned
        ):
            _lru_set(self.pane_im_state, self.current_context_key(), cleaned)

    def emit_state(self, force: bool = False) -> None:
        ctx_key = self.current_context_key()
        saved_target = ""
        if self.cfg.get("restoreOnLeave", True):
            if self.modal_restore_im:
                saved_target = self.modal_restore_im
            elif ctx_key and ctx_key in self.restore_per_context:
                saved_target = self.restore_per_context[ctx_key]
        will_restore = bool(saved_target)
        restore_target_id = self.resolve_active_im(saved_target) if will_restore else ""
        restore_entry = self._im_entry(restore_target_id) if restore_target_id else None
        restore_target_name = (
            str(restore_entry.get("name") or restore_target_id)
            if restore_entry
            else restore_target_id
        )

        cur_entry = self._im_entry(self.current_im)
        cur_name = str(cur_entry.get("name") or "") if cur_entry else ""
        cur_label = str(cur_entry.get("label") or "") if cur_entry else ""

        payload = {
            "enabled": bool(self.cfg["enabled"]),
            "restoreOnLeave": bool(self.cfg["restoreOnLeave"]),
            "detectPasswordPrompt": bool(self.cfg["detectPasswordPrompt"]),
            "isolateTerminalTabs": bool(self.cfg["isolateTerminalTabs"]),
            "fcitxAvailable": self.fcitx_available,
            "currentIm": self.current_im,
            "currentImName": cur_name,
            "currentImLabel": cur_label,
            "isChinese": self.fcitx_available
            and self.fcitx_state in (1, 2)
            and not is_direct_english_im(self.current_im),
            "availableIms": self.available_ims,
            "preferredIm": self.cfg.get("preferredIm", ""),
            "englishIm": self.cfg.get("englishIm", ""),
            "lastNonEnglishIm": self.last_non_english_im,
            "restoreTargetName": restore_target_name,
            "windowClass": self.window_class,
            "windowTitle": self.window_title,
            "isTerminal": self.is_terminal,
            "terminalProcess": self.terminal_process,
            "terminalContext": self.terminal_context_id,
            "passwordPrompt": self.password_prompt,
            "ruleActive": bool(self.cfg["enabled"] and self.matched_rule_type),
            "ruleType": self.matched_rule_type if self.cfg["enabled"] else "",
            "ruleDetail": self.matched_rule_detail if self.cfg["enabled"] else "",
            "lastSwitchReason": self.last_switch_reason,
            "willRestore": will_restore,
            "englishProcesses": self.cfg["englishProcesses"],
            "englishClasses": self.cfg["englishClasses"],
            "configPath": CONFIG_PATH,
        }
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        if force or encoded != self._last_emitted_json:
            self._last_emitted_json = encoded
            sys.stdout.write(encoded + "\n")
            sys.stdout.flush()

    def refresh_fcitx(self, *, record_pane: bool = False) -> None:
        avail, state, im = self.fcitx.query()
        self.fcitx_available = avail
        self.fcitx_state = state
        self.current_im = im
        if avail and state in (1, 2):
            self._record_current_im(im, record_pane=record_pane)

    def refresh_ims(self) -> None:
        default_im, ims = self.fcitx.list_group_ims()
        if ims:
            self.available_ims = ims
            self.group_default_im = default_im
            if not self.last_non_english_im and default_im and not is_direct_english_im(default_im):
                self.last_non_english_im = default_im

    def refresh_window(self) -> bool:
        win = self.hypr.active_window()
        old_addr = self.window_addr
        self.window = win
        self.window_addr = str(win.get("address") or "")
        self.window_class = clean_str(win.get("class") or win.get("initialClass") or "", 64)
        self.window_title = clean_str(win.get("title") or "", 80)
        self.window_pid = int(win.get("pid") or 0)
        self.is_terminal = is_terminal_window(win) if self.window_addr else False
        if not self.is_terminal:
            self.is_kitty = False
            self.terminal_process = ""
            self.terminal_context_id = ""
            self.password_prompt = False
        return self.window_addr != old_addr

    def refresh_terminal_state(self) -> None:
        if self.is_terminal and self.window_pid > 0:
            proc, is_pw, ctx_id, is_kitty = inspect_terminal(
                self.window_pid,
                window_title=self.window_title,
                detect_password_prompt=bool(self.cfg.get("detectPasswordPrompt", True)),
            )
            self.terminal_process = proc
            self.password_prompt = is_pw
            self.terminal_context_id = ctx_id
            self.is_kitty = is_kitty
        else:
            self.is_kitty = False
            self.terminal_process = ""
            self.terminal_context_id = ""
            self.password_prompt = False

    def evaluate_and_apply(self, *, allow_switch: bool = True) -> None:
        rule_type, rule_detail = match_rule(
            self.cfg,
            session_locked=self.session_locked,
            active_layers=self.active_layers,
            window_class=self.window_class,
            window_title=self.window_title,
            terminal_process=self.terminal_process,
            password_prompt=self.password_prompt,
            is_terminal=self.is_terminal,
        )
        self.matched_rule_type = rule_type
        self.matched_rule_detail = rule_detail

        ctx_key = self.current_context_key()

        if not self.cfg.get("enabled", True):
            self.active_rule_key = ""
            self.last_window_addr = self.window_addr
            self.last_context_key = ctx_key
            self.emit_state()
            return

        is_modal_rule = rule_type in ("layer", "session_lock")
        new_key = (
            f"{rule_type}:{rule_detail}"
            if is_modal_rule
            else (f"{ctx_key}|{rule_type}:{rule_detail}" if rule_type else "")
        )

        if not allow_switch:
            self.emit_state()
            return

        prev_win = self.last_window_addr
        prev_ctx = self.last_context_key
        prev_rule_key = self.active_rule_key
        same_window_tab_switch = bool(
            self.cfg.get("isolateTerminalTabs", True)
            and self.is_terminal
            and self.window_addr
            and self.window_addr == prev_win
            and prev_ctx
            and ctx_key
            and ctx_key != prev_ctx
        )

        if same_window_tab_switch:
            # Kitty/Herdr tabs & tmux panes share a single Fcitx5 input context
            # inside the OS window, so Fcitx5 still holds `prev_ctx`'s live IM now.
            self.refresh_fcitx(record_pane=False)
            if (
                not prev_rule_key
                and self.fcitx_available
                and self.fcitx_state in (1, 2)
                and self.current_im
            ):
                _lru_set(self.pane_im_state, prev_ctx, self.current_im)

            self.active_rule_key = new_key
            self.last_window_addr = self.window_addr
            self.last_context_key = ctx_key

            if self.fcitx_available and self.fcitx_state in (1, 2):
                if new_key:
                    if not is_direct_english_im(self.current_im):
                        self.fcitx.set_english(self.resolve_english_im())
                        self.last_switch_reason = f"tab_rule:{rule_type}:{rule_detail}"
                        self.refresh_fcitx(record_pane=False)
                else:
                    desired_im = self.pane_im_state.get(ctx_key, "")
                    if not desired_im and ctx_key in self.restore_per_context:
                        desired_im = self.restore_per_context.pop(ctx_key)
                    if desired_im and not is_direct_english_im(desired_im):
                        if self.current_im != desired_im:
                            self.fcitx.restore_im(desired_im)
                            self.last_switch_reason = f"tab_restore:{desired_im}"
                            self.refresh_fcitx(record_pane=False)
                    else:
                        if not is_direct_english_im(self.current_im):
                            self.fcitx.set_english(self.resolve_english_im())
                            self.last_switch_reason = "tab_isolate:english"
                            self.refresh_fcitx(record_pane=False)
                        if self.current_im:
                            _lru_set(self.pane_im_state, ctx_key, self.current_im)
            self.emit_state()
            return

        self.last_window_addr = self.window_addr
        self.last_context_key = ctx_key

        if new_key != prev_rule_key:
            self.active_rule_key = new_key

            self.refresh_fcitx(record_pane=False)
            if new_key:
                # Entered a matched English-only rule context.
                if (
                    self.fcitx_available
                    and self.fcitx_state in (1, 2)
                    and not is_direct_english_im(self.current_im)
                ):
                    if is_modal_rule:
                        if not self.modal_restore_im:
                            self.modal_restore_im = self.current_im
                    elif ctx_key:
                        if ctx_key not in self.restore_per_context:
                            _lru_set(self.restore_per_context, ctx_key, self.current_im)
                        if self.is_terminal and self.terminal_context_id:
                            _lru_set(self.pane_im_state, ctx_key, self.current_im)
                    self.fcitx.set_english(self.resolve_english_im())
                    self.last_switch_reason = f"rule:{rule_type}:{rule_detail}"
                    self.refresh_fcitx(record_pane=False)
            else:
                # Left a rule context: ONLY restore if closing a modal overlay OR
                # leaving a rule inside the SAME context (e.g. quitting vim/sudo),
                # never hijack an unrelated OS window focus change.
                if self.cfg.get("restoreOnLeave", True) and self.fcitx_available:
                    saved_im = ""
                    if prev_rule_key.startswith(("layer:", "session_lock:")) and self.modal_restore_im:
                        saved_im = self.modal_restore_im
                        self.modal_restore_im = ""
                    elif ctx_key and ctx_key == prev_ctx and ctx_key in self.restore_per_context:
                        saved_im = self.restore_per_context.pop(ctx_key)

                    if (
                        saved_im
                        and self.fcitx_state in (1, 2)
                        and is_direct_english_im(self.current_im)
                    ):
                        target_im = self.resolve_active_im(saved_im)
                        self.fcitx.restore_im(target_im)
                        self.last_switch_reason = f"restore:{target_im}"
                        self.refresh_fcitx(record_pane=True)
        elif not new_key:
            # Clear stale restore state if we returned to a non-rule context
            # whose rule already ended while unfocused, so it won't fire later.
            if ctx_key and ctx_key != prev_ctx:
                self.restore_per_context.pop(ctx_key, None)
            if (
                self.is_terminal
                and self.terminal_context_id
                and self.fcitx_available
                and self.fcitx_state in (1, 2)
                and self.current_im
            ):
                _lru_set(self.pane_im_state, ctx_key, self.current_im)

        self.emit_state()

    def handle_command(self, raw_line: str) -> None:
        line = raw_line.strip()
        if not line:
            return
        try:
            msg = json.loads(line)
        except Exception:
            return
        if not isinstance(msg, dict):
            return
        cmd = str(msg.get("cmd") or "")

        if cmd == "set_enabled":
            self.cfg["enabled"] = bool(msg.get("value"))
            if not self.cfg["enabled"]:
                self.restore_per_context.clear()
                self.modal_restore_im = ""
                self.active_rule_key = ""
            save_config(self.cfg)
            self.refresh_fcitx(record_pane=False)
            self.evaluate_and_apply(allow_switch=self.cfg["enabled"])
        elif cmd == "set_restore_on_leave":
            self.cfg["restoreOnLeave"] = bool(msg.get("value"))
            if not self.cfg["restoreOnLeave"]:
                self.restore_per_context.clear()
                self.modal_restore_im = ""
            save_config(self.cfg)
            self.emit_state(force=True)
        elif cmd == "set_detect_password_prompt":
            self.cfg["detectPasswordPrompt"] = bool(msg.get("value"))
            save_config(self.cfg)
            self.refresh_terminal_state()
            self.evaluate_and_apply(allow_switch=True)
        elif cmd == "set_isolate_terminal_tabs":
            self.cfg["isolateTerminalTabs"] = bool(msg.get("value"))
            if not self.cfg["isolateTerminalTabs"]:
                self.pane_im_state.clear()
            save_config(self.cfg)
            self.emit_state(force=True)
        elif cmd == "toggle_im":
            self.refresh_fcitx(record_pane=False)
            if self.fcitx_available and not is_direct_english_im(self.current_im):
                self._record_current_im(self.current_im)
                self.fcitx.set_english(self.resolve_english_im())
                self.last_switch_reason = "manual:toggle_english"
            elif self.fcitx_available:
                target = self.resolve_active_im()
                if target:
                    self.fcitx.restore_im(target)
                    self.last_switch_reason = f"manual:toggle:{target}"
                else:
                    self.fcitx.toggle()
                    self.last_switch_reason = "manual:toggle"
            else:
                self.fcitx.toggle()
            self.refresh_fcitx(record_pane=True)
            ctx_key = self.current_context_key()
            if not self.active_rule_key and ctx_key:
                self.restore_per_context.pop(ctx_key, None)
            self.emit_state(force=True)
        elif cmd == "set_im":
            target = clean_im_id(msg.get("value") or "")
            if target:
                if is_direct_english_im(target):
                    self.fcitx.set_english(target)
                else:
                    self._record_current_im(target)
                    self.fcitx.restore_im(target)
                self.last_switch_reason = f"manual:set:{target}"
                self.refresh_fcitx(record_pane=True)
                ctx_key = self.current_context_key()
                if not self.active_rule_key and ctx_key:
                    self.restore_per_context.pop(ctx_key, None)
                self.emit_state(force=True)
        elif cmd == "cycle_im":
            if not self.available_ims:
                self.refresh_ims()
            self.refresh_fcitx(record_pane=False)
            ids = [str(item.get("id") or "") for item in self.available_ims if item.get("id")]
            if len(ids) >= 2:
                try:
                    idx = ids.index(self.current_im)
                    next_im = ids[(idx + 1) % len(ids)]
                except ValueError:
                    next_im = ids[0]
                if is_direct_english_im(next_im):
                    self.fcitx.set_english(next_im)
                else:
                    self._record_current_im(next_im)
                    self.fcitx.restore_im(next_im)
                self.last_switch_reason = f"manual:cycle:{next_im}"
                self.refresh_fcitx(record_pane=True)
                ctx_key = self.current_context_key()
                if not self.active_rule_key and ctx_key:
                    self.restore_per_context.pop(ctx_key, None)
                self.emit_state(force=True)
            else:
                self.fcitx.toggle()
                self.refresh_fcitx(record_pane=True)
                self.emit_state(force=True)
        elif cmd == "set_preferred_im":
            raw_val = msg.get("value")
            target = clean_im_id(raw_val or "") if isinstance(raw_val, str) else ""
            if not target:
                self.cfg["preferredIm"] = ""
            elif not is_direct_english_im(target) and self._is_known_or_unlisted(target):
                self.cfg["preferredIm"] = target
                self._record_current_im(target)
            save_config(self.cfg)
            self.emit_state(force=True)
        elif cmd == "set_english_im":
            raw_val = msg.get("value")
            target = clean_im_id(raw_val or "") if isinstance(raw_val, str) else ""
            if not target:
                self.cfg["englishIm"] = ""
            elif is_direct_english_im(target) and self._is_known_or_unlisted(target):
                self.cfg["englishIm"] = target
            save_config(self.cfg)
            self.emit_state(force=True)
        elif cmd == "refresh_ims":
            self.refresh_ims()
            self.emit_state(force=True)
        elif cmd == "toggle_process_rule":
            val = clean_str(msg.get("value") or "", 48)
            if val:
                lst = list(self.cfg["englishProcesses"])
                lower = val.lower()
                existing = [x for x in lst if x.lower() == lower]
                if existing:
                    lst = [x for x in lst if x.lower() != lower]
                elif len(lst) < MAX_RULES_PER_LIST:
                    lst.append(val)
                self.cfg["englishProcesses"] = lst
                save_config(self.cfg)
                self.evaluate_and_apply(allow_switch=True)
        elif cmd == "toggle_class_rule":
            val = clean_str(msg.get("value") or "", 64)
            if val:
                lst = list(self.cfg["englishClasses"])
                lower = val.lower()
                existing = [x for x in lst if x.lower() == lower]
                if existing:
                    lst = [x for x in lst if x.lower() != lower]
                elif len(lst) < MAX_RULES_PER_LIST:
                    lst.append(val)
                self.cfg["englishClasses"] = lst
                save_config(self.cfg)
                self.evaluate_and_apply(allow_switch=True)
        elif cmd == "reset_defaults":
            self.cfg["englishProcesses"] = list(DEFAULT_CONFIG["englishProcesses"])
            self.cfg["englishClasses"] = list(DEFAULT_CONFIG["englishClasses"])
            self.cfg["englishTitlePatterns"] = list(DEFAULT_CONFIG["englishTitlePatterns"])
            self.cfg["englishLayers"] = list(DEFAULT_CONFIG["englishLayers"])
            save_config(self.cfg)
            self.evaluate_and_apply(allow_switch=True)
        elif cmd == "set_session_locked":
            self.session_locked = bool(msg.get("value"))
            self.evaluate_and_apply(allow_switch=True)
        elif cmd == "im_state_hint":
            # `Commons.InputMethodState` polls Fcitx5 every 500ms, so its hint
            # can lag behind fast tab/window switches. Verify directly against
            # live Fcitx5 instead of blindly overwriting `pane_im_state`.
            hinted = clean_im_id(msg.get("current") or "")
            if hinted:
                if self.pending_settle_at == 0.0:
                    self.refresh_fcitx(record_pane=False)
                if not self.fcitx_available:
                    self.fcitx_available = True
                    self.current_im = hinted
                    self.fcitx_state = 1 if is_direct_english_im(hinted) else 2
                    self._record_current_im(hinted, record_pane=False)
                if not self._im_entry(self.current_im or hinted):
                    self.refresh_ims()
                self.emit_state()
        elif cmd == "refresh":
            self.refresh_ims()
            self.refresh_window()
            self.refresh_terminal_state()
            self.refresh_fcitx(record_pane=True)
            self.evaluate_and_apply(allow_switch=True)

    def read_stdin_commands(self) -> bool:
        try:
            chunk = os.read(sys.stdin.fileno(), 65536)
        except BlockingIOError:
            return True
        except Exception:
            return False
        if not chunk:
            return False
        self._stdin_buf += chunk.decode("utf-8", "replace")
        while "\n" in self._stdin_buf:
            line, self._stdin_buf = self._stdin_buf.split("\n", 1)
            self.handle_command(line)
        return True

    def _terminal_poll_interval(self) -> float:
        return KITTY_POLL_SECONDS if self.is_kitty else TERMINAL_POLL_SECONDS

    def run(self) -> None:
        os.set_blocking(sys.stdin.fileno(), False)
        self.hypr.connect_events()
        self.active_layers = self.hypr.active_layers()
        self.refresh_ims()
        self.refresh_window()
        self.refresh_terminal_state()
        self.refresh_fcitx(record_pane=True)
        self.evaluate_and_apply(allow_switch=True)
        self.emit_state(force=True)

        last_reconnect = 0.0
        last_term_scan = time.monotonic()

        while self.running:
            now = time.monotonic()
            if self.hypr.ev_sock is None and now - last_reconnect > 2.0:
                last_reconnect = now
                if self.hypr.connect_events():
                    self.active_layers = self.hypr.active_layers()
                    self.refresh_window()
                    self.refresh_terminal_state()
                    self.evaluate_and_apply(allow_switch=True)

            fds: list[Any] = [sys.stdin.fileno()]
            if self.hypr.ev_sock is not None:
                fds.append(self.hypr.ev_sock)

            poll_interval = self._terminal_poll_interval()
            timeout: float | None = None
            if self.pending_settle_at > 0:
                timeout = max(0.01, self.pending_settle_at - now)
            elif self.is_terminal and self.cfg.get("enabled", True) and not self.session_locked:
                elapsed = now - last_term_scan
                timeout = max(0.015, poll_interval - elapsed)
            elif self.hypr.ev_sock is None:
                timeout = 2.0

            try:
                readable, _, _ = select.select(fds, [], [], timeout)
            except InterruptedError:
                continue
            except Exception:
                break

            now = time.monotonic()

            if sys.stdin.fileno() in readable:
                if not self.read_stdin_commands():
                    break

            if self.hypr.ev_sock is not None and self.hypr.ev_sock in readable:
                events = self.hypr.read_events()
                window_changed = False
                title_changed = False
                relevant_layer_changed = False
                layer_rules = self.cfg.get("englishLayers", [])
                for ev_name, ev_payload in events:
                    if ev_name in ("activewindowv2", "activewindow", "workspacev2"):
                        window_changed = True
                    elif ev_name in ("windowtitlev2", "windowtitle"):
                        title_changed = True
                    elif ev_name == "openlayer":
                        ns = ev_payload.strip()
                        if ns and layer_matches_rules(ns, layer_rules):
                            self.active_layers.add(ns)
                            relevant_layer_changed = True
                    elif ev_name == "closelayer":
                        ns = ev_payload.strip()
                        if ns and (ns in self.active_layers or layer_matches_rules(ns, layer_rules)):
                            self.active_layers.discard(ns)
                            relevant_layer_changed = True

                if window_changed:
                    changed_addr = self.refresh_window()
                    self.refresh_terminal_state()
                    last_term_scan = now
                    if changed_addr:
                        # Wait briefly for Fcitx5 to settle focus on the new OS window.
                        self.pending_settle_at = now + FOCUS_SETTLE_SECONDS
                        self.evaluate_and_apply(allow_switch=False)
                    elif self.pending_settle_at == 0.0:
                        self.evaluate_and_apply(allow_switch=True)
                elif title_changed:
                    self.refresh_window()
                    self.refresh_terminal_state()
                    last_term_scan = now
                    # Never bypass pending focus settle — switching early would
                    # hit the previous window's Fcitx5 input context!
                    self.evaluate_and_apply(allow_switch=(self.pending_settle_at == 0.0))
                elif relevant_layer_changed:
                    # Resync live layers so a missed closelayer can never stick.
                    self.active_layers = self.hypr.active_layers()
                    self.evaluate_and_apply(allow_switch=(self.pending_settle_at == 0.0))

            if self.pending_settle_at > 0 and now >= self.pending_settle_at:
                self.pending_settle_at = 0.0
                self.refresh_terminal_state()
                self.refresh_fcitx(record_pane=False)
                self.evaluate_and_apply(allow_switch=True)

            poll_interval = self._terminal_poll_interval()
            if (
                self.is_terminal
                and self.cfg.get("enabled", True)
                and not self.session_locked
                and self.pending_settle_at == 0.0
                and now - last_term_scan >= poll_interval
            ):
                last_term_scan = now
                old_proc = self.terminal_process
                old_pw = self.password_prompt
                old_ctx = self.terminal_context_id
                self.refresh_terminal_state()
                if (
                    self.terminal_process != old_proc
                    or self.password_prompt != old_pw
                    or self.terminal_context_id != old_ctx
                ):
                    self.evaluate_and_apply(allow_switch=True)

        self.hypr.close_events()


def main() -> int:
    daemon = AutoSwitchDaemon()

    def _stop(_signum: int, _frame: Any) -> None:
        daemon.running = False
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        daemon.run()
    except SystemExit:
        daemon.hypr.close_events()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
