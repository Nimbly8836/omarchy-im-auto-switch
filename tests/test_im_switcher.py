#!/usr/bin/env python3
"""Unit and regression tests for leat_lk.im-auto-switch."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PLUGIN_DIR)

import im_switcher  # noqa: E402


class FakeFcitxController:
    """In-memory Fcitx5 controller double for testing multi-IM workflows."""

    def __init__(self, ims: list[dict[str, object]], default_im: str, initial: str) -> None:
        self.ims = ims
        self.default_im = default_im
        self.current = initial
        self.available = True
        self.calls: list[tuple[str, str]] = []

    def query(self) -> tuple[bool, int, str]:
        if not self.available:
            return (False, 0, "")
        state = 1 if self.ims and self.current == self.ims[0]["id"] else 2
        return (True, state, self.current)

    def list_group_ims(self) -> tuple[str, list[dict[str, object]]]:
        return (self.default_im, list(self.ims))

    def set_im(self, im_name: str) -> None:
        self.calls.append(("set_im", im_name))
        self.current = im_name

    def set_english(self, english_im: str = "") -> None:
        self.calls.append(("set_english", english_im))
        if english_im:
            self.current = english_im
        elif self.ims:
            self.current = str(self.ims[0]["id"])

    def restore_im(self, im_name: str) -> None:
        self.calls.append(("restore_im", im_name))
        if im_name:
            self.current = im_name
        else:
            self.current = self.default_im

    def toggle(self) -> None:
        self.calls.append(("toggle", ""))
        if im_switcher.is_direct_english_im(self.current):
            self.current = self.default_im
        else:
            self.current = str(self.ims[0]["id"])


def make_multi_im_daemon(
    initial_im: str = "rime",
    preferred_im: str = "",
    english_im: str = "",
) -> tuple[im_switcher.AutoSwitchDaemon, FakeFcitxController]:
    ims = [
        {"id": "keyboard-us", "name": "English (US)", "label": "EN", "lang": "en", "isEnglish": True},
        {"id": "pinyin", "name": "拼音", "label": "拼", "lang": "zh_CN", "isEnglish": False},
        {"id": "rime", "name": "Rime", "label": "ㄓ", "lang": "zh", "isEnglish": False},
    ]
    daemon = im_switcher.AutoSwitchDaemon.__new__(im_switcher.AutoSwitchDaemon)
    daemon.cfg = {
        "enabled": True,
        "restoreOnLeave": True,
        "detectPasswordPrompt": True,
        "preferredIm": preferred_im,
        "englishIm": english_im,
        "englishProcesses": list(im_switcher.DEFAULT_CONFIG["englishProcesses"]),
        "englishClasses": list(im_switcher.DEFAULT_CONFIG["englishClasses"]),
        "englishTitlePatterns": list(im_switcher.DEFAULT_CONFIG["englishTitlePatterns"]),
        "englishLayers": list(im_switcher.DEFAULT_CONFIG["englishLayers"]),
    }
    daemon.hypr = im_switcher.HyprlandClient()
    fake = FakeFcitxController(ims=ims, default_im="pinyin", initial=initial_im)
    daemon.fcitx = fake  # type: ignore[assignment]
    daemon.running = True
    daemon.session_locked = False
    daemon.active_layers = set()
    daemon.window = {}
    daemon.window_addr = "0x1234"
    daemon.window_class = "kitty"
    daemon.window_title = ""
    daemon.window_pid = 0
    daemon.is_terminal = True
    daemon.terminal_process = "zsh"
    daemon.password_prompt = False
    daemon.fcitx_available = True
    daemon.fcitx_state = 2 if not im_switcher.is_direct_english_im(initial_im) else 1
    daemon.current_im = initial_im
    daemon.available_ims = list(ims)
    daemon.group_default_im = "pinyin"
    daemon.last_non_english_im = initial_im if not im_switcher.is_direct_english_im(initial_im) else ""
    daemon.matched_rule_type = ""
    daemon.matched_rule_detail = ""
    daemon.active_rule_key = ""
    daemon.restore_per_window = {}
    daemon.modal_restore_im = ""
    daemon.pending_settle_at = 0.0
    daemon._last_emitted_json = ""
    daemon._stdin_buf = ""
    daemon.emit_state = lambda force=False: None  # type: ignore[method-assign]
    return daemon, fake


class TestImSwitcherHelpers(unittest.TestCase):
    def test_clean_str_strips_controls_and_truncates(self) -> None:
        self.assertEqual(im_switcher.clean_str("vim\x00\n\t  test", 40), "vim test")
        truncated = im_switcher.clean_str("a" * 30, 10)
        self.assertEqual(len(truncated), 10)
        self.assertTrue(truncated.endswith("\u2026"))

    def test_clean_im_id_rejects_flags_and_spaces(self) -> None:
        self.assertEqual(im_switcher.clean_im_id("rime"), "rime")
        self.assertEqual(im_switcher.clean_im_id("-evil"), "")
        self.assertEqual(im_switcher.clean_im_id("bad im"), "")

    def test_normalize_rule_list_deduplicates_and_bounds(self) -> None:
        res = im_switcher.normalize_rule_list(["Vim", "vim", "  ", "nvim"], ["fallback"])
        self.assertEqual(res, ["Vim", "nvim"])
        self.assertEqual(im_switcher.normalize_rule_list("invalid", ["a"]), ["a"])

        huge = [f"proc-{i}" for i in range(im_switcher.MAX_RULES_PER_LIST + 50)]
        bounded = im_switcher.normalize_rule_list(huge, [])
        self.assertEqual(len(bounded), im_switcher.MAX_RULES_PER_LIST)

    def test_is_direct_english_im(self) -> None:
        self.assertTrue(im_switcher.is_direct_english_im(""))
        self.assertTrue(im_switcher.is_direct_english_im("keyboard-us"))
        self.assertTrue(im_switcher.is_direct_english_im("KEYBOARD-gb"))
        self.assertFalse(im_switcher.is_direct_english_im("pinyin"))
        self.assertFalse(im_switcher.is_direct_english_im("rime"))

    def test_parse_full_group_info_and_profile_fallback(self) -> None:
        dbus_data = [
            "Default",
            "pinyin",
            "us",
            {},
            [
                ["keyboard-us", "Keyboard - English (US)", "", "input-keyboard", "en", "en", "keyboard", True, "", {}],
                ["pinyin", "Pinyin", "拼音", "fcitx-pinyin", "拼", "zh_CN", "pinyin", True, "", {}],
                ["rime", "Rime", "", "fcitx-rime", "ㄓ", "zh", "rime", True, "", {}],
            ],
        ]
        default_im, ims = im_switcher.parse_full_group_info(dbus_data)
        self.assertEqual(default_im, "pinyin")
        self.assertEqual([x["id"] for x in ims], ["keyboard-us", "pinyin", "rime"])
        self.assertEqual(ims[1]["name"], "拼音")
        self.assertEqual(ims[1]["label"], "拼")
        self.assertEqual(ims[2]["name"], "Rime")
        self.assertEqual(ims[2]["label"], "ㄓ")

        profile = """
