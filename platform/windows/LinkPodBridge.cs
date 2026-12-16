using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace LinkPodApp
{
    /// <summary>
    /// Cầu nối HTTP cục bộ thuần TcpListener trên 127.0.0.1:17890 (không cần quyền Admin trên Windows)
    /// giúp Web LinkPod (linkpod.pages.dev) và Browser Extension gửi link & theo dõi tiến trình trực tiếp.
    /// </summary>
    internal sealed class LinkPodBridgeServer : IDisposable
    {
        public const int DefaultPort = 17890;

        private static readonly Regex AllowedOriginRx = new Regex(
            @"^(https://([a-z0-9-]+\.)?linkpod\.pages\.dev|https?://(localhost|127\.0\.0\.1)(:\d+)?|(chrome|moz|edge|safari-web)-extension://.+)$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private readonly Func<Dictionary<string, object>> _onPing;
        private readonly Func<string, string, Task<Dictionary<string, object>>> _onProbe;
        private readonly Func<string, string, bool, bool, string, Dictionary<string, object>> _onEnqueue;
        private readonly Func<List<Dictionary<string, object>>> _onListTasks;
        private readonly Func<string, bool> _onOpenFolder;
        private readonly Func<string, bool> _onCancel;

        private TcpListener _listener;
        private CancellationTokenSource _cts;

        public LinkPodBridgeServer(
            Func<Dictionary<string, object>> onPing,
            Func<string, string, Task<Dictionary<string, object>>> onProbe,
            Func<string, string, bool, bool, string, Dictionary<string, object>> onEnqueue,
            Func<List<Dictionary<string, object>>> onListTasks,
            Func<string, bool> onOpenFolder,
            Func<string, bool> onCancel)
        {
            _onPing = onPing;
            _onProbe = onProbe;
            _onEnqueue = onEnqueue;
            _onListTasks = onListTasks;
            _onOpenFolder = onOpenFolder;
            _onCancel = onCancel;
        }

        public bool Start(int port = DefaultPort)
        {
            try
            {
                _cts = new CancellationTokenSource();
                _listener = new TcpListener(IPAddress.Loopback, port);
                _listener.Start();
                Task.Run(() => AcceptLoopAsync(_cts.Token));
                return true;
            }
            catch
            {
                Stop();
                return false;
            }
        }

        public void Stop()
        {
            try { _cts?.Cancel(); } catch { }
            try { _listener?.Stop(); } catch { }
            _listener = null;
        }

        public void Dispose() => Stop();

        private async Task AcceptLoopAsync(CancellationToken ct)
        {
            while (!ct.IsCancellationRequested && _listener != null)
            {
                try
                {
                    var client = await _listener.AcceptTcpClientAsync();
                    var _ = Task.Run(() => HandleClientAsync(client));
                }
                catch
                {
                    if (ct.IsCancellationRequested) break;
                }
            }
        }

        private static bool IsAllowedOrigin(string origin)
        {
            return string.IsNullOrWhiteSpace(origin) || AllowedOriginRx.IsMatch(origin.Trim());
        }

        private async Task HandleClientAsync(TcpClient client)
        {
            using (client)
            {
                try
                {
                    client.ReceiveTimeout = 10000;
                    client.SendTimeout = 10000;
                    using (var ns = client.GetStream())
                    {
                        var req = await ReadHttpRequestAsync(ns);
                        if (req == null) return;

                        string origin = req.Headers.ContainsKey("origin") ? req.Headers["origin"] : "";
                        if (!IsAllowedOrigin(origin))
                        {
                            await WriteJsonAsync(ns, 403, origin, new Dictionary<string, object> { { "ok", false }, { "error", "Origin không được phép." } });
                            return;
                        }

                        if (req.Method == "OPTIONS")
                        {
                            await WriteEmptyAsync(ns, 204, origin);
                            return;
                        }

                        string path = req.Path.TrimEnd('/');
                        if (string.IsNullOrEmpty(path)) path = "/";

                        if (req.Method == "GET" && path == "/api/ping")
                        {
                            await WriteJsonAsync(ns, 200, origin, _onPing());
                            return;
                        }

                        if (req.Method == "GET" && path == "/api/tasks")
                        {
                            await WriteJsonAsync(ns, 200, origin, new Dictionary<string, object>
                            {
                                { "ok", true },
                                { "mode", "local" },
                                { "tasks", _onListTasks() }
                            });
                            return;
                        }

                        if (req.Method == "POST" && path == "/api/probe")
                        {
                            var body = ParseJsonObject(req.Body);
                            string url = GetStr(body, "url");
                            string cookies = GetStr(body, "cookies_browser", "none");
                            if (!url.StartsWith("http://", StringComparison.OrdinalIgnoreCase) && !url.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
                            {
                                await WriteJsonAsync(ns, 400, origin, new Dictionary<string, object> { { "ok", false }, { "error", "Liên kết không hợp lệ." } });
                                return;
                            }
                            var res = await _onProbe(url, cookies);
                            bool ok = res.ContainsKey("ok") && Convert.ToBoolean(res["ok"]);
                            await WriteJsonAsync(ns, ok ? 200 : 422, origin, res);
                            return;
                        }

                        if (req.Method == "POST" && path == "/api/download")
                        {
                            var body = ParseJsonObject(req.Body);
                            string url = GetStr(body, "url");
                            if (!url.StartsWith("http://", StringComparison.OrdinalIgnoreCase) && !url.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
                            {
                                await WriteJsonAsync(ns, 400, origin, new Dictionary<string, object> { { "ok", false }, { "error", "Liên kết không hợp lệ." } });
                                return;
                            }
                            string quality = GetStr(body, "quality", "best_mp4");
                            bool subs = GetBool(body, "subtitles");
                            bool playlist = GetBool(body, "playlist");
                            string cookies = GetStr(body, "cookies_browser", "none");
                            var res = _onEnqueue(url, quality, subs, playlist, cookies);
                            res["ok"] = true;
                            res["mode"] = "local";
                            await WriteJsonAsync(ns, 200, origin, res);
                            return;
                        }

                        if (req.Method == "POST" && path.StartsWith("/api/open-folder/", StringComparison.OrdinalIgnoreCase))
                        {
                            string id = path.Substring("/api/open-folder/".Length);
                            bool ok = _onOpenFolder(id);
                            await WriteJsonAsync(ns, ok ? 200 : 404, origin, new Dictionary<string, object> { { "ok", ok } });
                            return;
                        }

                        if (req.Method == "POST" && path.StartsWith("/api/cancel/", StringComparison.OrdinalIgnoreCase))
                        {
                            string id = path.Substring("/api/cancel/".Length);
                            bool ok = _onCancel(id);
                            await WriteJsonAsync(ns, ok ? 200 : 404, origin, new Dictionary<string, object> { { "ok", ok } });
                            return;
                        }

                        await WriteJsonAsync(ns, 404, origin, new Dictionary<string, object> { { "ok", false }, { "error", "Không tìm thấy endpoint." } });
                    }
                }
                catch { }
            }
        }

        private sealed class SimpleHttpReq
        {
            public string Method = "";
            public string Path = "/";
            public Dictionary<string, string> Headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            public string Body = "";
        }

        private static async Task<SimpleHttpReq> ReadHttpRequestAsync(NetworkStream ns)
        {
            var ms = new MemoryStream();
            var buf = new byte[4096];
            int headerEnd = -1;
            while (headerEnd < 0 && ms.Length < 65536)
            {
                int n = await ns.ReadAsync(buf, 0, buf.Length);
                if (n <= 0) return null;
                ms.Write(buf, 0, n);
                headerEnd = FindHeaderEnd(ms.GetBuffer(), (int)ms.Length);
            }
            if (headerEnd < 0) return null;

            string headerText = Encoding.UTF8.GetString(ms.GetBuffer(), 0, headerEnd);
            var lines = headerText.Split(new[] { "\r\n" }, StringSplitOptions.None);
            if (lines.Length == 0) return null;
            var first = lines[0].Split(' ');
            if (first.Length < 2) return null;

            var req = new SimpleHttpReq
            {
                Method = first[0].Trim().ToUpperInvariant(),
                Path = first[1].Split('?')[0]
            };
            for (int i = 1; i < lines.Length; i++)
            {
                int colon = lines[i].IndexOf(':');
                if (colon > 0)
                    req.Headers[lines[i].Substring(0, colon).Trim()] = lines[i].Substring(colon + 1).Trim();
            }

            int contentLen = 0;
            if (req.Headers.ContainsKey("content-length"))
                int.TryParse(req.Headers["content-length"], out contentLen);

            int bodyStart = headerEnd + 4;
            int haveBody = (int)ms.Length - bodyStart;
            if (contentLen > 0 && contentLen <= 2 * 1024 * 1024)
            {
                while (haveBody < contentLen)
                {
                    int n = await ns.ReadAsync(buf, 0, Math.Min(buf.Length, contentLen - haveBody));
                    if (n <= 0) break;
                    ms.Write(buf, 0, n);
                    haveBody += n;
                }
                req.Body = Encoding.UTF8.GetString(ms.GetBuffer(), bodyStart, Math.Min(contentLen, haveBody));
            }
            return req;
        }

        private static int FindHeaderEnd(byte[] data, int len)
        {
            for (int i = 0; i <= len - 4; i++)
            {
                if (data[i] == 13 && data[i + 1] == 10 && data[i + 2] == 13 && data[i + 3] == 10)
                    return i;
            }
            return -1;
        }

        private static Dictionary<string, object> ParseJsonObject(string json)
        {
            if (string.IsNullOrWhiteSpace(json)) return new Dictionary<string, object>();
            try
            {
                var obj = new JavaScriptSerializer().DeserializeObject(json) as Dictionary<string, object>;
                return obj ?? new Dictionary<string, object>();
            }
            catch { return new Dictionary<string, object>(); }
        }

        private static string GetStr(Dictionary<string, object> d, string key, string def = "")
        {
            return (d != null && d.ContainsKey(key) && d[key] != null) ? Convert.ToString(d[key]).Trim() : def;
        }

        private static bool GetBool(Dictionary<string, object> d, string key)
        {
            if (d == null || !d.ContainsKey(key) || d[key] == null) return false;
            try { return Convert.ToBoolean(d[key]); } catch { return false; }
        }

        private static string CorsHeaders(string origin)
        {
            string allow = string.IsNullOrWhiteSpace(origin) ? "*" : origin;
            return $"Access-Control-Allow-Origin: {allow}\r\n" +
                   "Vary: Origin\r\n" +
                   "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n" +
                   "Access-Control-Allow-Headers: Content-Type, X-LinkPod-Key\r\n" +
                   "Access-Control-Allow-Private-Network: true\r\n";
        }

        private static async Task WriteEmptyAsync(NetworkStream ns, int status, string origin)
        {
            string head = $"HTTP/1.1 {status} No Content\r\n{CorsHeaders(origin)}Content-Length: 0\r\nConnection: close\r\n\r\n";
            byte[] b = Encoding.UTF8.GetBytes(head);
            await ns.WriteAsync(b, 0, b.Length);
        }

        private static async Task WriteJsonAsync(NetworkStream ns, int status, string origin, object payload)
        {
            string json = new JavaScriptSerializer { MaxJsonLength = 16 * 1024 * 1024 }.Serialize(payload);
            byte[] body = Encoding.UTF8.GetBytes(json);
            string head = $"HTTP/1.1 {status} OK\r\n{CorsHeaders(origin)}Content-Type: application/json; charset=utf-8\r\nContent-Length: {body.Length}\r\nConnection: close\r\n\r\n";
            byte[] h = Encoding.UTF8.GetBytes(head);
            await ns.WriteAsync(h, 0, h.Length);
            await ns.WriteAsync(body, 0, body.Length);
        }
    }
}
