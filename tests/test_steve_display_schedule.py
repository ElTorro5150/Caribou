#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import tempfile
import unittest
import sys
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "steve-display-schedule.py"
spec = importlib.util.spec_from_file_location("steve_display_schedule", MODULE_PATH)
mod = importlib.util.module_from_spec(spec)
assert spec.loader is not None
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)


class ScheduleTests(unittest.TestCase):
    def at(self, hour, minute):
        return dt.datetime(2026, 10, 7, hour, minute)

    def test_default_day_schedule(self):
        s = mod.Schedule()
        self.assertFalse(mod.should_be_awake(s, self.at(7, 29)))
        self.assertTrue(mod.should_be_awake(s, self.at(7, 30)))
        self.assertTrue(mod.should_be_awake(s, self.at(19, 29)))
        self.assertFalse(mod.should_be_awake(s, self.at(19, 30)))

    def test_disabled_schedule_does_not_force_power(self):
        self.assertIsNone(mod.should_be_awake(mod.Schedule(enabled=False), self.at(3, 0)))

    def test_overnight_schedule(self):
        s = mod.Schedule(True, 19, 30, 7, 30)
        self.assertTrue(mod.should_be_awake(s, self.at(23, 0)))
        self.assertTrue(mod.should_be_awake(s, self.at(6, 0)))
        self.assertFalse(mod.should_be_awake(s, self.at(12, 0)))

    def test_equal_times_means_always_awake(self):
        s = mod.Schedule(True, 7, 30, 7, 30)
        self.assertTrue(mod.should_be_awake(s, self.at(2, 0)))

    def test_state_loader_validates_values(self):
        with tempfile.TemporaryDirectory() as td:
            release = Path(td)
            state = release / "state"
            state.mkdir()
            p = state / f"scene-{mod.SYSTEM_SCENE_ID}.json"
            p.write_text(json.dumps({
                "scheduleEnabled": False,
                "wakeHour": 6,
                "wakeMinute": 15,
                "sleepHour": 22,
                "sleepMinute": 45,
            }))
            self.assertEqual(mod.load_schedule(release, release / "missing.json"), mod.Schedule(False, 6, 15, 22, 45))

    def test_invalid_values_fall_back(self):
        with tempfile.TemporaryDirectory() as td:
            release = Path(td)
            state = release / "state"
            state.mkdir()
            p = state / f"scene-{mod.SYSTEM_SCENE_ID}.json"
            p.write_text(json.dumps({
                "scheduleEnabled": "yes",
                "wakeHour": 99,
                "wakeMinute": -1,
                "sleepHour": "x",
                "sleepMinute": 61,
            }))
            self.assertEqual(mod.load_schedule(release, release / "missing.json"), mod.Schedule())


    def test_iphone_schedule_file_takes_precedence(self):
        with tempfile.TemporaryDirectory() as td:
            release = Path(td)
            (release / "state").mkdir()
            schedule_file = release / "display_schedule.json"
            schedule_file.write_text(json.dumps({
                "enabled": False,
                "wakeTime": "06:45",
                "sleepTime": "20:15",
            }))
            self.assertEqual(
                mod.load_schedule(release, schedule_file),
                mod.Schedule(False, 6, 45, 20, 15),
            )

    def test_invalid_iphone_schedule_file_falls_back_to_legacy(self):
        with tempfile.TemporaryDirectory() as td:
            release = Path(td)
            state = release / "state"
            state.mkdir()
            legacy = state / f"scene-{mod.SYSTEM_SCENE_ID}.json"
            legacy.write_text(json.dumps({
                "scheduleEnabled": True,
                "wakeHour": 8,
                "wakeMinute": 10,
                "sleepHour": 21,
                "sleepMinute": 5,
            }))
            schedule_file = release / "display_schedule.json"
            schedule_file.write_text("{not-json")
            self.assertEqual(
                mod.load_schedule(release, schedule_file),
                mod.Schedule(True, 8, 10, 21, 5),
            )


if __name__ == "__main__":
    unittest.main()
