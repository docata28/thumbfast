"""Tests for the YouTube part of thumbfast, without network and without a window.

mpv plays a "YouTube" address; tests/test_helper.lua replaces the stream with a
local file and gives thumbfast fake yt-dlp data that points to local storyboard
sheets and a local "720p" video. The helper then asks for thumbnails like uosc.

Scenarios:
  normal - sheets converted, sharp frames for two positions, then after mpv quits:
           temporary files removed and no helper mpv process left behind
  crash  - the main mpv is killed; the hidden helper mpv must quit by itself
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


def fake_ytdl_json():
    sheets = [{"url": str(MEDIA / f"sheet-{i}.jpg"), "duration": 10.0} for i in (1, 2)]
    return {
        "id": VIDEO_ID,
        "formats": [
            {"format_id": "sb0", "protocol": "mhtml", "vcodec": "none", "acodec": "none",
             "width": 160, "height": 90, "rows": 5, "columns": 5, "fps": 2.5,
             "fragments": sheets},
            {"format_id": "136", "protocol": "https", "vcodec": "avc1.4d401f", "acodec": "none",
             "width": 640, "height": 360, "dynamic_range": "SDR",
             "url": str(MEDIA / "video.mkv")},
        ],
    }


def helpers_of(tmp_root):
    """hidden helper mpv processes started for this test (found by their options)"""
    found = []
    for p in psutil.process_iter(["cmdline"]):
        try:
            cmd = " ".join(p.info["cmdline"] or [])
        except (psutil.Error, TypeError):
            continue
        if "thumbfast_yt-dir=" in cmd and Path(tmp_root).name in cmd:
            found.append(p)
    return found


def wait_until(seconds, check):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.5)
    return check()


def run(mode, tmp):
    result_file = Path(tmp) / f"result-{mode}.json"
    json_file = Path(tmp) / "ytdl.json"
    json_file.write_text(json.dumps(fake_ytdl_json()), encoding="utf-8")
    env = dict(os.environ, THUMBFAST_TEST_RESULT=str(result_file), THUMBFAST_TEST_JSON=str(json_file),
               THUMBFAST_TEST_STREAM=str(MEDIA / "video.mkv"), THUMBFAST_TEST_MODE=mode)
    log = Path(tmp) / f"mpv-{mode}.log"
    cmd = [MPV, "--no-config", "--ytdl=no", "--vo=null", "--ao=null", "--pause", "--idle=no",
           f"--script={ROOT / 'thumbfast.lua'}", f"--script={ROOT / 'tests' / 'test_helper.lua'}",
           "--msg-level=thumbfast=v", f"--log-file={log}",
           f"https://www.youtube.com/watch?v={VIDEO_ID}"]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def read():
        try:
            return json.loads(result_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    errors = []
    wait_until(90, lambda: (read() or {}).get("finished"))
    res = read() or {}
    for s in res.get("steps", []):
        mark = "ok  " if s["ok"] else "FAIL"
        extra = s.get("info") or {}
        secs = f" ({extra['seconds']:.1f} s)" if isinstance(extra, dict) and "seconds" in extra else ""
        print(f"  {mark}  {s['name']}{secs}")
        if not s["ok"]:
            errors.append(s["name"])
            print(f"          {json.dumps(extra)[:600]}")
    if not res.get("finished"):
        errors.append("the test did not finish in 90 s")
    tmp_root = res.get("tmp_root", "")

    if mode == "normal":
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            errors.append("mpv did not quit")
            proc.kill()
        gone = wait_until(15, lambda: not os.path.exists(tmp_root) and not os.path.exists(res.get("cache_dir", "")))
        print(f"  {'ok  ' if gone else 'FAIL'}  temporary files removed after quitting")
        if not gone:
            errors.append("temporary files left behind")
            for d in (tmp_root, res.get("cache_dir", "")):
                for base, dirs, names in os.walk(d):
                    print(f"          left: {base} dirs={dirs} files={names}")
        no_helpers = wait_until(15, lambda: not helpers_of(tmp_root))
        print(f"  {'ok  ' if no_helpers else 'FAIL'}  no helper mpv process left behind")
        if not no_helpers:
            errors.append("helper mpv still running")
    else:
        had_helper = bool(helpers_of(tmp_root))
        print(f"  {'ok  ' if had_helper else 'FAIL'}  helper mpv is running before the crash")
        if not had_helper:
            errors.append("no helper mpv found before the crash")
        psutil.Process(proc.pid).kill()          # simulate a crash of the main mpv
        proc.wait(10)
        start = time.time()
        quit_alone = wait_until(45, lambda: not helpers_of(tmp_root))
        print(f"  {'ok  ' if quit_alone else 'FAIL'}  helper mpv quit by itself after the crash"
              f" ({time.time() - start:.0f} s)")
        if not quit_alone:
            errors.append("helper mpv kept running after the crash")
            for p in helpers_of(tmp_root):
                p.kill()

    if errors and log.exists():
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in [l for l in lines if "thumbfast" in l or "error" in l.lower()][-25:]:
            print("        | " + line)
    if errors and os.environ.get("GITHUB_ACTIONS"):
        print(f"::error title={sys.platform} {mode}::" + "; ".join(errors))
    return errors


def main():
    print(f"system: {sys.platform}, mpv: {MPV}")
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        for mode in ("normal", "crash"):
            print(f"\n[{mode}]")
            if run(mode, tmp):
                failed += 1
    print(f"\n{2 - failed}/2 scenarios passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
