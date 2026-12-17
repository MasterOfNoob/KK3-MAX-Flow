from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parent
SOUND_DIR = ROOT / "assets" / "sounds"


def convert(source, target, ffmpeg):
    if not source.is_file():
        return False
    if target.is_file() and target.stat().st_mtime_ns >= source.stat().st_mtime_ns:
        return True
    result = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-ac",
            "1",
            "-ar",
            "22050",
            "-c:a",
            "pcm_s16le",
            str(target),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0 and target.is_file()


def main():
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return 0
    for stem in ("ui_toggle_on", "ui_select"):
        source = SOUND_DIR / f"{stem}.mp3"
        target = SOUND_DIR / f"{stem}.wav"
        convert(source, target, ffmpeg)
    toggle_wave = SOUND_DIR / "ui_toggle_on.wav"
    select_wave = SOUND_DIR / "ui_select.wav"
    select_mp3 = SOUND_DIR / "ui_select.mp3"
    if not select_mp3.is_file() and toggle_wave.is_file():
        shutil.copy2(toggle_wave, select_wave)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
