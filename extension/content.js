/* LinkPod Content Script — Nút nổi tải nhanh siêu gọn trên góc video (Shadow DOM, không phá CSS trang) */

(function () {
  if (window.__linkPodExtInstalled) return;
  window.__linkPodExtInstalled = true;

  let enabled = true;
  let hostEl = null;
  let btnEl = null;
  let currentVideo = null;
  let hideTimer = null;

  try {
    chrome.storage.local.get({ showOverlayBtn: true }, (res) => {
      enabled = !!(res && res.showOverlayBtn);
    });
    chrome.storage.onChanged.addListener((changes) => {
      if (changes.showOverlayBtn) {
        enabled = !!changes.showOverlayBtn.newValue;
        if (!enabled) hideFloatingButton();
      }
    });
  } catch (e) {}

  function ensureButton() {
    if (hostEl) return;
    hostEl = document.createElement('div');
    hostEl.id = 'linkpod-floating-host';
    hostEl.style.cssText = 'position:fixed;z-index:2147483646;display:none;pointer-events:auto;';
    const shadow = hostEl.attachShadow({ mode: 'open' });
    shadow.innerHTML = `
      <style>
        .lp-fab {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          padding: 6px 12px;
          border-radius: 999px;
          border: 1px solid rgba(103, 232, 249, 0.55);
          background: rgba(11, 18, 30, 0.88);
          backdrop-filter: blur(8px);
          color: #ecfeff;
          font: 600 12px/1 system-ui, -apple-system, "Segoe UI", sans-serif;
          cursor: pointer;
          box-shadow: 0 8px 22px rgba(0, 0, 0, 0.42);
          transition: transform .12s ease, background .15s ease;
        }
        .lp-fab:hover {
          background: linear-gradient(135deg, #06b6d4, #10b981);
          color: #04131c;
          transform: translateY(-1px);
        }
        .lp-fab.ok {
          background: #10b981;
          color: #04131c;
          border-color: #6ee7b7;
        }
      </style>
      <button type="button" class="lp-fab" title="Tải video này bằng LinkPod">⬇ Tải LinkPod</button>
    `;
    btnEl = shadow.querySelector('.lp-fab');
    btnEl.addEventListener('mouseenter', () => {
      if (hideTimer) clearTimeout(hideTimer);
    });
    btnEl.addEventListener('mouseleave', () => {
      scheduleHide();
    });
    btnEl.addEventListener('click', (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      const targetUrl = resolveBestTargetUrl(currentVideo);
      btnEl.textContent = '⏳ Đang gửi…';
      chrome.runtime.sendMessage({ type: 'DOWNLOAD_URL', url: targetUrl }, (resp) => {
        if (resp && resp.ok) {
          btnEl.classList.add('ok');
          btnEl.textContent = resp.mode === 'local'
            ? '✓ Đang tải ở LinkPod!'
            : (resp.mode === 'server' ? '✓ Đang xử lý trên VPS!' : '✓ Đã bắt đầu tải!');
        } else {
          btnEl.textContent = '⚠ Mở LinkPod để tải';
        }
        setTimeout(() => {
          if (btnEl) {
            btnEl.classList.remove('ok');
            btnEl.textContent = '⬇ Tải LinkPod';
          }
        }, 2600);
      });
    });
    document.documentElement.appendChild(hostEl);
  }

  function resolveBestTargetUrl(video) {
    // Ưu tiên URL trang trên YouTube/TikTok/Facebook/Instagram/X/Bilibili (yt-dlp giải mã chuẩn 4K+audio)
    const href = window.location.href || '';
    if (/(youtube\.com|youtu\.be|tiktok\.com|facebook\.com|fb\.watch|instagram\.com|x\.com|twitter\.com|bilibili\.com|vimeo\.com)/i.test(href)) {
      return href;
    }
    if (video) {
      const src = video.currentSrc || video.src || '';
      if (src && src.startsWith('http') && !src.startsWith('blob:')) return src;
    }
    return href;
  }

  function positionButtonFor(video) {
    if (!video || !enabled) return;
    const r = video.getBoundingClientRect();
    if (r.width < 180 || r.height < 110 || r.bottom < 0 || r.top > window.innerHeight) {
      hideFloatingButton();
      return;
    }
    ensureButton();
    currentVideo = video;
    const top = Math.max(8, Math.min(window.innerHeight - 44, r.top + 12));
    const left = Math.max(8, Math.min(window.innerWidth - 135, r.right - 132));
    hostEl.style.top = `${top}px`;
    hostEl.style.left = `${left}px`;
    hostEl.style.display = 'block';
  }

  function hideFloatingButton() {
    if (hostEl) hostEl.style.display = 'none';
  }

  function scheduleHide() {
    if (hideTimer) clearTimeout(hideTimer);
    hideTimer = setTimeout(hideFloatingButton, 1800);
  }

  document.addEventListener('mousemove', (ev) => {
    if (!enabled) return;
    const videos = document.querySelectorAll('video');
    for (let i = 0; i < videos.length; i++) {
      const v = videos[i];
      const r = v.getBoundingClientRect();
      if (r.width >= 180 && r.height >= 110 &&
          ev.clientX >= r.left && ev.clientX <= r.right &&
          ev.clientY >= r.top && ev.clientY <= r.bottom) {
        if (hideTimer) clearTimeout(hideTimer);
        positionButtonFor(v);
        return;
      }
    }
  }, { passive: true });

  window.addEventListener('scroll', () => {
    if (hostEl && hostEl.style.display === 'block' && currentVideo) {
      positionButtonFor(currentVideo);
    }
  }, { passive: true });
})();
