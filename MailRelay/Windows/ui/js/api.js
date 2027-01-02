/* Authenticated Local API & Live SSE Client */
(function (global) {
  'use strict';

  const MF = (global.MF = global.MF || {});

  function getSessionToken() {
    const meta = document.querySelector('meta[name="mf-token"]');
    return meta ? (meta.getAttribute('content') || '').trim() : '';
  }

  async function api(path, method = 'GET', body = null) {
    const headers = { 'X-MF-Token': getSessionToken() };
    const opts = { method, headers, credentials: 'same-origin' };
    if (body !== null) {
      headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(path, opts);
    return await resp.json();
  }

  class StreamClient {
    constructor({ onMessage, onOpen, onError }) {
      this.onMessage = onMessage;
      this.onOpen = onOpen;
      this.onError = onError;
      this.source = null;
      this.retryDelay = 1500;
      this.closed = false;
      this.timer = null;
    }

    connect() {
      if (this.closed || typeof EventSource === 'undefined') return;
      this.disconnect(false);
      try {
        const es = new EventSource('/api/stream');
        this.source = es;
        es.onopen = () => {
          this.retryDelay = 1500;
          if (this.onOpen) this.onOpen();
        };
        es.onmessage = (evt) => {
          try {
            const msg = JSON.parse(evt.data);
            if (this.onMessage) this.onMessage(msg);
          } catch (_) {
            // ignore malformed frame
          }
        };
        es.onerror = () => {
          if (this.onError) this.onError();
          this.disconnect(false);
          if (!this.closed) {
            const wait = this.retryDelay;
            this.retryDelay = Math.min(this.retryDelay * 1.6, 15000);
            this.timer = setTimeout(() => this.connect(), wait);
          }
        };
      } catch (_) {
        // fallback polling handles updates
      }
    }

    disconnect(permanent = true) {
      if (permanent) this.closed = true;
      if (this.timer) {
        clearTimeout(this.timer);
        this.timer = null;
      }
      if (this.source) {
        try { this.source.close(); } catch (_) {}
        this.source = null;
      }
    }
  }

  MF.api = api;
  MF.getSessionToken = getSessionToken;
  MF.StreamClient = StreamClient;
})(window);
