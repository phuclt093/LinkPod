import tempfile
import unittest
from pathlib import Path
from unittest import mock

from linkpod.config import DEFAULT_CONFIG, load_config, load_history, save_config, save_history
from linkpod.engine import (
    build_ytdlp_args,
    detect_platform,
    extract_urls,
    format_duration,
    parse_progress_line,
)
from linkpod.updater import (
    compare_versions,
    fetch_latest_release,
    parse_version,
    select_linux_deb_asset,
)


class TestLinkPodEngine(unittest.TestCase):
    def test_extract_urls_dedup_and_strip_punctuation(self):
        raw = """
        Xem clip hay: https://youtu.be/abc123, và thêm (https://www.tiktok.com/@a/video/999).
        Lặp lại: https://youtu.be/abc123
        https://example.com/video.mp4?token=1;
        """
        urls = extract_urls(raw)
        self.assertEqual(
            urls,
            [
                "https://youtu.be/abc123",
                "https://www.tiktok.com/@a/video/999",
                "https://example.com/video.mp4?token=1",
            ],
        )

    def test_detect_platform(self):
        self.assertEqual(detect_platform("https://www.youtube.com/watch?v=1"), "YouTube")
        self.assertEqual(detect_platform("https://youtu.be/xyz"), "YouTube")
        self.assertEqual(detect_platform("https://fb.watch/abc"), "Facebook")
        self.assertEqual(detect_platform("https://www.tiktok.com/@u/video/1"), "TikTok")
        self.assertEqual(detect_platform("https://www.instagram.com/reel/abc"), "Instagram")
        self.assertEqual(detect_platform("https://x.com/user/status/1"), "X / Twitter")
        self.assertEqual(detect_platform("https://cdn.example.com/stream.m3u8?k=1"), "Link trực tiếp")
        self.assertEqual(detect_platform("https://www.ted.com/talks/demo"), "ted.com")

    def test_format_duration(self):
        self.assertEqual(format_duration(0), "")
        self.assertEqual(format_duration(None), "")
        self.assertEqual(format_duration(65), "1:05")
        self.assertEqual(format_duration(3661), "1:01:01")

    def test_build_ytdlp_args_presets(self):
        out = Path("/tmp/dl")

        # 1080p with ffmpeg + subtitles + cookies + no playlist
        args = build_ytdlp_args(
            "/usr/bin/yt-dlp",
            "https://youtu.be/test",
            out,
            quality="1080",
            download_subtitles=True,
            allow_playlist=False,
            cookies_browser="firefox",
            ffmpeg_available=True,
        )
        self.assertIn("--no-playlist", args)
        self.assertIn("--merge-output-format", args)
        self.assertIn("mp4", args)
        self.assertIn("--write-subs", args)
        self.assertIn("--cookies-from-browser", args)
        self.assertIn("firefox", args)
        self.assertTrue(any("height<=1080" in a for a in args))
        self.assertEqual(args[-1], "https://youtu.be/test")

        # MP3 mode should NOT add --write-subs and should include allow_playlist omission
        mp3_args = build_ytdlp_args(
            "yt-dlp",
            "https://youtu.be/pl",
            out,
            quality="mp3",
            download_subtitles=True,
            allow_playlist=True,
            ffmpeg_available=True,
        )
        self.assertNotIn("--no-playlist", mp3_args)
        self.assertIn("--audio-format", mp3_args)
        self.assertIn("mp3", mp3_args)
        self.assertNotIn("--write-subs", mp3_args)

        # Fallback without ffmpeg should avoid merge-output-format
        no_ff = build_ytdlp_args("yt-dlp", "https://youtu.be/a", out, quality="best_mp4", ffmpeg_available=False)
        self.assertNotIn("--merge-output-format", no_ff)

    def test_parse_progress_line(self):
        p = parse_progress_line("__LP__| 42.5%| 8.32MiB/s|00:12| 120.4MiB")
        self.assertIsNotNone(p)
        self.assertEqual(p["type"], "progress")
        self.assertAlmostEqual(p["progress"], 0.425, places=3)
        self.assertEqual(p["speed"], "8.32MiB/s")
        self.assertEqual(p["eta"], "00:12")
        self.assertEqual(p["size"], "120.4MiB")

        p_na = parse_progress_line("__LP__|100%|NA|Unknown|N/A")
        self.assertEqual(p_na["speed"], "")
        self.assertEqual(p_na["eta"], "")
        self.assertEqual(p_na["size"], "")

        f = parse_progress_line("__LP_FILE__|/home/user/Downloads/demo.mp4")
        self.assertEqual(f, {"type": "file", "filepath": "/home/user/Downloads/demo.mp4"})

        m = parse_progress_line('[Merger] Merging formats into "demo.mp4"')
        self.assertEqual(m, {"type": "merging"})

        self.assertIsNone(parse_progress_line("some random info line"))


