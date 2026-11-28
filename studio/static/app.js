/* 领卓内容审阅台 —— 前端逻辑 */
(function () {
  'use strict';

  const STATUSES = ['待改写', '改写中', '待审核', '修改中', '已通过', '已发布', '已归档'];
  const FIELD_LABELS = {
    raw_text: '原文素材',
    rewrite_long: '改写长文稿',
    rewrite_script: '口播稿',
    script_original: '口播逐字稿'
  };
  // 与 references/roles.md 的口径一致
  const FIELD_TARGET = {
    '文章': { rewrite_long: [2200, Infinity], rewrite_script: [220, 280] },
    '视频': { rewrite_script: [100, 200] },
    '图文': { rewrite_script: [230, 300] }
  };

  const state = {
    member: localStorage.getItem('lz_member') || '',
    color: localStorage.getItem('lz_color') || '#1e4ed8',
    items: [],
    subs: [],
    view: 'items',
    sub: null,
    subId: null,
    item: null,
    currentId: null,
    filterStatus: '',
    query: '',
    draftField: 'rewrite_long',
    draftMode: 'edit',
    tab: 'work',
    saveTimer: null,
    dirty: false,
    saving: false,
    anchor: '',
    showResolved: false,
    heartbeat: null,
    lastSaveAt: null
  };

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');

  /* ------------------------------------------------ API */

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      method: opts.method || 'GET',
      headers: Object.assign({
        'Content-Type': 'application/json',
        'X-Member': encodeURIComponent(state.member)
      }, opts.headers || {}),
      body: opts.body ? JSON.stringify(opts.body) : undefined
    });
    const data = await res.json().catch(() => ({ ok: false, error: '响应解析失败' }));
    if (res.status === 409) return data;
    if (!res.ok || data.ok === false) throw new Error(data.error || ('HTTP ' + res.status));
    return data;
  }

  /* ------------------------------------------------ 提示 */

  function toast(msg, kind) {
    const el = document.createElement('div');
    el.className = 'toast' + (kind ? ' ' + kind : '');
    el.textContent = msg;
    $('toast-wrap').appendChild(el);
    setTimeout(() => { el.style.opacity = '0'; el.style.transition = '.3s'; }, 2600);
    setTimeout(() => el.remove(), 3000);
  }

  /* ------------------------------------------------ 昵称 */

  function applyMember() {
    $('me-name').textContent = state.member || '设置昵称';
    const av = $('me-avatar');
    av.textContent = state.member ? state.member.slice(0, 1) : '?';
    av.style.background = state.color || '#1e4ed8';
  }

  function openNameModal() {
    $('name-modal').classList.remove('hidden');
    const inp = $('name-input');
    inp.value = state.member || '';
    setTimeout(() => inp.focus(), 50);
  }

  async function saveName() {
    const name = $('name-input').value.trim();
    if (!name) { toast('昵称不能为空', 'err'); return; }
    try {
      const r = await api('/api/members', { method: 'POST', body: { name } });
      state.member = r.name;
      localStorage.setItem('lz_member', r.name);
      const palette = ['#e8590c', '#2f9e44', '#1971c2', '#9c36b5', '#c2252c', '#0c8599', '#e67700', '#5f3dc4'];
      state.color = palette[(r.name.length * 3) % palette.length];
      localStorage.setItem('lz_color', state.color);
      applyMember();
      $('name-modal').classList.add('hidden');
      loadList();
      if (state.currentId) loadItem(state.currentId);
    } catch (e) { toast(e.message, 'err'); }
  }

  /* ------------------------------------------------ 投稿箱 */

  async function loadSubs() {
    try {
      const r = await api('/api/submissions');
      state.subs = r.submissions || [];
      renderSubs();
    } catch (e) { toast('投稿箱加载失败：' + e.message, 'err'); }
  }

  function renderSubs() {
    const list = $('item-list');
    const pending = state.subs.filter(s => s.status === '待抓取' || s.status === '抓取中').length;
    $('count').textContent = state.subs.length + ' 条';
    if (!state.subs.length) {
      list.innerHTML = `<div style="padding:32px 14px;text-align:center;color:var(--ink-3);font-size:13px;line-height:1.9;">
        还没有投稿<br><span style="font-size:12px;">在上面粘贴文章链接，回车即可<br>同事在飞书群里甩的链接会自动进来</span></div>`;
      return;
    }
    list.innerHTML = '';
    state.subs.forEach(s => {
      const card = document.createElement('div');
      card.className = 'item-card' + (s.id === state.subId ? ' active' : '');
      card.innerHTML = `
        <div class="ic-title">${esc(s.title || s.url)}</div>
        <div class="ic-meta">
          <span class="st st-sub-${esc(s.status)}">${esc(s.status)}</span>
          ${s.site ? `<span>${esc(s.site)}</span>` : ''}
        </div>
        <div class="ic-foot">
          <span>${s.text_len ? s.text_len + ' 字符' : ''}</span>
          <span style="margin-left:auto">${esc(s.submitted_by || '')}${s.created_at ? ' · ' + esc(s.created_at.slice(5, 16)) : ''}</span>
        </div>`;
      card.onclick = () => loadSub(s.id);
      list.appendChild(card);
    });
    if (pending) {
      clearTimeout(state.subPoll);
      state.subPoll = setTimeout(() => {
        if (state.view === 'subs') loadSubs();
        if (state.sub && (state.sub.status === '抓取中' || state.sub.status === '待抓取')) loadSub(state.subId);
      }, 3000);
    }
  }

  async function loadSub(id) {
    try {
      const r = await api('/api/submissions/' + id);
      state.sub = r.submission;
      state.subId = id;
      $('empty-state').classList.add('hidden');
      $('detail-body').classList.add('hidden');
      $('sub-detail').classList.remove('hidden');
      $('side').classList.add('hidden');
      renderSubDetail();
      renderSubs();
    } catch (e) { toast('打开失败：' + e.message, 'err'); }
  }

  function renderSubDetail() {
    const s = state.sub;
    if (!s) return;
    $('sd-title').textContent = s.title || s.url;
    const st = $('sd-status');
    st.textContent = s.status;
    st.className = 'st st-sub-' + s.status;

    const bits = [];
    bits.push(`<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.url.length > 62 ? s.url.slice(0, 62) + '…' : s.url)}</a>`);
    if (s.site) bits.push(`<span>${esc(s.site)}</span>`);
    if (s.author) bits.push(`<span>${esc(s.author)}</span>`);
    if (s.published) bits.push(`<span>${esc(s.published.slice(0, 16))}</span>`);
    bits.push(`<span>投稿：${esc(s.submitted_by || '未知')}</span>`);
    if (s.source) bits.push(`<span>来源：${esc(s.source)}</span>`);
    $('sd-sub').innerHTML = bits.join('');

    $('sd-len').textContent = s.raw_text ? (s.raw_text.length + ' 字符') : '';
    $('sd-text').textContent = s.raw_text
      || (s.error ? '抓取失败：' + s.error : '（还没有正文，点「重新抓取」试试）');

    const canPromote = s.status === '已抓取' || (s.raw_text && s.raw_text.length > 200);
    const btn = $('btn-sd-promote');
    btn.disabled = !canPromote;
    btn.textContent = s.status === '已入库' ? '去素材库查看' : '转为素材';
    btn.title = canPromote ? '' : '先抓取到正文才能转';
    $('btn-sd-open').href = s.url;
  }

  async function submitUrl() {
    const inp = $('sub-url');
    const url = inp.value.trim();
    if (!url) return;
    try {
      const r = await api('/api/submissions', { method: 'POST', body: { url } });
      inp.value = '';
      await loadSubs();
      await loadSub(r.id);
      toast(r.duplicated ? '这条链接已经收过了' : '已收下，正在抓取正文', 'ok');
    } catch (e) { toast(e.message, 'err'); }
  }

  function switchView(v) {
    if (state.view === v) return;
    state.view = v;
    document.querySelectorAll('#view-switch .seg-btn').forEach(b => {
      b.classList.toggle('on', b.dataset.view === v);
    });
    const isSubs = v === 'subs';
    $('sub-input').classList.toggle('hidden', !isSubs);
    $('filters').classList.toggle('hidden', isSubs);
    $('sub-detail').classList.add('hidden');
    $('detail-body').classList.add('hidden');
    $('empty-state').classList.remove('hidden');
    state.subId = null;
    state.currentId = null;
    if (isSubs) loadSubs(); else loadList();
  }

  /* ------------------------------------------------ 列表 */

  async function loadList() {
    const params = new URLSearchParams();
    if (state.query) params.set('q', state.query);
    if (state.filterStatus) params.set('status', state.filterStatus);
    try {
      const r = await api('/api/items?' + params.toString());
      state.items = r.items;
      renderFilters();
      renderList();
    } catch (e) { toast('列表加载失败：' + e.message, 'err'); }
  }

  function renderFilters() {
    const counts = {};
    state.items.forEach(i => { counts[i.status] = (counts[i.status] || 0) + 1; });
    const box = $('filters');
    box.innerHTML = '';
    const mk = (label, val, n) => {
      const b = document.createElement('button');
      b.className = 'chip' + (state.filterStatus === val ? ' on' : '');
      b.textContent = n === undefined ? label : `${label} ${n}`;
      b.onclick = () => { state.filterStatus = val; loadList(); };
      return b;
    };
    box.appendChild(mk('全部', '', state.items.length));
    STATUSES.forEach(s => {
      if (counts[s]) box.appendChild(mk(s, s, counts[s]));
    });
  }

  function renderList() {
    const list = $('item-list');
    $('count').textContent = state.items.length + ' 条';
    if (!state.items.length) {
      list.innerHTML = '<div style="padding:32px 14px;text-align:center;color:var(--ink-3);font-size:13px;">还没有素材<br><span style="font-size:12px;">点右上角「+ 新建素材」</span></div>';
      return;
    }
    list.innerHTML = '';
    state.items.forEach(it => {
      const card = document.createElement('div');
      card.className = 'item-card' + (it.id === state.currentId ? ' active' : '');
      const draftLen = lenLabel(it.long_len, it.long_en);
      const showLen = draftLen || lenLabel(it.raw_len, it.raw_en) || '未写稿';
      card.innerHTML = `
        <div class="ic-title">${esc(it.title)}</div>
        <div class="ic-meta">
          <span class="st st-${esc(it.status)}">${esc(it.status)}</span>
          ${it.category ? `<span class="tag">${esc(it.category)}</span>` : ''}
          ${it.platform ? `<span>${esc(it.platform)}</span>` : ''}
        </div>
        <div class="ic-foot">
          <span>${showLen}</span>
          ${it.comments_open ? `<span class="cmt-badge">${it.comments_open} 条待处理</span>` : ''}
          <span style="margin-left:auto">${esc(it.editor_name || '')}${it.updated_at ? ' · ' + esc(it.updated_at.slice(5, 16)) : ''}</span>
        </div>`;
      card.onclick = () => { if (state.dirty) flushSave(); loadItem(it.id); };
      list.appendChild(card);
    });
  }

  /* ------------------------------------------------ 详情 */

  async function loadItem(id) {
    try {
      const r = await api('/api/items/' + id + '?field=' + encodeURIComponent(state.draftField));
      state.item = r.item;
      state.currentId = id;
      state.dirty = false;
      $('empty-state').classList.add('hidden');
      $('detail-body').classList.remove('hidden');
      $('sub-detail').classList.add('hidden');
      $('side').classList.remove('hidden');
      renderDetail();
      renderList();
      startHeartbeat();
    } catch (e) { toast('打开失败：' + e.message, 'err'); }
  }

  function renderDetail() {
    const it = state.item;
    if (!it) return;

    $('d-title').textContent = it.title || '';
    document.title = (it.title || '领卓内容审阅台') + ' · 审阅台';

    // 状态下拉
    const sel = $('d-status');
    sel.innerHTML = STATUSES.map(s => `<option value="${s}" ${s === it.status ? 'selected' : ''}>${s}</option>`).join('');
    sel.className = 'st st-' + it.status;

    // 副信息
    const sub = [];
    if (it.source_url) {
      sub.push(`<a href="${esc(it.source_url)}" target="_blank" rel="noopener">查看原文 ↗</a>`);
    }
    if (it.source_author) sub.push(`<span>来源：${esc(it.source_author)}</span>`);
    if (it.source_date) sub.push(`<span>${esc(it.source_date)}</span>`);
    if (it.category) sub.push(`<span>${esc(it.category)}</span>`);
    if (it.account) sub.push(`<span>${esc(it.account)}</span>`);
    const presence = it.presence || [];
    const ppl = presence.length
      ? `<span class="presence-label">${presence.map(p => esc(p.member)).join('、')} 也在看</span>` +
        `<div class="presence">${presence.map(p => `<div class="avatar" style="background:${p.color}" title="${esc(p.member)} · ${esc(p.field_label || '浏览中')}">${esc(p.member.slice(0, 1))}</div>`).join('')}</div>`
      : '';
    $('d-sub').innerHTML = sub.join('') + (ppl ? ppl : '');

    // 原文
    $('raw-view').textContent = it.raw_text || '（未填原文）';
    $('wc-raw').textContent = lenLabel(cjkLen(it.raw_text), enWords(it.raw_text)) || '0 字';

    // 草稿
    const ed = $('draft-editor');
    ed.value = it[state.draftField] || '';
    $('draft-switch').value = state.draftField;
    $('draft-preview').innerHTML = mdToHtml(ed.value);
    autoGrow(ed);
    updateWordCount();
    setDraftMode(state.draftMode, true);

    renderTabs();
    renderMeta();
    renderComments();
    setSaveState('idle');
  }

  // 与 qa_check.py 的 cjk_len 完全一致：只数汉字
  function cjkLen(t) {
    if (!t) return 0;
    const m = String(t).match(/[\u4e00-\u9fff]/g);
    return m ? m.length : 0;
  }

  function enWords(t) {
    if (!t) return 0;
    const m = String(t).match(/[A-Za-z][A-Za-z'’\-]*/g);
    return m ? m.length : 0;
  }

  // 中文按汉字、英文按词，取占主导的那个
  function lenLabel(cjk, en) {
    if (!cjk && !en) return '';
    if (en > cjk * 2) return en + ' 词';
    return cjk + ' 字';
  }

  function isEnglish(text) {
    const c = cjkLen(text), e = enWords(text);
    return e > 0 && e > c * 2;
  }

  function countWords(t) {
    return cjkLen(t);
  }

  function updateWordCount() {
    const it = state.item;
    const field = state.draftField;
    const val = $('draft-editor').value;
    const n = cjkLen(val);
    const chars = val.replace(/\s/g, '').length;
    const el = $('wc-draft');

    // 英文内容不套中文闸门口径
    if (isEnglish(val)) {
      const ew = enWords(val);
      el.className = 'wc';
      el.textContent = `英文原文 ${ew} 词`;
      el.title = '这段是英文，不套中文闸门字数。改写后按中文口径计算。';
      return;
    }

    const target = (FIELD_TARGET[it.media_type] || {})[field];
    if (target) {
      const [lo, hi] = target;
      let cls = '', tip = '';
      if (n < lo) { cls = 'warn'; tip = `还差 ${lo - n} 字`; }
      else if (n > hi) { cls = 'warn'; tip = `超上限 ${n - hi} 字`; }
      else { cls = 'ok'; tip = '达标'; }
      el.className = 'wc ' + cls;
      const hiText = (hi === Infinity) ? ' 以上' : (hi === lo ? '' : '–' + hi);
      el.textContent = `汉字 ${n} · 目标 ${lo}${hiText} · ${tip}`;
      el.title = `汉字数 ${n}（闸门口径，只数中文）；含符号总字符 ${chars}`;
    } else {
      el.className = 'wc';
      el.textContent = `汉字 ${n}`;
      el.title = `含符号总字符 ${chars}`;
    }
  }

  /* ------------------------------------------------ markdown 预览 */

  function inlineMd(s) {
    return esc(s)
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/(?<!\*)\*([^*\n]+)\*(?!\*)/g, '<em>$1</em>')
      .replace(/`([^`\n]+)`/g, '<code>$1</code>');
  }

  function mdToHtml(md) {
    const lines = String(md || '').split('\n');
    const out = [];
    let buf = [], listOpen = false;
    const flushPara = () => {
      if (buf.length) {
        out.push('<p>' + inlineMd(buf.join('\n')).replace(/\n/g, '<br>') + '</p>');
        buf = [];
      }
    };
    const closeList = () => { if (listOpen) { out.push('</ul>'); listOpen = false; } };

    for (const raw of lines) {
      const line = raw.replace(/\s+$/, '');
      if (!line.trim()) { flushPara(); closeList(); continue; }
      let m = line.match(/^(#{1,4})\s+(.*)$/);
      if (m) {
        flushPara(); closeList();
        const lv = Math.min(m[1].length, 4);
        out.push(`<h${lv}>${inlineMd(m[2])}</h${lv}>`);
        continue;
      }
      m = line.match(/^[-*•]\s+(.*)$/);
      if (m) {
        flushPara();
        if (!listOpen) { out.push('<ul>'); listOpen = true; }
        out.push('<li>' + inlineMd(m[1]) + '</li>');
        continue;
      }
      m = line.match(/^\d+[.、)]\s+(.*)$/);
      if (m) {
        flushPara();
        if (!listOpen) { out.push('<ul>'); listOpen = true; }
        out.push('<li>' + inlineMd(m[1]) + '</li>');
        continue;
      }
      closeList();
      buf.push(line);
    }
    flushPara(); closeList();
    return out.join('');
  }

  function setDraftMode(mode, force) {
    if (mode === state.draftMode && !force) return;
    if (mode === 'preview') {
      flushSave();
      $('draft-preview').innerHTML = mdToHtml($('draft-editor').value);
    }
    state.draftMode = mode;
    document.querySelectorAll('#draft-mode .seg-btn').forEach(b => {
      b.classList.toggle('on', b.dataset.mode === mode);
    });
    const isEdit = mode === 'edit';
    $('draft-editor').classList.toggle('hidden', !isEdit);
    $('draft-preview').classList.toggle('hidden', isEdit);
  }


  function setSaveState(kind, msg) {
    const el = $('save-state');
    el.className = 'save-state ' + (kind === 'idle' ? '' : kind);
    if (kind === 'saving') el.textContent = '保存中…';
    else if (kind === 'saved') el.textContent = '已保存 ' + (state.lastSaveAt || '');
    else if (kind === 'conflict') el.textContent = '⚠ 有冲突';
    else if (kind === 'dirty') el.textContent = '未保存';
    else el.textContent = msg || '';
  }

  function markDirty() {
    state.dirty = true;
    setSaveState('dirty');
    clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(flushSave, 1200);
  }

  async function flushSave(force) {
    if (!state.item || !state.dirty) return;
    clearTimeout(state.saveTimer);
    const it = state.item;
    const payload = {
      base_version: it.version,
      _field: state.draftField,
      [state.draftField]: $('draft-editor').value
    };
    state.saving = true;
    setSaveState('saving');
    try {
      const r = await api('/api/items/' + it.id, { method: 'PATCH', body: payload });
      if (r.conflict) {
        setSaveState('conflict');
        const who = r.editor_name || '同事';
        if (force || confirm(`${who} 刚刚也保存了这条内容。\n\n确定要用你的版本覆盖吗？\n（点取消 → 拉取对方版本，你的修改会丢失）`)) {
          it.version = r.version;
          state.dirty = true;
          return flushSave(true);
        }
        toast('已拉取对方的最新版本', 'err');
        return loadItem(it.id);
      }
      it.version = r.version;
      it.updated_at = r.updated_at;
      it.editor_name = r.editor_name;
      state.dirty = false;
      state.lastSaveAt = r.updated_at.slice(11, 19);
      setSaveState('saved');
      updateItemInList(r.version, r.updated_at, r.editor_name, countWords($('draft-editor').value));
    } catch (e) {
      setSaveState('conflict');
      toast('保存失败：' + e.message, 'err');
    } finally {
      state.saving = false;
    }
  }

  function updateItemInList(version, updatedAt, editor, len) {
    const it = state.items.find(x => x.id === state.currentId);
    if (!it) return;
    it.version = version;
    it.updated_at = updatedAt;
    it.editor_name = editor;
    if (state.draftField === 'rewrite_long') it.long_len = len;
    if (state.draftField === 'rewrite_script') it.script_len = len;
    renderList();
  }

  /* ------------------------------------------------ 标题 / 元数据 */

  async function saveTitle() {
    if (!state.item) return;
    const t = $('d-title').textContent.trim();
    if (!t || t === state.item.title) return;
    try {
      const r = await api('/api/items/' + state.item.id, {
        method: 'PATCH', body: { base_version: state.item.version, title: t }
      });
      if (r.conflict) { toast('标题被同事改过，已刷新', 'err'); return loadItem(state.item.id); }
      state.item.title = t;
      state.item.version = r.version;
      loadList();
      toast('标题已更新', 'ok');
    } catch (e) { toast('标题保存失败：' + e.message, 'err'); }
  }

  function renderMeta() {
    const it = state.item;
    const F = (label, key, type, opts) => {
      let inner;
      if (type === 'select') {
        inner = `<select data-key="${key}">${opts.map(o =>
          `<option value="${esc(o)}" ${o === it[key] ? 'selected' : ''}>${o === '' ? '未设置' : esc(o)}</option>`).join('')}</select>`;
      } else if (type === 'textarea') {
        inner = `<textarea data-key="${key}">${esc(it[key] || '')}</textarea>`;
      } else {
        inner = `<input data-key="${key}" value="${esc(it[key] || '')}">`;
      }
      return `<div class="field"><label>${label}</label>${inner}</div>`;
    };
    $('meta-grid').innerHTML =
      F('标题', 'title', 'text') +
      F('平台', 'platform', 'select', ['公众号', '小红书', '抖音', '视频号', 'B站', 'YouTube', 'TikTok', 'Instagram', '网站']) +
      F('类型', 'media_type', 'select', ['文章', '图文', '视频']) +
      F('内容栏目', 'category', 'select', ['签证政策', '留学申请', '移民路径', '职业评估', '州担保', '落地生活', '行业观察']) +
      F('账号归属', 'account', 'text') +
      F('来源链接', 'source_url', 'text') +
      F('原文作者', 'source_author', 'text') +
      F('原文发布日期', 'source_date', 'text') +
      F('迫切程度', 'priority', 'select', ['', 'P0', 'P1', 'P2']) +
      F('飞书文档', 'feishu_doc', 'text') +
      `<div class="field wide"><label>备注</label><textarea data-key="note">${esc(it.note || '')}</textarea></div>`;

    $('meta-grid').querySelectorAll('[data-key]').forEach(el => {
      el.addEventListener('change', () => saveMeta(el.dataset.key, el.value));
      if (el.tagName === 'INPUT') el.addEventListener('blur', () => saveMeta(el.dataset.key, el.value));
    });

    const logs = it.logs || [];
    $('log-list').innerHTML = logs.length ? logs.map(l => `
      <div class="log-row">
        <span class="log-time">${esc(l.created_at)}</span>
        <span class="log-actor">${esc(l.actor)}</span>
        <span>${esc(l.action)}${l.from_status && l.to_status ? `：${esc(l.from_status)} → <b>${esc(l.to_status)}</b>` : (l.to_status ? '：' + esc(l.to_status) : '')}</span>
        ${l.note ? `<span class="log-note">${esc(l.note)}</span>` : ''}
      </div>`).join('') : '<div style="color:var(--ink-3);font-size:12.5px;">暂无记录</div>';
  }

  async function saveMeta(key, val) {
    if (!state.item || state.item[key] === val) return;
    try {
      const r = await api('/api/items/' + state.item.id, {
        method: 'PATCH', body: { base_version: state.item.version, [key]: val }
      });
      if (r.conflict) { toast('有同事同时修改，已刷新', 'err'); return loadItem(state.item.id); }
      state.item[key] = val;
      state.item.version = r.version;
      if (key === 'title') { $('d-title').textContent = val; }
      toast('已更新', 'ok');
      loadList();
      updateWordCount();
    } catch (e) { toast('保存失败：' + e.message, 'err'); }
  }

  /* ------------------------------------------------ 批注 */

  function renderComments() {
    const it = state.item;
    const all = it.comments || [];
    const shown = state.showResolved ? all : all.filter(c => !c.resolved);
    const open = all.filter(c => !c.resolved).length;
    $('cmt-count').textContent = open;
    $('btn-show-resolved').textContent = state.showResolved ? '隐藏已解决' : '显示已解决';

    if (!shown.length) {
      $('cmt-list').innerHTML = '<div style="padding:24px 8px;text-align:center;color:var(--ink-3);font-size:12.5px;line-height:1.8;">还没有批注<br>在右侧正文里选中一句话<br>就能带着引用提问</div>';
      return;
    }
    $('cmt-list').innerHTML = shown.map(c => `
      <div class="cmt ${c.resolved ? 'resolved' : ''}" data-cid="${c.id}">
        <div class="cmt-top">
          <span class="cmt-author">${esc(c.author)}</span>
          ${c.field ? `<span class="cmt-field">${esc(FIELD_LABELS[c.field] || c.field)}</span>` : ''}
          <span class="cmt-time">${esc((c.created_at || '').slice(5, 16))}</span>
        </div>
        ${c.anchor ? `<div class="cmt-anchor">「${esc(c.anchor)}」</div>` : ''}
        <div class="cmt-body">${esc(c.body)}</div>
        <div class="cmt-actions">
          <button data-act="${c.resolved ? 'reopen' : 'resolve'}">${c.resolved ? '重新打开' : '标记解决'}</button>
          <button data-act="del">删除</button>
        </div>
      </div>`).join('');

    $('cmt-list').querySelectorAll('[data-act]').forEach(btn => {
      btn.onclick = async (ev) => {
        const cid = ev.target.closest('.cmt').dataset.cid;
        const act = ev.target.dataset.act;
        try {
          if (act === 'del') {
            if (!confirm('删除这条批注？')) return;
            await api('/api/comments/' + cid, { method: 'DELETE' });
          } else {
            await api('/api/comments/' + cid, {
              method: 'PATCH', body: { resolved: act === 'resolve' }
            });
          }
          await loadItem(state.currentId);
          loadList();
        } catch (e) { toast(e.message, 'err'); }
      };
    });
  }

  async function sendComment() {
    if (!state.item) return;
    const body = $('cmt-input').value.trim();
    if (!body) { toast('批注内容为空', 'err'); return; }
    try {
      await api('/api/items/' + state.item.id + '/comments', {
        method: 'POST',
        body: { field: state.draftField, anchor: state.anchor, body }
      });
      $('cmt-input').value = '';
      clearAnchor();
      await loadItem(state.currentId);
      loadList();
      toast('批注已提交', 'ok');
    } catch (e) { toast(e.message, 'err'); }
  }

  function clearAnchor() {
    state.anchor = '';
    $('anchor-preview').classList.add('hidden');
  }

  function captureSelection() {
    const ed = $('draft-editor');
    const start = ed.selectionStart, end = ed.selectionEnd;
    if (start === end) return;
    const text = ed.value.slice(start, end).trim();
    if (!text) return;
    state.anchor = text.slice(0, 280);
    $('anchor-text').textContent = state.anchor;
    $('anchor-preview').classList.remove('hidden');
    $('cmt-input').focus();
  }

  function capturePreviewSelection() {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed) return;
    const text = sel.toString().trim();
    if (!text) return;
    let node = sel.anchorNode;
    if (node && node.nodeType === 3) node = node.parentNode;
    if (!node || !$('draft-preview').contains(node)) return;
    state.anchor = text.slice(0, 280);
    $('anchor-text').textContent = state.anchor;
    $('anchor-preview').classList.remove('hidden');
    $('cmt-input').focus();
  }

  /* ------------------------------------------------ 心跳 / 在线 */

  function startHeartbeat() {
    if (state.heartbeat) clearInterval(state.heartbeat);
    state.heartbeat = setInterval(async () => {
      if (!state.currentId) return;
      try {
        const r = await api('/api/presence', {
          method: 'POST', body: { item_id: state.currentId, field: state.draftField }
        });
        const p = r.presence || [];
        const label = p.length
          ? `<span class="presence-label">${p.map(x => esc(x.member)).join('、')} 也在看</span>` +
            `<div class="presence">${p.map(x => `<div class="avatar" style="background:${x.color}" title="${esc(x.member)} · ${esc(x.field_label || '浏览中')}">${esc(x.member.slice(0, 1))}</div>`).join('')}</div>`
          : '';
        const sub = $('d-sub');
        const old = sub.querySelector('.presence, .presence-label');
        if (old) {
          sub.querySelectorAll('.presence, .presence-label').forEach(e => e.remove());
        }
        if (label) sub.insertAdjacentHTML('beforeend', label);
      } catch (_) { /* 静默 */ }
    }, 20000);
  }

  /* ------------------------------------------------ 状态流转 */

  async function changeStatus(newStatus) {
    if (!state.item) return;
    let note = '';
    if (newStatus === '修改中') {
      note = prompt('请写一句驳回理由，方便改稿的人知道要改哪里：') || '';
      if (note === null) return;
    }
    try {
      const r = await api('/api/items/' + state.item.id + '/status', {
        method: 'POST', body: { status: newStatus, note }
      });
      state.item.status = r.status;
      state.item.logs = r.logs;
      $('d-status').className = 'st st-' + newStatus;
      renderMeta();
      loadList();
      toast('状态已改为「' + newStatus + '」', 'ok');
    } catch (e) { toast(e.message, 'err'); }
  }

  /* ------------------------------------------------ 工具 */

  function autoGrow(el) {
    el.style.height = 'auto';
    el.style.height = Math.max(el.scrollHeight, 400) + 'px';
  }

  function renderTabs() {
    document.querySelectorAll('.tab').forEach(t => {
      t.classList.toggle('on', t.dataset.tab === state.tab);
    });
    $('tab-work').classList.toggle('hidden', state.tab !== 'work');
    $('tab-meta').classList.toggle('hidden', state.tab !== 'meta');
  }

  /* ------------------------------------------------ 新建 */

  async function createItem() {
    const title = $('n-title').value.trim();
    if (!title) { toast('标题不能为空', 'err'); return; }
    try {
      const r = await api('/api/items', {
        method: 'POST',
        body: {
          title,
          source_url: $('n-url').value.trim(),
          platform: $('n-platform').value,
          media_type: $('n-type').value,
          category: $('n-category').value,
          raw_text: $('n-raw').value,
          status: '待改写'
        }
      });
      $('new-modal').classList.add('hidden');
      ['n-title', 'n-url', 'n-raw'].forEach(id => $(id).value = '');
      await loadList();
      await loadItem(r.id);
      toast('素材已创建', 'ok');
    } catch (e) { toast(e.message, 'err'); }
  }

  /* ------------------------------------------------ 事件绑定 */

  function bind() {
    $('me').onclick = openNameModal;
    $('btn-name-ok').onclick = saveName;
    $('name-input').addEventListener('keydown', e => { if (e.key === 'Enter') saveName(); });

    let searchTimer;
    $('search').addEventListener('input', e => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { state.query = e.target.value.trim(); loadList(); }, 260);
    });

    $('btn-refresh').onclick = () => {
      if (state.view === 'subs') { loadSubs(); if (state.subId) loadSub(state.subId); return; }
      loadList(); if (state.currentId) loadItem(state.currentId);
    };

    // 视图切换
    document.querySelectorAll('#view-switch .seg-btn').forEach(b => {
      b.onclick = () => switchView(b.dataset.view);
    });

    // 投稿
    $('sub-url').addEventListener('keydown', e => {
      if (e.key === 'Enter') { e.preventDefault(); submitUrl(); }
    });
    $('btn-sd-refetch').onclick = async () => {
      if (!state.sub) return;
      try {
        await api('/api/submissions/' + state.sub.id + '/fetch', { method: 'POST' });
        toast('正在重新抓取…');
        setTimeout(() => loadSub(state.subId), 1500);
        loadSubs();
      } catch (e) { toast(e.message, 'err'); }
    };
    $('btn-sd-promote').onclick = async () => {
      if (!state.sub) return;
      try {
        const r = await api('/api/submissions/' + state.sub.id + '/promote', { method: 'POST' });
        toast(r.existed ? '这条已经在素材库里了' : '已转入素材库，去写稿吧', 'ok');
        switchView('items');
        await loadList();
        loadItem(r.id);
      } catch (e) { toast(e.message, 'err'); }
    };
    $('btn-sd-del').onclick = async () => {
      if (!state.sub) return;
      if (!confirm('从投稿箱删掉这条？')) return;
      try {
        await api('/api/submissions/' + state.sub.id, { method: 'DELETE' });
        state.sub = null; state.subId = null;
        $('sub-detail').classList.add('hidden');
        $('empty-state').classList.remove('hidden');
        loadSubs();
      } catch (e) { toast(e.message, 'err'); }
    };

    $('btn-new').onclick = () => {
      $('new-modal').classList.remove('hidden');
      setTimeout(() => $('n-title').focus(), 50);
    };
    $('btn-new-cancel').onclick = () => $('new-modal').classList.add('hidden');
    $('btn-new-ok').onclick = createItem;

    $('d-title').addEventListener('blur', saveTitle);
    $('d-title').addEventListener('keydown', e => {
      if (e.key === 'Enter') { e.preventDefault(); $('d-title').blur(); }
    });

    $('d-status').onchange = (e) => changeStatus(e.target.value);

    document.querySelectorAll('.tab').forEach(t => {
      t.onclick = () => { state.tab = t.dataset.tab; renderTabs(); };
    });

    const ed = $('draft-editor');
    ed.addEventListener('input', () => {
      markDirty(); autoGrow(ed); updateWordCount();
      if (state.draftMode === 'preview') $('draft-preview').innerHTML = mdToHtml(ed.value);
    });
    ed.addEventListener('mouseup', captureSelection);
    ed.addEventListener('keyup', (e) => {
      if (e.shiftKey && e.key.startsWith('Arrow')) captureSelection();
      if (e.ctrlKey && e.key === 'Enter') sendComment();
    });

    document.querySelectorAll('#draft-mode .seg-btn').forEach(b => {
      b.onclick = () => setDraftMode(b.dataset.mode);
    });
    $('draft-preview').addEventListener('mouseup', capturePreviewSelection);

    $('draft-switch').onchange = async (e) => {
      await flushSave();
      state.draftField = e.target.value;
        ed.value = state.item[state.draftField] || '';
      $('draft-preview').innerHTML = mdToHtml(ed.value);
      autoGrow(ed);
      updateWordCount();
      state.dirty = false;
      setSaveState('idle');
    };

    $('btn-cmt-send').onclick = sendComment;
    $('anchor-clear').onclick = clearAnchor;

    $('btn-export').onclick = () => {
      if (!state.currentId) return;
      window.open('/api/items/' + state.currentId + '/export', '_blank');
    };

    $('btn-delete').onclick = async () => {
      if (!state.item) return;
      if (!confirm(`确定删除「${state.item.title}」？\n\n批注和记录会一起删掉，不可恢复。`)) return;
      try {
        await api('/api/items/' + state.item.id, { method: 'DELETE' });
        state.currentId = null;
        state.item = null;
        $('detail-body').classList.add('hidden');
        $('empty-state').classList.remove('hidden');
        await loadList();
        if (state.items.length) loadItem(state.items[0].id);
        toast('已删除', 'ok');
      } catch (e) { toast('删除失败：' + e.message, 'err'); }
    };
    $('btn-show-resolved').onclick = () => {
      state.showResolved = !state.showResolved;
      renderComments();
    };

    $('btn-copy-raw').onclick = async () => {
      try {
        await navigator.clipboard.writeText(state.item.raw_text || '');
        toast('原文已复制', 'ok');
      } catch (_) { toast('复制失败，请手动选中', 'err'); }
    };

    window.addEventListener('beforeunload', (e) => {
      if (state.dirty) { flushSave(); e.preventDefault(); e.returnValue = ''; }
    });

    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 's') { e.preventDefault(); flushSave(); }
      if (e.key === 'Escape') {
        $('name-modal').classList.add('hidden');
        $('new-modal').classList.add('hidden');
      }
    });
  }

  /* ------------------------------------------------ 启动 */

  async function boot() {
    bind();
    applyMember();
    if (!state.member) openNameModal();
    await loadList();
    // 有素材就自动打开第一条
    if (state.items.length) loadItem(state.items[0].id);
  }

  boot();
})();
