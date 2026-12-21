import threading
import unittest
from unittest.mock import Mock, patch

from linkpod.engine import DownloadTask

try:
    from linkpod import app
except (ImportError, ValueError):
    app = None


@unittest.skipIf(app is None, "Cần GTK3")
class CancelTest(unittest.TestCase):
    def test_cancel_during_engine_setup(self):
        window = Mock(_dl_sem=threading.Semaphore(), _task_lock=threading.Lock(), _procs={})
        task = DownloadTask("job", "https://example.org/movie")

        def prepare(**kwargs):
            app.LinkPodWindow._cancel_task(window, task)
            return True, "yt-dlp"

        with patch.object(app, "ensure_ytdlp", prepare), patch.object(app, "GLib"), \
                patch.object(app.subprocess, "Popen") as spawn:
            app.LinkPodWindow._run_download_task(window, task, False, False, "")
            spawn.assert_not_called()
            self.assertEqual(task.status, "cancelled")