class TestLinkPodConfigAndUpdater(unittest.TestCase):
    def test_config_and_history_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = load_config(d)
            self.assertEqual(cfg["quality"], DEFAULT_CONFIG["quality"])

            cfg["quality"] = "2160"
            cfg["download_subtitles"] = True
            save_config(cfg, d)

            reloaded = load_config(d)
            self.assertEqual(reloaded["quality"], "2160")
            self.assertTrue(reloaded["download_subtitles"])

            items = [{"url": f"https://example.com/{i}", "title": f"V{i}"} for i in range(95)]
            save_history(items, d)
            hist = load_history(d)
            self.assertEqual(len(hist), 80)
            self.assertEqual(hist[0]["title"], "V0")

    def test_updater_semver_and_fallback(self):
        self.assertEqual(parse_version("v1.2.3"), (1, 2, 3))
        self.assertEqual(compare_versions("1.0.1", "1.0.0"), 1)
        self.assertEqual(compare_versions("1.0.0", "1.0.0"), 0)
        self.assertEqual(compare_versions("0.9.9", "1.0.0"), -1)

        assets = [
            {"name": "LinkPod-Setup-1.1.0.exe", "browser_download_url": "https://x/setup.exe"},
            {"name": "linkpod_1.1.0_amd64.deb", "browser_download_url": "https://x/amd64.deb"},
        ]
        chosen = select_linux_deb_asset(assets, arch="amd64")
        self.assertEqual(chosen["name"], "linkpod_1.1.0_amd64.deb")

        # Fallback from GitHub API failure to Pages manifest
        with mock.patch("linkpod.updater._fetch_json") as fake_fetch:
            fake_fetch.side_effect = [
                RuntimeError("rate limit"),
                {"version": "1.1.0", "assets": assets, "notes": "New release"},
            ]
            res = fetch_latest_release("1.0.0")
            self.assertTrue(res["update_available"])
            self.assertEqual(res["latest_version"], "1.1.0")
            self.assertEqual(res["asset"]["name"], "linkpod_1.1.0_amd64.deb")


class TestLinkPodHybridBridgeAndServer(unittest.TestCase):
    def test_server_capacity(self):
        from server.linkpod_server import LinkPodRemoteEngine
        with tempfile.TemporaryDirectory() as tmp, mock.patch("threading.Thread.start"):
            engine = LinkPodRemoteEngine(Path(tmp), max_concurrent=1)
            tasks = [engine.enqueue("https://example.org/video") for _ in range(3)]
            with self.assertRaises(OverflowError):
                engine.enqueue("https://example.org/full")
            tasks[0].status = "done"
            engine.enqueue("https://example.org/next")

    def test_bridge_origin_policy_and_endpoints(self):
        import json
        import urllib.error
        import urllib.request
        from linkpod.bridge import LinkPodBridgeServer, is_allowed_origin

        self.assertTrue(is_allowed_origin("https://linkpod.pages.dev"))
        self.assertTrue(is_allowed_origin("https://7d19706c.linkpod.pages.dev"))
        self.assertTrue(is_allowed_origin("chrome-extension://abcdefghijklmnop"))
        self.assertTrue(is_allowed_origin("moz-extension://1234-5678"))
        self.assertTrue(is_allowed_origin("http://localhost:8080"))
        self.assertFalse(is_allowed_origin("https://evil.example.com"))

        enqueued = []
        bridge = LinkPodBridgeServer(
            on_enqueue=lambda u, q, s, p, c: (enqueued.append((u, q)), {"task_id": "t001", "platform": "YouTube"})[1],
            on_list_tasks=lambda: [{"task_id": "t001", "status": "downloading", "progress": 0.5}],
            on_open_folder=lambda tid: tid == "t001",
            on_cancel=lambda tid: tid == "t001",
            port=0,
        )
        self.assertTrue(bridge.start())
        try:
            base = f"http://127.0.0.1:{bridge.bound_port}"

            # 1. Ping với origin hợp lệ → 200 + PNA header
            req = urllib.request.Request(f"{base}/api/ping", headers={"Origin": "https://linkpod.pages.dev"})
            with urllib.request.urlopen(req, timeout=3) as r:
                self.assertEqual(r.status, 200)
                self.assertEqual(r.headers.get("Access-Control-Allow-Private-Network"), "true")
                body = json.loads(r.read().decode("utf-8"))
                self.assertTrue(body["ok"])
                self.assertEqual(body["mode"], "local")

            # 2. Origin lạ phải bị chặn 403
            bad_req = urllib.request.Request(f"{base}/api/ping", headers={"Origin": "https://evil.example.com"})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(bad_req, timeout=3)
            self.assertEqual(ctx.exception.code, 403)

            # 3. POST /api/download
            dl_req = urllib.request.Request(
                f"{base}/api/download",
                data=json.dumps({"url": "https://youtu.be/demo", "quality": "1080"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": "https://linkpod.pages.dev"},
                method="POST",
            )
            with urllib.request.urlopen(dl_req, timeout=3) as r:
                d = json.loads(r.read().decode("utf-8"))
                self.assertTrue(d["ok"])
                self.assertEqual(d["task_id"], "t001")
            self.assertEqual(enqueued, [("https://youtu.be/demo", "1080")])

            # 4. GET /api/tasks
            with urllib.request.urlopen(f"{base}/api/tasks", timeout=3) as r:
                t = json.loads(r.read().decode("utf-8"))
                self.assertEqual(len(t["tasks"]), 1)
                self.assertEqual(t["tasks"][0]["task_id"], "t001")
        finally:
            bridge.stop()

    def test_remote_server_ping_and_cleanup(self):
        import json
        import threading
        import time
        import urllib.request
        from server.linkpod_server import LinkPodRemoteEngine, ServerTask, create_server

        with tempfile.TemporaryDirectory() as td:
            eng = LinkPodRemoteEngine(work_dir=Path(td), max_concurrent=1)
            old_dir = Path(td) / "expired1"
            old_dir.mkdir()
            (old_dir / "a.mp4").write_bytes(b"123")
            eng._tasks["expired1"] = ServerTask(
                task_id="expired1",
                url="https://example.com/a.mp4",
                status="done",
                filepath=str(old_dir / "a.mp4"),
                finished_at=time.time() - 5000,
            )
            eng._order.append("expired1")
            self.assertEqual(eng.cleanup_expired(ttl_sec=60), 1)
            self.assertFalse(old_dir.exists())

            srv = create_server(host="127.0.0.1", port=0, engine=eng)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=3) as r:
                    d = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(d["ok"])
                    self.assertEqual(d["mode"], "server")
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
