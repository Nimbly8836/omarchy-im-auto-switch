#!/usr/bin/env python3
"""Lightweight Hyprland + Fcitx5 auto-switcher daemon for leat_lk.im-auto-switch.

Uses Hyprland's native UNIX sockets (0% CPU when outside terminals), Kitty's
remote-control socket for exact active tab/pane process detection, /proc + tmux
fallback for other terminals, and termios ICANON && !ECHO detection for
terminal password prompts.
"""

from __future__ import annotations

import json
import os
import select
import signal
import socket
import subprocess
import sys
import termios
import time
from typing import Any

CONFIG_PATH = os.path.expanduser("~/.config/omarchy/im-auto-switch.json")
MAX_CONFIG_BYTES = 65536
MAX_RULES_PER_LIST = 120
MAX_STRING_LEN = 80
TERMINAL_POLL_SECONDS = 0.25
FOCUS_SETTLE_SECONDS = 0.06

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

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "restoreOnLeave": True,
    "detectPasswordPrompt": True,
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


def is_terminal_window(win: dict[str, Any]) -> bool:
    tags = win.get("tags") or []
    if isinstance(tags, list):
        for tag in tags:
            if str(tag).lower().startswith("terminal"):
                return True
    wclass = str(win.get("class") or "").strip().lower()
    iclass = str(win.get("initialClass") or "").strip().lower()
    return wclass in TERMINAL_CLASSES or iclass in TERMINAL_CLASSES


def match_rule(
    cfg: dict[str, Any],
    *,
    session_locked: bool,
    active_layers: set[str],
    window_class: str,
    window_title: str,
    terminal_process: str,
    password_prompt: bool,
) -> tuple[str, str]:
    """Returns (rule_type, rule_detail) or ("", "") if no rule matches."""
    if session_locked:
        return ("session_lock", "session")

    layer_rules = [x.lower() for x in cfg.get("englishLayers", [])]
    for layer in sorted(active_layers):
        ll = layer.lower()
        for rule in layer_rules:
            if ll == rule or ll.startswith(rule):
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

    title_l = window_title.strip().lower()
    if title_l:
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


def normalize_proc_name(raw_name: str, pid: int = 0) -> str:
    name = clean_str(os.path.basename(raw_name.strip().lstrip("-")), 48)
    if name in ("python", "python3", "node", "ruby", "perl") and pid > 0:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                parts = [p.decode("utf-8", "replace") for p in fh.read(512).split(b"\x00") if p]
            if len(parts) >= 2 and not parts[1].startswith("-"):
                script = clean_str(os.path.basename(parts[1]), 48)
                if script:
                    return script
        except Exception:
            pass
    return name


def query_kitty_active(terminal_pid: int) -> tuple[str, str] | None:
    """Queries Kitty's UNIX remote-control socket for the active pane process & TTY."""
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "")
    if not runtime_dir or terminal_pid <= 0:
        return None
    candidates = [
        os.path.join(runtime_dir, f"omarchy-kitty-{terminal_pid}"),
        os.path.join(runtime_dir, f"kitty-{terminal_pid}"),
    ]
    sock_path = next((p for p in candidates if os.path.exists(p)), "")
    if not sock_path:
        return None

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(0.15)
    try:
        sock.connect(sock_path)
        req = json.dumps({"cmd": "ls", "version": [0, 26, 0]}).encode("utf-8")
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
        data = json.loads(resp.get("data", "[]"))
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

        fg_list = win.get("foreground_processes") or []
        fg_pid = int(win.get("pid") or 0)
        proc_name = ""
        if isinstance(fg_list, list) and fg_list:
            # Prefer the last (deepest) non-empty foreground process entry.
            fg = fg_list[-1]
            fg_pid = int(fg.get("pid") or fg_pid)
            cmdline = fg.get("cmdline") or []
            if isinstance(cmdline, list) and cmdline:
                proc_name = normalize_proc_name(str(cmdline[0]), fg_pid)

        tty_path = ""
        if fg_pid > 0:
            st = read_proc_stat(fg_pid)
            if st:
                if not proc_name:
                    proc_name = normalize_proc_name(st[0], fg_pid)
                tty_path = tty_path_from_nr(st[3])
        return (proc_name, tty_path)
    except Exception:
        return None
    finally:
        try:
            sock.close()
        except Exception:
            pass


def query_proc_tree_active(terminal_pid: int) -> tuple[str, str]:
    """Walks /proc children of terminal_pid to find foreground PTY process."""
    if terminal_pid <= 0:
        return ("", "")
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
        return ("", "")

    candidates: list[tuple[int, int, int, str, str]] = []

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
            candidates.append((is_fg, not_shell, depth, name, tty_path))
        for child in children.get(pid, ()):
            walk(child, depth + 1)

    walk(terminal_pid, 0)
    if not candidates:
        return ("", "")
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    best = candidates[-1]
    return (best[3], best[4])


