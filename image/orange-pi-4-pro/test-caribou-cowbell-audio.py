"""Offline exercise of About audio and the activation lock. No sound output."""
from array import array
import hashlib
import os
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import wave

audio = runpy.run_path(str(Path(__file__).with_name("caribou-cowbell.py")))


class SoundTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        self.clips = self.state / "clips"
        self.clips.mkdir()

    def clip(self, name, sample, channels=1, rate=48000):
        path = self.clips / name
        with wave.open(str(path), "wb") as f:
            f.setparams((channels, 2, rate, 0, "NONE", ""))
            f.writeframes(array("h", [sample, -sample] * 200).tobytes())
        return path

    def run_cue(self, cue, player, acquired=True):
        with patch.dict(audio["run"].__globals__, claim=lambda lock, kind: acquired):
            audio["run"](cue, self.state, self.clips, player)

    def test_cues_and_missing_clips(self):
        self.clips.rmdir()
        played = []
        self.run_cue("ring", played.append)
        self.run_cue("quote", played.append)
        ding, rhythm = played
        self.assertEqual(len(ding), 15360 * 4)
        self.assertTrue(rhythm.endswith(ding))
        self.assertGreater(len(rhythm), 2 * len(ding))
        samples = array("h", ding)
        self.assertEqual(samples[::2], samples[1::2])
        self.assertGreater(max(samples), 2000)
        self.assertLess(max(map(abs, samples)), audio["LIMIT"])
        self.assertFalse((self.state / "last").exists())

    def test_malformed_truncated_oversized_and_wrong_rate(self):
        (self.clips / "corrupt.wav").write_bytes(b"RIFF")
        self.clip("wrong.wav", 900, rate=16000)
        self.clip("silent.wav", 0)
        path = self.clip("truncated.wav", 200)
        path.write_bytes(path.read_bytes()[:-24])
        path = self.clip("oversized.wav", 800)
        with path.open("r+b") as f:
            f.truncate(4 * audio["MAX_FRAMES"] + 65537)
        self.assertIsNone(audio["choose"](self.clips, "")[1])

    def test_long_clips_play_in_full_and_duration_is_bounded(self):
        rate = audio["RATE"]
        self.assertEqual(audio["MAX_FRAMES"], rate * 60)
        unit = Path(__file__).with_name("caribou-cowbell@.service").read_text()
        watchdog = next(line for line in unit.splitlines() if line.startswith("RuntimeMaxSec="))
        self.assertGreater(int(watchdog.split("=")[1]), audio["MAX_FRAMES"] / rate)
        for seconds in (54, 60, 61):
            path = self.clips / "long.wav"
            with wave.open(str(path), "wb") as f:
                f.setparams((1, 2, rate, 0, "NONE", ""))
                f.writeframes(array("h", [333]) * (seconds * rate))
            if seconds <= 60:
                self.assertEqual(len(audio["read_clip"](path)), seconds * rate * 4)
            else:
                with self.assertRaises(ValueError):
                    audio["read_clip"](path)

    def test_mono_stereo_and_loudness(self):
        for channels in (1, 2):
            path = self.clip("audio.WAV", 32767, channels)
            samples = array("h", audio["read_clip"](path))
            self.assertEqual(len(samples), 800 // channels)
            self.assertEqual(max(samples), audio["LIMIT"])
            self.assertEqual(samples[1], samples[0] * (1 if channels == 1 else -1))

    def test_no_adjacent_repeat_even_with_duplicate_content(self):
        self.clip("first.wav", 700)
        self.clip("copy.WAV", 700)
        self.clip("second.wav", 1400)
        played = []
        for _ in range(20):
            self.run_cue("quote", played.append)
            self.run_cue("ring", lambda sound: None)
        self.assertEqual(len(set(played)), 2)
        self.assertTrue(all(a != b for a, b in zip(played, played[1:])))

    def test_only_one_clip(self):
        one = self.clip("first.wav", 550)
        sound = audio["read_clip"](one)
        played = []
        self.run_cue("quote", played.append)
        self.run_cue("quote", played.append)
        self.assertEqual(played, [sound, sound])

    def test_only_record_successful_playback_after_finish(self):
        self.clip("first.wav", 700)
        last = self.state / "last"
        def fail(sound):
            self.assertFalse(last.exists())
            raise OSError("No audio device")
        with self.assertRaises(OSError):
            self.run_cue("quote", fail)
        self.assertFalse(last.exists())
        played = []
        def finish(sound):
            self.assertFalse(last.exists())
            played.append(sound)
        self.run_cue("quote", finish)
        self.assertEqual(last.read_text(), hashlib.sha256(played[0]).hexdigest())

    def test_busy_is_dropped(self):
        player = Mock()
        self.run_cue("ring", player, False)
        self.run_cue("quote", player, False)
        player.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "requires real flock")
    def test_real_lock_kept_during_playback(self):
        calls = []
        def attempt_overlap(sound):
            calls.append(sound)
            for attempted in ("quote", "ring"):
                audio["run"](attempted, self.state, self.clips, calls.append)
        audio["run"]("quote", self.state, self.clips, attempt_overlap)
        self.assertEqual(len(calls), 1)

    def test_partial_writes_recovery_and_drain(self):
        lib = Mock()
        for name in ("open", "nonblock", "set_params", "recover", "drain", "close"):
            getattr(lib, "snd_pcm_" + name).return_value = 0
        lib.snd_pcm_writei.side_effect = [30, -32, 70]
        with patch.object(audio["ct"], "CDLL", return_value=lib):
            audio["play"](bytes(400), "null")
        self.assertEqual([call.args[2] for call in lib.snd_pcm_writei.call_args_list], [100, 70, 70])
        self.assertEqual([call[0] for call in lib.method_calls][-2:], ["snd_pcm_drain", "snd_pcm_close"])


if __name__ == "__main__":
    unittest.main()
