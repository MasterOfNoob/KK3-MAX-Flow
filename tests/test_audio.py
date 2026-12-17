import unittest
from pathlib import Path

from audio_utils import SoundRateLimiter


ROOT = Path(__file__).resolve().parents[1]
SOUND_DIR = ROOT / "assets" / "sounds"


class SoundRateLimiterTests(unittest.TestCase):
    def test_rejects_repeated_events_inside_interval(self):
        limiter = SoundRateLimiter({"select": 0.085})
        self.assertTrue(limiter.allow("select", 10.0))
        self.assertFalse(limiter.allow("select", 10.04))
        self.assertFalse(limiter.allow("select", 10.084))
        self.assertTrue(limiter.allow("select", 10.085))

    def test_sound_channels_have_independent_intervals(self):
        limiter = SoundRateLimiter({"select": 0.085, "click": 0.055})
        self.assertTrue(limiter.allow("select", 20.0))
        self.assertTrue(limiter.allow("click", 20.0))
        self.assertFalse(limiter.allow("select", 20.05))
        self.assertTrue(limiter.allow("click", 20.06))

    def test_rejects_clock_rollback_until_interval_elapses(self):
        limiter = SoundRateLimiter({"toggle": 0.12})
        self.assertTrue(limiter.allow("toggle", 5.0))
        self.assertFalse(limiter.allow("toggle", 4.9))
        self.assertTrue(limiter.allow("toggle", 5.12))

    def test_zero_interval_allows_each_event(self):
        limiter = SoundRateLimiter({"test": 0.0})
        self.assertTrue(limiter.allow("test", 1.0))
        self.assertTrue(limiter.allow("test", 1.0))


class SoundAssetTests(unittest.TestCase):
    def test_ui_sound_waves_are_pcm_wav_files(self):
        for name in ("ui_toggle_on.wav", "ui_select.wav"):
            path = SOUND_DIR / name
            with self.subTest(name=name):
                self.assertTrue(path.is_file())
                data = path.read_bytes()
                self.assertGreater(len(data), 44)
                self.assertEqual(data[:4], b"RIFF")
                self.assertEqual(data[8:12], b"WAVE")

    def test_ui_playback_uses_cached_sound_effects_not_media_players(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("QSoundEffect", source)
        self.assertIn("effect.isLoaded() and not effect.isPlaying()", source)
        self.assertIn("self._sound_rate_limiter.allow(name)", source)
        play_sound_section = source.split("    def play_sound(self, name: str):", 1)[1].split("    def toggle_sound", 1)[0]
        self.assertNotIn("player.stop()", play_sound_section)
        self.assertNotIn("ui_click_wooden", source)


if __name__ == "__main__":
    unittest.main()