def query_tmux_active() -> tuple[str, str] | None:
    try:
        res = subprocess.run(
            ["tmux", "display-message", "-p", "#{pane_current_command}\t#{pane_tty}"],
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
        return (cmd, tty)
    except Exception:
        return None


def inspect_terminal(terminal_pid: int) -> tuple[str, bool]:
    """Returns (foreground_process_name, is_password_prompt)."""
    detected = query_kitty_active(terminal_pid)
    if detected is None:
        detected = query_proc_tree_active(terminal_pid)
    proc_name, tty_path = detected

    if proc_name.lower() == "tmux" or proc_name.lower().startswith("tmux:"):
        tmux_info = query_tmux_active()
        if tmux_info is not None:
            proc_name, tty_path = tmux_info

    is_pw = is_tty_password_prompt(tty_path) if tty_path else False
    return (clean_str(proc_name, 48), is_pw)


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
    def query(self) -> tuple[bool, int, str]:
        """Returns (available, state_int, current_im_name)."""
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
            im_name = clean_str(r_name.stdout.strip(), 48) if r_name.returncode == 0 else ""
            return (True, state, im_name)
        except Exception:
            return (False, 0, "")

    def set_english(self) -> None:
        try:
            subprocess.run(["fcitx5-remote", "-c"], capture_output=True, timeout=0.4, check=False)
        except Exception:
            pass

    def restore_im(self, im_name: str) -> None:
        try:
            subprocess.run(["fcitx5-remote", "-o"], capture_output=True, timeout=0.4, check=False)
            if im_name and not is_direct_english_im(im_name):
                avail, _state, cur = self.query()
                if avail and cur and cur != im_name:
                    subprocess.run(
                        ["fcitx5-remote", "-s", im_name],
                        capture_output=True,
                        timeout=0.4,
                        check=False,
                    )
        except Exception:
            pass

    def toggle(self) -> None:
        try:
            subprocess.run(["fcitx5-remote", "-t"], capture_output=True, timeout=0.4, check=False)
        except Exception:
            pass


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
        self.terminal_process = ""
        self.password_prompt = False

        self.fcitx_available = False
        self.fcitx_state = 0
        self.current_im = ""

        self.matched_rule_type = ""
        self.matched_rule_detail = ""
        self.active_rule_key = ""

        # Map window_addr -> saved Chinese IM name to restore when rule clears.
        self.restore_per_window: dict[str, str] = {}
        # Modal/overlay restore (for polkit/lock overlays).
        self.modal_restore_im = ""
        self.pending_settle_at = 0.0
        self._last_emitted_json = ""
        self._stdin_buf = ""

    def emit_state(self, force: bool = False) -> None:
        will_restore = bool(
            self.cfg.get("restoreOnLeave", True)
            and (
                (self.window_addr and self.window_addr in self.restore_per_window)
                or bool(self.modal_restore_im)
            )
        )
        payload = {
            "enabled": bool(self.cfg["enabled"]),
            "restoreOnLeave": bool(self.cfg["restoreOnLeave"]),
            "detectPasswordPrompt": bool(self.cfg["detectPasswordPrompt"]),
            "fcitxAvailable": self.fcitx_available,
            "currentIm": self.current_im,
            "isChinese": self.fcitx_available
            and self.fcitx_state == 2
            and not is_direct_english_im(self.current_im),
            "windowClass": self.window_class,
            "windowTitle": self.window_title,
            "isTerminal": self.is_terminal,
            "terminalProcess": self.terminal_process,
            "passwordPrompt": self.password_prompt,
            "ruleActive": bool(self.cfg["enabled"] and self.matched_rule_type),
            "ruleType": self.matched_rule_type if self.cfg["enabled"] else "",
            "ruleDetail": self.matched_rule_detail if self.cfg["enabled"] else "",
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

    def refresh_fcitx(self) -> None:
        avail, state, im = self.fcitx.query()
        self.fcitx_available = avail
        self.fcitx_state = state
        self.current_im = im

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
            self.terminal_process = ""
            self.password_prompt = False
        return self.window_addr != old_addr

    def refresh_terminal_state(self) -> None:
        if self.is_terminal and self.window_pid > 0:
            proc, is_pw = inspect_terminal(self.window_pid)
            self.terminal_process = proc
            self.password_prompt = is_pw
        else:
            self.terminal_process = ""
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
        )
        self.matched_rule_type = rule_type
        self.matched_rule_detail = rule_detail

        if not self.cfg.get("enabled", True):
            self.active_rule_key = ""
            self.emit_state()
            return

        is_modal_rule = rule_type in ("layer", "session_lock")
        new_key = (
            f"{rule_type}:{rule_detail}"
            if is_modal_rule
            else (f"{self.window_addr}|{rule_type}:{rule_detail}" if rule_type else "")
        )

        if not allow_switch:
            self.emit_state()
            return

        if new_key != self.active_rule_key:
            prev_key = self.active_rule_key
            self.active_rule_key = new_key

            self.refresh_fcitx()
            if new_key:
                # Entered a matched English-only rule context.
                if (
                    self.fcitx_available
                    and self.fcitx_state == 2
                    and not is_direct_english_im(self.current_im)
                ):
                    if is_modal_rule:
                        if not self.modal_restore_im:
                            self.modal_restore_im = self.current_im
                    elif self.window_addr:
                        self.restore_per_window.setdefault(self.window_addr, self.current_im)
                    self.fcitx.set_english()
                    self.refresh_fcitx()
            else:
                # Left a rule context (or focused a non-rule window).
                if self.cfg.get("restoreOnLeave", True) and self.fcitx_available:
                    target_im = ""
                    if prev_key.startswith(("layer:", "session_lock:")) and self.modal_restore_im:
                        target_im = self.modal_restore_im
                        self.modal_restore_im = ""
                    elif self.window_addr and self.window_addr in self.restore_per_window:
                        target_im = self.restore_per_window.pop(self.window_addr)

                    if target_im and self.fcitx_state == 1:
                        self.fcitx.restore_im(target_im)
                        self.refresh_fcitx()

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
                self.restore_per_window.clear()
                self.modal_restore_im = ""
                self.active_rule_key = ""
            save_config(self.cfg)
            self.refresh_fcitx()
            self.evaluate_and_apply(allow_switch=self.cfg["enabled"])
        elif cmd == "set_restore_on_leave":
            self.cfg["restoreOnLeave"] = bool(msg.get("value"))
            if not self.cfg["restoreOnLeave"]:
                self.restore_per_window.clear()
                self.modal_restore_im = ""
            save_config(self.cfg)
            self.emit_state(force=True)
        elif cmd == "set_detect_password_prompt":
            self.cfg["detectPasswordPrompt"] = bool(msg.get("value"))
            save_config(self.cfg)
            self.refresh_terminal_state()
            self.evaluate_and_apply(allow_switch=True)
        elif cmd == "toggle_im":
            self.fcitx.toggle()
            self.refresh_fcitx()
            # If the user manually toggled IM while in a non-rule state, clear stale restore.
            if not self.active_rule_key and self.window_addr:
                self.restore_per_window.pop(self.window_addr, None)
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
            hinted = clean_str(msg.get("current") or "", 48)
            if hinted:
                self.fcitx_available = True
                self.current_im = hinted
                self.fcitx_state = 1 if is_direct_english_im(hinted) else 2
                self.emit_state()
        elif cmd == "refresh":
            self.refresh_window()
            self.refresh_terminal_state()
            self.refresh_fcitx()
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

    def run(self) -> None:
        os.set_blocking(sys.stdin.fileno(), False)
        self.hypr.connect_events()
        self.active_layers = self.hypr.active_layers()
        self.refresh_window()
        self.refresh_terminal_state()
        self.refresh_fcitx()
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

            timeout: float | None = None
            if self.pending_settle_at > 0:
                timeout = max(0.01, self.pending_settle_at - now)
            elif self.is_terminal and self.cfg.get("enabled", True) and not self.session_locked:
                elapsed = now - last_term_scan
                timeout = max(0.02, TERMINAL_POLL_SECONDS - elapsed)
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
                layer_changed = False
                for ev_name, ev_payload in events:
                    if ev_name in ("activewindowv2", "activewindow", "workspacev2"):
                        window_changed = True
                    elif ev_name in ("windowtitlev2", "windowtitle"):
                        title_changed = True
                    elif ev_name == "openlayer":
                        ns = ev_payload.strip()
                        if ns:
                            self.active_layers.add(ns)
                            layer_changed = True
                    elif ev_name == "closelayer":
                        ns = ev_payload.strip()
                        if ns:
                            self.active_layers.discard(ns)
                            layer_changed = True

                if window_changed:
                    changed_addr = self.refresh_window()
                    self.refresh_terminal_state()
                    last_term_scan = now
                    if changed_addr:
                        # Let Fcitx5 process focus-in on the new window before switching.
                        self.pending_settle_at = now + FOCUS_SETTLE_SECONDS
                        self.evaluate_and_apply(allow_switch=False)
                    else:
                        self.evaluate_and_apply(allow_switch=True)
                elif title_changed:
                    self.refresh_window()
                    self.refresh_terminal_state()
                    last_term_scan = now
                    self.evaluate_and_apply(allow_switch=True)
                elif layer_changed:
                    self.evaluate_and_apply(allow_switch=True)

            if self.pending_settle_at > 0 and now >= self.pending_settle_at:
                self.pending_settle_at = 0.0
                self.refresh_terminal_state()
                self.refresh_fcitx()
                self.evaluate_and_apply(allow_switch=True)

            if (
                self.is_terminal
                and self.cfg.get("enabled", True)
                and not self.session_locked
                and self.pending_settle_at == 0.0
                and now - last_term_scan >= TERMINAL_POLL_SECONDS
            ):
                last_term_scan = now
                old_proc = self.terminal_process
                old_pw = self.password_prompt
                self.refresh_terminal_state()
                if self.terminal_process != old_proc or self.password_prompt != old_pw:
                    self.evaluate_and_apply(allow_switch=True)

        self.hypr.close_events()


def main() -> int:
    daemon = AutoSwitchDaemon()

    def _stop(_signum: int, _frame: Any) -> None:
        daemon.running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    daemon.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
