/* Application Controller — Event Delegation, State Orchestration, Modals & Shortcuts */
(function (global) {
  'use strict';

  const MF = (global.MF = global.MF || {});
  const { api, StreamClient } = MF;
  const {
    esc, brandClass, showToast, copyText, openBackdrop, closeBackdrop, showDialog, closeDialog,
  } = MF.ui;
  const R = MF.render;

  let appState = null;
  let currentTab = 'home';
  let editingIndex = null;
  let editingChannelIndex = null;
  let editingRuleIndex = null;
  let selectedProvider = 'qq';
  let selectedChannelType = 'feishu';
  let groupManuallyEdited = false;
  let outlookPollTimer = null;
  let histStatusFilter = 'ALL';
  let histCodeOnly = false;
  let logLevelFilter = 'ALL';
  let modalRouteMode = 'default';
  let accProxyMode = 'inherit';
  let chProxyMode = 'direct';
  let globalProxyMode = 'direct';
  let settingsDirty = false;
  let inactiveExpanded = null;
  let cachedLogs = [];
  let currentDetailEvent = null;

  const TAB_ORDER = ['home', 'dashboard', 'accounts', 'channels', 'history', 'settings', 'logs'];
  const TAB_TITLES = {
    home: '主页',
    dashboard: '路由分流',
    accounts: '邮箱管理',
    channels: '发送通道',
    history: '转发历史',
    settings: '全局设置',
    logs: '实时日志',
  };
  const DOMAIN_PRESET_MAP = {
    'qq.com': 'qq', 'foxmail.com': 'qq',
    '163.com': '163', '126.com': '126', 'yeah.net': '126',
    'gmail.com': 'gmail', 'googlemail.com': 'gmail',
    'outlook.com': 'outlook', 'hotmail.com': 'outlook', 'live.com': 'outlook', 'msn.com': 'outlook',
    'aliyun.com': 'aliyun', 'feishu.cn': 'feishu',
  };

  /* Theme Handling */
  function syncThemeColorMeta() {
    const mode = document.documentElement.getAttribute('data-theme');
    const isDark = mode === 'dark' || (!mode && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
    const meta = document.getElementById('metaThemeColor');
    if (meta) meta.setAttribute('content', isDark ? '#000000' : '#f2f2f7');
  }

  function applyThemePref(mode) {
    const m = ['system', 'light', 'dark'].includes(mode) ? mode : 'system';
    if (m === 'system') document.documentElement.removeAttribute('data-theme');
    else document.documentElement.setAttribute('data-theme', m);
    document.querySelectorAll('[data-theme-opt]').forEach((b) =>
      b.setAttribute('aria-selected', String(b.dataset.themeOpt === m))
    );
    syncThemeColorMeta();
  }

  function setThemePref(mode) {
    try { localStorage.setItem('mf_theme', mode); } catch (_) {}
    applyThemePref(mode);
  }

  function updateDocTitle() {
    const err = (appState && appState.error_count) || 0;
    const page = TAB_TITLES[currentTab] || '主页';
    document.title = err > 0 ? `(${err} 异常) ${page} — 多邮箱转发助手 Windows v1.0` : `${page} — 多邮箱转发助手 Windows v1.0`;
  }

  function renderToolbar() {
    document.getElementById('toolbarTitle').textContent = TAB_TITLES[currentTab] || '主页';
    updateDocTitle();
    const box = document.getElementById('toolbarActions');
    if (currentTab === 'home') {
      box.innerHTML = `<button type="button" class="btn btn-neutral btn-sm" data-action="switch-tab" data-tab="history">搜索历史</button>`;
    } else if (currentTab === 'dashboard') {
      box.innerHTML = `<button type="button" class="btn btn-neutral btn-sm" data-action="open-channel-modal" data-ch-type="feishu">添加通道</button>`;
    } else if (currentTab === 'accounts') {
      box.innerHTML = `
        <button type="button" class="btn btn-neutral btn-sm" id="btnTestAll" data-action="test-all-accounts">批量测试</button>
        <button type="button" class="btn btn-prominent btn-sm" data-action="open-account-modal">添加邮箱</button>
      `;
    } else if (currentTab === 'channels') {
      box.innerHTML = `
        <button type="button" class="btn btn-neutral btn-sm" id="btnTestAllCh" data-action="test-all-channels">测试全部</button>
        <button type="button" class="btn btn-prominent btn-sm" data-action="open-channel-modal" data-ch-type="feishu">添加通道</button>
      `;
    } else if (currentTab === 'history') {
      box.innerHTML = `
        <button type="button" class="btn btn-neutral btn-sm" data-action="export-history" data-fmt="csv">导出 CSV</button>
        <button type="button" class="btn btn-destructive-tinted btn-sm" data-action="clear-history">清空历史</button>
      `;
    } else if (currentTab === 'settings') {
      const dirtyPill = settingsDirty ? `<span class="pill pill-orange">有未保存更改</span>` : '';
      box.innerHTML = `${dirtyPill}<button type="button" class="btn btn-prominent btn-sm" data-action="save-global-settings">保存设置</button>`;
    } else {
      box.innerHTML = '';
    }
  }

  function switchTab(name) {
    currentTab = name;
    document.querySelectorAll('[data-tab]').forEach((el) => {
      if (el.dataset.tab === name) el.setAttribute('aria-current', 'page');
      else el.removeAttribute('aria-current');
    });
    document.querySelectorAll('.view').forEach((v) => v.classList.toggle('active', v.id === 'view-' + name));
    const scroller = document.getElementById('scroller');
    scroller.scrollTop = 0;
    const pane = document.getElementById('mainPane');
    pane.classList.remove('is-scrolled');
    pane.classList.toggle('on-home', name === 'home');
    renderToolbar();
    if (name === 'logs') refreshLogs();
    if (name === 'settings') fillSettingsForm();
    if (name === 'history') renderHistory(true);
  }

  function triggerSignalBurst() {
    const track = document.getElementById('pipeTrack');
    if (!track) return;
    track.classList.remove('burst');
    void track.offsetWidth;
    track.classList.add('burst');
    setTimeout(() => track.classList.remove('burst'), 1450);
  }

  function updateHistoryAccountOptions() {
    const sel = document.getElementById('histAccountFilter');
    if (!sel || document.activeElement === sel) return;
    const prev = sel.value || 'ALL';
    const names = new Set();
    (appState.history_accounts || []).forEach(name => names.add(name));
    ((appState.config && appState.config.accounts) || []).forEach((a) => { if (a.name) names.add(a.name); });
    const opts = '<option value="ALL">全部邮箱</option>' + Array.from(names).map((n) => `<option value="${esc(n)}">${esc(n)}</option>`).join('');
    if (sel.innerHTML !== opts) {
      sel.innerHTML = opts;
      if (Array.from(sel.options).some((o) => o.value === prev)) sel.value = prev;
    }
  }

  let historyOffset = 0, historyRequest = 0, historyTimer, historyKey = '';
  const pageSize = 40;

  function renderHistory(force = false) {
    if (!appState || currentTab !== 'history') return;
    const keyword = document.getElementById('histSearch').value.trim();
    const account = document.getElementById('histAccountFilter').value;
    const filters = { keyword, account, status: histStatusFilter, code_only: histCodeOnly ? '1' : '0' };
    const key = JSON.stringify(filters);
    if (key !== historyKey) historyOffset = 0;
    historyKey = key;
    const request = ++historyRequest;
    const box = document.getElementById('historyContainer');
    const range = document.getElementById('historyRange');
    const prev = document.getElementById('histPrev'), next = document.getElementById('histNext');
    clearTimeout(historyTimer);
    box.setAttribute('aria-busy', 'true');
    historyTimer = setTimeout(async () => {
      try {
        const qs = new URLSearchParams({ ...filters, limit: pageSize, offset: historyOffset });
        const res = await api('/api/events?' + qs);
        if (request !== historyRequest || currentTab !== 'history') return;
        if (!res.ok) throw Error();
        historyOffset = res.offset;
        const end = historyOffset + res.events.length;
        range.textContent = res.total ? `第 ${historyOffset+1}–${end} 条，共 ${res.total} 条` : '没有匹配的记录';
        prev.disabled = historyOffset === 0;
        next.disabled = end >= res.total;
        R.renderHistoryPage(res.events, force);
      } catch (_) {
        if (request !== historyRequest) return;
        range.textContent = '历史加载失败，请检查本地服务';
        box.innerHTML = '<button type="button" class="btn btn-neutral" data-action="history-refresh">重新加载</button>';
        prev.disabled = next.disabled = true;
      } finally {
        if (request === historyRequest) box.removeAttribute('aria-busy');
      }
    }, keyword ? 180 : 0);
  }

  function renderAll(force = false) {
    if (!appState) return;
    const running = appState.running;
    const errCount = appState.error_count || 0;

    const sideStatus = document.getElementById('sideStatus');
    sideStatus.className = 'relay-pill' + (running ? (errCount > 0 ? ' degraded' : ' running') : '');
    document.getElementById('sideStatusText').textContent = running
      ? (errCount > 0 ? `运行中 · ${errCount} 异常` : '长连接监控中')
      : '已暂停监控';

    const navAcc = document.getElementById('navAccBadge');
    navAcc.textContent = errCount > 0 ? `${errCount} 异常` : `${appState.enabled_count}/${appState.total_accounts}`;
    navAcc.className = 'nav-count' + (errCount > 0 ? ' err' : '');
    document.getElementById('navChBadge').textContent = `${appState.enabled_channels_count || 0}/${appState.total_channels || 0}`;
    document.getElementById('navHistBadge').textContent = appState.history_count || 0;

    document.getElementById('heroTitle').textContent = running
      ? (errCount > 0 ? `实时中继运行中（${errCount} 个邮箱连接异常）` : '实时中继运行中')
      : '实时中继已暂停';
    document.getElementById('heroSub').textContent = running
      ? `启动于 ${appState.started_at} · 已启用 ${appState.enabled_channels_count} 个发送通道 · 差异热重载`
      : '启用邮箱与发送通道后，点击「启动监控」开始转发。';

    const pipeTrack = document.getElementById('pipeTrack');
    if (pipeTrack) {
      const hasBurst = pipeTrack.classList.contains('burst');
      pipeTrack.className = 'pipe-track' + (running ? ' live' : '') + (hasBurst ? ' burst' : '');
    }

    const btnToggle = document.getElementById('btnToggleMonitor');
    document.getElementById('btnPollNow').disabled = !running;
    btnToggle.textContent = running ? '停止监控' : '启动监控';
    btnToggle.className = running ? 'btn btn-destructive-tinted btn-sm' : 'btn btn-prominent btn-sm';

    document.getElementById('statEnabled').textContent = appState.enabled_count;
    document.getElementById('statTotal').textContent = appState.total_accounts;
    document.getElementById('statToday').textContent = appState.today_forwarded || 0;
    document.getElementById('statForwarded').textContent = appState.total_forwarded || 0;
    const setAuto = document.getElementById('setAutostart');
    if (setAuto) setAuto.checked = !!appState.autostart;

    updateDocTitle();
    R.renderHome(appState, force);
    R.renderDashLiveChips(appState, force);
    R.renderDashChannels(appState, force);
    R.renderRouteMatrix(appState, force);
    R.renderContentRules(appState, force);
    R.renderAccounts(appState, inactiveExpanded, force);
    R.renderChannels(appState, force);
    R.renderSecurityAndStorageStatus(appState);
    updateHistoryAccountOptions();
    if (currentTab === 'history') renderHistory(force);
  }

  function setOfflineState(offline) {
    document.getElementById('offlineBanner').classList.toggle('show', offline);
  }

  async function refreshState(force = false) {
    try {
      const res = await api('/api/state');
      if (res.ok && appState && res.data.version < appState.version) return;
      if (!res.ok) { setOfflineState(true); return; }
      if (res.ok) {
        setOfflineState(false);
        appState = res.data;
        renderAll(force);
      }
    } catch (_) {
      setOfflineState(true);
    }
  }

  /* Logs */
  function renderLogBuffer() {
    const box = document.getElementById('logBox');
    const kw = (document.getElementById('logSearch').value || '').trim().toLowerCase();
    const list = kw ? cachedLogs.filter((l) => (l.formatted || '').toLowerCase().includes(kw)) : cachedLogs;
    if (!list.length) {
      box.textContent = '暂无匹配的日志记录。';
      return;
    }
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 44;
    box.innerHTML = list.map((l) => `
      <div class="log-entry ${esc(l.level)}">
        <span class="log-ts">${esc(l.time)}</span>
        <span class="log-msg">${esc(l.message)}</span>
      </div>
    `).join('');
    if (atBottom) box.scrollTop = box.scrollHeight;
  }

  async function refreshLogs() {
    try {
      const res = await api('/api/logs?level=' + encodeURIComponent(logLevelFilter));
      if (res.ok) {
        cachedLogs = res.logs || [];
        renderLogBuffer();
      }
    } catch (_) {}
  }

  /* Settings Form */
  function markSettingsDirty() {
    if (!settingsDirty) {
      settingsDirty = true;
      renderToolbar();
    }
  }

  function setGlobalProxyMode(mode, byUser = false) {
    globalProxyMode = mode;
    document.querySelectorAll('[data-gproxy]').forEach((b) =>
      b.setAttribute('aria-selected', String(b.dataset.gproxy === mode))
    );
    document.getElementById('setGlobalProxy').classList.toggle('is-hidden', mode !== 'custom');
    if (byUser) markSettingsDirty();
  }

  function fillSettingsForm() {
    if (!appState) return;
    const cfg = appState.config || {};
    const gf = cfg.global_filters || {};
    document.getElementById('setPollInterval').value = cfg.poll_interval_seconds || 15;
    document.getElementById('setBodyMax').value = cfg.body_max_chars || 240;
    document.getElementById('setMaxBatch').value = cfg.max_push_per_poll || 10;
    document.getElementById('setQuietHours').value = cfg.quiet_hours || '';
    document.getElementById('setBypassCode').checked = cfg.bypass_quiet_on_code !== false;
    const gp = (cfg.proxy || '').trim();
    if (!gp) {
      setGlobalProxyMode('direct', false);
      document.getElementById('setGlobalProxy').value = '';
    } else if (gp.toLowerCase() === 'system' || gp.toLowerCase() === 'auto') {
      setGlobalProxyMode('system', false);
      document.getElementById('setGlobalProxy').value = '';
    } else {
      setGlobalProxyMode('custom', false);
      document.getElementById('setGlobalProxy').value = gp;
    }
    document.getElementById('setGlobalExcludeKw').value = (gf.exclude_keywords || []).join('\n');
    document.getElementById('setGlobalExcludeSender').value = (gf.exclude_senders || []).join('\n');
    document.getElementById('setAutostart').checked = !!appState.autostart;
    const dn = (cfg.desktop_notify || 'code').toLowerCase();
    document.querySelectorAll('[data-dnotify]').forEach((b) =>
      b.setAttribute('aria-selected', String(b.dataset.dnotify === dn))
    );
    document.getElementById('setAutoCopyCode').checked = !!cfg.auto_copy_code;
    document.getElementById('setProtectContent').checked = !!cfg.protect_content;
    document.getElementById('setImapIdle').checked = cfg.use_imap_idle !== false;
    const sp = appState.system_proxy;
    document.getElementById('sysProxyHint').textContent = sp
      ? `当前检测到 Windows 系统代理：${sp}`
      : '当前未检测到 Windows 系统代理（若已开 TUN 模式，选直连即可）';
    R.renderSecurityAndStorageStatus(appState);
    settingsDirty = false;
    renderToolbar();
  }

  async function saveInstantSetting(patch, okMsg) {
    const res = await api('/api/config/global', 'POST', patch);
    if (res.ok) {
      appState = res.data;
      renderAll(true);
      showToast(okMsg || '设置已生效', 'ok');
    } else {
      showToast(res.message || '保存失败', 'err');
      fillSettingsForm();
    }
  }

  async function saveGlobalSettings() {
    const splitLines = (s) => s.replace(/，/g, ',').split(/[\n,]+/).map((x) => x.trim()).filter(Boolean);
    const payload = {
      poll_interval_seconds: parseInt(document.getElementById('setPollInterval').value || '15', 10),
      body_max_chars: parseInt(document.getElementById('setBodyMax').value || '240', 10),
      max_push_per_poll: parseInt(document.getElementById('setMaxBatch').value || '10', 10),
      quiet_hours: document.getElementById('setQuietHours').value.trim(),
      bypass_quiet_on_code: document.getElementById('setBypassCode').checked,
      proxy: globalProxyMode === 'direct' ? '' : (globalProxyMode === 'system' ? 'system' : document.getElementById('setGlobalProxy').value.trim()),
      global_filters: {
        exclude_keywords: splitLines(document.getElementById('setGlobalExcludeKw').value),
        exclude_senders: splitLines(document.getElementById('setGlobalExcludeSender').value),
      },
    };
    const res = await api('/api/config/global', 'POST', payload);
    if (res.ok) {
      appState = res.data;
      settingsDirty = false;
      renderToolbar();
      renderAll(true);
      showToast('全局设置已保存', 'ok');
    } else {
      showToast(res.message || '保存失败', 'err');
    }
  }

  /* Detail Inspector (with live SQLite delivery audit ledger) */
  let detailRequest = 0;
  async function openDetailModal(evId) {
    const request = ++detailRequest;
    try {
      const res = await api('/api/events/detail?id=' + encodeURIComponent(evId));
      if (request !== detailRequest) return;
      if (!res.ok || !res.data) throw Error();
      currentDetailEvent = res.data;
      R.renderDetailModalContent(appState, res.data);
      openBackdrop('detailModal');
    } catch (_) {
      if (request === detailRequest) showToast('记录已清理或本地服务不可用', 'err');
    }
  }

  /* Content Routing Rules Modal */
  function updateRuleModalFields() {
    const mtype = document.getElementById('rMatchType').value;
    const needPattern = !['has_code', 'has_attachment'].includes(mtype);
    document.getElementById('rPatternField').classList.toggle('is-hidden', !needPattern);
    const act = document.getElementById('rAction').value;
    document.getElementById('rChannelsBox').classList.toggle('is-hidden', act === 'drop');
    document.getElementById('rBarkLvField').classList.toggle('is-hidden', act === 'drop');
  }

  function openRuleModal(idx = null) {
    editingRuleIndex = idx;
    const rules = (appState && appState.config && appState.config.routing_rules) || [];
    const accounts = (appState && appState.config && appState.config.accounts) || [];
    const channels = (appState && appState.config && appState.config.channels) || [];

    const scopeSel = document.getElementById('rScopeAccount');
    scopeSel.innerHTML = '<option value="">所有邮箱均生效</option>'
      + accounts.map((a) => `<option value="${esc(a.email)}">${esc(a.name || a.email)} (${esc(a.email)})</option>`).join('');

    const rule = (idx !== null && rules[idx]) ? rules[idx] : {
      name: '', account_email: '', match_type: 'has_code', pattern: '', action: 'route', channel_ids: [], bark_level: '',
    };
    document.getElementById('ruleModalTitle').textContent = idx === null ? '添加智能内容路由规则' : `编辑规则：${rule.name}`;
    document.getElementById('rName').value = rule.name || '';
    scopeSel.value = rule.account_email || '';
    document.getElementById('rMatchType').value = rule.match_type || 'has_code';
    document.getElementById('rPattern').value = rule.pattern || '';
    document.getElementById('rAction').value = rule.action || 'route';
    document.getElementById('rBarkLevel').value = rule.bark_level || '';

    const selSet = new Set(rule.channel_ids || []);
    const box = document.getElementById('rChannelChecks');
    box.innerHTML = channels.length
      ? channels.map((ch) => `
          <label class="ch-check-chip">
            <input type="checkbox" class="r-ch-cb" value="${esc(ch.id)}" ${selSet.has(ch.id) ? 'checked' : ''} />
            <span class="select-dot ${brandClass(ch.type)}" aria-hidden="true"></span>
            <span>${esc(ch.name)}</span>
          </label>
        `).join('')
      : '<span class="field-help">请先在「发送通道」添加通道。</span>';

    document.getElementById('ruleModalErr').className = 'inline-banner';
    updateRuleModalFields();
    openBackdrop('ruleModal');
  }

  async function saveRuleFromModal() {
    const rules = JSON.parse(JSON.stringify((appState.config && appState.config.routing_rules) || []));
    const mtype = document.getElementById('rMatchType').value;
    const pat = document.getElementById('rPattern').value.trim();
    const act = document.getElementById('rAction').value;
    const cids = act === 'route'
      ? Array.from(document.querySelectorAll('.r-ch-cb:checked')).map((el) => el.value)
      : [];
    const errBox = document.getElementById('ruleModalErr');

    if (!['has_code', 'has_attachment'].includes(mtype) && !pat) {
      errBox.className = 'inline-banner err';
      errBox.textContent = '请填写匹配关键词、发件人或正则表达式';
      return;
    }
    if (act === 'route' && !cids.length) {
      errBox.className = 'inline-banner err';
      errBox.textContent = '请至少勾选 1 个目标发送通道';
      return;
    }

    const existing = editingRuleIndex !== null ? rules[editingRuleIndex] : null;
    const item = {
      id: existing ? existing.id : '',
      name: document.getElementById('rName').value.trim() || (mtype === 'has_code' ? '验证码定向分流' : '内容分流规则'),
      enabled: existing ? (existing.enabled !== false) : true,
      account_email: document.getElementById('rScopeAccount').value,
      match_type: mtype,
      pattern: pat,
      action: act,
      channel_ids: cids,
      bark_level: document.getElementById('rBarkLevel').value,
    };
    if (editingRuleIndex !== null && editingRuleIndex < rules.length) rules[editingRuleIndex] = item;
    else rules.push(item);

    const res = await api('/api/rules/save', 'POST', { rules });
    if (res.ok) {
      appState = res.data;
      renderAll(true);
      closeBackdrop('ruleModal');
      showToast(res.message || '规则已保存', 'ok');
    } else {
      errBox.className = 'inline-banner err';
      errBox.textContent = res.message || '保存失败';
    }
  }

  /* Dry-run Rule Sandbox */
  async function runDryRun() {
    const box = document.getElementById('drResult');
    const attRaw = document.getElementById('drAttachments').value.trim();
    const payload = {
      account_index: document.getElementById('drAccount').value,
      sender: document.getElementById('drSender').value.trim(),
      subject: document.getElementById('drSubject').value.trim(),
      body: document.getElementById('drBody').value,
      attachments: attRaw ? attRaw.split(/[,，\n]+/).map((x) => x.trim()).filter(Boolean) : [],
    };
    const res = await api('/api/rules/dry-run', 'POST', payload);
    if (!res.ok) {
      box.className = 'inline-banner err';
      box.textContent = res.message || '模拟失败';
      return;
    }
    const d = res.data;
    const chNames = (d.target_channels || []).map((c) => c.name).join('、') || '无';
    const extra = [
      d.code ? `提取验证码：${d.code}` : '',
      (d.tags || []).length ? `标签：${d.tags.join('/')}` : '',
      d.bark_level_override ? `Bark 级别：${d.bark_level_override}` : '',
    ].filter(Boolean).join(' · ');
    box.className = 'inline-banner ' + (d.would_push ? 'ok' : 'warn');
    box.textContent = d.would_push
      ? `将推送至 [${chNames}]（${d.reason}）${extra ? ' · ' + extra : ''}`
      : `不会推送（${d.reason}）${extra ? ' · ' + extra : ''}`;
  }

  /* Channel Modal (Secret-safe: never exposes stored keys, blank preserves existing) */
  function setChProxyMode(mode) {
    chProxyMode = mode;
    document.querySelectorAll('[data-cproxy]').forEach((b) =>
      b.setAttribute('aria-selected', String(b.dataset.cproxy === mode))
    );
    document.getElementById('cCustomProxyRow').classList.toggle('is-hidden', mode !== 'custom');
  }

  function setChProxyFields(proxyVal) {
    const v = (proxyVal || '').trim();
    if (!v) { setChProxyMode('direct'); document.getElementById('cProxy').value = ''; }
    else if (v.toLowerCase() === 'system' || v.toLowerCase() === 'auto') { setChProxyMode('system'); document.getElementById('cProxy').value = ''; }
    else { setChProxyMode('custom'); document.getElementById('cProxy').value = v; }
  }

  function getChProxyValue() {
    if (chProxyMode === 'direct') return '';
    if (chProxyMode === 'system') return 'system';
    return document.getElementById('cProxy').value.trim();
  }

  function renderChTypeButtons() {
    const grid = document.getElementById('chTypeGrid');
    const list = (appState && appState.channel_meta) || [];
    grid.innerHTML = list.map((m) => `
      <button type="button" class="preset-tile" data-action="select-ch-type" data-ch-type="${esc(m.id)}" aria-pressed="${String(m.id === selectedChannelType)}">
        ${esc(m.label)}
      </button>
    `).join('');
    document.getElementById('chTypeHint').textContent = R.getChannelMeta(appState, selectedChannelType).hint || '';
  }

  function selectChannelType(typeId, isUserClick) {
    selectedChannelType = typeId;
    renderChTypeButtons();
    document.querySelectorAll('.ch-fields').forEach((el) => el.classList.add('is-hidden'));
    const map = {
      bark: 'cFieldsBark', feishu: 'cFieldsFeishu', wecom: 'cFieldsWecom', dingtalk: 'cFieldsDingtalk',
      telegram: 'cFieldsTelegram', pushplus: 'cFieldsPushplus', serverchan: 'cFieldsServerchan', webhook: 'cFieldsWebhook',
    };
    const target = document.getElementById(map[typeId] || 'cFieldsWebhook');
    if (target) target.classList.remove('is-hidden');
    if (isUserClick) {
      if (editingChannelIndex === null) document.getElementById('cName').value = R.getChannelMeta(appState, typeId).label;
      setChProxyFields(typeId === 'telegram' ? 'system' : '');
    }
  }

  function openChannelModal(idx, defaultType = 'feishu') {
    editingChannelIndex = idx;
    document.getElementById('chTestResult').className = 'inline-banner';
    const secretPlaceholders = {
      cBarkUrl: 'https://api.day.app/你的22位专属Key/',
      cFeishuUrl: 'https://open.feishu.cn/open-apis/bot/v2/hook/xxxxxxxx',
      cFeishuSecret: '可选',
      cWecomUrl: 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxxxxxxx',
      cDingUrl: 'https://oapi.dingtalk.com/robot/send?access_token=xxxxxxxx',
      cDingSecret: 'SECxxxxxxxx',
      cTgToken: '123456789:ABCdef…',
      cPpToken: '官网复制的 Token',
      cScKey: 'SCTxxxx / sctp123t… / https://…',
      cWhUrl: 'https://your-server.com/hook',
      cWhHeaders: 'Authorization: Bearer your_token',
    };
    Object.keys(secretPlaceholders).forEach((id) => {
      const el = document.getElementById(id);
      el.value = '';
      el.placeholder = secretPlaceholders[id];
      el.classList.remove('invalid');
    });
    document.getElementById('cTgChatId').value = '';
    document.getElementById('cPpTopic').value = '';
    document.getElementById('cBarkLevel').value = 'active';
    document.getElementById('cBarkSound').value = '';
    document.getElementById('cTgBase').value = 'https://api.telegram.org';
    document.getElementById('cTemplate').value = '';

    if (idx === null) {
      document.getElementById('chModalTitle').textContent = '添加发送通道';
      document.getElementById('cName').value = R.getChannelMeta(appState, defaultType).label;
      setChProxyFields(defaultType === 'telegram' ? 'system' : '');
      selectChannelType(defaultType, false);
    } else {
      const ch = appState.config.channels[idx];
      document.getElementById('chModalTitle').textContent = '编辑通道：' + ch.name;
      document.getElementById('cName').value = ch.name || '';
      document.getElementById('cTemplate').value = ch.message_template || '';
      setChProxyFields(ch.proxy || '');

      const setSavedPh = (id, hasFlag, masked) => {
        if (hasFlag) document.getElementById(id).placeholder = `已安全保存 (${masked || '••••'})，留空保持不变`;
      };
      if (ch.type === 'bark') {
        setSavedPh('cBarkUrl', ch.has_url, ch.url_masked);
        document.getElementById('cBarkLevel').value = ch.level || 'active';
        document.getElementById('cBarkSound').value = ch.sound || '';
      } else if (ch.type === 'feishu') {
        setSavedPh('cFeishuUrl', ch.has_webhook_url, ch.webhook_url_masked);
        setSavedPh('cFeishuSecret', ch.has_secret, ch.secret_masked);
      } else if (ch.type === 'wecom') {
        setSavedPh('cWecomUrl', ch.has_webhook_url, ch.webhook_url_masked);
      } else if (ch.type === 'dingtalk') {
        setSavedPh('cDingUrl', ch.has_webhook_url, ch.webhook_url_masked);
        setSavedPh('cDingSecret', ch.has_secret, ch.secret_masked);
      } else if (ch.type === 'telegram') {
        setSavedPh('cTgToken', ch.has_bot_token, ch.bot_token_masked);
        document.getElementById('cTgChatId').value = ch.chat_id || '';
        document.getElementById('cTgBase').value = ch.api_base || 'https://api.telegram.org';
      } else if (ch.type === 'pushplus') {
        setSavedPh('cPpToken', ch.has_token, ch.token_masked);
        document.getElementById('cPpTopic').value = ch.topic || '';
      } else if (ch.type === 'serverchan') {
        setSavedPh('cScKey', ch.has_sendkey, ch.sendkey_masked);
      } else if (ch.type === 'webhook') {
        setSavedPh('cWhUrl', ch.has_url, ch.url_masked);
        setSavedPh('cWhHeaders', ch.has_headers, ch.headers_masked);
      }
      selectChannelType(ch.type || 'webhook', false);
    }
    openBackdrop('channelModal');
  }

  function collectChannelForm() {
    const existing = (editingChannelIndex !== null && appState) ? appState.config.channels[editingChannelIndex] : null;
    const base = {
      id: existing ? existing.id : '',
      name: document.getElementById('cName').value.trim(),
      type: selectedChannelType,
      enabled: existing ? (existing.enabled !== false) : true,
      proxy: getChProxyValue(),
      message_template: document.getElementById('cTemplate').value.trim(),
    };
    if (selectedChannelType === 'bark') {
      base.url = document.getElementById('cBarkUrl').value.trim();
      base.level = document.getElementById('cBarkLevel').value;
      base.sound = document.getElementById('cBarkSound').value;
    } else if (selectedChannelType === 'feishu') {
      base.webhook_url = document.getElementById('cFeishuUrl').value.trim();
      base.secret = document.getElementById('cFeishuSecret').value.trim();
    } else if (selectedChannelType === 'wecom') {
      base.webhook_url = document.getElementById('cWecomUrl').value.trim();
    } else if (selectedChannelType === 'dingtalk') {
      base.webhook_url = document.getElementById('cDingUrl').value.trim();
      base.secret = document.getElementById('cDingSecret').value.trim();
    } else if (selectedChannelType === 'telegram') {
      base.bot_token = document.getElementById('cTgToken').value.trim();
      base.chat_id = document.getElementById('cTgChatId').value.trim();
      base.api_base = document.getElementById('cTgBase').value.trim() || 'https://api.telegram.org';
    } else if (selectedChannelType === 'pushplus') {
      base.token = document.getElementById('cPpToken').value.trim();
      base.topic = document.getElementById('cPpTopic').value.trim();
    } else if (selectedChannelType === 'serverchan') {
      base.sendkey = document.getElementById('cScKey').value.trim();
    } else if (selectedChannelType === 'webhook') {
      base.url = document.getElementById('cWhUrl').value.trim();
      base.headers = document.getElementById('cWhHeaders').value.trim();
    }
    return base;
  }

  function validateChannelForm(ch) {
    const existing = (editingChannelIndex !== null && appState) ? appState.config.channels[editingChannelIndex] : null;
    const sameType = existing && existing.type === ch.type;
    const reqMap = {
      bark: ['cBarkUrl', ch.url || (sameType && existing.has_url), '请填写 Bark 推送地址'],
      feishu: ['cFeishuUrl', ch.webhook_url || (sameType && existing.has_webhook_url), '请填写飞书机器人 Webhook 地址'],
      wecom: ['cWecomUrl', ch.webhook_url || (sameType && existing.has_webhook_url), '请填写企业微信机器人 Webhook 地址'],
      dingtalk: ['cDingUrl', ch.webhook_url || (sameType && existing.has_webhook_url), '请填写钉钉机器人 Webhook 地址'],
      pushplus: ['cPpToken', ch.token || (sameType && existing.has_token), '请填写 PushPlus Token'],
      serverchan: ['cScKey', ch.sendkey || (sameType && existing.has_sendkey), '请填写 Server酱 SendKey'],
      webhook: ['cWhUrl', ch.url || (sameType && existing.has_url), '请填写 Webhook URL'],
    };
    if (ch.type === 'telegram') {
      if (!ch.bot_token && !(sameType && existing.has_bot_token)) {
        document.getElementById('cTgToken').classList.add('invalid');
        return '请填写 Telegram Bot Token';
      }
      if (!ch.chat_id) {
        document.getElementById('cTgChatId').classList.add('invalid');
        return '请填写 Telegram Chat ID';
      }
      return '';
    }
    const rule = reqMap[ch.type];
    if (rule && !rule[1]) {
      const el = document.getElementById(rule[0]);
      if (el) { el.classList.add('invalid'); el.focus(); }
      return rule[2];
    }
    return '';
  }

  /* Account Modal */
  function setRouteMode(mode) {
    modalRouteMode = mode;
    document.querySelectorAll('[data-rmode]').forEach((b) =>
      b.setAttribute('aria-selected', String(b.dataset.rmode === mode))
    );
    document.getElementById('mChannelPicker').classList.toggle('is-hidden', mode !== 'custom');
    updateNotifPreview();
  }

  function renderChannelPicker(selectedIds) {
    const box = document.getElementById('mChannelPicker');
    const channels = (appState && appState.config && appState.config.channels) || [];
    const defId = (appState && appState.default_channel_id) || '';
    const defCh = channels.find((c) => c.id === defId);
    const defLabel = defId === '__ALL__' ? '全部通道' : (defCh ? defCh.name : '默认');
    document.getElementById('mDefaultRouteLabel').textContent = `走默认（${defLabel}）`;

    const isCustom = Array.isArray(selectedIds) && selectedIds.length > 0;
    const sel = new Set(selectedIds || []);
    if (!channels.length) {
      box.innerHTML = '<span class="field-help">暂无通道，请先去「发送通道」添加。</span>';
    } else {
      box.innerHTML = channels.map((ch) => `
        <label class="ch-check-chip">
          <input type="checkbox" class="m-ch-cb" value="${esc(ch.id)}" ${sel.has(ch.id) ? 'checked' : ''} />
          <span class="select-dot ${brandClass(ch.type)}" aria-hidden="true"></span>
          <span>${esc(ch.name)}</span>
        </label>
      `).join('');
    }
    setRouteMode(isCustom ? 'custom' : 'default');
  }

  function renderPresetButtons() {
    const grid = document.getElementById('presetGrid');
    const providers = (appState && appState.providers) || [];
    grid.innerHTML = providers.map((p) => `
      <button type="button" class="preset-tile" data-action="select-provider" data-provider="${esc(p.id)}" aria-pressed="${String(p.id === selectedProvider)}">
        ${esc(p.label)}
      </button>
    `).join('');
    document.getElementById('providerHint').textContent = R.getProviderMeta(appState, selectedProvider).hint || '';
  }

  function setAccProxyMode(mode) {
    accProxyMode = mode;
    document.querySelectorAll('[data-mproxy]').forEach((b) =>
      b.setAttribute('aria-selected', String(b.dataset.mproxy === mode))
    );
    document.getElementById('mCustomProxyRow').classList.toggle('is-hidden', mode !== 'custom');
  }

  function setProxyFields(proxyVal) {
    const v = (proxyVal || '').trim();
    const low = v.toLowerCase();
    if (!v || low === 'inherit') { setAccProxyMode('inherit'); document.getElementById('mProxy').value = ''; }
    else if (low === 'direct' || low === 'none') { setAccProxyMode('direct'); document.getElementById('mProxy').value = ''; }
    else if (low === 'system' || low === 'auto') { setAccProxyMode('system'); document.getElementById('mProxy').value = ''; }
    else { setAccProxyMode('custom'); document.getElementById('mProxy').value = v; }
  }

  function getProxyValueFromForm() {
    if (accProxyMode === 'inherit') return '';
    if (accProxyMode === 'direct') return 'direct';
    if (accProxyMode === 'system') return 'system';
    return document.getElementById('mProxy').value.trim();
  }

  function getPreviewTargetChannel() {
    const channels = (appState && appState.config && appState.config.channels) || [];
    if (modalRouteMode === 'custom') {
      const checked = Array.from(document.querySelectorAll('.m-ch-cb:checked')).map((el) => el.value);
      const picked = channels.filter((c) => checked.includes(c.id));
      if (picked.length) return picked[0];
    }
    const defId = (appState && appState.default_channel_id) || '';
    return channels.find((c) => c.id === defId) || channels[0] || { type: 'bark', name: 'iPhone Bark' };
  }

  function updateNotifPreview() {
    const name = document.getElementById('mName').value.trim() || R.getProviderMeta(appState, selectedProvider).label;
    const group = document.getElementById('mGroup').value.trim() || ('邮件-' + name);
    const lvMap = { active: '普通响铃', timeSensitive: '穿透专注', passive: '静默通知' };
    const lv = lvMap[document.getElementById('mLevel').value] || '普通响铃';
    const snd = document.getElementById('mSound').value;
    const targetCh = getPreviewTargetChannel();
    const card = document.getElementById('notifPreview');

    card.classList.remove('style-feishu', 'style-wecom');
    if (targetCh.type === 'feishu') {
      card.classList.add('style-feishu');
      document.getElementById('prevCardHeader').textContent = `飞书卡片 · ${targetCh.name}`;
      document.getElementById('prevCardTag').textContent = '交互卡片';
      document.getElementById('prevTopLeft').innerHTML = `来源：<strong>${esc(name)}</strong>`;
      document.getElementById('prevMeta').textContent = '刚刚';
    } else if (targetCh.type === 'wecom' || targetCh.type === 'dingtalk') {
      card.classList.add('style-wecom');
      document.getElementById('prevCardHeader').textContent = `${R.getChannelMeta(appState, targetCh.type).label} · ${targetCh.name}`;
      document.getElementById('prevCardTag').textContent = 'Markdown';
      document.getElementById('prevTopLeft').innerHTML = `来源：<strong>${esc(name)}</strong>`;
      document.getElementById('prevMeta').textContent = '刚刚';
    } else {
      document.getElementById('prevTopLeft').innerHTML = `分组：<strong>${esc(group)}</strong>`;
      document.getElementById('prevMeta').textContent = targetCh.type === 'bark' ? (lv + (snd ? ` · ${snd}` : '')) : targetCh.name;
    }
    document.getElementById('prevTitle').textContent = `[${name}] 示例：您的登录验证码`;
  }

  function autoFillGroup() {
    if (!groupManuallyEdited) {
      const name = document.getElementById('mName').value.trim();
      document.getElementById('mGroup').value = name ? ('邮件-' + name) : '';
    }
  }

  function updateAuthUi() {
    const isOutlook = selectedProvider === 'outlook' || document.getElementById('mAuthType').value === 'oauth2_microsoft';
    document.getElementById('outlookAuthBox').classList.toggle('is-hidden', !isOutlook);
    const authType = document.getElementById('mAuthType').value;
    document.getElementById('mPasswordWrap').classList.toggle('is-hidden', isOutlook && authType === 'oauth2_microsoft');
  }

  function selectProvider(id, isUserClick) {
    selectedProvider = id;
    renderPresetButtons();
    const meta = R.getProviderMeta(appState, id);
    if (isUserClick) {
      document.getElementById('mHost').value = meta.imap_host || '';
      document.getElementById('mPort').value = meta.imap_port || 993;
      document.getElementById('mAuthType').value = meta.auth_type || 'password';
      setProxyFields(meta.default_proxy || '');
      if (editingIndex === null && !document.getElementById('mName').value.trim()) {
        document.getElementById('mName').value = meta.label;
        autoFillGroup();
      }
    }
    updateAuthUi();
    updateNotifPreview();
  }

  function openAccountModal(idx, focusRoute = false) {
    editingIndex = idx;
    groupManuallyEdited = idx !== null;
    document.getElementById('modalTestResult').className = 'inline-banner';
    document.getElementById('outlookFlowBox').className = 'inline-banner';
    document.getElementById('mEmail').classList.remove('invalid');
    document.getElementById('mEmailErr').classList.remove('show');
    document.getElementById('mPassword').type = 'password';
    document.getElementById('mFolderChips').classList.add('is-hidden');
    document.getElementById('mFolderChips').innerHTML = '';

    if (idx === null) {
      document.getElementById('modalTitle').textContent = '添加邮箱';
      ['mName', 'mGroup', 'mEmail', 'mPassword', 'mPoll', 'mBarkUrl', 'mClientId', 'mIncSenders', 'mExcSenders', 'mIncKw', 'mExcKw'].forEach((id) => {
        document.getElementById(id).value = '';
      });
      document.getElementById('mPassword').placeholder = '填写授权码，非登录密码';
      document.getElementById('mPwdSavedHint').classList.add('is-hidden');
      document.getElementById('mBarkUrl').placeholder = '一般留空，统一在发送通道管理';
      document.getElementById('mLevel').value = 'active';
      document.getElementById('mSound').value = '';
      setProxyFields('');
      renderChannelPicker([]);
      document.getElementById('mHost').value = 'imap.qq.com';
      document.getElementById('mPort').value = 993;
      document.getElementById('mFolders').value = 'INBOX';
      document.getElementById('mUseSsl').checked = true;
      document.getElementById('mExtractCode').checked = true;
      document.getElementById('mMarkRead').checked = false;
      document.getElementById('mAuthType').value = 'password';
      document.getElementById('mTenant').value = 'consumers';
      selectProvider('qq', false);
    } else {
      const acc = appState.config.accounts[idx];
      document.getElementById('modalTitle').textContent = '编辑邮箱：' + (acc.name || acc.email);
      document.getElementById('mName').value = acc.name || '';
      document.getElementById('mGroup').value = acc.bark_group || '';
      document.getElementById('mEmail').value = acc.email || '';
      document.getElementById('mPassword').value = '';
      document.getElementById('mPassword').placeholder = acc.has_password
        ? `已安全保存 (${acc.password_masked || '••••'})，留空保持不变`
        : '填写授权码，非登录密码';
      document.getElementById('mPwdSavedHint').classList.toggle('is-hidden', !acc.has_password);
      document.getElementById('mBarkUrl').value = '';
      document.getElementById('mBarkUrl').placeholder = acc.has_bark_url
        ? `已保存 (${acc.bark_url_masked || '••••'})，留空保持不变`
        : '一般留空，统一在发送通道管理';
      document.getElementById('mLevel').value = acc.bark_level || 'active';
      document.getElementById('mSound').value = acc.bark_sound || '';
      setProxyFields(acc.proxy || '');
      renderChannelPicker(acc.channel_ids || []);
      const meta = R.getProviderMeta(appState, acc.provider || 'custom');
      document.getElementById('mHost').value = acc.imap_host || meta.imap_host || '';
      document.getElementById('mPort').value = acc.imap_port || meta.imap_port || 993;
      document.getElementById('mFolders').value = (acc.folders || ['INBOX']).join(', ');
      document.getElementById('mPoll').value = acc.poll_interval || '';
      document.getElementById('mUseSsl').checked = acc.use_ssl !== false;
      document.getElementById('mExtractCode').checked = acc.extract_code !== false;
      document.getElementById('mMarkRead').checked = !!acc.mark_as_read;
      document.getElementById('mAuthType').value = acc.auth_type || meta.auth_type || 'password';
      document.getElementById('mClientId').value = acc.oauth2_client_id || '';
      document.getElementById('mTenant').value = acc.oauth2_tenant || 'consumers';
      const f = acc.filters || {};
      document.getElementById('mIncSenders').value = (f.include_senders || []).join('\n');
      document.getElementById('mExcSenders').value = (f.exclude_senders || []).join('\n');
      document.getElementById('mIncKw').value = (f.include_keywords || []).join('\n');
      document.getElementById('mExcKw').value = (f.exclude_keywords || []).join('\n');
      selectProvider(acc.provider || 'custom', false);
    }
    updateNotifPreview();
    openBackdrop('accountModal');
    if (focusRoute) {
      setTimeout(() => {
        const rb = document.getElementById('mRouteBox');
        rb.scrollIntoView({ behavior: 'smooth', block: 'center' });
        rb.classList.add('flash');
        setTimeout(() => rb.classList.remove('flash'), 1200);
      }, 80);
    }
  }

  function closeModal(id) {
    closeBackdrop(id);
    if (id === 'accountModal' && outlookPollTimer) {
      clearInterval(outlookPollTimer);
      outlookPollTimer = null;
    }
  }

  function collectAccountForm() {
    const existing = (editingIndex !== null && appState) ? appState.config.accounts[editingIndex] : null;
    const splitLines = (s) => s.replace(/，/g, ',').split(/[\n,]+/).map((x) => x.trim()).filter(Boolean);
    const selectedChannelIds = modalRouteMode === 'custom'
      ? Array.from(document.querySelectorAll('.m-ch-cb:checked')).map((el) => el.value)
      : [];
    return {
      enabled: existing ? !!existing.enabled : true,
      name: document.getElementById('mName').value.trim(),
      provider: selectedProvider,
      email: document.getElementById('mEmail').value.trim(),
      password: document.getElementById('mPassword').value.trim(),
      auth_type: document.getElementById('mAuthType').value,
      oauth2_client_id: document.getElementById('mClientId').value.trim(),
      oauth2_tenant: document.getElementById('mTenant').value.trim() || 'consumers',
      imap_host: document.getElementById('mHost').value.trim(),
      imap_port: parseInt(document.getElementById('mPort').value || '993', 10),
      use_ssl: document.getElementById('mUseSsl').checked,
      bark_url: document.getElementById('mBarkUrl').value.trim(),
      bark_group: document.getElementById('mGroup').value.trim(),
      bark_level: document.getElementById('mLevel').value,
      bark_sound: document.getElementById('mSound').value,
      channel_ids: selectedChannelIds,
      proxy: getProxyValueFromForm(),
      poll_interval: document.getElementById('mPoll').value ? parseInt(document.getElementById('mPoll').value, 10) : null,
      folders: splitLines(document.getElementById('mFolders').value),
      mark_as_read: document.getElementById('mMarkRead').checked,
      extract_code: document.getElementById('mExtractCode').checked,
      filters: {
        include_senders: splitLines(document.getElementById('mIncSenders').value),
        exclude_senders: splitLines(document.getElementById('mExcSenders').value),
        include_keywords: splitLines(document.getElementById('mIncKw').value),
        exclude_keywords: splitLines(document.getElementById('mExcKw').value),
      },
    };
  }

  /* Async Action Handlers */
  async function runDiagnostics() {
    const panel = document.getElementById('diagPanel');
    panel.className = 'grouped batch-panel open';
    panel.innerHTML = '<div class="list-row"><div class="row-sub">正在运行全链路系统体检…</div></div>';
    const res = await api('/api/diagnostics');
    if (!res.ok) {
      panel.innerHTML = `<div class="list-row"><div class="row-error">${esc(res.message || '体检失败')}</div></div>`;
      return;
    }
    const rep = res.data;
    const rows = (rep.checks || []).map((c) => {
      const cls = c.status === 'ok' ? 'pill-green' : (c.status === 'error' ? 'pill-red' : 'pill-orange');
      const txt = c.status === 'ok' ? '正常' : (c.status === 'error' ? '异常' : '建议优化');
      return `
        <div class="list-row">
          <div class="row-main">
            <div class="row-body">
              <div class="row-title-line">
                <span class="pill ${cls}">${txt}</span>
                <span class="row-title">${esc(c.name)}</span>
              </div>
              <div class="row-sub">${esc(c.detail)}</div>
            </div>
          </div>
        </div>
      `;
    }).join('');
    panel.innerHTML = `
      <div class="list-row">
        <div class="row-title">全链路健康体检（v${esc(rep.app_version)} · ${esc(rep.generated_at)}）</div>
        <button type="button" class="btn btn-plain btn-sm" data-action="close-panel" data-panel="diagPanel">收起</button>
      </div>
      ${rows}
    `;
  }

  async function fetchServerFolders() {
    const btn = document.getElementById('btnFetchFolders');
    const chipsBox = document.getElementById('mFolderChips');
    btn.disabled = true;
    btn.textContent = '获取中…';
    try {
      const res = await api('/api/accounts/folders', 'POST', { index: editingIndex, account: collectAccountForm() });
      if (!res.ok || !(res.folders || []).length) {
        showToast(res.message || '未能获取到服务器文件夹', 'err');
        return;
      }
      const curSet = new Set(
        document.getElementById('mFolders').value.replace(/，/g, ',').split(',').map((s) => s.trim()).filter(Boolean)
      );
      chipsBox.classList.remove('is-hidden');
      chipsBox.innerHTML = res.folders.map((f) => `
        <button type="button" class="folder-chip ${curSet.has(f.name) ? 'selected' : ''}" data-action="toggle-folder-chip" data-folder="${esc(f.name)}">${esc(f.name)}</button>
      `).join('');
      showToast(res.message, 'ok');
    } finally {
      btn.disabled = false;
      btn.textContent = '获取服务器文件夹';
    }
  }

  function toggleFolderChip(btn) {
    const fname = btn.dataset.folder;
    const input = document.getElementById('mFolders');
    const cur = input.value.replace(/，/g, ',').split(',').map((s) => s.trim()).filter(Boolean);
    const idx = cur.indexOf(fname);
    if (idx >= 0 && cur.length > 1) {
      cur.splice(idx, 1);
      btn.classList.remove('selected');
    } else if (idx < 0) {
      cur.push(fname);
      btn.classList.add('selected');
    }
    input.value = cur.join(', ');
  }

  /* Centralized Click Delegation */
  document.addEventListener('click', async (e) => {
    const backdrop = e.target.dataset && e.target.dataset.backdropClose;
    if (backdrop && e.target.classList.contains('sheet-backdrop')) {
      closeModal(backdrop);
      return;
    }

    const el = e.target.closest('[data-action]');
    if (!el) return;
    if (el.dataset.stopProp === '1' || e.target.closest('[data-stop-prop="1"]')) {
      e.stopPropagation();
    }

    const act = el.dataset.action;
    try {
      if (act === 'switch-tab') {
        switchTab(el.dataset.tab);
      } else if (act === 'toggle-sidebar') {
        document.getElementById('shell').classList.toggle('sidebar-hidden');
      } else if (act === 'retry-connect') {
        refreshState(true);
      } else if (act === 'close-modal') {
        closeModal(el.dataset.modal);
      } else if (act === 'close-panel') {
        const p = document.getElementById(el.dataset.panel);
        if (p) p.className = 'grouped batch-panel';
      } else if (act === 'toggle-monitor') {
        const path = (appState && appState.running) ? '/api/monitor/stop' : '/api/monitor/start';
        const res = await api(path, 'POST', {});
        if (res.data) { appState = res.data; renderAll(true); }
        showToast(res.message || (res.ok ? '操作成功' : '操作失败'), res.ok ? 'ok' : 'err');
      } else if (act === 'poll-now') {
        const res = await api('/api/monitor/poll-now', 'POST', {});
        showToast(res.message || '已触发立即检查', res.ok ? 'ok' : 'err');
        setTimeout(() => refreshState(true), 1000);
      } else if (act === 'poll-account') {
        const res = await api('/api/monitor/poll-now', 'POST', { index: Number(el.dataset.index) });
        showToast(res.message || '已触发重试', res.ok ? 'ok' : 'err');
        setTimeout(() => refreshState(true), 1000);
      } else if (act === 'open-account-modal') {
        const idx = el.dataset.index !== undefined ? Number(el.dataset.index) : null;
        openAccountModal(idx, el.dataset.focusRoute === '1');
      } else if (act === 'open-channel-modal') {
        const idx = el.dataset.index !== undefined ? Number(el.dataset.index) : null;
        openChannelModal(idx, el.dataset.chType || 'feishu');
      } else if (act === 'open-rule-modal') {
        const idx = el.dataset.index !== undefined ? Number(el.dataset.index) : null;
        openRuleModal(idx);
      } else if (act === 'save-rule') {
        await saveRuleFromModal();
      } else if (act === 'delete-rule') {
        const idx = Number(el.dataset.index);
        const rules = JSON.parse(JSON.stringify((appState.config && appState.config.routing_rules) || []));
        const ok = await showDialog({
          title: `删除内容规则「${rules[idx] ? rules[idx].name : ''}」？`,
          message: '删除后匹配该条件的邮件将改由单邮箱或默认通道路由。',
          confirmText: '删除规则',
          cancelText: '取消',
          destructive: true,
        });
        if (!ok) return;
        rules.splice(idx, 1);
        const res = await api('/api/rules/save', 'POST', { rules });
        if (res.ok) { appState = res.data; renderAll(true); showToast('规则已删除', 'ok'); }
      } else if (act === 'run-dry-run') {
        await runDryRun();
      } else if (act === 'select-provider') {
        selectProvider(el.dataset.provider, true);
      } else if (act === 'select-ch-type') {
        selectChannelType(el.dataset.chType, true);
      } else if (act === 'set-rmode') {
        setRouteMode(el.dataset.rmode);
      } else if (act === 'set-mproxy') {
        setAccProxyMode(el.dataset.mproxy);
      } else if (act === 'set-cproxy') {
        setChProxyMode(el.dataset.cproxy);
      } else if (act === 'set-gproxy') {
        setGlobalProxyMode(el.dataset.gproxy, true);
      } else if (act === 'toggle-pwd-vis') {
        const pwd = document.getElementById('mPassword');
        pwd.type = pwd.type === 'password' ? 'text' : 'password';
      } else if (act === 'fetch-folders') {
        await fetchServerFolders();
      } else if (act === 'toggle-folder-chip') {
        toggleFolderChip(el);
      } else if (act === 'test-account-modal') {
        const acc = collectAccountForm();
        if (!acc.email || !acc.email.includes('@')) {
          const em = document.getElementById('mEmail');
          em.classList.add('invalid');
          const err = document.getElementById('mEmailErr');
          err.textContent = '请输入完整的邮箱地址（例如 name@qq.com）';
          err.classList.add('show');
          em.focus();
          return;
        }
        el.disabled = true;
        el.textContent = '连接测试中…';
        const box = document.getElementById('modalTestResult');
        box.className = 'inline-banner';
        try {
          const res = await api('/api/test/account', 'POST', { index: editingIndex, account: acc });
          box.className = 'inline-banner ' + (res.ok ? 'ok' : 'err');
          box.textContent = res.message + (res.hint ? ' · ' + res.hint : '');
        } finally {
          el.disabled = false;
          el.textContent = '测试登录连接';
        }
      } else if (act === 'save-account') {
        const acc = collectAccountForm();
        if (!acc.email || !acc.email.includes('@')) {
          const em = document.getElementById('mEmail');
          em.classList.add('invalid');
          const err = document.getElementById('mEmailErr');
          err.textContent = '请输入完整的邮箱地址（例如 name@qq.com）';
          err.classList.add('show');
          em.focus();
          return;
        }
        const res = await api('/api/accounts/save', 'POST', { index: editingIndex, account: acc });
        if (res.ok) { appState = res.data; renderAll(true); closeModal('accountModal'); showToast('邮箱配置已保存', 'ok'); }
        else showToast(res.message || '保存失败', 'err');
      } else if (act === 'quick-test-account') {
        const idx = Number(el.dataset.index);
        const acc = appState.config.accounts[idx];
        showToast(`正在测试连接 [${acc.name}]…`, 'ok');
        const res = await api('/api/test/account', 'POST', { index: idx, account: acc });
        if (res.ok) showToast(res.message, 'ok');
        else await showDialog({ title: '连接失败', message: res.message + (res.hint ? '\n\n' + res.hint : ''), confirmText: '知道了' });
      } else if (act === 'test-all-accounts') {
        const box = document.getElementById('batchBox');
        el.disabled = true; el.textContent = '检测中…';
        box.className = 'grouped batch-panel open';
        box.innerHTML = '<div class="list-row"><div class="row-sub">正在并发测试所有已启用的邮箱…</div></div>';
        try {
          const res = await api('/api/test/all', 'POST', {});
          const rows = (res.results || []).map((r) => `
            <div class="list-row">
              <div class="row-main"><div class="row-body">
                <div class="row-title-line"><span class="pill ${r.ok ? 'pill-green' : 'pill-red'}">${r.ok ? '通过' : '失败'}</span><span class="row-title">${esc(r.name)}</span></div>
                <div class="row-sub">${esc(r.message)}${r.hint ? ' · ' + esc(r.hint) : ''}</div>
              </div></div>
            </div>
          `).join('');
          box.innerHTML = `<div class="list-row"><div class="row-title">${esc(res.message)}</div><button type="button" class="btn btn-plain btn-sm" data-action="close-panel" data-panel="batchBox">收起</button></div>${rows}`;
          showToast(res.message, res.ok ? 'ok' : 'err');
        } finally { el.disabled = false; el.textContent = '批量测试'; }
      } else if (act === 'push-latest') {
        const idx = Number(el.dataset.index);
        const acc = appState.config.accounts[idx];
        showToast(`正在从 [${acc.name}] 拉取最新 1 封邮件…`, 'ok');
        const res = await api('/api/test/latest', 'POST', { index: idx });
        if (res.ok) { showToast(res.message, 'ok'); refreshState(true); }
        else await showDialog({ title: '推送失败', message: res.message + (res.hint ? '\n\n' + res.hint : ''), confirmText: '知道了' });
      } else if (act === 'delete-account') {
        const idx = Number(el.dataset.index);
        const acc = appState.config.accounts[idx];
        const ok = await showDialog({
          title: `删除邮箱「${acc.name || acc.email}」？`,
          message: '仅从本软件移除监控配置，不会影响原邮箱里的任何邮件。',
          confirmText: '删除邮箱', cancelText: '取消', destructive: true,
        });
        if (!ok) return;
        const res = await api('/api/accounts/delete', 'POST', { index: idx });
        if (res.ok) { appState = res.data; renderAll(true); showToast('已删除邮箱', 'ok'); }
      } else if (act === 'test-channel-modal') {
        const ch = collectChannelForm();
        const err = validateChannelForm(ch);
        const box = document.getElementById('chTestResult');
        if (err) { box.className = 'inline-banner err'; box.textContent = err; return; }
        el.disabled = true; el.textContent = '正在发送…';
        box.className = 'inline-banner';
        try {
          const res = await api('/api/channels/test', 'POST', { index: editingChannelIndex, channel: ch });
          box.className = 'inline-banner ' + (res.ok ? 'ok' : 'err');
          box.textContent = res.message;
        } finally { el.disabled = false; el.textContent = '发送测试消息'; }
      } else if (act === 'save-channel') {
        const ch = collectChannelForm();
        const err = validateChannelForm(ch);
        if (err) {
          const box = document.getElementById('chTestResult');
          box.className = 'inline-banner err'; box.textContent = err;
          return;
        }
        const res = await api('/api/channels/save', 'POST', { index: editingChannelIndex, channel: ch });
        if (res.ok) { appState = res.data; renderAll(true); closeModal('channelModal'); showToast('发送通道已保存', 'ok'); }
        else showToast(res.message || '保存失败', 'err');
      } else if (act === 'quick-test-channel') {
        const idx = Number(el.dataset.index);
        const ch = appState.config.channels[idx];
        showToast(`正在向「${ch.name}」发送测试消息…`, 'ok');
        const res = await api('/api/channels/test', 'POST', { index: idx, channel: ch });
        if (res.ok) showToast(res.message, 'ok');
        else await showDialog({ title: '通道测试失败', message: res.message, confirmText: '知道了' });
      } else if (act === 'test-all-channels') {
        const box = document.getElementById('chBatchBox');
        el.disabled = true; el.textContent = '测试中…';
        box.className = 'grouped batch-panel open';
        box.innerHTML = '<div class="list-row"><div class="row-sub">正在并发测试所有已启用的发送通道…</div></div>';
        try {
          const res = await api('/api/channels/test-all', 'POST', {});
          const rows = (res.results || []).map((r) => `
            <div class="list-row">
              <div class="row-main"><div class="row-body">
                <div class="row-title-line"><span class="pill ${r.ok ? 'pill-green' : 'pill-red'}">${r.ok ? '送达' : '失败'}</span><span class="row-title">${esc(r.name)}</span></div>
                <div class="row-sub">${esc(r.message)}</div>
              </div></div>
            </div>
          `).join('');
          box.innerHTML = `<div class="list-row"><div class="row-title">${esc(res.message)}</div><button type="button" class="btn btn-plain btn-sm" data-action="close-panel" data-panel="chBatchBox">收起</button></div>${rows}`;
          showToast(res.message, res.ok ? 'ok' : 'err');
        } finally { el.disabled = false; el.textContent = '测试全部'; }
      } else if (act === 'set-default-channel-btn') {
        const res = await api('/api/channels/set-default', 'POST', { channel_id: el.dataset.channelId });
        if (res.ok) { appState = res.data; renderAll(true); showToast(res.message || '默认通道已切换', 'ok'); }
      } else if (act === 'delete-channel') {
        const idx = Number(el.dataset.index);
        const ch = appState.config.channels[idx];
        const ok = await showDialog({
          title: `删除通道「${ch.name}」？`,
          message: '删除后该通道将停止接收推送，关联邮箱会自动回退到默认通道。',
          confirmText: '删除通道', cancelText: '取消', destructive: true,
        });
        if (!ok) return;
        const res = await api('/api/channels/delete', 'POST', { index: idx });
        if (res.ok) { appState = res.data; renderAll(true); showToast('已删除通道', 'ok'); }
      } else if (act === 'open-detail') {
        await openDetailModal(el.dataset.eventId);
      } else if (act === 'copy-code') {
        copyText(el.dataset.code, '已复制验证码', el);
      } else if (act === 'copy-detail-body') {
        if (currentDetailEvent) copyText(currentDetailEvent.full_body || currentDetailEvent.summary || '', '已复制正文', el);
      } else if (act === 'resend-history') {
        if (!await showDialog({ title: '确认重新推送？', message: '将使用当前通道地址，可能与原收件人不同。请先核对地址和邮件内容。', confirmText: '确认推送', cancelText: '取消' })) return;
        showToast('正在重新推送…', 'ok');
        const res = await api('/api/history/resend', 'POST', { id: el.dataset.eventId });
        showToast(res.message || (res.ok ? '已重新推送' : '重推失败'), res.ok ? 'ok' : 'err');
        refreshState(false);
      } else if (act === 'resend-detail') {
        const chSel = document.getElementById('detailResendCh');
        if (!await showDialog({ title: '确认重新推送？', message: '将使用当前通道地址，可能与原收件人不同。请先核对地址和邮件内容。', confirmText: '确认推送', cancelText: '取消' })) return;
        showToast('正在重新推送…', 'ok');
        const res = await api('/api/history/resend', 'POST', { id: el.dataset.eventId, channel_id: chSel ? chSel.value : '' });
        showToast(res.message || (res.ok ? '已重新推送' : '重推失败'), res.ok ? 'ok' : 'err');
        await openDetailModal(el.dataset.eventId);
      } else if (act === 'retry-delivery') {
        const res = await api('/api/deliveries/retry', 'POST', { delivery_id: Number(el.dataset.deliveryId) });
        showToast(res.message || '已触发重试', res.ok ? 'ok' : 'err');
        setTimeout(() => openDetailModal(el.dataset.eventId), 800);
      } else if (act === 'retry-all-dl') {
        if (!await showDialog({ title: '立即重试所有失败任务？', message: '包含等待自动重试的任务。如果对方已接收但未返回回执，接收方可能收到重复通知。', confirmText: '全部重试', cancelText: '取消' })) return;
        const res = await api('/api/deliveries/retry-all', 'POST', {});
        showToast(res.message || '已触发批量重试', res.ok ? 'ok' : 'err');
        setTimeout(() => refreshState(true), 800);
      } else if (act === 'inspect-queue') {
        histStatusFilter = el.dataset.status;
        histCodeOnly = false;
        document.getElementById('btnCodeOnly').setAttribute('aria-pressed', 'false');
        document.getElementById('histAccountFilter').value = 'ALL';
        document.getElementById('histSearch').value = '';
        document.getElementById('histClearBtn').classList.remove('show');
        document.querySelectorAll('[data-hstatus]').forEach(b =>
          b.setAttribute('aria-selected', String(b.dataset.hstatus === histStatusFilter)));
        historyOffset = 0;
        switchTab('history');
      } else if (act === 'history-prev' || act === 'history-next' || act === 'history-refresh') {
        if (act !== 'history-refresh') historyOffset = Math.max(0, historyOffset + (act === 'history-prev' ? -pageSize : pageSize));
        renderHistory(true);
        document.getElementById('scroller').scrollTop = 0;
      } else if (act === 'clear-hist-search') {
        document.getElementById('histSearch').value = '';
        document.getElementById('histClearBtn').classList.remove('show');
        document.getElementById('histSearch').focus();
        renderHistory(true);
      } else if (act === 'set-hist-status') {
        histStatusFilter = el.dataset.hstatus;
        document.querySelectorAll('[data-hstatus]').forEach((b) =>
          b.setAttribute('aria-selected', String(b.dataset.hstatus === histStatusFilter))
        );
        renderHistory(true);
      } else if (act === 'toggle-code-only') {
        histCodeOnly = !histCodeOnly;
        el.setAttribute('aria-pressed', String(histCodeOnly));
        renderHistory(true);
      } else if (act === 'export-history') {
        window.location.href = '/api/history/export?format=' + encodeURIComponent(el.dataset.fmt || 'csv');
        showToast('正在下载转发历史记录', 'ok');
      } else if (act === 'clear-history') {
        const ok = await showDialog({
          title: '清空本地转发历史？',
          message: '仅清理已完成和已过滤的记录。待发送、重试中和失败的任务会保留，不影响原邮箱。',
          confirmText: '清空历史', cancelText: '取消', destructive: true,
        });
        if (!ok) return;
        const res = await api('/api/history/clear', 'POST', {});
        if (res.ok) { appState = res.data; renderAll(true); showToast('已清理完成和过滤的记录', 'ok'); }
      } else if (act === 'set-theme') {
        setThemePref(el.dataset.themeOpt);
      } else if (act === 'set-dnotify') {
        const mode = el.dataset.dnotify;
        document.querySelectorAll('[data-dnotify]').forEach((b) =>
          b.setAttribute('aria-selected', String(b.dataset.dnotify === mode))
        );
        const labelMap = { off: '已关闭桌面弹窗提醒', code: '已设为仅验证码邮件弹窗提醒', all: '已设为全部转发邮件弹窗提醒' };
        await saveInstantSetting({ desktop_notify: mode }, labelMap[mode]);
      } else if (act === 'test-dnotify') {
        const res = await api('/api/desktop-notify/test', 'POST', {});
        showToast(res.message || (res.ok ? '已发送桌面提醒' : '测试失败'), res.ok ? 'ok' : 'err');
      } else if (act === 'create-shortcut') {
        const res = await api('/api/desktop-shortcut', 'POST', {});
        showToast(res.message || (res.ok ? '已创建桌面快捷方式' : '创建失败'), res.ok ? 'ok' : 'err');
      } else if (act === 'open-dir') {
        await api('/api/open-dir', 'POST', { target: el.dataset.target || 'root' });
      } else if (act === 'save-global-settings') {
        await saveGlobalSettings();
      } else if (act === 'toggle-dpapi') {
        const nextEnable = el.dataset.nextEnable !== '0';
        const ok = await showDialog({
          title: nextEnable ? '启用 Windows DPAPI 本地凭据加密？' : '改为明文存储配置文件？',
          message: nextEnable
            ? '所有邮箱授权码与通道密钥将绑定当前 Windows 账户加密存储，防止他人直接翻看 config.json。跨机迁移时仍可通过「完整备份」导出。'
            : '停用后本地 config.json 将以明文保存密码与密钥，一般仅用于手动排查。',
          confirmText: nextEnable ? '立即加密' : '转为明文',
          cancelText: '取消',
          destructive: !nextEnable,
        });
        if (!ok) return;
        const res = await api('/api/security/dpapi', 'POST', { enable: nextEnable });
        if (res.ok) { appState = res.data; renderAll(true); showToast(res.message, 'ok'); }
        else showToast(res.message || '操作失败', 'err');
      } else if (act === 'run-diagnostics') {
        await runDiagnostics();
      } else if (act === 'download-diagnostics') {
        window.location.href = '/api/diagnostics/download';
        showToast('正在下载脱敏诊断包 JSON', 'ok');
      } else if (act === 'export-config') {
        const masked = el.dataset.masked === '1';
        window.location.href = '/api/config/export?masked=' + (masked ? '1' : '0');
        showToast(masked ? '正在下载脱敏配置文件' : '正在下载完整配置备份', 'ok');
      } else if (act === 'pick-import-file') {
        document.getElementById('importConfigInput').click();
      } else if (act === 'set-log-level') {
        logLevelFilter = el.dataset.loglv;
        document.querySelectorAll('[data-loglv]').forEach((b) =>
          b.setAttribute('aria-selected', String(b.dataset.loglv === logLevelFilter))
        );
        refreshLogs();
      } else if (act === 'export-logs') {
        window.location.href = '/api/logs/export';
        showToast('正在导出当前运行日志', 'ok');
      } else if (act === 'clear-logs') {
        await api('/api/logs/clear', 'POST', {});
        cachedLogs = [];
        renderLogBuffer();
      } else if (act === 'start-outlook-auth') {
        const box = document.getElementById('outlookFlowBox');
        box.className = 'inline-banner ok';
        box.textContent = '正在向微软请求设备登录码…';
        const res = await api('/api/outlook/start-auth', 'POST', { index: editingIndex, account: collectAccountForm() });
        if (!res.ok) { box.className = 'inline-banner err'; box.textContent = res.message || '启动授权失败'; return; }
        box.className = 'inline-banner ok';
        box.innerHTML = `请打开 <a href="${esc(res.verification_uri)}" target="_blank" rel="noopener noreferrer">${esc(res.verification_uri)}</a> 输入代码 <strong>${esc(res.user_code)}</strong> 完成登录…`;
        window.open(res.verification_uri, '_blank', 'noopener,noreferrer');
        if (outlookPollTimer) clearInterval(outlookPollTimer);
        outlookPollTimer = setInterval(async () => {
          const st = await api('/api/outlook/auth-status?flow_id=' + encodeURIComponent(res.flow_id));
          if (st.status === 'success') {
            clearInterval(outlookPollTimer); outlookPollTimer = null;
            box.className = 'inline-banner ok'; box.textContent = st.message;
            showToast('Outlook OAuth2 授权成功', 'ok');
          } else if (st.status === 'error') {
            clearInterval(outlookPollTimer); outlookPollTimer = null;
            box.className = 'inline-banner err'; box.textContent = '授权失败：' + st.error;
          }
        }, 2500);
      } else if (act === 'quit-app') {
        const ok = await showDialog({
          title: '完全退出多邮箱转发助手？',
          message: '退出后将停止所有后台邮箱监控。如果只是暂时隐藏界面，直接关闭窗口即可。',
          confirmText: '退出程序', cancelText: '取消', destructive: true,
        });
        if (!ok) return;
        streamClient.disconnect(true);
        await api('/api/quit', 'POST', {});
        document.body.innerHTML = '<div class="quit-screen">多邮箱转发助手已安全退出，现在可以关闭此窗口。</div>';
        setTimeout(() => window.close(), 350);
      }
    } catch (err) {
      showToast('操作失败：' + (err.message || err), 'err');
    }
  });

  /* Centralized Change Delegation */
  document.addEventListener('change', async (e) => {
    const t = e.target;
    if (t.id === 'inactiveAccountsGroup') {
      inactiveExpanded = t.open;
      return;
    }
    if (t.id === 'histAccountFilter') { renderHistory(true); return; }
    if (t.id === 'setAutoCopyCode') {
      await saveInstantSetting({ auto_copy_code: t.checked }, t.checked ? '已开启验证码自动复制' : '已关闭验证码自动复制');
      return;
    }
    if (t.id === 'setProtectContent') {
      await saveInstantSetting({ protect_content: t.checked }, t.checked ? '新邮件内容将加密保存' : '新邮件不再加密，已有密文仍受保护');
      return;
    }
    if (t.id === 'setImapIdle') {
      await saveInstantSetting({ use_imap_idle: t.checked }, t.checked ? '已开启 IMAP IDLE 实时推送' : '已切换为常规轮询模式');
      return;
    }
    if (t.id === 'setAutostart') {
      const res = await api('/api/autostart', 'POST', { enable: t.checked });
      if (res.ok) { showToast(res.message, 'ok'); refreshState(true); }
      else { showToast(res.message || '设置失败', 'err'); t.checked = !t.checked; }
      return;
    }
    if (t.id === 'setBypassCode') { markSettingsDirty(); return; }
    if (t.id === 'importConfigInput') {
      const file = t.files && t.files[0];
      t.value = '';
      if (!file) return;
      try {
        const parsed = JSON.parse(await file.text());
        const accCnt = Array.isArray(parsed.accounts) ? parsed.accounts.length : 0;
        const chCnt = Array.isArray(parsed.channels) ? parsed.channels.length : 0;
        const ok = await showDialog({
          title: '从备份恢复配置？',
          message: `将导入「${file.name}」（包含 ${accCnt} 个邮箱、${chCnt} 个发送通道）。当前配置会自动备份为 config.json.bak。`,
          confirmText: '确认恢复', cancelText: '取消', destructive: true,
        });
        if (!ok) return;
        const res = await api('/api/config/import', 'POST', { config: parsed });
        if (res.ok) { appState = res.data; fillSettingsForm(); renderAll(true); showToast(res.message, 'ok'); }
        else await showDialog({ title: '恢复失败', message: res.message || '配置文件无效', confirmText: '知道了' });
      } catch (err) {
        await showDialog({ title: '无法解析备份文件', message: '请确认选择的是有效的 JSON 备份文件：' + err.message, confirmText: '知道了' });
      }
      return;
    }
    if (t.id === 'rMatchType' || t.id === 'rAction') { updateRuleModalFields(); return; }
    if (t.id === 'mAuthType') { updateAuthUi(); return; }
    if (t.id === 'mLevel' || t.id === 'mSound' || t.classList.contains('m-ch-cb')) { updateNotifPreview(); return; }

    const act = t.dataset && t.dataset.action;
    if (act === 'set-default-channel') {
      const res = await api('/api/channels/set-default', 'POST', { channel_id: t.value });
      if (res.ok) { appState = res.data; renderAll(true); showToast(res.message || '默认通道已切换', 'ok'); }
      else showToast(res.message || '切换失败', 'err');
    } else if (act === 'quick-route-account') {
      const idx = Number(t.dataset.index);
      const val = t.value;
      if (val === '__MULTI__') {
        openAccountModal(idx, true);
        R.renderRouteMatrix(appState, true);
        return;
      }
      const cids = val === '__DEFAULT__' ? [] : [val];
      const res = await api('/api/accounts/route', 'POST', { index: idx, channel_ids: cids });
      if (res.ok) {
        appState = res.data;
        renderAll(true);
        showToast(res.message || '邮箱分流已生效', 'ok');
      } else {
        showToast(res.message || '修改路由失败', 'err');
        R.renderRouteMatrix(appState, true);
      }
    } else if (act === 'toggle-account') {
      const res = await api('/api/accounts/toggle', 'POST', { index: Number(t.dataset.index), enabled: t.checked });
      if (res.ok) { appState = res.data; renderAll(true); showToast(t.checked ? '已启用邮箱' : '已停用邮箱', 'ok'); }
    } else if (act === 'toggle-channel') {
      const res = await api('/api/channels/toggle', 'POST', { index: Number(t.dataset.index), enabled: t.checked });
      if (res.ok) { appState = res.data; renderAll(true); showToast(t.checked ? '已启用通道' : '已停用通道', 'ok'); }
    } else if (act === 'toggle-rule') {
      const idx = Number(t.dataset.index);
      const rules = JSON.parse(JSON.stringify((appState.config && appState.config.routing_rules) || []));
      if (rules[idx]) {
        rules[idx].enabled = t.checked;
        const res = await api('/api/rules/save', 'POST', { rules });
        if (res.ok) { appState = res.data; renderAll(true); showToast(t.checked ? '已启用内容规则' : '已停用内容规则', 'ok'); }
      }
    }
  });

  /* Centralized Input Delegation */
  document.addEventListener('input', (e) => {
    const id = e.target.id;
    if (id === 'histSearch') {
      document.getElementById('histClearBtn').classList.toggle('show', e.target.value.length > 0);
      renderHistory(true);
    } else if (id === 'logSearch') {
      renderLogBuffer();
    } else if (['setPollInterval', 'setBodyMax', 'setMaxBatch', 'setQuietHours', 'setGlobalProxy', 'setGlobalExcludeKw', 'setGlobalExcludeSender'].includes(id)) {
      markSettingsDirty();
    } else if (id === 'mName') {
      autoFillGroup();
      updateNotifPreview();
    } else if (id === 'mGroup') {
      groupManuallyEdited = true;
      updateNotifPreview();
    } else if (id === 'mEmail') {
      e.target.classList.remove('invalid');
      document.getElementById('mEmailErr').classList.remove('show');
      if (editingIndex === null) {
        const val = e.target.value.trim().toLowerCase();
        const at = val.indexOf('@');
        if (at > 0) {
          const matched = DOMAIN_PRESET_MAP[val.slice(at + 1)];
          if (matched && matched !== selectedProvider) selectProvider(matched, true);
        }
      }
    }
  });

  /* Keyboard Accessibility, Enter/Space on clickable rows, Modal Focus Trap & Shortcuts */
  document.addEventListener('keydown', (e) => {
    if ((e.key === 'Enter' || e.key === ' ') && e.target && e.target.matches('[role="button"][data-action]')) {
      e.preventDefault();
      e.target.click();
      return;
    }

    const openModal = ['alertBackdrop', 'detailModal', 'ruleModal', 'channelModal', 'accountModal']
      .map((id) => document.getElementById(id))
      .find((el) => el && el.classList.contains('open'));

    if (e.key === 'Tab' && openModal) {
      const focusables = Array.from(openModal.querySelectorAll('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex="0"]'))
        .filter((el) => el.offsetParent !== null);
      if (focusables.length) {
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
      return;
    }

    if (e.key === 'Escape') {
      if (document.getElementById('alertBackdrop').classList.contains('open')) { closeDialog(false); return; }
      if (openModal) { closeModal(openModal.id); return; }
    }

    if ((e.ctrlKey || e.metaKey) && !e.altKey && !openModal) {
      const idx = parseInt(e.key, 10) - 1;
      if (idx >= 0 && idx < TAB_ORDER.length) {
        e.preventDefault();
        switchTab(TAB_ORDER[idx]);
      } else if (e.key.toLowerCase() === 'k') {
        e.preventDefault();
        switchTab('history');
        setTimeout(() => document.getElementById('histSearch').focus(), 40);
      }
    }
  });

  /* Toggle persistence for collapsible inactive accounts */
  document.addEventListener('toggle', (e) => {
    if (e.target && e.target.id === 'inactiveAccountsGroup') {
      inactiveExpanded = e.target.open;
    }
  }, true);

  /* Scroll-aware Liquid Glass Toolbar */
  const scroller = document.getElementById('scroller');
  const pane = document.getElementById('mainPane');
  scroller.addEventListener('scroll', () => {
    pane.classList.toggle('is-scrolled', scroller.scrollTop > 4);
  }, { passive: true });

  /* Theme Initialization */
  applyThemePref((() => { try { return localStorage.getItem('mf_theme') || 'system'; } catch (_) { return 'system'; } })());
  if (window.matchMedia) {
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    if (mq.addEventListener) mq.addEventListener('change', syncThemeColorMeta);
  }

  /* Live SSE Stream */
  let logDebounce = null;
  const streamClient = new StreamClient({
    onOpen: () => setOfflineState(false),
    onError: () => setOfflineState(true),
    onMessage: (msg) => {
      if (msg.kind === 'log') {
        if (currentTab === 'logs' && !logDebounce) {
          logDebounce = setTimeout(() => {
            logDebounce = null;
            refreshLogs();
          }, 250);
        }
        return;
      }
      if (msg.kind === 'mail') triggerSignalBurst();
      if (msg.kind !== 'hello') refreshState(false);
    },
  });

  /* Boot */
  renderToolbar();
  refreshState(true);
  streamClient.connect();

  setInterval(() => {
    if (appState && currentTab === 'history') renderHistory(true);
  }, 60000);
  setInterval(() => {
    refreshState(false);
    if (currentTab === 'logs') refreshLogs();
  }, 15000);
})(window);
