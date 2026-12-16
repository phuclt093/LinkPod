/* LinkPod MV3 Background Worker — Bắt luồng media & điều phối Hybrid (Local Companion / VPS Server / Browser Direct) */

const LOCAL_BRIDGE = 'http://127.0.0.1:17890';
const MEDIA_EXT_RE = /\.(mp4|webm|mkv|m3u8|mpd|mp3|m4a)(\?|#|$)/i;
const SKIP_SNIFF_RE = /(googlevideo\.com|doubleclick\.net|googlesyndication|segment|chunk|init\.mp4|\.ts(\?|$)|\.m4s(\?|$))/i;
const VIDEO_SITE_RE = /(youtube\.com\/(watch|shorts|live)|youtu\.be\/|tiktok\.com\/|facebook\.com\/(watch|reel|share\/v|.*\/videos)|fb\.watch\/|instagram\.com\/(reel|p|tv)\/|(x|twitter)\.com\/.*\/status\/|bilibili\.com\/video|vimeo\.com\/\d+|dailymotion\.com\/video)/i;

// Lưu media bắt được theo từng tabId (tối đa 16 mục / tab)
const tabMediaMap = new Map();

const DEFAULT_SETTINGS = {
  quality: 'best_mp4',
  subtitles: false,
  showOverlayBtn: true,
  serverUrl: '',
  apiKey: ''
};

async function getSettings() {
  try {
    const res = await chrome.storage.local.get(DEFAULT_SETTINGS);
    return Object.assign({}, DEFAULT_SETTINGS, res || {});
  } catch (e) {
    return Object.assign({}, DEFAULT_SETTINGS);
  }
}

function classifyMediaUrl(url, contentType) {
  const ct = (contentType || '').toLowerCase();
  const cleanPath = (url || '').split('?')[0].toLowerCase();
  if (cleanPath.endsWith('.m3u8') || ct.includes('mpegurl')) return { kind: 'HLS (.m3u8)', direct: false };
  if (cleanPath.endsWith('.mpd') || ct.includes('dash+xml')) return { kind: 'DASH (.mpd)', direct: false };
  if (cleanPath.endsWith('.mp4') || ct.includes('video/mp4')) return { kind: 'MP4', direct: true };
  if (cleanPath.endsWith('.webm') || ct.includes('video/webm')) return { kind: 'WebM', direct: true };
  if (cleanPath.endsWith('.mp3') || ct.includes('audio/mpeg')) return { kind: 'MP3', direct: true };
  if (cleanPath.endsWith('.m4a') || ct.includes('audio/mp4')) return { kind: 'M4A', direct: true };
  if (ct.startsWith('video/')) return { kind: 'Video', direct: true };
  return null;
}

function updateBadge(tabId) {
  if (typeof tabId !== 'number' || tabId < 0) return;
  const list = tabMediaMap.get(tabId) || [];
  const text = list.length > 0 ? String(list.length) : '';
  try {
    chrome.action.setBadgeText({ tabId, text });
    chrome.action.setBadgeBackgroundColor({ tabId, color: '#06b6d4' });
  } catch (e) {}
}

function recordMedia(tabId, url, contentType, sizeBytes) {
  if (typeof tabId !== 'number' || tabId < 0 || !url || !url.startsWith('http')) return;
  if (SKIP_SNIFF_RE.test(url)) return;
  const info = classifyMediaUrl(url, contentType);
  if (!info) return;

  const list = tabMediaMap.get(tabId) || [];
  if (list.some((x) => x.url === url)) return;
  list.unshift({
    url,
    kind: info.kind,
    direct: info.direct,
    sizeBytes: Number(sizeBytes || 0),
    ts: Date.now()
  });
  if (list.length > 16) list.length = 16;
  tabMediaMap.set(tabId, list);
  updateBadge(tabId);
}

// Bắt luồng video/audio theo phản hồi mạng (chỉ đọc header, không chặn request)
try {
  chrome.webRequest.onHeadersReceived.addListener(
    (details) => {
      if (details.tabId < 0 || details.statusCode < 200 || details.statusCode >= 400) return;
      let ctype = '';
      let clen = 0;
      for (const h of details.responseHeaders || []) {
        const name = (h.name || '').toLowerCase();
        if (name === 'content-type') ctype = h.value || '';
        else if (name === 'content-length') clen = parseInt(h.value || '0', 10) || 0;
      }
      if (MEDIA_EXT_RE.test(details.url) || ctype.toLowerCase().startsWith('video/') || ctype.toLowerCase().includes('mpegurl')) {
        // Bỏ qua các mảnh rất nhỏ (< 40KB) trừ playlist .m3u8/.mpd
        const isManifest = /\.(m3u8|mpd)(\?|$)/i.test(details.url) || ctype.toLowerCase().includes('mpegurl');
        if (!isManifest && clen > 0 && clen < 40960) return;
        recordMedia(details.tabId, details.url, ctype, clen);
      }
    },
    { urls: ['http://*/*', 'https://*/*'] },
    ['responseHeaders']
  );
} catch (e) {}

chrome.tabs.onRemoved.addListener((tabId) => tabMediaMap.delete(tabId));
chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.status === 'loading' && changeInfo.url) {
    tabMediaMap.delete(tabId);
    updateBadge(tabId);
  }
});