[Groups/0]
Name=Default
DefaultIM=rime

[Groups/0/Items/0]
Name=keyboard-us

[Groups/0/Items/1]
Name=pinyin

[Groups/0/Items/2]
Name=rime

[GroupOrder]
0=Default
"""
        p_default, p_ims = im_switcher.parse_fcitx_profile_text(profile)
        self.assertEqual(p_default, "rime")
        self.assertEqual([x["id"] for x in p_ims], ["keyboard-us", "pinyin", "rime"])

    def test_is_terminal_window(self) -> None:
        self.assertTrue(im_switcher.is_terminal_window({"class": "kitty"}))
        self.assertTrue(im_switcher.is_terminal_window({"initialClass": "org.omarchy.herdr"}))
        self.assertTrue(im_switcher.is_terminal_window({"class": "custom", "tags": ["terminal"]}))
        self.assertFalse(im_switcher.is_terminal_window({"class": "firefox"}))

    def test_match_rule_priority(self) -> None:
        cfg = dict(im_switcher.DEFAULT_CONFIG)

        self.assertEqual(
            im_switcher.match_rule(
                cfg,
                session_locked=True,
                active_layers={"omarchy-polkit"},
                window_class="Bitwarden",
                window_title="pinentry",
                terminal_process="vim",
                password_prompt=True,
            ),
            ("session_lock", "session"),
        )
        self.assertEqual(
            im_switcher.match_rule(
                cfg,
                session_locked=False,
                active_layers={"omarchy-polkit"},
                window_class="kitty",
                window_title="",
                terminal_process="vim",
                password_prompt=False,
            ),
            ("layer", "omarchy-polkit"),
        )
        self.assertEqual(
            im_switcher.match_rule(
                cfg,
                session_locked=False,
                active_layers=set(),
                window_class="kitty",
                window_title="",
                terminal_process="sudo",
                password_prompt=True,
            ),
            ("password_prompt", "sudo"),
        )
        self.assertEqual(
            im_switcher.match_rule(
                cfg,
                session_locked=False,
                active_layers=set(),
                window_class="kitty",
                window_title="",
                terminal_process="yazi",
                password_prompt=False,
            ),
            ("process", "yazi"),
        )
        self.assertEqual(
            im_switcher.match_rule(
                cfg,
                session_locked=False,
                active_layers=set(),
                window_class="pinentry-wayland",
                window_title="",
                terminal_process="",
                password_prompt=False,
            ),
            ("class", "pinentry-wayland"),
        )
        self.assertEqual(
            im_switcher.match_rule(
                cfg,
                session_locked=False,
                active_layers=set(),
                window_class="chromium",
                window_title="Authentication Required - System",
                terminal_process="",
                password_prompt=False,
            ),
            ("title", "authentication required"),
        )
        self.assertEqual(
            im_switcher.match_rule(
                cfg,
                session_locked=False,
                active_layers=set(),
                window_class="firefox",
                window_title="GitHub",
                terminal_process="",
                password_prompt=False,
            ),
            ("", ""),
        )

    def test_multi_im_auto_restore_preserves_exact_chinese_im(self) -> None:
        daemon, fake = make_multi_im_daemon(initial_im="rime", preferred_im="")

        # Entering nvim switches from rime -> English and saves rime
        daemon.terminal_process = "nvim"
        daemon.evaluate_and_apply(allow_switch=True)
        self.assertEqual(fake.current, "keyboard-us")
        self.assertEqual(daemon.restore_per_window.get("0x1234"), "rime")

        # Leaving nvim restores rime directly (not group default pinyin)
        daemon.terminal_process = "zsh"
        daemon.evaluate_and_apply(allow_switch=True)
        self.assertEqual(fake.current, "rime")
        self.assertEqual(fake.calls[-1], ("restore_im", "rime"))

    def test_multi_im_pinned_preferred_im_overrides_toggle_and_restore(self) -> None:
        daemon, fake = make_multi_im_daemon(initial_im="keyboard-us", preferred_im="rime")

        # Toggling from English activates pinned rime even though DefaultIM is pinyin
        daemon.handle_command(json.dumps({"cmd": "toggle_im"}))
        self.assertEqual(fake.current, "rime")

        # Toggling again goes back to English
        daemon.handle_command(json.dumps({"cmd": "toggle_im"}))
        self.assertEqual(fake.current, "keyboard-us")

        # Even if user temporarily switched to pinyin, pinned rime is restored on leave
        fake.current = "pinyin"
        daemon.current_im = "pinyin"
        daemon.terminal_process = "vim"
        daemon.evaluate_and_apply(allow_switch=True)
        self.assertEqual(fake.current, "keyboard-us")
        daemon.terminal_process = "zsh"
        daemon.evaluate_and_apply(allow_switch=True)
        self.assertEqual(fake.current, "rime")

    def test_multi_im_direct_set_and_cycle_commands(self) -> None:
        daemon, fake = make_multi_im_daemon(initial_im="keyboard-us")

        daemon.handle_command(json.dumps({"cmd": "set_im", "value": "rime"}))
        self.assertEqual(fake.current, "rime")
        self.assertEqual(daemon.last_non_english_im, "rime")

        # Toggle EN -> remembers rime -> toggle back restores rime
        daemon.handle_command(json.dumps({"cmd": "toggle_im"}))
        self.assertEqual(fake.current, "keyboard-us")
        daemon.handle_command(json.dumps({"cmd": "toggle_im"}))
        self.assertEqual(fake.current, "rime")

        # Cycle wraps rime -> keyboard-us -> pinyin -> rime
        daemon.handle_command(json.dumps({"cmd": "cycle_im"}))
        self.assertEqual(fake.current, "keyboard-us")
        daemon.handle_command(json.dumps({"cmd": "cycle_im"}))
        self.assertEqual(fake.current, "pinyin")
        daemon.handle_command(json.dumps({"cmd": "cycle_im"}))
        self.assertEqual(fake.current, "rime")

    def test_load_and_save_config_including_preferred_and_english_im(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = os.path.join(tmpdir, "im-auto-switch.json")
            cfg = im_switcher.load_config(cfg_path)
            self.assertTrue(os.path.isfile(cfg_path))
            self.assertTrue(cfg["enabled"])
            self.assertEqual(cfg["preferredIm"], "")
            self.assertEqual(cfg["englishIm"], "")

            cfg["enabled"] = False
            cfg["preferredIm"] = "rime"
            cfg["englishIm"] = "keyboard-us"
            cfg["englishProcesses"] = ["nvim", "yazi"]
            im_switcher.save_config(cfg, cfg_path)

            reloaded = im_switcher.load_config(cfg_path)
            self.assertFalse(reloaded["enabled"])
            self.assertEqual(reloaded["preferredIm"], "rime")
            self.assertEqual(reloaded["englishIm"], "keyboard-us")
            self.assertEqual(reloaded["englishProcesses"], ["nvim", "yazi"])

            # Invalid cross-assigned values are sanitized on load
            with open(cfg_path, "w", encoding="utf-8") as fh:
                json.dump({"preferredIm": "keyboard-us", "englishIm": "rime"}, fh)
            sanitized = im_switcher.load_config(cfg_path)
            self.assertEqual(sanitized["preferredIm"], "")
            self.assertEqual(sanitized["englishIm"], "")

    def test_i18n_catalogs_are_valid_json_and_aligned(self) -> None:
        i18n_dir = os.path.join(PLUGIN_DIR, "i18n")
        with open(os.path.join(i18n_dir, "en.json"), encoding="utf-8") as fh:
            en_keys = set(json.load(fh).keys())
        for filename in ("zh-CN.json", "zh-TW.json"):
            with open(os.path.join(i18n_dir, filename), encoding="utf-8") as fh:
                keys = set(json.load(fh).keys())
            self.assertEqual(keys, en_keys, f"{filename} keys mismatch en.json")


if __name__ == "__main__":
    unittest.main()
