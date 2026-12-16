using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace LinkPodApp
{
    internal sealed class LinkPodConfig
    {
        public string download_dir { get; set; } = "";
        public string quality { get; set; } = "best_mp4";
        public bool download_subtitles { get; set; }
        public bool allow_playlist { get; set; }
        public string cookies_browser { get; set; } = "none";

        public static string AppDataDir
        {
            get
            {
                string d = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "LinkPod");
                Directory.CreateDirectory(d);
                return d;
            }
        }

        public static string DefaultDownloadDir()
        {
            string d = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads", "LinkPod");
            Directory.CreateDirectory(d);
            return d;
        }

        public static LinkPodConfig Load()
        {
            var cfg = new LinkPodConfig();
            try
            {
                string p = Path.Combine(AppDataDir, "config.json");
                if (File.Exists(p))
                {
                    var loaded = new JavaScriptSerializer().Deserialize<LinkPodConfig>(File.ReadAllText(p, Encoding.UTF8));
                    if (loaded != null) cfg = loaded;
                }
            }
            catch { }
            if (string.IsNullOrWhiteSpace(cfg.download_dir)) cfg.download_dir = DefaultDownloadDir();
            if (string.IsNullOrWhiteSpace(cfg.quality)) cfg.quality = "best_mp4";
            if (string.IsNullOrWhiteSpace(cfg.cookies_browser)) cfg.cookies_browser = "none";
            return cfg;
        }

        public void Save()
        {
            try
            {
                string p = Path.Combine(AppDataDir, "config.json");
                File.WriteAllText(p, new JavaScriptSerializer().Serialize(this), new UTF8Encoding(false));
            }
            catch { }
        }
    }

    internal sealed class DownloadEntry
    {
        public string id { get; set; } = Guid.NewGuid().ToString("N").Substring(0, 10);
        public string url { get; set; } = "";
        public string title { get; set; } = "";
        public string platform { get; set; } = "Web";
        public string quality { get; set; } = "best_mp4";
        public string status { get; set; } = "queued"; // queued | downloading | merging | done | failed | cancelled
        public double progress { get; set; }
        public string speed { get; set; } = "";
        public string eta { get; set; } = "";
        public string size_text { get; set; } = "";
        public string filepath { get; set; } = "";
        public string error { get; set; } = "";
        public double created_at { get; set; }
    }

    internal sealed class LinkPodMainForm : Form
    {
        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

        private static readonly string AppVersion =
            Assembly.GetExecutingAssembly().GetName().Version != null
                ? string.Format("{0}.{1}.{2}",
                    Assembly.GetExecutingAssembly().GetName().Version.Major,
                    Assembly.GetExecutingAssembly().GetName().Version.Minor,
                    Assembly.GetExecutingAssembly().GetName().Version.Build)
                : "1.0.0";

        private static readonly Tuple<string, string>[] Qualities = new[]
        {
            Tuple.Create("best_mp4", "Tốt nhất (MP4 tự động)"),
            Tuple.Create("2160", "4K Ultra HD (2160p)"),
            Tuple.Create("1080", "Full HD (1080p)"),
            Tuple.Create("720", "HD (720p)"),
            Tuple.Create("480", "SD gọn nhẹ (480p)"),
            Tuple.Create("mp3", "Chỉ âm thanh (MP3 320kbps)"),
            Tuple.Create("m4a", "Chỉ âm thanh gốc (M4A)")
        };

        private static readonly Tuple<string, string>[] Cookies = new[]
        {
            Tuple.Create("none", "Không dùng cookie"),
            Tuple.Create("edge", "Microsoft Edge"),
            Tuple.Create("chrome", "Google Chrome"),
            Tuple.Create("firefox", "Firefox")
        };

        private static readonly HttpClient Http = CreateHttp();
        private static readonly Regex UrlRe = new Regex(@"https?://[^\s<>'""`]+", RegexOptions.IgnoreCase | RegexOptions.Compiled);
        private static readonly Regex PctRe = new Regex(@"(\d+(?:\.\d+)?)%", RegexOptions.Compiled);

        private readonly LinkPodConfig _config;
        private readonly List<DownloadEntry> _tasks = new List<DownloadEntry>();
        private readonly Dictionary<string, Process> _procs = new Dictionary<string, Process>();
        private readonly SemaphoreSlim _dlSem = new SemaphoreSlim(3);

        private readonly Color _bg = Color.FromArgb(15, 20, 30);
        private readonly Color _card = Color.FromArgb(22, 31, 46);
        private readonly Color _rowBg = Color.FromArgb(18, 26, 39);
        private readonly Color _rowHover = Color.FromArgb(26, 36, 54);
        private readonly Color _border = Color.FromArgb(38, 50, 74);
        private readonly Color _text = Color.FromArgb(241, 245, 249);
        private readonly Color _muted = Color.FromArgb(148, 163, 184);
        private readonly Color _accent = Color.FromArgb(16, 185, 129);

        private TextBox _txtUrls;
        private ComboBox _cmbQuality;
        private ComboBox _cmbCookies;
        private CheckBox _chkSubs;
        private CheckBox _chkPlaylist;
        private Label _lblDir;
        private Label _lblPreview;
        private Panel _listPanel;
        private Label _lblStatus;
        private Label _lblEngine;
        private LinkPodBridgeServer _bridge;

        private static HttpClient CreateHttp()
        {
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            var cli = new HttpClient { Timeout = TimeSpan.FromSeconds(60) };
            cli.DefaultRequestHeaders.TryAddWithoutValidation("User-Agent", "LinkPod/1.0");
            return cli;
        }

        public LinkPodMainForm(string[] initialArgs)
        {
            _config = LinkPodConfig.Load();
            LoadHistory();

            Text = "LinkPod v" + AppVersion + " — Tải video từ mọi trang web";
            Width = 900;
            Height = 700;
            MinimumSize = new Size(760, 560);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = _bg;
            ForeColor = _text;
            Font = new Font("Segoe UI", 9.3f);
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            HandleCreated += (s, e) =>
            {
                try { int v = 1; DwmSetWindowAttribute(Handle, 20, ref v, sizeof(int)); } catch { }
            };

            BuildUi();
            RebuildList();
            RefreshEngineLabel();

            _bridge = new LinkPodBridgeServer(
                onPing: () => new Dictionary<string, object>
                {
                    { "ok", true },
                    { "app", "LinkPod" },
                    { "mode", "local" },
                    { "version", AppVersion },
                    { "has_ytdlp", !string.IsNullOrEmpty(FindYtdlp()) },
                    { "has_ffmpeg", HasFfmpeg() }
                },
                onProbe: ProbeForBridgeAsync,
                onEnqueue: EnqueueFromBridge,
                onListTasks: ListTasksForBridge,
                onOpenFolder: OpenFolderFromBridge,
                onCancel: CancelFromBridge);
            _bridge.Start();

            var initUrls = (initialArgs ?? new string[0]).Where(a => a.StartsWith("http", StringComparison.OrdinalIgnoreCase)).ToList();
            if (initUrls.Count > 0) _txtUrls.Text = string.Join(Environment.NewLine, initUrls);

            FormClosing += (s, e) =>
            {
                try { _bridge?.Stop(); } catch { }
                foreach (var p in _procs.Values.ToList())
                {
                    try { if (!p.HasExited) p.Kill(); } catch { }
                }
                SaveHistory();
            };
        }

        private void BuildUi()
        {
            // Header bar
            var topBar = new Panel { Dock = DockStyle.Top, Height = 54, BackColor = Color.FromArgb(19, 26, 39), Padding = new Padding(14, 8, 14, 8) };
            var lblBrand = new Label { Text = "LinkPod v" + AppVersion, Font = new Font("Segoe UI", 12.5f, FontStyle.Bold), ForeColor = _text, Location = new Point(14, 7), AutoSize = true };
            var lblSub = new Label { Text = "Tải video 1,000+ trang web (YouTube, Facebook, TikTok, HLS...) · Miễn phí", Font = new Font("Segoe UI", 8.5f), ForeColor = Color.FromArgb(52, 211, 153), Location = new Point(15, 29), AutoSize = true };

            var btnUpdApp = MakeBtn("Cập nhật App", false);
            btnUpdApp.Size = new Size(112, 32);
            btnUpdApp.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            btnUpdApp.Location = new Point(Width - 270, 11);
            btnUpdApp.Click += async (s, e) => await CheckAppUpdatesAsync();

            var btnUpdYt = MakeBtn("Cập nhật yt-dlp", false);
            btnUpdYt.Size = new Size(124, 32);
            btnUpdYt.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            btnUpdYt.Location = new Point(Width - 150, 11);
            btnUpdYt.Click += async (s, e) => await UpdateYtdlpAsync();

            topBar.Controls.AddRange(new Control[] { lblBrand, lblSub, btnUpdApp, btnUpdYt });

            // Status bar
            var statusBar = new Panel { Dock = DockStyle.Bottom, Height = 30, BackColor = Color.FromArgb(18, 25, 38), Padding = new Padding(12, 6, 12, 4) };
            _lblStatus = new Label { Text = "Sẵn sàng", ForeColor = _muted, Font = new Font("Segoe UI", 8.6f), Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };
            _lblEngine = new Label { Text = "", ForeColor = _muted, Font = new Font("Segoe UI", 8.4f), Dock = DockStyle.Right, Width = 360, TextAlign = ContentAlignment.MiddleRight };
            statusBar.Controls.Add(_lblStatus);
            statusBar.Controls.Add(_lblEngine);

            // Input card
            var cardHost = new Panel { Dock = DockStyle.Top, Height = 236, Padding = new Padding(14, 12, 14, 6), BackColor = _bg };
            var card = new Panel { Dock = DockStyle.Fill, BackColor = _card, Padding = new Padding(12) };

            var lblIn = new Label { Text = "Dán đường dẫn video (mỗi dòng 1 link — YouTube, Facebook, TikTok, Instagram, X, Bilibili, .mp4/.m3u8):", ForeColor = _text, Font = new Font("Segoe UI", 9.3f, FontStyle.Bold), Location = new Point(12, 10), Size = new Size(650, 22) };
            var btnPaste = MakeBtn("Dán link", false);
            btnPaste.Size = new Size(82, 28);
            btnPaste.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            btnPaste.Location = new Point(card.Width - 160, 6);
            btnPaste.Click += (s, e) =>
            {
                try
                {
                    string t = Clipboard.GetText();
                    if (!string.IsNullOrWhiteSpace(t))
                        _txtUrls.Text = string.IsNullOrWhiteSpace(_txtUrls.Text) ? t.Trim() : (_txtUrls.Text.TrimEnd() + Environment.NewLine + t.Trim());
                }
                catch { }
            };
            var btnClear = MakeBtn("Xóa", false);
            btnClear.Size = new Size(64, 28);
            btnClear.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            btnClear.Location = new Point(card.Width - 72, 6);
            btnClear.Click += (s, e) => { _txtUrls.Clear(); _lblPreview.Text = ""; };

            _txtUrls = new TextBox
            {
                Multiline = true,
                ScrollBars = ScrollBars.Vertical,
                Location = new Point(12, 38),
                Size = new Size(820, 66),
                Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right,
                BackColor = Color.FromArgb(13, 19, 29),
                ForeColor = _text,
                BorderStyle = BorderStyle.FixedSingle,
                Font = new Font("Consolas", 9.6f)
            };

            _lblPreview = new Label
            {
                Location = new Point(12, 108),
                Size = new Size(820, 20),
                Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right,
                ForeColor = Color.FromArgb(52, 211, 153),
                Font = new Font("Segoe UI", 8.6f),
                AutoEllipsis = true
            };

            _cmbQuality = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Location = new Point(12, 134), Size = new Size(240, 28), BackColor = Color.FromArgb(30, 41, 59), ForeColor = _text };
            int qSel = 0;
            for (int i = 0; i < Qualities.Length; i++)
            {
                _cmbQuality.Items.Add(Qualities[i].Item2);
                if (Qualities[i].Item1 == _config.quality) qSel = i;
            }
            _cmbQuality.SelectedIndex = qSel;
            _cmbQuality.SelectedIndexChanged += (s, e) => { _config.quality = Qualities[Math.Max(0, _cmbQuality.SelectedIndex)].Item1; _config.Save(); };

            _cmbCookies = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Location = new Point(260, 134), Size = new Size(160, 28), BackColor = Color.FromArgb(30, 41, 59), ForeColor = _text };
            int cSel = 0;
            for (int i = 0; i < Cookies.Length; i++)
            {
                _cmbCookies.Items.Add(Cookies[i].Item2);
                if (Cookies[i].Item1 == _config.cookies_browser) cSel = i;
            }
            _cmbCookies.SelectedIndex = cSel;
            _cmbCookies.SelectedIndexChanged += (s, e) => { _config.cookies_browser = Cookies[Math.Max(0, _cmbCookies.SelectedIndex)].Item1; _config.Save(); };

            var btnProbe = MakeBtn("Phân tích link", false);
            btnProbe.Location = new Point(430, 132);
            btnProbe.Size = new Size(118, 32);
            btnProbe.Click += async (s, e) => await ProbeFirstUrlAsync();

            var btnDownload = MakeBtn("Tải xuống ngay", true);
            btnDownload.Location = new Point(558, 132);
            btnDownload.Size = new Size(156, 32);
            btnDownload.Click += (s, e) => StartDownloadsFromInput();

            _chkSubs = new CheckBox { Text = "Tải kèm phụ đề (VI/EN)", Checked = _config.download_subtitles, ForeColor = _text, Location = new Point(12, 174), AutoSize = true };
            _chkSubs.CheckedChanged += (s, e) => { _config.download_subtitles = _chkSubs.Checked; _config.Save(); };

            _chkPlaylist = new CheckBox { Text = "Tải cả Playlist", Checked = _config.allow_playlist, ForeColor = _text, Location = new Point(195, 174), AutoSize = true };
            _chkPlaylist.CheckedChanged += (s, e) => { _config.allow_playlist = _chkPlaylist.Checked; _config.Save(); };

            _lblDir = new Label { Text = "Lưu vào: " + _config.download_dir, ForeColor = _muted, Font = new Font("Segoe UI", 8.4f), Location = new Point(320, 177), Size = new Size(310, 20), AutoEllipsis = true, Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right };

            var btnPickDir = MakeBtn("Đổi thư mục…", false);
            btnPickDir.Size = new Size(102, 28);
            btnPickDir.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            btnPickDir.Location = new Point(card.Width - 200, 170);
            btnPickDir.Click += (s, e) => ChooseDownloadDir();

            var btnOpenDir = MakeBtn("Mở thư mục", false);
            btnOpenDir.Size = new Size(88, 28);
            btnOpenDir.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            btnOpenDir.Location = new Point(card.Width - 92, 170);
            btnOpenDir.Click += (s, e) => { Directory.CreateDirectory(_config.download_dir); try { Process.Start("explorer.exe", "\"" + _config.download_dir + "\""); } catch { } };

            card.Controls.AddRange(new Control[] { lblIn, btnPaste, btnClear, _txtUrls, _lblPreview, _cmbQuality, _cmbCookies, btnProbe, btnDownload, _chkSubs, _chkPlaylist, _lblDir, btnPickDir, btnOpenDir });
            cardHost.Controls.Add(card);

            // List header + scrollable queue
            var listHeader = new Panel { Dock = DockStyle.Top, Height = 34, Padding = new Padding(14, 4, 14, 4), BackColor = _bg };
            var lblQ = new Label { Text = "Hàng đợi & Lịch sử tải xuống (nhấp đúp mở video · chuột phải mở thư mục/tải lại/xóa)", ForeColor = _text, Font = new Font("Segoe UI", 9.3f, FontStyle.Bold), Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };
            var btnClearDone = MakeBtn("Xóa mục đã xong", false);
            btnClearDone.Dock = DockStyle.Right;
            btnClearDone.Width = 128;
            btnClearDone.Click += (s, e) =>
            {
                _tasks.RemoveAll(t => t.status == "done" || t.status == "failed" || t.status == "cancelled");
                SaveHistory();
                RebuildList();
                SetStatus("Đã xóa các mục hoàn tất khỏi danh sách.");
            };
            listHeader.Controls.Add(lblQ);
            listHeader.Controls.Add(btnClearDone);

            _listPanel = new Panel { Dock = DockStyle.Fill, AutoScroll = true, Padding = new Padding(14, 4, 14, 10), BackColor = _bg };

            Controls.Add(_listPanel);
            Controls.Add(listHeader);
            Controls.Add(cardHost);
            Controls.Add(topBar);
            Controls.Add(statusBar);
        }

        private Button MakeBtn(string text, bool primary)
        {
            var b = new Button
            {
                Text = text,
                FlatStyle = FlatStyle.Flat,
                BackColor = primary ? _accent : Color.FromArgb(30, 41, 59),
                ForeColor = primary ? Color.FromArgb(4, 19, 26) : _text,
                Font = new Font("Segoe UI", 9.0f, primary ? FontStyle.Bold : FontStyle.Regular),
                Cursor = Cursors.Hand
            };
            b.FlatAppearance.BorderSize = primary ? 0 : 1;
            b.FlatAppearance.BorderColor = _border;
            return b;
        }

        private void SetStatus(string msg)
        {
            if (IsDisposed) return;
            if (InvokeRequired) BeginInvoke((Action)(() => { if (!IsDisposed) _lblStatus.Text = msg; }));
            else _lblStatus.Text = msg;
        }

        private static string ManagedYtdlpPath() => Path.Combine(LinkPodConfig.AppDataDir, "yt-dlp.exe");

        private static string FindYtdlp()
        {
            string local = ManagedYtdlpPath();
            if (File.Exists(local)) return local;
            string appDir = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "yt-dlp.exe");
            if (File.Exists(appDir)) return appDir;
            return null;
        }

        private static bool HasFfmpeg()
        {
            try
            {
                string p = Path.Combine(LinkPodConfig.AppDataDir, "ffmpeg.exe");
                if (File.Exists(p)) return true;
                var pathEnv = Environment.GetEnvironmentVariable("PATH") ?? "";
                foreach (var dir in pathEnv.Split(';'))
                {
                    if (!string.IsNullOrWhiteSpace(dir) && File.Exists(Path.Combine(dir.Trim(), "ffmpeg.exe")))
                        return true;
                }
            }
            catch { }
            return false;
        }

        private void RefreshEngineLabel()
        {
            if (IsDisposed) return;
            string yt = FindYtdlp() != null ? "yt-dlp: Sẵn sàng" : "yt-dlp: Tự tải khi bấm Tải";
            string ff = HasFfmpeg() ? "ffmpeg: Có" : "ffmpeg: Tải MP4 đơn";
            if (InvokeRequired) BeginInvoke((Action)(() => _lblEngine.Text = yt + "  ·  " + ff));
            else _lblEngine.Text = yt + "  ·  " + ff;
        }

        private async Task<string> EnsureYtdlpAsync(bool forceUpdate = false)
        {
            if (!forceUpdate)
            {
                string existing = FindYtdlp();
                if (!string.IsNullOrEmpty(existing)) return existing;
            }
            string dest = ManagedYtdlpPath();
            string tmp = dest + ".tmp";
            SetStatus("Đang tải lõi yt-dlp.exe mới nhất từ GitHub Releases…");
            try
            {
                using (var resp = await Http.GetAsync("https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe", HttpCompletionOption.ResponseHeadersRead))
                {
                    resp.EnsureSuccessStatusCode();
                    using (var src = await resp.Content.ReadAsStreamAsync())
                    using (var dst = File.Create(tmp))
                        await src.CopyToAsync(dst);
                }
                if (File.Exists(dest)) File.Delete(dest);
                File.Move(tmp, dest);
                RefreshEngineLabel();
                return dest;
            }
            catch (Exception ex)
            {
                try { if (File.Exists(tmp)) File.Delete(tmp); } catch { }
                SetStatus("Lỗi tải yt-dlp.exe: " + ex.Message);
                return null;
            }
        }

        private async Task UpdateYtdlpAsync()
        {
            string p = await EnsureYtdlpAsync(forceUpdate: true);
            if (!string.IsNullOrEmpty(p)) SetStatus("Đã cập nhật lõi yt-dlp.exe mới nhất!");
        }

        private static List<string> ExtractUrls(string raw)
        {
            var list = new List<string>();
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (Match m in UrlRe.Matches(raw ?? ""))
            {
                string u = m.Value.TrimEnd('.', ',', ')', ';', ']');
                if (!string.IsNullOrEmpty(u) && seen.Add(u)) list.Add(u);
            }
            return list;
        }

        private static string DetectPlatform(string url)
        {
            try
            {
                string host = new Uri(url).Host.ToLowerInvariant();
                if (host.Contains("youtube.com") || host.Contains("youtu.be")) return "YouTube";
                if (host.Contains("facebook.com") || host.Contains("fb.watch")) return "Facebook";
                if (host.Contains("tiktok.com")) return "TikTok";
                if (host.Contains("instagram.com")) return "Instagram";
                if (host.Contains("x.com") || host.Contains("twitter.com")) return "X / Twitter";
                if (host.Contains("bilibili.com")) return "Bilibili";
                if (host.Contains("vimeo.com")) return "Vimeo";
                return host.Replace("www.", "");
            }
            catch { return "Web"; }
        }

        private void ChooseDownloadDir()
        {
            using (var dlg = new FolderBrowserDialog())
            {
                dlg.Description = "Chọn thư mục lưu video LinkPod";
                dlg.SelectedPath = _config.download_dir;
                dlg.ShowNewFolderButton = true;
                if (dlg.ShowDialog(this) == DialogResult.OK && !string.IsNullOrWhiteSpace(dlg.SelectedPath))
                {
                    _config.download_dir = dlg.SelectedPath;
                    _config.Save();
                    _lblDir.Text = "Lưu vào: " + _config.download_dir;
                    SetStatus("Đã đổi thư mục lưu: " + _config.download_dir);
                }
            }
        }

        private async Task ProbeFirstUrlAsync()
        {
            var urls = ExtractUrls(_txtUrls.Text);
            if (urls.Count == 0) { SetStatus("Hãy dán ít nhất 1 liên kết video hợp lệ."); return; }
            string ytdlp = await EnsureYtdlpAsync();
            if (string.IsNullOrEmpty(ytdlp)) return;

            string url = urls[0];
            SetStatus("Đang phân tích liên kết (" + DetectPlatform(url) + ")…");
            await Task.Run(() =>
            {
                try
                {
                    var psi = new ProcessStartInfo(ytdlp, $"--dump-single-json --no-playlist --no-warnings --skip-download \"{url}\"")
                    {
                        UseShellExecute = false,
                        RedirectStandardOutput = true,
                        RedirectStandardError = true,
                        CreateNoWindow = true,
                        StandardOutputEncoding = Encoding.UTF8
                    };
                    using (var p = Process.Start(psi))
                    {
                        string stdout = p.StandardOutput.ReadToEnd();
                        p.WaitForExit(25000);
                        if (p.ExitCode == 0 && !string.IsNullOrWhiteSpace(stdout))
                        {
                            var ser = new JavaScriptSerializer { MaxJsonLength = 32 * 1024 * 1024 };
                            var d = ser.DeserializeObject(stdout) as Dictionary<string, object>;
                            string title = d != null && d.ContainsKey("title") ? Convert.ToString(d["title"]) : url;
                            string up = d != null && d.ContainsKey("uploader") ? Convert.ToString(d["uploader"]) : "";
                            BeginInvoke((Action)(() =>
                            {
                                _lblPreview.Text = $"✓ {DetectPlatform(url)} · {title}" + (string.IsNullOrEmpty(up) ? "" : $" ({up})");
                                SetStatus("Phân tích xong! Chọn chất lượng rồi bấm Tải xuống ngay.");
                            }));
                            return;
                        }
                    }
                    SetStatus("Không phân tích được liên kết này.");
                }
                catch (Exception ex) { SetStatus("Lỗi phân tích: " + ex.Message); }
            });
        }

        private void StartDownloadsFromInput()
        {
            var urls = ExtractUrls(_txtUrls.Text);
            if (urls.Count == 0) { SetStatus("Chưa có liên kết video hợp lệ."); return; }
            string quality = Qualities[Math.Max(0, _cmbQuality.SelectedIndex)].Item1;
            string cookies = Cookies[Math.Max(0, _cmbCookies.SelectedIndex)].Item1;
            bool subs = _chkSubs.Checked;
            bool playlist = _chkPlaylist.Checked;

            foreach (var u in urls) EnqueueDownload(u, quality, subs, playlist, cookies);
            _txtUrls.Clear();
            _lblPreview.Text = "";
            SetStatus($"Đã thêm {urls.Count} liên kết vào hàng đợi tải xuống.");
        }

        private DownloadEntry EnqueueDownload(string url, string quality, bool subs, bool playlist, string cookies)
        {
            var entry = new DownloadEntry
            {
                url = url,
                title = url,
                platform = DetectPlatform(url),
                quality = quality,
                status = "queued",
                created_at = (DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds
            };
            _tasks.Insert(0, entry);
            RebuildList();
            Task.Run(() => RunDownloadAsync(entry, subs, playlist, cookies));
            return entry;
        }

        private async Task<Dictionary<string, object>> ProbeForBridgeAsync(string url, string cookies)
        {
            try
            {
                string ytdlp = await EnsureYtdlpAsync();
                if (string.IsNullOrEmpty(ytdlp))
                    return new Dictionary<string, object> { { "ok", false }, { "error", "Không tải được yt-dlp.exe" } };
                string cookieArg = (!string.IsNullOrEmpty(cookies) && cookies != "none") ? $"--cookies-from-browser {cookies} " : "";
                var psi = new ProcessStartInfo
                {
                    FileName = ytdlp,
                    Arguments = $"--dump-single-json --no-playlist --no-warnings --skip-download {cookieArg}\"{url}\"",
                    UseShellExecute = false,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    CreateNoWindow = true,
                    StandardOutputEncoding = Encoding.UTF8
                };
                using (var p = Process.Start(psi))
                {
                    string stdout = p.StandardOutput.ReadToEnd();
                    string stderr = p.StandardError.ReadToEnd();
                    p.WaitForExit(25000);
                    if (p.ExitCode == 0 && !string.IsNullOrWhiteSpace(stdout))
                    {
                        var ser = new JavaScriptSerializer { MaxJsonLength = 32 * 1024 * 1024 };
                        var d = ser.DeserializeObject(stdout) as Dictionary<string, object>;
                        string title = d != null && d.ContainsKey("title") ? Convert.ToString(d["title"]) : url;
                        string up = d != null && d.ContainsKey("uploader") ? Convert.ToString(d["uploader"]) : "";
                        var heights = new HashSet<int>();
                        if (d != null && d.ContainsKey("formats") && d["formats"] is object[] fmts)
                        {
                            foreach (var fObj in fmts)
                            {
                                if (fObj is Dictionary<string, object> f && f.ContainsKey("height") && f["height"] != null)
                                {
                                    int h;
                                    if (int.TryParse(Convert.ToString(f["height"]), out h) && h >= 240) heights.Add(h);
                                }
                            }
                        }
                        string durText = "";
                        if (d != null && d.ContainsKey("duration") && d["duration"] != null)
                        {
                            double sec;
                            if (double.TryParse(Convert.ToString(d["duration"]), NumberStyles.Any, CultureInfo.InvariantCulture, out sec) && sec > 0)
                            {
                                var ts = TimeSpan.FromSeconds((int)sec);
                                durText = ts.Hours > 0 ? $"{ts.Hours}:{ts.Minutes:D2}:{ts.Seconds:D2}" : $"{ts.Minutes}:{ts.Seconds:D2}";
                            }
                        }
                        return new Dictionary<string, object>
                        {
                            { "ok", true },
                            { "title", title },
                            { "uploader", up },
                            { "duration", durText },
                            { "platform", DetectPlatform(url) },
                            { "heights", heights.OrderByDescending(x => x).Take(6).ToArray() }
                        };
                    }
                    return new Dictionary<string, object> { { "ok", false }, { "error", string.IsNullOrWhiteSpace(stderr) ? "Không phân tích được liên kết." : stderr.Trim() } };
                }
            }
            catch (Exception ex)
            {
                return new Dictionary<string, object> { { "ok", false }, { "error", ex.Message } };
            }
        }

        private Dictionary<string, object> EnqueueFromBridge(string url, string quality, bool subs, bool playlist, string cookies)
        {
            var res = new Dictionary<string, object>();
            if (IsHandleCreated)
            {
                Invoke((Action)(() =>
                {
                    var e = EnqueueDownload(url, quality, subs, playlist, cookies);
                    SetStatus("Đã nhận link từ Web/Extension: " + e.platform);
                    res["task_id"] = e.id;
                    res["platform"] = e.platform;
                }));
            }
            return res;
        }

        private List<Dictionary<string, object>> ListTasksForBridge()
        {
            var list = new List<Dictionary<string, object>>();
            foreach (var t in _tasks.Take(30).ToList())
            {
                list.Add(new Dictionary<string, object>
                {
                    { "task_id", t.id },
                    { "url", t.url },
                    { "title", t.title },
                    { "platform", t.platform },
                    { "quality", t.quality },
                    { "status", t.status },
                    { "progress", Math.Round(t.progress, 4) },
                    { "speed", t.speed },
                    { "eta", t.eta },
                    { "size_text", t.size_text },
                    { "filepath", t.filepath },
                    { "error", t.error }
                });
            }
            return list;
        }

        private bool OpenFolderFromBridge(string taskId)
        {
            var t = _tasks.FirstOrDefault(x => x.id == taskId && !string.IsNullOrWhiteSpace(x.filepath));
            if (t == null) return false;
            if (IsHandleCreated) BeginInvoke((Action)(() => RevealFile(t.filepath)));
            return true;
        }

        private bool CancelFromBridge(string taskId)
        {
            var t = _tasks.FirstOrDefault(x => x.id == taskId);
            if (t == null) return false;
            if (IsHandleCreated) BeginInvoke((Action)(() => CancelTask(t)));
            return true;
        }

        private async Task RunDownloadAsync(DownloadEntry entry, bool subs, bool playlist, string cookies)
        {
            await _dlSem.WaitAsync();
            try
            {
                if (entry.status == "cancelled") return;
                string ytdlp = await EnsureYtdlpAsync();
                if (string.IsNullOrEmpty(ytdlp))
                {
                    entry.status = "failed";
                    entry.error = "Không tải được yt-dlp.exe";
                    BeginInvoke((Action)RebuildList);
                    return;
                }

                entry.status = "downloading";
                BeginInvoke((Action)RebuildList);

                Directory.CreateDirectory(_config.download_dir);
                string outTpl = Path.Combine(_config.download_dir, "%(title).140B [%(id)s].%(ext)s");
                bool ff = HasFfmpeg();

                var sb = new StringBuilder();
                sb.Append("--newline --no-color --ignore-errors --concurrent-fragments 4 ");
                sb.Append("--progress-template \"download:__LP__|%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s|%(progress._total_bytes_estimate_str)s\" ");
                sb.Append("--print \"after_move:__LP_FILE__|%(filepath)s\" ");
                sb.Append($"-o \"{outTpl}\" ");
                if (!playlist) sb.Append("--no-playlist ");

                if (entry.quality == "mp3") sb.Append("-f bestaudio/best -x --audio-format mp3 --audio-quality 0 ");
                else if (entry.quality == "m4a") sb.Append("-f \"bestaudio[ext=m4a]/bestaudio/best\" -x --audio-format m4a ");
                else if (entry.quality == "2160" || entry.quality == "1080" || entry.quality == "720" || entry.quality == "480")
                {
                    sb.Append(ff
                        ? $"-f \"bestvideo[height<={entry.quality}][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<={entry.quality}]+bestaudio/best[height<={entry.quality}]/best\" --merge-output-format mp4 "
                        : $"-f \"best[height<={entry.quality}][ext=mp4]/best[height<={entry.quality}]/best\" ");
                }
                else
                {
                    sb.Append(ff
                        ? "-f \"bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best\" --merge-output-format mp4 "
                        : "-f \"best[ext=mp4]/best\" ");
                }

                if (subs && entry.quality != "mp3" && entry.quality != "m4a")
                    sb.Append("--write-subs --write-auto-subs --sub-langs vi,en --convert-subs srt ");
                if (!string.IsNullOrEmpty(cookies) && cookies != "none")
                    sb.Append($"--cookies-from-browser {cookies} ");
                sb.Append($"\"{entry.url}\"");

                var psi = new ProcessStartInfo(ytdlp, sb.ToString())
                {
                    UseShellExecute = false,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    CreateNoWindow = true,
                    StandardOutputEncoding = Encoding.UTF8
                };
                using (var proc = Process.Start(psi))
                {
                    _procs[entry.id] = proc;
                    string lastErr = "";
                    DateTime lastUi = DateTime.MinValue;
                    string line;
                    while ((line = await proc.StandardOutput.ReadLineAsync()) != null)
                    {
                        if (entry.status == "cancelled") break;
                        string s = line.Trim();
                        if (s.StartsWith("__LP_FILE__|"))
                        {
                            string fp = s.Substring("__LP_FILE__|".Length).Trim();
                            if (!string.IsNullOrEmpty(fp))
                            {
                                entry.filepath = fp;
                                entry.title = Path.GetFileNameWithoutExtension(fp);
                            }
                        }
                        else if (s.StartsWith("__LP__|"))
                        {
                            var parts = s.Split('|');
                            if (parts.Length >= 5)
                            {
                                var m = PctRe.Match(parts[1]);
                                if (m.Success) entry.progress = Math.Max(0, Math.Min(1, double.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture) / 100.0));
                                entry.speed = parts[2].Trim() == "NA" ? "" : parts[2].Trim();
                                entry.eta = parts[3].Trim() == "NA" ? "" : parts[3].Trim();
                                string sz = parts[4].Trim();
                                if (sz != "NA" && sz != "N/A" && !string.IsNullOrEmpty(sz)) entry.size_text = sz;
                                if ((DateTime.UtcNow - lastUi).TotalMilliseconds > 250)
                                {
                                    lastUi = DateTime.UtcNow;
                                    BeginInvoke((Action)RebuildList);
                                }
                            }
                        }
                        else if (s.Contains("[Merger]") || s.Contains("[ExtractAudio]"))
                        {
                            entry.status = "merging";
                            entry.progress = 0.99;
                            BeginInvoke((Action)RebuildList);
                        }
                        else if (s.StartsWith("[download] Destination:"))
                        {
                            string dp = s.Substring("[download] Destination:".Length).Trim();
                            if (!string.IsNullOrEmpty(dp))
                            {
                                entry.title = Path.GetFileNameWithoutExtension(dp);
                                if (string.IsNullOrEmpty(entry.filepath)) entry.filepath = dp;
                                BeginInvoke((Action)RebuildList);
                            }
                        }
                    }
                    string errText = await proc.StandardError.ReadToEndAsync();
                    if (!string.IsNullOrWhiteSpace(errText)) lastErr = errText.Split('\n').LastOrDefault(x => x.Contains("ERROR:")) ?? errText.Trim();
                    proc.WaitForExit();
                    _procs.Remove(entry.id);

                    if (entry.status != "cancelled")
                    {
                        if (proc.ExitCode == 0 || (!string.IsNullOrEmpty(entry.filepath) && File.Exists(entry.filepath)))
                        {
                            entry.status = "done";
                            entry.progress = 1.0;
                            if (!string.IsNullOrEmpty(entry.filepath) && File.Exists(entry.filepath))
                                entry.size_text = string.Format("{0:F1} MB", new FileInfo(entry.filepath).Length / (1024.0 * 1024.0));
                            SetStatus("Đã tải xong: " + entry.title);
                        }
                        else
                        {
                            entry.status = "failed";
                            entry.error = lastErr.Length > 180 ? lastErr.Substring(0, 180) : lastErr;
                            SetStatus("Tải thất bại: " + entry.error);
                        }
                    }
                }
            }
            catch (Exception ex)
            {
                _procs.Remove(entry.id);
                if (entry.status != "cancelled") { entry.status = "failed"; entry.error = ex.Message; }
            }
            finally
            {
                _dlSem.Release();
                SaveHistory();
                if (!IsDisposed) BeginInvoke((Action)RebuildList);
            }
        }

        private string FormatMeta(DownloadEntry t)
        {
            if (t.status == "queued") return t.platform + " · Đang chờ…";
            if (t.status == "downloading")
                return $"{t.platform} · Đang tải {t.progress * 100:F0}%" +
                       (string.IsNullOrEmpty(t.speed) ? "" : " · " + t.speed) +
                       (string.IsNullOrEmpty(t.size_text) ? "" : " · " + t.size_text) +
                       (string.IsNullOrEmpty(t.eta) ? "" : " · còn " + t.eta);
            if (t.status == "merging") return t.platform + " · Đang hoàn tất tệp video…";
            if (t.status == "done") return t.platform + " · Hoàn tất" + (string.IsNullOrEmpty(t.size_text) ? "" : " · " + t.size_text);
            if (t.status == "cancelled") return t.platform + " · Đã hủy";
            return t.platform + " · Lỗi: " + (string.IsNullOrEmpty(t.error) ? "Không tải được" : t.error);
        }

        private void RebuildList()
        {
            _listPanel.SuspendLayout();
            foreach (Control c in _listPanel.Controls) c.Dispose();
            _listPanel.Controls.Clear();

            if (_tasks.Count == 0)
            {
                _listPanel.Controls.Add(new Label
                {
                    Text = "Chưa có video nào trong danh sách.\nDán link YouTube, Facebook, TikTok, Instagram, X, Bilibili hoặc .mp4/.m3u8 ở trên để tải ngay!",
                    ForeColor = _muted,
                    TextAlign = ContentAlignment.MiddleCenter,
                    Dock = DockStyle.Fill
                });
                _listPanel.ResumeLayout();
                return;
            }

            int y = 4;
            int w = Math.Max(680, _listPanel.ClientSize.Width - 36);
            foreach (var item in _tasks.Take(50))
            {
                var t = item;
                bool active = t.status == "queued" || t.status == "downloading" || t.status == "merging";
                var row = new Panel
                {
                    Location = new Point(14, y),
                    Size = new Size(w, active ? 66 : 54),
                    BackColor = _rowBg,
                    Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right,
                    Cursor = Cursors.Hand
                };
                var lblT = new Label { Text = string.IsNullOrEmpty(t.title) ? t.url : t.title, ForeColor = _text, Font = new Font("Segoe UI", 9.3f, FontStyle.Bold), Location = new Point(12, 7), Size = new Size(w - 130, 20), AutoEllipsis = true, Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right };
                var lblM = new Label { Text = FormatMeta(t), ForeColor = _muted, Font = new Font("Segoe UI", 8.3f), Location = new Point(12, 29), Size = new Size(w - 130, 18), AutoEllipsis = true, Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right };
                row.Controls.Add(lblT);
                row.Controls.Add(lblM);

                if (active)
                {
                    var pb = new ProgressBar { Location = new Point(12, 51), Size = new Size(w - 130, 7), Maximum = 100, Value = Math.Max(0, Math.Min(100, (int)Math.Round(t.progress * 100))), Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right };
                    row.Controls.Add(pb);
                    var btnCancel = MakeBtn("Hủy", false);
                    btnCancel.Location = new Point(w - 92, 16);
                    btnCancel.Size = new Size(78, 30);
                    btnCancel.Anchor = AnchorStyles.Top | AnchorStyles.Right;
                    btnCancel.Click += (s, e) => CancelTask(t);
                    row.Controls.Add(btnCancel);
                }
                else if (t.status == "done")
                {
                    var btnPlay = MakeBtn("Mở", false);
                    btnPlay.Location = new Point(w - 116, 12);
                    btnPlay.Size = new Size(48, 28);
                    btnPlay.Anchor = AnchorStyles.Top | AnchorStyles.Right;
                    btnPlay.Click += (s, e) => OpenFile(t);

                    var btnDir = MakeBtn("📁", false);
                    btnDir.Location = new Point(w - 62, 12);
                    btnDir.Size = new Size(48, 28);
                    btnDir.Anchor = AnchorStyles.Top | AnchorStyles.Right;
                    btnDir.Click += (s, e) => RevealFile(t.filepath);
                    row.Controls.Add(btnPlay);
                    row.Controls.Add(btnDir);
                }

                MouseEventHandler onMouse = (s, e) =>
                {
                    if (e.Button == MouseButtons.Right)
                        ShowItemMenu(t, s as Control ?? row, e.Location);
                    else if (e.Button == MouseButtons.Left && e.Clicks == 2 && !active)
                        OpenFile(t);
                };
                EventHandler enter = (s, e) => row.BackColor = _rowHover;
                EventHandler leave = (s, e) => row.BackColor = _rowBg;
                row.MouseUp += onMouse; lblT.MouseUp += onMouse; lblM.MouseUp += onMouse;
                row.MouseEnter += enter; lblT.MouseEnter += enter; lblM.MouseEnter += enter;
                row.MouseLeave += leave; lblT.MouseLeave += leave; lblM.MouseLeave += leave;

                _listPanel.Controls.Add(row);
                y += row.Height + 6;
            }
            _listPanel.ResumeLayout();
        }

        private void CancelTask(DownloadEntry t)
        {
            t.status = "cancelled";
            if (_procs.TryGetValue(t.id, out var p))
            {
                try { if (!p.HasExited) p.Kill(); } catch { }
                _procs.Remove(t.id);
            }
            SaveHistory();
            RebuildList();
        }

        private void OpenFile(DownloadEntry t)
        {
            if (string.IsNullOrWhiteSpace(t.filepath) || !File.Exists(t.filepath)) { SetStatus("Tệp không còn tồn tại."); return; }
            try { Process.Start(new ProcessStartInfo(t.filepath) { UseShellExecute = true }); } catch (Exception ex) { SetStatus("Lỗi mở tệp: " + ex.Message); }
        }

        private void RevealFile(string fp)
        {
            try
            {
                if (!string.IsNullOrWhiteSpace(fp) && File.Exists(fp)) Process.Start("explorer.exe", "/select,\"" + fp + "\"");
                else Process.Start("explorer.exe", "\"" + _config.download_dir + "\"");
            }
            catch { }
        }

        private void ShowItemMenu(DownloadEntry t, Control owner, Point pt)
        {
            var cm = new ContextMenuStrip();
            bool exists = !string.IsNullOrWhiteSpace(t.filepath) && File.Exists(t.filepath);
            bool active = t.status == "queued" || t.status == "downloading" || t.status == "merging";
            if (active) cm.Items.Add("Hủy tải xuống", null, (s, e) => CancelTask(t));
            else
            {
                cm.Items.Add(new ToolStripMenuItem("Mở video / âm thanh", null, (s, e) => OpenFile(t)) { Enabled = exists });
                cm.Items.Add(new ToolStripMenuItem("Hiển thị trong thư mục", null, (s, e) => RevealFile(t.filepath)) { Enabled = !string.IsNullOrWhiteSpace(t.filepath) });
                cm.Items.Add("Tải lại liên kết này", null, (s, e) => EnqueueDownload(t.url, Qualities[Math.Max(0, _cmbQuality.SelectedIndex)].Item1, _chkSubs.Checked, _chkPlaylist.Checked, Cookies[Math.Max(0, _cmbCookies.SelectedIndex)].Item1));
            }
            cm.Items.Add("Sao chép liên kết gốc", null, (s, e) => { try { Clipboard.SetText(t.url); SetStatus("Đã sao chép liên kết."); } catch { } });
            if (!string.IsNullOrWhiteSpace(t.filepath))
                cm.Items.Add("Sao chép đường dẫn tệp", null, (s, e) => { try { Clipboard.SetText(t.filepath); SetStatus("Đã sao chép đường dẫn tệp."); } catch { } });
            cm.Items.Add(new ToolStripSeparator());
            if (!active)
            {
                cm.Items.Add("Xóa khỏi danh sách", null, (s, e) => { _tasks.Remove(t); SaveHistory(); RebuildList(); });
                if (exists) cm.Items.Add("Xóa tệp khỏi máy tính", null, (s, e) => { try { File.Delete(t.filepath); } catch { } _tasks.Remove(t); SaveHistory(); RebuildList(); });
            }
            cm.Show(owner, pt);
        }

        private async Task CheckAppUpdatesAsync()
        {
            SetStatus("Đang kiểm tra phiên bản LinkPod mới…");
            try
            {
                string json = null;
                foreach (var u in new[] { "https://api.github.com/repos/phuclt093/LinkPod/releases/latest", "https://linkpod.pages.dev/update.json" })
                {
                    try { json = await Http.GetStringAsync(u); if (!string.IsNullOrEmpty(json)) break; } catch { }
                }
                if (string.IsNullOrEmpty(json)) { SetStatus("Không kết nối được máy chủ cập nhật."); return; }
                var d = new JavaScriptSerializer().DeserializeObject(json) as Dictionary<string, object>;
                string latest = (d != null && d.ContainsKey("version") ? Convert.ToString(d["version"]) : (d != null && d.ContainsKey("tag_name") ? Convert.ToString(d["tag_name"]) : "")).TrimStart('v', 'V');
                if (string.IsNullOrEmpty(latest) || latest == AppVersion)
                {
                    SetStatus("LinkPod v" + AppVersion + " đang là bản mới nhất.");
                    return;
                }
                if (MessageBox.Show(this, $"Đã có LinkPod v{latest}! Mở trang tải về bản mới ngay?", "Cập nhật LinkPod", MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
                    Process.Start(new ProcessStartInfo("https://linkpod.pages.dev/download.html") { UseShellExecute = true });
            }
            catch (Exception ex) { SetStatus("Lỗi kiểm tra cập nhật: " + ex.Message); }
        }

        private void LoadHistory()
        {
            try
            {
                string p = Path.Combine(LinkPodConfig.AppDataDir, "history.json");
                if (!File.Exists(p)) return;
                var items = new JavaScriptSerializer().Deserialize<List<DownloadEntry>>(File.ReadAllText(p, Encoding.UTF8));
                if (items != null) _tasks.AddRange(items.Take(40));
            }
            catch { }
        }

        private void SaveHistory()
        {
            try
            {
                string p = Path.Combine(LinkPodConfig.AppDataDir, "history.json");
                var done = _tasks.Where(t => t.status == "done" || t.status == "failed" || t.status == "cancelled").Take(60).ToList();
                File.WriteAllText(p, new JavaScriptSerializer().Serialize(done), new UTF8Encoding(false));
            }
            catch { }
        }
    }
}
