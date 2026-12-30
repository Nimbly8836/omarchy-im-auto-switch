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


class TestImSwitcherHelpers(unittest.TestCase):
    def test_clean_str_strips_controls_and_truncates(self) -> None:
        self.assertEqual(im_switcher.clean_str("vim\x00\n\t  test", 40), "vim test")
        truncated = im_switcher.clean_str("a" * 30, 10)
        self.assertEqual(len(truncated), 10)
        self.assertTrue(truncated.endswith("\u2026"))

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

    def test_is_terminal_window(self) -> None:
        self.assertTrue(im_switcher.is_terminal_window({"class": "kitty"}))
        self.assertTrue(im_switcher.is_terminal_window({"initialClass": "org.omarchy.herdr"}))
        self.assertTrue(im_switcher.is_terminal_window({"class": "custom", "tags": ["terminal"]}))
        self.assertFalse(im_switcher.is_terminal_window({"class": "firefox"}))

    def test_match_rule_priority(self) -> None:
        cfg = dict(im_switcher.DEFAULT_CONFIG)

        # 1. Session lock highest priority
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

        # 2. Layer overlay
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

        # 3. Password prompt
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

        # 4. Terminal process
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

        # 5. Window class (including pinentry prefix)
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

        # 6. Title pattern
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

        # 7. No match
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

    def test_load_and_save_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = os.path.join(tmpdir, "im-auto-switch.json")
            cfg = im_switcher.load_config(cfg_path)
            self.assertTrue(os.path.isfile(cfg_path))
            self.assertTrue(cfg["enabled"])

            cfg["enabled"] = False
            cfg["englishProcesses"] = ["nvim", "yazi"]
            im_switcher.save_config(cfg, cfg_path)

            reloaded = im_switcher.load_config(cfg_path)
            self.assertFalse(reloaded["enabled"])
            self.assertEqual(reloaded["englishProcesses"], ["nvim", "yazi"])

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