async function pingEndpoint(baseUrl, apiKey, timeoutMs = 1500) {
  const clean = (baseUrl || '').replace(/\/+$/, '');
  if (!clean) return null;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const headers = {};
    if (apiKey) headers['X-LinkPod-Key'] = apiKey;
    const resp = await fetch(`${clean}/api/ping`, { headers, signal: ctrl.signal });
    if (!resp.ok) return null;
    const data = await resp.json();
    if (data && data.ok) return Object.assign({ baseUrl: clean }, data);
  } catch (e) {} finally {
    clearTimeout(timer);
  }
  return null;
}

async function detectBackend() {
  const cfg = await getSettings();
  const local = await pingEndpoint(LOCAL_BRIDGE, '', 900);
  if (local) return { connected: true, mode: 'local', baseUrl: LOCAL_BRIDGE, apiKey: '', info: local };
  if (cfg.serverUrl) {
    const remote = await pingEndpoint(cfg.serverUrl, cfg.apiKey, 2500);
    if (remote) return { connected: true, mode: 'server', baseUrl: remote.baseUrl, apiKey: cfg.apiKey, info: remote };
  }
  return { connected: false, mode: 'browser', baseUrl: '', apiKey: '', info: null };
}

async function sendDownloadToBackend(url, options) {
  const cfg = await getSettings();
  const quality = (options && options.quality) || cfg.quality || 'best_mp4';
  const subtitles = typeof (options && options.subtitles) === 'boolean' ? options.subtitles : !!cfg.subtitles;
  const backend = await detectBackend();

  if (backend.connected) {
    const headers = { 'Content-Type': 'application/json' };
    if (backend.apiKey) headers['X-LinkPod-Key'] = backend.apiKey;
    const resp = await fetch(`${backend.baseUrl}/api/download`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ url, quality, subtitles, playlist: false, cookies_browser: 'none' })
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      throw new Error((data && data.error) || `Lỗi HTTP ${resp.status}`);
    }
    return { ok: true, mode: backend.mode, task_id: data.task_id, baseUrl: backend.baseUrl, apiKey: backend.apiKey };
  }

  // Fallback: nếu là file trực tiếp (.mp4/.webm/.mp3/.m4a), tải thẳng bằng trình duyệt
  const cls = classifyMediaUrl(url, '');
  if (cls && cls.direct) {
    await chrome.downloads.download({ url, saveAs: false });
    return { ok: true, mode: 'browser' };
  }

  // Không có app desktop & không có VPS → mở LinkPod Web kèm sẵn link để người dùng cài app hoặc dùng VPS
  const webUrl = `https://linkpod.pages.dev/?url=${encodeURIComponent(url)}#web-downloader`;
  await chrome.tabs.create({ url: webUrl });
  return { ok: true, mode: 'web_redirect' };
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    try {
      if (!msg || !msg.type) {
        sendResponse({ ok: false, error: 'Invalid message' });
        return;
      }
      if (msg.type === 'GET_STATUS') {
        const backend = await detectBackend();
        const cfg = await getSettings();
        sendResponse({ ok: true, backend, settings: cfg });
        return;
      }
      if (msg.type === 'GET_TAB_MEDIA') {
        const tabId = msg.tabId;
        const tab = await chrome.tabs.get(tabId);
        const sniffed = tabMediaMap.get(tabId) || [];
        const isVideoPage = VIDEO_SITE_RE.test(tab.url || '');
        sendResponse({
          ok: true,
          tabUrl: tab.url || '',
          tabTitle: tab.title || '',
          isVideoPage,
          media: sniffed
        });
        return;
      }
      if (msg.type === 'DIRECT_DOWNLOAD') {
        await chrome.downloads.download({ url: msg.url, saveAs: false });
        sendResponse({ ok: true, mode: 'browser' });
        return;
      }
      if (msg.type === 'DOWNLOAD_URL') {
        const res = await sendDownloadToBackend(msg.url, msg.options || {});
        sendResponse(res);
        return;
      }
      if (msg.type === 'SAVE_SETTINGS') {
        await chrome.storage.local.set(msg.settings || {});
        sendResponse({ ok: true });
        return;
      }
      if (msg.type === 'POLL_SERVER_FILE') {
        const { baseUrl, apiKey, taskId } = msg;
        const headers = {};
        if (apiKey) headers['X-LinkPod-Key'] = apiKey;
        const resp = await fetch(`${baseUrl}/api/tasks`, { headers });
        const data = await resp.json();
        const task = (data.tasks || []).find((t) => t.task_id === taskId) || null;
        if (task && task.status === 'done' && task.download_url) {
          const dlUrl = `${baseUrl}${task.download_url}${apiKey ? `?key=${encodeURIComponent(apiKey)}` : ''}`;
          await chrome.downloads.download({ url: dlUrl, saveAs: false });
        }
        sendResponse({ ok: true, task });
        return;
      }
      sendResponse({ ok: false, error: 'Unknown type' });
    } catch (err) {
      sendResponse({ ok: false, error: String(err && err.message ? err.message : err) });
    }
  })();
  return true;
});
