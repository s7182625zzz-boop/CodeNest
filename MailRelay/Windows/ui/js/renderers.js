/* Pure View Renderers (Zero inline JS / Zero inline CSS / Strict CSP) */
(function (global) {
  'use strict';

  const MF = (global.MF = global.MF || {});

  const MATCH_TYPE_LABELS = {
    has_code: '包含验证码',
    sender: '发件人匹配',
    subject: '主题匹配',
    keyword: '正文/主题匹配',
    has_attachment: '包含附件',
  };

  function getProviderMeta(state, id) {
    const list = (state && state.providers) || [];
    return list.find((p) => p.id === id) || list[list.length - 1] || { id: 'custom', label: id || '自定义', imap_host: '', imap_port: 993, hint: '' };
  }

  function getChannelMeta(state, id) {
    const list = (state && state.channel_meta) || [];
    return list.find((p) => p.id === id) || list[list.length - 1] || { id: 'webhook', label: id || '通道', hint: '' };
  }

  const sigCache = {
    home: '',
    homeCh: '',
    dashCh: '',
    liveChips: '',
    routeMatrix: '',
    rules: '',
    acc: '',
    ch: '',
    hist: '',
  };

  function resetSignatures() {
    Object.keys(sigCache).forEach((k) => { sigCache[k] = ''; });
  }

  function renderEventRow(ev) {
    const { esc, formatRelativeTime } = MF.ui;
    const atts = ev.attachments || [];
    const tags = (ev.tags || []).filter((t) => t !== '验证码' && t !== '含附件');
    const attPill = atts.length ? `<span class="pill pill-accent">附件 ${atts.length}</span>` : '';
    const tagPills = tags.map((t) => `<span class="pill pill-purple">${esc(t)}</span>`).join('');
    const chs = ev.sent_channels || [];
    const chPill = chs.length ? `<span class="pill">${esc(chs.join(' · '))}</span>` : '';
    const dsum = ev.delivery_summary || {};
    const hasDead = (dsum.dead_letter || 0) > 0;
    const hasRetry = (dsum.retrying || 0) > 0 || (dsum.pending || 0) > 0;

    let statusBadge = `<span class="pill ${ev.pushed ? 'pill-green' : ''}">${ev.pushed ? '已推送' : '已过滤'}</span>`;
    if (hasDead) statusBadge = `<span class="pill pill-red">投递失败</span>`;
    else if (hasRetry) statusBadge = `<span class="pill pill-orange">${dsum.retrying ? '重试中' : '待发送'}</span>`;

    const reasonPill = (!ev.pushed && ev.filter_reason) ? `<span class="pill pill-orange">${esc(ev.filter_reason)}</span>` : '';
    const relTime = formatRelativeTime(ev.time);

    return `
      <div class="list-row clickable" tabindex="0" role="button" data-action="open-detail" data-event-id="${esc(ev.id)}" aria-label="查看邮件详情：${esc(ev.subject)}">
        <div class="row-main">
          <div class="row-body">
            <div class="row-title-line">
              <span class="pill pill-accent">${esc(ev.group || ev.account)}</span>
              <span class="row-title">${esc(ev.subject)}</span>
              ${ev.code ? `<button type="button" class="pill pill-code" data-action="copy-code" data-code="${esc(ev.code)}" data-stop-prop="1" title="点击复制验证码">验证码 ${esc(ev.code)}</button>` : ''}
              ${tagPills}
              ${attPill}
              ${chPill}
              ${reasonPill}
            </div>
            <div class="row-sub" title="${esc(ev.time || '')}">${esc(ev.sender)} · ${esc(relTime)}</div>
          </div>
        </div>
        <div class="row-trailing" data-stop-prop="1">
          ${statusBadge}
          ${ev.id ? `<button type="button" class="btn btn-neutral btn-sm" data-action="resend-history" data-event-id="${esc(ev.id)}">重推</button>` : ''}
          <svg class="ico ico-sm row-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>
        </div>
      </div>
    `;
  }

  /* Home View: Calm editorial overview — STRICTLY ZERO forwarding records and ZERO specific mailbox names */
  function renderHome(state, force = false) {
    const { esc, brandClass, getGreetingText } = MF.ui;
    const running = state.running;
    const errCount = state.error_count || 0;
    const deadCount = state.dead_letter_count || 0;
    const accounts = (state.config && state.config.accounts) || [];
    const channels = (state.config && state.config.channels) || [];
    const statuses = state.account_statuses || {};
    const defId = state.default_channel_id || '';
    const defIdx = channels.findIndex((c) => c.id === defId);
    const defCh = defIdx >= 0 ? channels[defIdx] : null;
    const defName = defId === '__ALL__' ? '全部已启用通道' : (defCh ? defCh.name : '未设置');
    const lat = state.latency || {};
    const p50 = lat.p50_ms || lat.avg_ms || null;
    const customRouteCount = accounts.filter((a) => (a.channel_ids || []).length > 0).length;
    const ruleCount = ((state.config && state.config.routing_rules) || []).filter((r) => r.enabled).length;

    const okCount = Object.values(statuses).filter(s => s && s.status === 'ok').length;
    const queued = state.queued_deliveries || 0;
    const needsAccount = !state.enabled_count;
    const needsChannel = !state.enabled_channels_count;
    const setup = !running && (needsAccount || needsChannel);
    document.getElementById('homeGreeting').textContent = setup ? '连接你的邮箱' : '收信概览';
    document.getElementById('homeHeroSub').textContent = running
      ? (errCount > 0
        ? `${state.enabled_count} 个邮箱监控中（${errCount} 个异常）· 默认送往 ${defName}`
        : `${okCount} / ${state.enabled_count} 个邮箱已连接${p50 ? ` · 检查耗时中位数 ${p50}ms` : ''} · 今日转发 ${state.today_forwarded || 0} 封`)
      : setup ? '完成以下两步后，即可开始转发新邮件。' : '收信已暂停。恢复后会从上次进度继续检查。';


    document.getElementById('homeAccCountVal').textContent = `${state.enabled_count} / ${state.total_accounts} 个邮箱`;
    const accPill = document.getElementById('homeAccCountPill');
    if (!running) {
      accPill.className = 'pill';
      accPill.textContent = '已暂停';
    } else if (errCount > 0) {
      accPill.className = 'pill pill-red';
      accPill.textContent = `${errCount} 异常`;
    } else {
      accPill.className = 'pill pill-green';
      accPill.textContent = `${okCount} 在线`;
    }

    const parts = [`默认出口「${defName}」`];
    if (customRouteCount > 0) parts.push(`${customRouteCount} 个邮箱单独分流`);
    if (ruleCount > 0) parts.push(`${ruleCount} 条内容路由规则`);
    document.getElementById('homeRouteSummarySub').textContent = parts.join(' · ');

    const hPoll = document.getElementById('homeBtnPoll');
    const hToggle = document.getElementById('homeBtnToggle');
    hPoll.disabled = !running;
    hPoll.hidden = setup;
    hToggle.hidden = setup;
    document.querySelector('#view-home .home-hero-actions').hidden = setup;
    hToggle.textContent = running ? '停止监控' : '启动监控';
    hToggle.className = running ? 'btn btn-destructive-tinted btn-sm' : 'btn btn-prominent btn-sm';

    const activeHomeSel = document.getElementById('homeDefaultChSelect');
    const chSig = JSON.stringify({ channels: channels.map((c) => [c.id, c.name, c.type, c.enabled]), defId });
    if (force || (chSig !== sigCache.homeCh && !(activeHomeSel && document.activeElement === activeHomeSel))) {
      sigCache.homeCh = chSig;
      const ctrl = document.getElementById('homeChCtrl');
      if (!channels.length) {
        ctrl.innerHTML = `<button class="btn btn-prominent btn-sm w-full" type="button" data-action="open-channel-modal" data-ch-type="feishu">添加第一个发送通道</button>`;
      } else {
        const dotCls = defId === '__ALL__' ? 'brand-all' : (defCh ? brandClass(defCh.type) : 'brand-none');
        const opts = channels.map((ch) => {
          const m = getChannelMeta(state, ch.type);
          const suffix = ch.enabled ? '' : '（将自动启用）';
          return `<option value="${esc(ch.id)}" ${ch.id === defId ? 'selected' : ''}>默认：${esc(ch.name)} · ${esc(m.label)}${suffix}</option>`;
        }).join('') + `<option value="__ALL__" ${defId === '__ALL__' ? 'selected' : ''}>默认：全部已启用通道（同时群发）</option>`;
        ctrl.innerHTML = `
          <div class="default-channel-bar">
            <div class="select-pill-wrap hub-select-surface">
              <span class="select-dot ${dotCls}" aria-hidden="true"></span>
              <select id="homeDefaultChSelect" class="select-pill" data-action="set-default-channel" aria-label="选择默认发送通道">${opts}</select>
              <svg class="ico ico-sm select-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m7 15 5 5 5-5"/><path d="m7 9 5-5 5 5"/></svg>
            </div>
            ${defIdx >= 0 ? `<button class="btn btn-neutral btn-sm" type="button" data-action="quick-test-channel" data-index="${defIdx}">测试</button>` : ''}
          </div>
        `;
      }
    }

    const idleCount = Object.values(statuses).filter((s) => s && s.status === 'ok' && s.mode === 'idle').length;
    const histCount = state.history_count || 0;
    const completed = (state.storage?.deliveries_sent || 0) + deadCount;
    const rate = completed ? (state.delivery_success_rate + '%') : '暂无数据';
    document.getElementById('homeHistoryCount').textContent = `${histCount} 条`;
    document.getElementById('homeHistorySub').textContent = `今日转发 ${state.today_forwarded || 0} 封 · 累计送达率 ${rate} · 本地留存 ${histCount} 条`;

    const homeSig = JSON.stringify({
      running, errCount, deadCount, queued, okCount, needsAccount, needsChannel, histCount, hourly: state.hourly_24h, started: state.started_at, idleCount, p50, rate,
      today: state.today_forwarded, sessionFwd: state.total_forwarded,
    });
    if (!force && homeSig === sigCache.home) return;
    sigCache.home = homeSig;

    const spot = document.getElementById('homeSpotlight');
    spot.classList.toggle('is-setup', setup);
    if (setup) {
      const step = (num, done, title, sub, tab, action, existing) => `
        <button type="button" class="relay-step" data-action="${existing ? 'switch-tab' : action}" data-tab="${tab}" data-ch-type="feishu">
          <span class="step-index${done ? ' ready' : ''}">${done ? '✓' : num}</span>
          <span class="step-info"><strong>${title}</strong><span>${sub}</span></span>
          <span class="step-action">${done ? '管理' : existing ? '启用' : '添加'} ›</span>
        </button>`;
      spot.innerHTML = step(1, !needsAccount, '收件邮箱', needsAccount ? '使用 IMAP 授权码登录，首次连接跳过旧邮件' : '已启用 ' + state.enabled_count + ' 个邮箱', 'accounts', 'open-account-modal', accounts.length)
        + step(2, !needsChannel, '发送通道', needsChannel ? '选择 Bark、飞书或其他接收方式' : '已启用 ' + state.enabled_channels_count + ' 个通道', 'channels', 'open-channel-modal', channels.length);
      return;
    }
    const hourly = state.hourly_24h || [];
    const lastDay = hourly.reduce((total,h) => total + h.pushed + h.filtered + (h.waiting || 0), 0);
    const statusPill = running
      ? (errCount > 0 ? `<span class="pill pill-red">${errCount} 个邮箱异常</span>` : `<span class="pill pill-green">${okCount === 0 ? '正在连接' : idleCount > 0 ? 'IMAP IDLE 已连接' : '定时检查中'}</span>`)
      : `<span class="pill">已暂停</span>`;
    const deadPill = deadCount > 0 ? `<button type="button" class="pill pill-red queue-link" data-action="inspect-queue" data-status="FAILED">${deadCount} 条投递失败 ›</button>` : '';
    const queuePill = queued > 0 ? `<button type="button" class="pill pill-orange queue-link" data-action="inspect-queue" data-status="QUEUE">${queued} 条排队中 ›</button>` : '';

    spot.innerHTML = `
      <div class="spotlight-main">
        <div class="spotlight-meta">
          ${statusPill}
          ${p50 ? `<span class="pill">检查耗时中位数 ${p50}ms</span>` : ''}
          <span class="pill pill-accent">累计送达率 ${rate}</span>
          ${queuePill}${deadPill}
        </div>
        <div class="spotlight-title">${running ? (deadCount ? '有投递失败的邮件，请检查回执' : errCount ? '部分邮箱连接异常' : '正在监控收件箱') : '收信已暂停，已入队任务仍会投递'}</div>
        <div class="spotlight-sub">${running
          ? `启动于 ${esc(state.started_at || '')} · 本次已送达 ${state.total_forwarded || 0} 次 · 关闭窗口后自动驻留系统托盘`
          : '启用至少 1 个邮箱与 1 个发送通道后，点击右上角「启动监控」即可开始实时转发。'}</div>
      </div>
      <div class="flex-row shrink-0">
        ${deadCount > 0 ? `<button type="button" class="btn btn-destructive-tinted btn-sm" data-action="retry-all-dl">重试失败任务</button>` : ''}
        <button type="button" class="relay-trend" data-action="switch-tab" data-tab="history">
          <span>近 24 小时收信 <strong>${lastDay} 封</strong> ›</span>
          ${MF.ui.buildSparklineSvg(hourly)}
        </button>
      </div>
    `;
  }

  function renderDashLiveChips(state, force = false) {
    const { esc } = MF.ui;
    const accounts = (state.config && state.config.accounts) || [];
    const statuses = state.account_statuses || {};
    const enabled = accounts
      .map((acc, idx) => ({ acc, idx, st: statuses[String(idx)] || {} }))
      .filter((x) => x.acc.enabled);
    const sig = JSON.stringify(enabled.map((x) => [x.idx, x.acc.name, x.st.status, x.st.mode, x.st.latency_ms]));
    if (!force && sig === sigCache.liveChips) return;
    sigCache.liveChips = sig;

    const dashBox = document.getElementById('dashLiveChips');
    if (!dashBox) return;
    dashBox.innerHTML = enabled.map(({ acc, idx, st }) => {
      const isErr = st.status === 'error';
      const isOk = st.status === 'ok';
      const dotCls = isErr ? 'err' : (isOk ? 'ok' : '');
      const modeTag = (isOk && st.mode === 'idle') ? 'IDLE ' : '';
      const lat = (isOk && st.latency_ms) ? `<span class="live-chip-lat">${modeTag}${st.latency_ms}ms</span>` : '';
      const action = isErr ? 'poll-account' : 'open-account-modal';
      const title = isErr ? `连接异常，点击立即重试「${acc.name || acc.email}」` : `点击编辑「${acc.name || acc.email}」`;
      return `
        <button type="button" class="live-chip ${isErr ? 'err' : ''}" data-action="${action}" data-index="${idx}" title="${esc(title)}">
          <span class="live-dot ${dotCls}" aria-hidden="true"></span>
          <span class="live-chip-name">${esc(acc.name || acc.email)}</span>
          ${isErr ? '<span>重试</span>' : lat}
        </button>
      `;
    }).join('');
  }

  function renderDashChannels(state, force = false) {
    const { esc, brandClass, buildSparklineSvg } = MF.ui;
    const activeSel = document.getElementById('dashDefaultChSelect');
    if (!force && activeSel && document.activeElement === activeSel) return;

    const channels = (state.config && state.config.channels) || [];
    const defId = state.default_channel_id || '';
    const customAccounts = ((state.config && state.config.accounts) || [])
      .filter((a) => (a.channel_ids || []).length > 0)
      .map((a) => ({ n: a.name || a.email, c: a.channel_ids }));
    const hourly = state.hourly_24h || [];
    const lat = state.latency || {};
    const sig = JSON.stringify({
      channels: channels.map((c) => [c.id, c.name, c.type, c.enabled]),
      defId, customAccounts, hourly, lat, rate: state.delivery_success_rate,
    });
    if (!force && sig === sigCache.dashCh) return;
    sigCache.dashCh = sig;

    const dashCh = document.getElementById('dashChannels');
    const strip = document.getElementById('dashOverrideStrip');
    const sparkStrip = document.getElementById('dashSparkStrip');

    const tot24Pushed = hourly.reduce((s, x) => s + (x.pushed || 0), 0);
    const tot24Filt = hourly.reduce((s, x) => s + (x.filtered || 0), 0);
    sparkStrip.innerHTML = `
      <div class="spark-meta">
        近 24 小时：<strong>${tot24Pushed}</strong> 封已推送 · <strong>${tot24Filt}</strong> 封已过滤 · <strong>${hourly.reduce((sum,h) => sum + (h.waiting || 0),0)}</strong> 封未送达
        ${lat.p50_ms ? ` · 延迟 p50 <strong>${lat.p50_ms}ms</strong>` : ''}${lat.p95_ms ? ` / p95 <strong>${lat.p95_ms}ms</strong>` : ''}
      </div>
      ${buildSparklineSvg(hourly)}
    `;

    if (!channels.length) {
      dashCh.innerHTML = `<button type="button" class="btn btn-prominent btn-sm w-full" data-action="open-channel-modal" data-ch-type="feishu">添加第一个发送通道</button>`;
      strip.innerHTML = `<span>支持 Bark、飞书、企业微信、钉钉、Telegram 与微信推送。</span>`;
      return;
    }

    const defIdx = channels.findIndex((c) => c.id === defId);
    const defCh = defIdx >= 0 ? channels[defIdx] : null;
    const dotCls = defId === '__ALL__' ? 'brand-all' : (defCh ? brandClass(defCh.type) : 'brand-none');
    const opts = channels.map((ch) => {
      const m = getChannelMeta(state, ch.type);
      const suffix = ch.enabled ? '' : '（已停用，选中将自动启用）';
      return `<option value="${esc(ch.id)}" ${ch.id === defId ? 'selected' : ''}>默认：${esc(ch.name)} · ${esc(m.label)}${suffix}</option>`;
    }).join('') + `<option value="__ALL__" ${defId === '__ALL__' ? 'selected' : ''}>默认：全部已启用通道（同时群发）</option>`;

    dashCh.innerHTML = `
      <div class="default-channel-bar">
        <div class="select-pill-wrap">
          <span class="select-dot ${dotCls}" aria-hidden="true"></span>
          <select id="dashDefaultChSelect" class="select-pill" data-action="set-default-channel" aria-label="选择默认发送通道">${opts}</select>
          <svg class="ico ico-sm select-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m7 15 5 5 5-5"/><path d="m7 9 5-5 5 5"/></svg>
        </div>
        ${defIdx >= 0 ? `<button type="button" class="btn btn-neutral btn-sm" data-action="quick-test-channel" data-index="${defIdx}">测试</button>` : ''}
        ${defIdx >= 0 ? `<button type="button" class="btn btn-neutral btn-sm" data-action="open-channel-modal" data-index="${defIdx}">编辑</button>` : ''}
      </div>
    `;

    const chById = {};
    channels.forEach((c) => { chById[c.id] = c.name; });
    const leftTags = customAccounts.length
      ? `<span>单独分流：</span>` + customAccounts.map((a) =>
          `<span class="pill pill-purple">${esc(a.n)} → ${esc(a.c.map((id) => chById[id] || id).join(' + '))}</span>`
        ).join('')
      : `<span>其余邮箱均走右侧默认通道，下方可随时为单个邮箱改派出口。</span>`;
    strip.innerHTML = `
      <div class="override-tags">${leftTags}</div>
      <div class="flex-row">
        <button type="button" class="btn btn-plain btn-sm" data-action="open-channel-modal" data-ch-type="feishu">添加通道</button>
        <button type="button" class="btn btn-plain btn-sm" data-action="switch-tab" data-tab="channels">管理全部</button>
      </div>
    `;
  }

  function renderRouteMatrix(state, force = false) {
    const { esc, brandClass, shortMark } = MF.ui;
    const activeSel = document.activeElement;
    if (!force && activeSel && activeSel.classList && activeSel.classList.contains('route-inline-sel')) return;

    const accounts = (state.config && state.config.accounts) || [];
    const channels = (state.config && state.config.channels) || [];
    const statuses = state.account_statuses || {};
    const defId = state.default_channel_id || '';
    const enabledList = accounts
      .map((acc, idx) => ({ acc, idx, st: statuses[String(idx)] || {} }))
      .filter((x) => x.acc.enabled);
    const sig = JSON.stringify({
      enabled: enabledList.map((x) => [x.idx, x.acc.name, x.acc.channel_ids, x.st.status, x.st.mode, x.st.latency_ms]),
      chs: channels.map((c) => [c.id, c.name, c.enabled]),
      defId,
    });
    if (!force && sig === sigCache.routeMatrix) return;
    sigCache.routeMatrix = sig;

    // 同步更新沙盒模拟器的邮箱下拉列表
    const drAcc = document.getElementById('drAccount');
    if (drAcc && document.activeElement !== drAcc) {
      const prev = drAcc.value;
      drAcc.innerHTML = accounts.length
        ? accounts.map((a, i) => `<option value="${i}">${esc(a.name || a.email)}${a.enabled ? '' : '（未启用）'}</option>`).join('')
        : '<option value="">默认规则</option>';
      if (prev && Array.from(drAcc.options).some((o) => o.value === prev)) drAcc.value = prev;
      else if (enabledList.length) drAcc.value = String(enabledList[0].idx);
    }

    const box = document.getElementById('routeMatrix');
    if (!enabledList.length) {
      box.innerHTML = `
        <div class="empty-state">
          <div>当前没有已启用的邮箱，启用邮箱后即可在此直接分配每个邮箱的发送通道。</div>
          <div class="mt-md"><button type="button" class="btn btn-neutral btn-sm" data-action="switch-tab" data-tab="accounts">前往邮箱管理</button></div>
        </div>
      `;
      return;
    }

    const chById = {};
    channels.forEach((c) => { chById[c.id] = c.name; });
    const defLabel = defId === '__ALL__' ? '全部启用通道' : (chById[defId] || '未设默认');

    box.innerHTML = enabledList.map(({ acc, idx, st }) => {
      const meta = getProviderMeta(state, acc.provider);
      const cids = acc.channel_ids || [];
      const isMulti = cids.length > 1;
      const curVal = cids.length === 0 ? '__DEFAULT__' : (isMulti ? '__MULTI_CUR__' : cids[0]);
      const stPill = st.status === 'ok'
        ? `<span class="pill pill-green">${st.mode === 'idle' ? 'IDLE' : '轮询'}${st.latency_ms ? ' · ' + st.latency_ms + 'ms' : ''}</span>`
        : (st.status === 'error' ? `<span class="pill pill-red">异常</span>` : `<span class="pill">待机</span>`);

      const opts = [
        `<option value="__DEFAULT__" ${curVal === '__DEFAULT__' ? 'selected' : ''}>跟随默认（${esc(defLabel)}）</option>`,
        ...channels.map((c) => `<option value="${esc(c.id)}" ${curVal === c.id ? 'selected' : ''}>单独：${esc(c.name)}</option>`),
        isMulti ? `<option value="__MULTI_CUR__" selected>多通道：${esc(cids.map((id) => chById[id] || id).join(' + '))}</option>` : '',
        channels.length > 1 ? `<option value="__MULTI__">自定义多通道…</option>` : '',
      ].join('');

      return `
        <div class="list-row">
          <div class="row-main">
            <div class="emblem" aria-hidden="true">
              ${esc(shortMark(meta.label))}
              <span class="emblem-dot ${brandClass(meta.id)}"></span>
            </div>
            <div class="row-body">
              <div class="row-title-line">
                <span class="row-title">${esc(acc.name || acc.email)}</span>
                ${stPill}
                ${cids.length ? `<span class="pill pill-purple">独立分流</span>` : ''}
              </div>
              <div class="row-sub">${esc(acc.email || '')} · 分组：${esc(acc.bark_group || '邮件-' + (acc.name || ''))}</div>
            </div>
          </div>
          <div class="row-trailing">
            <select class="route-inline-sel" data-action="quick-route-account" data-index="${idx}" aria-label="为 ${esc(acc.name || acc.email)} 选择发送通道">
              ${opts}
            </select>
            <button class="btn btn-neutral btn-sm" type="button" data-action="push-latest" data-index="${idx}">测 1 封</button>
          </div>
        </div>
      `;
    }).join('');
  }

  function renderContentRules(state, force = false) {
    const { esc } = MF.ui;
    const rules = (state.config && state.config.routing_rules) || [];
    const channels = (state.config && state.config.channels) || [];
    const sig = JSON.stringify({ rules, chs: channels.map((c) => [c.id, c.name]) });
    if (!force && sig === sigCache.rules) return;
    sigCache.rules = sig;

    const box = document.getElementById('contentRulesList');
    if (!rules.length) {
      box.innerHTML = `<div class="empty-state">尚未配置智能内容规则。例如：让所有「包含验证码」的邮件优先发往 iPhone Bark，或让「@github.com」邮件定向发往飞书群。</div>`;
      return;
    }

    const chById = {};
    channels.forEach((c) => { chById[c.id] = c.name; });

    box.innerHTML = rules.map((r, idx) => {
      const mLabel = MATCH_TYPE_LABELS[r.match_type] || r.match_type;
      const condText = r.pattern ? `${mLabel}：${r.pattern}` : mLabel;
      const scopeText = r.account_email ? `仅 ${r.account_email}` : '全部邮箱';
      const actionBadge = r.action === 'drop'
        ? `<span class="pill pill-red">静默拦截</span>`
        : `<span class="pill pill-purple">发往：${esc((r.channel_ids || []).map((id) => (id === '__ALL__' ? '全部启用通道' : (chById[id] || id))).join(' + ') || '未选通道')}</span>`;

      return `
        <div class="list-row ${r.enabled ? '' : 'disabled-row'}">
          <div class="row-main">
            <label class="apple-switch">
              <input type="checkbox" role="switch" data-action="toggle-rule" data-index="${idx}" aria-label="启用规则 ${esc(r.name)}" ${r.enabled ? 'checked' : ''} />
              <span class="switch-track"><span class="switch-thumb"></span></span>
            </label>
            <div class="row-body">
              <div class="row-title-line">
                <span class="row-title">${esc(r.name)}</span>
                ${actionBadge}
                ${r.bark_level ? `<span class="pill pill-orange">${esc(r.bark_level)}</span>` : ''}
              </div>
              <div class="row-sub">${esc(scopeText)} · ${esc(condText)}</div>
            </div>
          </div>
          <div class="row-trailing">
            <button type="button" class="btn btn-neutral btn-sm" data-action="open-rule-modal" data-index="${idx}">编辑</button>
            <button type="button" class="btn btn-destructive-tinted btn-sm" data-action="delete-rule" data-index="${idx}">删除</button>
          </div>
        </div>
      `;
    }).join('');
  }

  function renderAccountRowHtml(state, acc, idx, st, chById, defLabel) {
    const { esc, brandClass, shortMark } = MF.ui;
    const meta = getProviderMeta(state, acc.provider);
    let statusPill = '';
    if (!acc.enabled) statusPill = '<span class="pill">已停用</span>';
    else if (st.status === 'ok') {
      const modeLabel = st.mode === 'idle' ? 'IDLE 实时' : '正常';
      const latText = st.latency_ms ? ` · ${st.latency_ms}ms` : '';
      const p95Tip = st.p95_ms ? `p50=${st.p50_ms}ms, p95=${st.p95_ms}ms` : '';
      statusPill = `<span class="pill pill-green" title="${esc(p95Tip)}">${modeLabel}${latText} · ${esc(st.last_poll_at)}</span>`;
    } else if (st.status === 'connecting') statusPill = '<span class="pill">连接中…</span>';
    else if (st.status === 'error') statusPill = '<span class="pill pill-red">连接异常</span>';
    else statusPill = '<span class="pill">待启动</span>';

    const cids = acc.channel_ids || [];
    const routePill = cids.length
      ? `<button type="button" class="pill pill-btn pill-purple" data-action="open-account-modal" data-index="${idx}" data-focus-route="1" title="点击修改此邮箱的发送通道">单独：${esc(cids.map((id) => chById[id] || id).join(' + '))}</button>`
      : `<button type="button" class="pill pill-btn pill-accent" data-action="open-account-modal" data-index="${idx}" data-focus-route="1" title="点击可改为单独通道">默认：${esc(defLabel)}</button>`;

    const rawProxy = (acc.proxy || '').trim();
    const proxyLabel = !rawProxy ? ''
      : (rawProxy.toLowerCase() === 'direct' ? '强制直连'
      : (rawProxy.toLowerCase() === 'system' ? '系统代理' : rawProxy));
    const proxyPill = proxyLabel ? `<span class="pill">代理：${esc(proxyLabel)}</span>` : '';
    const fwdPill = st.forwarded_count ? `<span class="pill pill-green">已转 ${st.forwarded_count}</span>` : '';
    const folderList = (acc.folders || ['INBOX']).join(', ');

    return `
      <div class="list-row ${acc.enabled ? '' : 'disabled-row'}">
        <div class="row-main">
          <label class="apple-switch">
            <input type="checkbox" role="switch" data-action="toggle-account" data-index="${idx}" aria-label="启用 ${esc(acc.name || acc.email)}" ${acc.enabled ? 'checked' : ''} />
            <span class="switch-track"><span class="switch-thumb"></span></span>
          </label>
          <div class="emblem" aria-hidden="true">
            ${esc(shortMark(meta.label))}
            <span class="emblem-dot ${brandClass(meta.id)}"></span>
          </div>
          <div class="row-body">
            <div class="row-title-line">
              <span class="row-title">${esc(acc.name || acc.email)}</span>
              ${routePill}
              ${statusPill}
              ${fwdPill}
              ${proxyPill}
            </div>
            <div class="row-sub">${esc(acc.email || '未填邮箱地址')} · ${esc(meta.label)} · 文件夹：${esc(folderList)}</div>
            ${st.last_error ? `<div class="row-error">${esc(st.last_error)}</div>` : ''}
          </div>
        </div>
        <div class="row-trailing">
          ${(acc.enabled && st.status === 'error') ? `<button type="button" class="btn btn-sm" data-action="poll-account" data-index="${idx}">立即重试</button>` : ''}
          <button type="button" class="btn btn-neutral btn-sm" data-action="quick-test-account" data-index="${idx}">测试</button>
          <button type="button" class="btn btn-neutral btn-sm" data-action="push-latest" data-index="${idx}">推最新 1 封</button>
          <button type="button" class="btn btn-neutral btn-sm" data-action="open-account-modal" data-index="${idx}">编辑</button>
          <button type="button" class="btn btn-destructive-tinted btn-sm" data-action="delete-account" data-index="${idx}">删除</button>
        </div>
      </div>
    `;
  }

  function renderAccounts(state, inactiveExpanded, force = false) {
    const accounts = (state.config && state.config.accounts) || [];
    const channels = (state.config && state.config.channels) || [];
    const statuses = state.account_statuses || {};
    const defId = state.default_channel_id || '';
    const sig = JSON.stringify({ accounts, statuses, defId, chs: channels.map((c) => [c.id, c.name]) });
    if (!force && sig === sigCache.acc) return;
    sigCache.acc = sig;

    const wrap = document.getElementById('accListWrap');
    if (!accounts.length) {
      wrap.innerHTML = '<div class="grouped"><div class="empty-state">还没有添加任何邮箱，点击右上角「添加邮箱」开始配置。</div></div>';
      return;
    }

    const chById = {};
    channels.forEach((c) => { chById[c.id] = c.name; });
    const defLabel = defId === '__ALL__' ? '全部启用通道' : (chById[defId] || '未设默认');

    const activeItems = [];
    const inactiveItems = [];
    accounts.forEach((acc, idx) => {
      const html = renderAccountRowHtml(state, acc, idx, statuses[String(idx)] || {}, chById, defLabel);
      if (acc.enabled) activeItems.push(html);
      else inactiveItems.push(html);
    });

    let out = '';
    if (activeItems.length) {
      out += `
        <div class="section-head">
          <h2 class="section-title">已启用邮箱 (${activeItems.length})</h2>
          <span class="field-help">点击路由标签可快速修改单个邮箱的发送通道</span>
        </div>
        <div class="grouped">${activeItems.join('')}</div>
      `;
    }
    if (inactiveItems.length) {
      const shouldOpen = inactiveExpanded !== null ? inactiveExpanded : (activeItems.length === 0);
      out += `
        <details id="inactiveAccountsGroup" class="inactive-group" ${shouldOpen ? 'open' : ''}>
          <summary>
            <span class="section-title">未启用 / 模板邮箱 (${inactiveItems.length})</span>
            <span class="summary-toggle-hint">
              <span>展开或收起</span>
              <svg class="ico ico-sm chev" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
            </span>
          </summary>
          <div class="grouped mb-0">${inactiveItems.join('')}</div>
        </details>
      `;
    }
    wrap.innerHTML = out;
  }

  function renderChannels(state, force = false) {
    const { esc, brandClass, shortMark } = MF.ui;
    const channels = (state.config && state.config.channels) || [];
    const defId = state.default_channel_id || '';
    const healthMap = state.channel_health || {};
    const breakerMap = state.channel_breakers || {};
    const sig = JSON.stringify({ channels, defId, healthMap, breakerMap });
    if (!force && sig === sigCache.ch) return;
    sigCache.ch = sig;

    const list = document.getElementById('channelList');
    if (!channels.length) {
      list.innerHTML = '<div class="empty-state">还没有添加任何发送通道，点击下方任意通道或右上角「添加通道」开始配置。</div>';
    } else {
      list.innerHTML = channels.map((ch, idx) => {
        const m = getChannelMeta(state, ch.type);
        const isDef = ch.id === defId;
        const h = healthMap[ch.id];
        const brk = breakerMap[ch.id];

        let detail = ch.endpoint_preview || '已保存凭据';
        if (ch.type === 'telegram') detail = `Chat ID: ${ch.chat_id || '未填'}` + (ch.has_bot_token ? ' · Token 已保存' : '');
        else if ((ch.type === 'feishu' || ch.type === 'dingtalk') && ch.has_secret) detail += ' · 已启用签名校验';
        else if (ch.type === 'pushplus' && ch.topic) detail += ` · 群组 ${ch.topic}`;

        let healthPill = '';
        if (brk && brk.circuit_open) {
          healthPill = `<span class="pill pill-red">熔断保护 (${brk.cooldown_seconds}s)</span>`;
        } else if (h && h.total > 0) {
          const okCls = h.success_rate >= 95 ? 'pill-green' : (h.success_rate >= 70 ? 'pill-orange' : 'pill-red');
          const latStr = h.avg_latency_ms ? ` · ${h.avg_latency_ms}ms` : '';
          healthPill = `<span class="pill ${okCls}">送达率 ${h.success_rate}%${latStr}</span>`;
        }

        const proxyPill = ch.proxy ? `<span class="pill">代理：${esc(ch.proxy === 'system' ? '跟随系统' : ch.proxy)}</span>` : '';

        return `
          <div class="list-row ${ch.enabled ? '' : 'disabled-row'}">
            <div class="row-main">
              <label class="apple-switch">
                <input type="checkbox" role="switch" data-action="toggle-channel" data-index="${idx}" aria-label="启用通道 ${esc(ch.name)}" ${ch.enabled ? 'checked' : ''} />
                <span class="switch-track"><span class="switch-thumb"></span></span>
              </label>
              <div class="emblem" aria-hidden="true">
                ${esc(shortMark(m.label))}
                <span class="emblem-dot ${brandClass(m.id)}"></span>
              </div>
              <div class="row-body">
                <div class="row-title-line">
                  <span class="row-title">${esc(ch.name)}</span>
                  ${isDef ? '<span class="pill pill-orange">默认通道</span>' : ''}
                  <span class="pill">${esc(m.label)}</span>
                  ${healthPill}
                  ${proxyPill}
                </div>
                <div class="row-sub">${esc(detail)}</div>
              </div>
            </div>
            <div class="row-trailing">
              ${!isDef ? `<button type="button" class="btn btn-sm" data-action="set-default-channel-btn" data-channel-id="${esc(ch.id)}">设为默认</button>` : ''}
              <button type="button" class="btn btn-neutral btn-sm" data-action="quick-test-channel" data-index="${idx}">测试</button>
              <button type="button" class="btn btn-neutral btn-sm" data-action="open-channel-modal" data-index="${idx}">编辑</button>
              <button type="button" class="btn btn-destructive-tinted btn-sm" data-action="delete-channel" data-index="${idx}">删除</button>
            </div>
          </div>
        `;
      }).join('');
    }

    const existingTypes = new Set(channels.map((c) => c.type));
    const metaList = (state.channel_meta || []).filter((m) => !existingTypes.has(m.id));
    const quickSec = document.getElementById('quickChSection');
    const quickGrid = document.getElementById('quickChGrid');
    quickSec.classList.toggle('is-hidden', metaList.length === 0);
    quickGrid.innerHTML = metaList.map((m) => `
      <button type="button" class="quick-ch-btn" data-action="open-channel-modal" data-ch-type="${esc(m.id)}">
        <span class="emblem emblem-cell" aria-hidden="true">
          ${esc(shortMark(m.label))}
          <span class="emblem-dot ${brandClass(m.id)}"></span>
        </span>
        <span class="flex-1">
          <div class="quick-ch-name">${esc(m.label)}</div>
          <div class="quick-ch-add">+ 添加配置</div>
        </span>
      </button>
    `).join('');
  }

  function renderHistoryPage(filtered, force = false) {
    const { esc, formatDayLabel } = MF.ui;
    const sig = JSON.stringify(filtered.map(e => [e.id, e.delivery_summary, e.sent_channels, e.pushed]));
    if (!force && sig === sigCache.hist) return;
    sigCache.hist = sig;
    const box = document.getElementById('historyContainer');
    if (!filtered.length) {
      box.innerHTML = '<div class="grouped"><div class="empty-state">没有匹配的转发历史记录。</div></div>';
      return;
    }

    const groups = new Map();
    filtered.forEach((ev) => {
      const day = formatDayLabel(ev.time);
      if (!groups.has(day)) groups.set(day, []);
      groups.get(day).push(ev);
    });

    let html = '';
    groups.forEach((items, day) => {
      html += `
        <div class="section-head">
          <h2 class="section-title">${esc(day)}</h2>
          <span class="field-help">${items.length} 条 · 点击查看详情与投递回执</span>
        </div>
        <div class="grouped">${items.map((ev) => renderEventRow(ev)).join('')}</div>
      `;
    });
    box.innerHTML = html;
  }

  function renderSecurityAndStorageStatus(state) {
    const { formatBytes } = MF.ui;
    const sec = state.security || {};
    const stg = state.storage || {};

    const dpapiPill = document.getElementById('dpapiStatusPill');
    const dpapiSub = document.getElementById('dpapiStatusSub');
    const dpapiBtn = document.getElementById('btnToggleDpapi');
    if (dpapiPill && dpapiSub && dpapiBtn) {
      if (!sec.dpapi_supported) {
        dpapiPill.className = 'pill';
        dpapiPill.textContent = '当前系统不支持';
        dpapiBtn.disabled = true;
      } else if (sec.fully_encrypted) {
        dpapiPill.className = 'pill pill-green';
        dpapiPill.textContent = `已全部加密 (${sec.encrypted_secrets}/${sec.total_secrets})`;
        dpapiSub.textContent = '全部邮箱授权码与通道密钥均已通过 Windows DPAPI 绑定当前用户加密存储。';
        dpapiBtn.textContent = '已启用保护';
        dpapiBtn.dataset.nextEnable = '0';
      } else {
        dpapiPill.className = 'pill pill-orange';
        dpapiPill.textContent = `待加密 (${sec.plaintext_secrets} 项明文)`;
        dpapiSub.textContent = '点击右侧「开启加密」立即将 config.json 中的授权码与通道密钥转为 DPAPI 密文。';
        dpapiBtn.textContent = '立即加密凭据';
        dpapiBtn.dataset.nextEnable = '1';
      }
    }

    const sqPill = document.getElementById('sqliteStatusPill');
    const sqSub = document.getElementById('sqliteStatusSub');
    const retryBtn = document.getElementById('btnRetryDeadLetters');
    if (sqPill && sqSub) {
      sqPill.className = 'pill ' + (stg.integrity === 'ok' ? 'pill-green' : 'pill-orange');
      sqPill.textContent = `${stg.journal_mode || 'WAL'} · ${formatBytes(stg.size_bytes || 0)}`;
      sqSub.textContent = `已归档 ${stg.events_count || 0} 条记录 · 累计成功送达 ${stg.deliveries_sent || 0} 次 · 重试队列 ${stg.deliveries_queued || 0} · 死信 ${stg.deliveries_dead_letter || 0}`;
    }
    if (retryBtn) {
      const hasDl = (stg.deliveries_dead_letter || 0) + (stg.deliveries_queued || 0) > 0;
      retryBtn.classList.toggle('is-hidden', !hasDl);
    }
  }

  function renderDetailModalContent(state, ev) {
    const { esc, linkifyEscaped } = MF.ui;
    document.getElementById('detailTitle').textContent = ev.subject || '邮件详情';
    const atts = ev.attachments || [];
    const tags = ev.tags || [];
    const deliveries = ev.deliveries || [];
    const channels = (state && state.config && state.config.channels) || [];
    const chOpts = `<option value="__DEFAULT__">按默认/原路由重推</option>`
      + channels.map((c) => `<option value="${esc(c.id)}">推送到：${esc(c.name)}</option>`).join('')
      + (channels.length > 1 ? `<option value="__ALL__">推送到：全部已启用通道</option>` : '');
    const bodyContent = ev.full_body || ev.summary || '(无正文内容)';

    const ledgerHtml = deliveries.length
      ? `
        <div class="section-title mb-sm">投递回执追踪 (${deliveries.length})</div>
        <div class="ledger-box">
          ${deliveries.map((d) => {
            const stCls = d.status === 'sent' ? 'pill-green' : (d.status === 'dead_letter' ? 'pill-red' : 'pill-orange');
            const stTxt = d.status === 'sent' ? '通道已接收' : (d.status === 'dead_letter' ? '已暂停' : d.status === 'pending' ? '待发送' : `退避重试 (${d.attempts}/${d.max_attempts})`);
            const metaParts = [];
            if (d.latency_ms) metaParts.push(`${d.latency_ms}ms`);
            if (d.http_status) metaParts.push(`HTTP ${d.http_status}`);
            if (d.sent_at) metaParts.push(d.sent_at.slice(11, 19));
            return `
              <div class="ledger-row">
                <div class="flex-1">
                  <div class="flex-row-wrap">
                    <strong>${esc(d.channel_name)}</strong>
                    <span class="pill ${stCls}">${esc(stTxt)}</span>
                    ${metaParts.length ? `<span class="field-help text-mono">${esc(metaParts.join(' · '))}</span>` : ''}
                  </div>
                  ${d.last_error ? `<div class="row-error">${esc(d.last_error)}</div>` : ''}
                </div>
                ${d.status !== 'sent' ? `<button type="button" class="btn btn-neutral btn-sm" data-action="retry-delivery" data-delivery-id="${d.id}" data-event-id="${esc(ev.id)}">立即重试</button>` : ''}
              </div>
            `;
          }).join('')}
        </div>
      `
      : '';

    document.getElementById('detailBody').innerHTML = `
      <div class="flex-row-wrap mb-md">
        <span class="pill pill-accent">${esc(ev.group || ev.account)}</span>
        <span class="pill ${ev.pushed ? 'pill-green' : 'pill-orange'}">${ev.pushed ? '已推送' : ('已过滤' + (ev.filter_reason ? ' · ' + ev.filter_reason : ''))}</span>
        ${ev.route_reason ? `<span class="pill">${esc(ev.route_reason)}</span>` : ''}
        ${ev.code ? `<button type="button" class="pill pill-code" data-action="copy-code" data-code="${esc(ev.code)}">验证码 ${esc(ev.code)}</button>` : ''}
        ${tags.filter((t) => t !== '验证码').map((t) => `<span class="pill pill-purple">${esc(t)}</span>`).join('')}
      </div>
      <div class="grouped mb-md">
        <div class="list-row"><div class="row-sub">来源邮箱</div><div class="row-title">${esc(ev.account)}${ev.email && ev.email !== ev.account ? ' (' + esc(ev.email) + ')' : ''}</div></div>
        <div class="list-row"><div class="row-sub">发件人</div><div class="row-title text-sm text-right">${esc(ev.sender)}</div></div>
        <div class="list-row"><div class="row-sub">时间</div><div class="row-title text-sm text-mono">${esc(ev.time)}</div></div>
        ${atts.length ? `<div class="list-row"><div class="row-sub">附件 (${atts.length})</div><div class="row-title text-sm text-right">${esc(atts.join('、'))}</div></div>` : ''}
      </div>
      ${ledgerHtml}
      <div class="flex-between mb-sm">
        <span class="section-title">${ev.full_body ? '邮件正文' : '正文摘要'}</span>
        <button class="btn btn-plain btn-micro" type="button" data-action="copy-detail-body" data-event-id="${esc(ev.id)}">复制正文</button>
      </div>
      <div class="summary-snippet">${linkifyEscaped(bodyContent)}</div>
    `;

    document.getElementById('detailFoot').innerHTML = `
      <div class="flex-row-wrap">
        ${ev.code ? `<button class="btn btn-neutral btn-sm" type="button" data-action="copy-code" data-code="${esc(ev.code)}">复制验证码</button>` : ''}
        <select id="detailResendCh" class="filter-select compact-sel" aria-label="选择重推目标通道">${chOpts}</select>
      </div>
      <div class="flex-row">
        <button class="btn btn-neutral btn-sm" type="button" data-action="close-modal" data-modal="detailModal">关闭</button>
        <button class="btn btn-prominent btn-sm" type="button" data-action="resend-detail" data-event-id="${esc(ev.id)}">重新推送</button>
      </div>
    `;
  }

  MF.render = {
    getProviderMeta,
    getChannelMeta,
    resetSignatures,
    renderHome,
    renderDashLiveChips,
    renderDashChannels,
    renderRouteMatrix,
    renderContentRules,
    renderAccounts,
    renderChannels,
    renderHistoryPage,
    renderSecurityAndStorageStatus,
    renderDetailModalContent,
  };
})(window);
