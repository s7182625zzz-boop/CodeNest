/* Shared UI Utilities, Safe Formatters, Focus Trap, Dialogs, Toasts & Sparkline SVG */
(function (global) {
  'use strict';

  const MF = (global.MF = global.MF || {});

  const KNOWN_BRANDS = new Set([
    'qq', '163', '126', 'yeah', 'exmail', 'gmail', 'qiye_aliyun', 'feishu',
    'aliyun', 'outlook', 'sina', 'custom', 'bark', 'wecom', 'dingtalk',
    'telegram', 'pushplus', 'serverchan', 'webhook', 'all', 'none',
  ]);

  function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, (c) => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    }[c]));
  }

  function brandClass(id) {
    const k = String(id || 'custom').toLowerCase();
    return 'brand-' + (KNOWN_BRANDS.has(k) ? k : 'custom');
  }

  function shortMark(label) {
    const s = String(label || '').replace(/[^A-Za-z0-9\u4e00-\u9fa5]/g, '');
    if (/^[A-Za-z0-9]+$/.test(s)) return s.slice(0, 2).toUpperCase();
    return s.slice(0, 2) || '邮';
  }

  function formatBytes(n) {
    const b = Number(n || 0);
    if (b < 1024) return `${b} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
    return `${(b / (1024 * 1024)).toFixed(2)} MB`;
  }

  function formatDayLabel(ts) {
    const d = String(ts || '').slice(0, 10);
    if (!d) return '较早';
    const now = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    const today = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
    const yest = new Date(now.getTime() - 86400000);
    const yesterday = `${yest.getFullYear()}-${pad(yest.getMonth() + 1)}-${pad(yest.getDate())}`;
    if (d === today) return '今天';
    if (d === yesterday) return '昨天';
    return d;
  }

  function formatRelativeTime(ts) {
    const s = String(ts || '').trim();
    if (!s) return '';
    const dt = new Date(s.replace(' ', 'T'));
    if (isNaN(dt.getTime())) return s.slice(11, 16) || s;
    const diffSec = Math.floor((Date.now() - dt.getTime()) / 1000);
    if (diffSec >= 0 && diffSec < 60) return '刚刚';
    if (diffSec >= 60 && diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
    const day = formatDayLabel(s);
    const hm = s.slice(11, 16);
    if (day === '今天') return `今天 ${hm}`;
    if (day === '昨天') return `昨天 ${hm}`;
    return `${s.slice(5, 10)} ${hm}`;
  }

  function linkifyEscaped(rawText) {
    const safe = esc(rawText || '');
    return safe.replace(
      /(https?:\/\/[^\s<>"'）)]+)/g,
      '<a class="reader-link" href="$1" target="_blank" rel="noopener noreferrer">$1</a>'
    );
  }

  function getGreetingText() {
    const h = new Date().getHours();
    if (h < 6) return '凌晨好';
    if (h < 12) return '上午好';
    if (h < 14) return '中午好';
    if (h < 18) return '下午好';
    return '晚上好';
  }

  function buildSparklineSvg(buckets) {
    const list = Array.isArray(buckets) && buckets.length ? buckets : [];
    if (!list.length) return '';
    const maxVal = Math.max(1, ...list.map((b) => (b.pushed || 0) + (b.filtered || 0) + (b.waiting || 0)));
    const barW = 6;
    const gap = 3;
    const totalW = list.length * (barW + gap) - gap;
    const height = 26;
    const rects = list.map((b, i) => {
      const cnt = (b.pushed || 0) + (b.filtered || 0) + (b.waiting || 0);
      const h = cnt > 0 ? Math.max(4, Math.round((cnt / maxVal) * (height - 2))) : 2;
      const x = i * (barW + gap);
      const y = height - h;
      const cls = cnt > 0 ? 'spark-bar' : 'spark-bar-empty';
      return `<rect class="${cls}" x="${x}" y="${y}" width="${barW}" height="${h}" rx="2"><title>${esc(b.hour)} · 推送 ${b.pushed || 0} / 过滤 ${b.filtered || 0} / 未送达 ${b.waiting || 0}</title></rect>`;
    }).join('');
    return `<svg class="spark-svg" viewBox="0 0 ${totalW} ${height}" role="img" aria-label="近 24 小时收信量趋势">${rects}</svg>`;
  }

  function showToast(msg, type = 'ok') {
    const wrap = document.getElementById('toastStack');
    if (!wrap) return;
    const el = document.createElement('div');
    el.className = 'toast ' + type;
    const ico = type === 'err'
      ? '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 8v5"/><path d="M12 16h.01"/></svg>'
      : '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>';
    el.innerHTML = ico + `<span>${esc(msg)}</span>`;
    wrap.appendChild(el);
    setTimeout(() => {
      el.classList.add('fade-out');
      setTimeout(() => el.remove(), 220);
    }, 3200);
  }

  function copyText(text, label = '已复制', triggerBtn = null) {
    if (!text) return;
    navigator.clipboard.writeText(text).then(() => {
      showToast(`${label}：${text.length > 36 ? text.slice(0, 36) + '…' : text}`, 'ok');
      if (triggerBtn) {
        const prev = triggerBtn.textContent;
        triggerBtn.textContent = '已复制 ✓';
        triggerBtn.classList.add('copied');
        setTimeout(() => {
          triggerBtn.textContent = prev;
          triggerBtn.classList.remove('copied');
        }, 1500);
      }
    }).catch(() => showToast('复制失败', 'err'));
  }

  let lastFocusedEl = null;
  let alertResolver = null;

  function openBackdrop(id) {
    lastFocusedEl = document.activeElement;
    const el = document.getElementById(id);
    if (!el) return;
    el.classList.add('open');
    setTimeout(() => {
      const first = el.querySelector('input:not([type="hidden"]):not(.is-hidden), select, button, textarea, [tabindex="0"]');
      if (first) first.focus();
    }, 20);
  }

  function closeBackdrop(id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove('open');
    if (lastFocusedEl && typeof lastFocusedEl.focus === 'function') {
      try { lastFocusedEl.focus(); } catch (_) {}
    }
    lastFocusedEl = null;
  }

  function closeDialog(val) {
    closeBackdrop('alertBackdrop');
    if (alertResolver) {
      const r = alertResolver;
      alertResolver = null;
      r(val);
    }
  }

  function showDialog({ title, message, confirmText = '好', cancelText = '', destructive = false }) {
    return new Promise((resolve) => {
      alertResolver = resolve;
      document.getElementById('alertTitle').textContent = title;
      document.getElementById('alertMsg').textContent = message;
      const box = document.getElementById('alertActions');
      box.innerHTML = '';
      if (cancelText) {
        const cBtn = document.createElement('button');
        cBtn.type = 'button';
        cBtn.className = 'btn btn-neutral';
        cBtn.textContent = cancelText;
        cBtn.addEventListener('click', () => closeDialog(false));
        box.appendChild(cBtn);
      }
      const okBtn = document.createElement('button');
      okBtn.type = 'button';
      okBtn.className = 'btn ' + (destructive ? 'btn-destructive' : 'btn-prominent');
      okBtn.textContent = confirmText;
      okBtn.addEventListener('click', () => closeDialog(true));
      box.appendChild(okBtn);
      openBackdrop('alertBackdrop');
      setTimeout(() => okBtn.focus(), 25);
    });
  }

  MF.ui = {
    esc,
    brandClass,
    shortMark,
    formatBytes,
    formatDayLabel,
    formatRelativeTime,
    linkifyEscaped,
    getGreetingText,
    buildSparklineSvg,
    showToast,
    copyText,
    openBackdrop,
    closeBackdrop,
    showDialog,
    closeDialog,
  };
})(window);
