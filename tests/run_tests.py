"""Tests for the YouTube part of thumbfast, without network and without a window.

mpv plays a "YouTube" address; tests/test_helper.lua replaces the stream with a
local file and gives thumbfast fake yt-dlp data that points to local storyboard
sheets. The helper then asks for thumbnails like uosc.

Checks: sheets converted, the right storyboard tile drawn for two positions,
files left by a crashed (dead) mpv removed at start, and after mpv quits its
temporary files removed and no helper mpv process left behind.
Usage: python tests/run_tests.py [path-to-mpv]     (needs psutil: pip install psutil)
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parent.parent
MEDIA = ROOT / "tests" / "media"
MPV = sys.argv[1] if len(sys.argv) > 1 else "mpv"
VIDEO_ID = "dQw4w9WgXcQ"
DEAD_PID = "999999"
# with --no-config thumbfast keeps sheets in the system temp folder
TMP_DIR = Path(os.environ.get("TEMP") or os.environ.get("TMP") or ".") if sys.platform == "win32" else Path("/tmp")


def fake_ytdl_json():
    sheets = [{"url": str(MEDIA / f"sheet-{i}.jpg"), "duration": 10.0} for i in (1, 2)]
    return {
        "id": VIDEO_ID,
        "formats": [
            {"format_id": "sb0", "protocol": "mhtml", "vcodec": "none", "acodec": "none",
             "width": 160, "height": 90, "rows": 5, "columns": 5, "fps": 2.5,
             "fragments": sheets},
        ],
    }


def helpers_of(pid):
    """mpv processes started by the tested mpv (sheet conversion)"""
    try:
        return [p for p in psutil.Process(pid).children(recursive=True) if "mpv" in p.name().lower()]
    except psutil.Error:
        return []


def wait_until(seconds, check):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.5)
    return check()


def run(tmp):
    result_file = Path(tmp) / "result.json"
    json_file = Path(tmp) / "ytdl.json"
    json_file.write_text(json.dumps(fake_ytdl_json()), encoding="utf-8")
    # files of a crashed mpv: storyboard sheets and a folder of an older fork version
    dead_cache = TMP_DIR / "thumbfast-storyboards" / DEAD_PID
    dead_old = TMP_DIR / f"thumbfast{DEAD_PID}.yt"
    for d in (dead_cache / "1", dead_old / "1"):
        d.mkdir(parents=True, exist_ok=True)
        (d / "leftover.bgra").write_bytes(b"x")
    env = dict(os.environ, THUMBFAST_TEST_RESULT=str(result_file), THUMBFAST_TEST_JSON=str(json_file),
               THUMBFAST_TEST_STREAM=str(MEDIA / "video.mkv"))
    log = Path(tmp) / "mpv.log"
    cmd = [MPV, "--no-config", "--ytdl=no", "--vo=null", "--ao=null", "--pause", "--idle=no",
           f"--script={ROOT / 'thumbfast.lua'}", f"--script={ROOT / 'tests' / 'test_helper.lua'}",
           "--msg-level=thumbfast=debug", f"--log-file={log}",
           f"https://www.youtube.com/watch?v={VIDEO_ID}"]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def read():
        try:
            return json.loads(result_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    errors = []

    def check(name, ok, details=None):
        print(f"  {'ok  ' if ok else 'FAIL'}  {name}")
        if not ok:
            errors.append(name)
            if details:
                print(f"          {details}")

    wait_until(90, lambda: (read() or {}).get("finished"))
    res = read() or {}
    for s in res.get("steps", []):
        extra = s.get("info") or {}
        secs = f" ({extra['seconds']:.1f} s)" if isinstance(extra, dict) and "seconds" in extra else ""
        check(s["name"] + secs, s["ok"], None if s["ok"] else json.dumps(extra)[:600])
    if not res.get("finished"):
        errors.append("the test did not finish in 90 s")

    try:
        proc.wait(30)
    except subprocess.TimeoutExpired:
        errors.append("mpv did not quit")
        proc.kill()
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    check("tile from sheet 1 drawn for 5 s", "of sheet 1 for 5.0 s" in text)
    check("tile from sheet 2 drawn for 15 s", "of sheet 2 for 15.0 s" in text)
    check("files of a crashed mpv removed at start", not dead_cache.exists() and not dead_old.exists())
    cache_dir = res.get("cache_dir", "")
    gone = wait_until(15, lambda: cache_dir and not os.path.exists(cache_dir))
    left = [f"{b} {n}" for b, _, n in os.walk(cache_dir)] if cache_dir else []
    check("temporary files removed after quitting", bool(gone), "; ".join(left)[:600])
    check("no helper mpv process left behind", wait_until(15, lambda: not helpers_of(proc.pid)))

    if errors and text:
        lines = text.splitlines()
        for line in [l for l in lines if "thumbfast" in l or "error" in l.lower()][-25:]:
            print("        | " + line)
    if errors and os.environ.get("GITHUB_ACTIONS"):
        print(f"::error title={sys.platform}::" + "; ".join(errors))
    return errors


def main():
    print(f"system: {sys.platform}, mpv: {MPV}")
    with tempfile.TemporaryDirectory() as tmp:
        errors = run(tmp)
    print(f"\n{'all checks passed' if not errors else f'{len(errors)} check(s) failed'}")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
