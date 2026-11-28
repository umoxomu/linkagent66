/* 领卓内容中心 */
const $ = (s, r=document) => r.querySelector(s);
const $$ = (s, r=document) => [...r.querySelectorAll(s)];

const state = {
  view: 'bench',
  benchMode: 'reports',
  summary: null,
  platforms: {bilibili:'B站',xiaohongshu:'小红书',douyin:'抖音',wechat:'公众号',zhihu:'知乎',facebook:'Facebook'},
  reports: [],
  report: null,
  accounts: [],
  account: null,
  accountPosts: [],
  links: [],
  link: null,
  rating: 0,
  auto: null,
  autoTimer: null,
};

let member = localStorage.getItem('hub_member') || '';

function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function nl2br(s){return esc(s).replace(/\n/g,'<br>');}
function fmtTime(s){return (s||'').replace('T',' ').replace(/\.\d+$/,'') || '—';}
function fmtNum(n){n=Number(n)||0;return n>=10000?(n/10000).toFixed(1)+'万':String(n);}
function fmtBytes(n){n=Number(n)||0;if(n>=1073741824)return (n/1073741824).toFixed(1)+'GB';
  if(n>=1048576)return (n/1048576).toFixed(0)+'MB';return Math.round(n/1024)+'KB';}
function mediaUrl(p){if(!p)return '';if(/^(https?:)?\/\//.test(p))return p;if(p.startsWith('/media/'))return p;if(p.startsWith('media/'))return '/'+p;return '/media/'+p;}
function platformName(k){return state.platforms[k]||k||'—';}
function statusBadge(s){
  const map={'已改写':'green','已抓取':'green','已发布':'blue','待改写':'orange','待抓取':'orange','抓取中':'orange','抓取失败':'red','失败':'red'};
  return `<span class="badge ${map[s]||''}">${esc(s||'—')}</span>`;
}

async function api(path, opts={}){
  const headers = Object.assign({'X-Member': encodeURIComponent(member)}, opts.headers||{});
  if(opts.body) headers['Content-Type']='application/json';
  const res = await fetch(path, Object.assign({}, opts, {headers}));
  let data = null;
  try{ data = await res.json(); }catch(e){}
  if(!res.ok || (data && data.ok===false)) throw new Error((data&&data.error)||`HTTP ${res.status}`);
  return data;
}

async function ensureMember(){
  if(!member){
    // 首次进站不弹窗打断加载，先给个默认名，点右上角可改
    member = '同事' + String(Math.floor(Math.random()*90)+10);
    localStorage.setItem('hub_member', member);
  }
  updateMe();
  try{ await api('/api/members',{method:'POST',body:JSON.stringify({name:member})}); }catch(e){}
}
function updateMe(){
  $('#me-name').textContent = member || '设置昵称';
  $('#me-avatar').textContent = (member||'?').slice(0,1);
}

/* ---------------------------------------------------------------- 统计条 */
async function loadSummary(){
  try{
    const d = await api('/api/hub/summary');
    state.summary = d; state.platforms = d.platforms || state.platforms;
    const b=d.bench||{}, f=d.feishu||{};
    const last=b.last_scan?`最近扫描 ${fmtTime(b.last_scan.finished_at||b.last_scan.started_at)} · ${b.last_scan.status||''}`:'还没扫描过';
    const acc=b.accounts||0, sc=b.scannable_accounts||acc, un=b.unsupported_accounts||0;
    const unTitle=Object.entries(b.unsupported||{}).map(([k,v])=>platformName(k)+' '+v+' 个').join('，')||'无';
    $('#stats').innerHTML = `
      <span title="已接入采集：${esc((b.scannable_platforms||[]).map(platformName).join('、')||'—')}；待接入：${esc(unTitle)}">对标账号 <b>${acc}</b>${un?`<span class="muted small"> · 可扫 ${sc} · 待接入 ${un}</span>`:''}</span><span class="dot"></span>
      <span>48h 新内容 <b>${b.new_48h||0}</b></span><span class="dot"></span>
      <span>报告 <b>${b.reports||0}</b></span><span class="dot"></span>
      <span>飞书链接 <b>${f.links||0}</b></span><span class="dot"></span>
      <span>已改写图文 <b>${f.rewrites||0}</b></span><span class="dot"></span>
      <span id="stat-storage" title="点击查看存储分布" style="cursor:pointer">存储 <b>${fmtBytes((d.system||{}).data||0)}</b></span>
      <span class="spacer"></span><span>${esc(last)}</span>`;
    const sel=$('#f-platform');
    if(sel){
      const cur=sel.value;
      sel.innerHTML='<option value="">全部平台</option>'+Object.entries(state.platforms).map(([k,v])=>`<option value="${k}">${esc(v)}</option>`).join('');
      sel.value=cur;
    }
  }catch(e){ $('#stats').innerHTML = `<span>统计加载失败：${esc(e.message)}</span>`; }
}

/* ---------------------------------------------------------------- 导航 */
function bindNav(){
  $('#views').addEventListener('click', e=>{
    const b=e.target.closest('button[data-view]'); if(!b)return;
    switchView(b.dataset.view);
  });
  $('#btn-refresh').addEventListener('click', ()=>{ loadSummary(); state.view==='bench'?loadBenchIndex():loadFeishu(); });
  $('#stats').addEventListener('click', e=>{ if(e.target.closest('#stat-storage')) openSystem(); });
  $('#me').addEventListener('click', async ()=>{
    const v=(prompt('修改昵称', member)||'').trim().slice(0,24);
    if(v){ member=v; localStorage.setItem('hub_member',v); updateMe(); try{await api('/api/members',{method:'POST',body:JSON.stringify({name:member})});}catch(e){} }
  });
  $('#bench-mode').addEventListener('click', e=>{
    const b=e.target.closest('button[data-mode]'); if(!b)return;
    state.benchMode=b.dataset.mode;
    $$('#bench-mode button').forEach(x=>x.classList.toggle('on',x===b));
    $('#bench-filters').classList.toggle('hidden', state.benchMode!=='accounts');
    state.report=null; state.account=null;
    loadBenchIndex();
  });
  $('#f-platform').addEventListener('change', renderAccountIndex);
  $('#f-side').addEventListener('change', renderAccountIndex);
  $('#f-q').addEventListener('input', renderAccountIndex);
  $('#f-link-status').addEventListener('change', loadFeishu);
  $('#f-link-q').addEventListener('input', debounce(loadFeishu,300));
  $('#btn-bench-scan').addEventListener('click', scanBench);
  $('#btn-feishu-scan').addEventListener('click', scanFeishu);
  $('#auto-bar').addEventListener('change', e=>{
    const sel=e.target.closest('select[data-set]');
    if(sel){ updateAutomation({[sel.dataset.set]:+sel.value}); return; }
    const plat=e.target.closest('input[data-plat]');
    if(plat){
      const list=$$('#auto-bar input[data-plat]:checked').map(x=>x.dataset.plat);
      if(!list.length){ plat.checked=true; alert('至少选一个平台'); return; }
      updateAutomation({bench_platforms:list}); return;
    }
    const chk=e.target.closest('input[data-on]');
    if(chk) updateAutomation({[chk.dataset.on]: chk.checked});
  });
  $('#auto-bar').addEventListener('click', e=>{
    if(e.target.closest('button[data-notify-test]')){ testNotify(); return; }
    const lg=e.target.closest('button[data-log]');
    if(lg){ openLog(lg.dataset.log); return; }
    const b=e.target.closest('button[data-run]'); if(!b) return;
    runAutomation(b.dataset.run, b);
  });
  loadAutomation();
  $('#btn-add-link').addEventListener('click', addLink);
  $('#modal-close').addEventListener('click', closeModal);
  $('#modal').addEventListener('click', e=>{ if(e.target.id==='modal') closeModal(); });
  bindCommentEvents();
}

function switchView(v){
  state.view=v;
  $$('#views button').forEach(b=>b.classList.toggle('on', b.dataset.view===v));
  $('#view-bench').classList.toggle('hidden', v!=='bench');
  $('#view-feishu').classList.toggle('hidden', v!=='feishu');
  v==='bench'?loadBenchIndex():loadFeishu();
}

function debounce(fn,ms){let t;return(...a)=>{clearTimeout(t);t=setTimeout(()=>fn(...a),ms);};}

/* ---------------------------------------------------------------- 对标库 */
async function loadBenchIndex(){
  if(state.benchMode==='reports'){
    try{
      const d = await api('/api/hub/bench/reports?limit=90');
      state.reports = d.reports||[];
      renderReportIndex();
      if(state.report && state.reports.some(r=>r.id===state.report.id)) return;
      if(state.reports.length) await selectReport(state.reports[0].id);
      else { state.report=null; renderBenchEmpty('还没有每日报告','点右上角「扫描」抓取 48 小时内新内容，然后让 agent 生成报告。'); }
    }catch(e){ renderBenchEmpty('加载失败', e.message); }
  }else{
    try{
      const d = await api('/api/hub/bench/accounts');
      state.accounts = d.accounts||[];
      renderAccountIndex();
      if(state.account && state.accounts.some(a=>a.id===state.account.id)) return;
      if(state.accounts.length) await selectAccount(state.accounts[0].id);
      else renderBenchEmpty('账号库是空的','先运行账号导入脚本。');
    }catch(e){ renderBenchEmpty('加载失败', e.message); }
  }
}

function renderReportIndex(){
  const box=$('#bench-index');
  if(!state.reports.length){ box.innerHTML='<div class="empty">还没有报告</div>'; return; }
  box.innerHTML = state.reports.map(r=>`
    <div class="li ${state.report&&state.report.id===r.id?'on':''}" data-report="${r.id}">
      <div class="li-title">${esc(r.title||r.report_date)}</div>
      <div class="li-sub">
        <span class="badge blue">${esc(r.report_date||'')}</span>
        <span>${r.post_count||0} 条内容</span>
        ${r.comments?`<span>· ${r.comments} 条反馈</span>`:''}
      </div>
    </div>`).join('');
  $$('#bench-index .li').forEach(el=>el.addEventListener('click',()=>selectReport(+el.dataset.report)));
}

function renderAccountIndex(){
  const box=$('#bench-index');
  if(!state.accounts.length){ box.innerHTML='<div class="empty">账号库为空</div>'; return; }
  const p=$('#f-platform')?.value||'', side=$('#f-side')?.value||'', q=($('#f-q')?.value||'').trim().toLowerCase();
  const list=state.accounts.filter(a=>{
    if(p && a.platform!==p) return false;
    if(side && !(a.side||'').includes(side)) return false;
    if(q && !(`${a.name} ${a.handle} ${a.positioning} ${a.business}`.toLowerCase().includes(q))) return false;
    return true;
  });
  if(!list.length){ box.innerHTML='<div class="empty">没有匹配的账号</div>'; return; }
  box.innerHTML = list.map(a=>`
    <div class="li ${state.account&&state.account.id===a.id?'on':''}" data-account="${a.id}">
      <div class="li-title">${esc(a.name)} <span class="badge">${esc(platformName(a.platform))}</span></div>
      <div class="li-sub">
        <span>${esc(a.side||'C')}端</span>
        ${a.tier?`<span>· ${esc(a.tier)}</span>`:''}
        <span>· ${a.post_count||0} 条</span>
        ${a.new_48h?`<span class="badge orange">48h +${a.new_48h}</span>`:''}
      </div>
    </div>`).join('');
  $$('#bench-index .li').forEach(el=>el.addEventListener('click',()=>selectAccount(+el.dataset.account)));
}

async function selectReport(id){
  try{
    const d=await api(`/api/hub/bench/reports/${id}`);
    state.report=d.report; state.account=null;
    renderReportIndex(); renderBenchMeta(); renderReportOutput();
  }catch(e){ renderBenchEmpty('报告打不开', e.message); }
}

async function selectAccount(id){
  const acct=state.accounts.find(a=>a.id===id);
  if(!acct) return;
  state.account=acct; state.report=null;
  try{
    const d=await api(`/api/hub/bench/posts?account_id=${id}&limit=200`);
    state.accountPosts=d.posts||[];
  }catch(e){ state.accountPosts=[]; }
  renderAccountIndex(); renderBenchMeta(); renderAccountOutput();
}

function renderBenchMeta(){
  const box=$('#bench-meta'), title=$('#bench-meta-title'), count=$('#bench-meta-count');
  if(state.report){
    const posts=state.report.posts||[];
    title.textContent='报告覆盖的内容';
    count.textContent=`${posts.length} 条`;
    if(!posts.length){ box.innerHTML='<div class="empty">这份报告没有关联内容</div>'; return; }
    const groups={};
    posts.forEach(p=>{const k=`${p.platform} · ${p.account_name||'未归属'}`;(groups[k]=groups[k]||[]).push(p);});
    box.innerHTML=Object.entries(groups).map(([k,list])=>`
      <details class="group" open>
        <summary>${esc(k)} <span class="badge">${list.length}</span></summary>
        ${list.map(postCard).join('')}
      </details>`).join('');
    bindPostCards();
  }else if(state.account){
    const a=state.account;
    title.textContent='账号元数据';
    count.textContent=`${state.accountPosts.length} 条内容`;
    box.innerHTML=`
      <div class="mcard">
        <dl class="kv">
          <dt>平台</dt><dd>${esc(platformName(a.platform))}</dd>
          <dt>名称</dt><dd>${esc(a.name)}</dd>
          <dt>端 / 档位</dt><dd>${esc(a.side||'C')}端 · ${esc(a.tier||'—')}</dd>
          <dt>定位</dt><dd>${esc(a.positioning||'—')}</dd>
          <dt>业务</dt><dd>${esc(a.business||'—')}</dd>
          <dt>粉丝/数据</dt><dd>${esc(a.followers||'—')}</dd>
          <dt>内容形式</dt><dd>${esc(a.content_form||'—')}</dd>
          <dt>可借鉴</dt><dd>${esc(a.borrow||'—')}</dd>
          <dt>短板</dt><dd>${esc(a.weakness||'—')}</dd>
          <dt>备注</dt><dd>${esc(a.notes||'—')}</dd>
          <dt>主页</dt><dd>${a.profile_url?`<a href="${esc(a.profile_url)}" target="_blank">${esc(a.profile_url)}</a>`:'—'}</dd>
          <dt>最近扫描</dt><dd>${fmtTime(a.last_scan_at)} ${a.last_error?`<span class="badge red">${esc(a.last_error)}</span>`:''}</dd>
        </dl>
      </div>
      ${state.accountPosts.map(postCard).join('')}`;
    bindPostCards();
  }else{
    title.textContent='元数据'; count.textContent='';
    box.innerHTML='<div class="empty">左侧选择一份报告或账号</div>';
  }
}

function postCard(p){
  return `<div class="mcard" data-post="${p.id}" style="cursor:pointer">
    <div class="mcard-title">${esc(p.title||'（无标题）')}</div>
    <div class="mcard-sub">
      <span class="badge">${esc(platformName(p.platform))}</span>
      <span>${fmtTime(p.published_at)}</span>
      ${p.likes?`<span>赞 ${fmtNum(p.likes)}</span>`:''}
      ${p.comments?`<span>评 ${fmtNum(p.comments)}</span>`:''}
      ${p.media_type?`<span>${esc(p.media_type)}</span>`:''}
      ${p.transcript_status?`<span class="badge ${p.transcript_status==='done'||p.transcript_status==='已完成'?'green':(p.transcript_status==='running'||p.transcript_status==='转写中'?'orange':'red')}">${esc(transcriptLabel(p.transcript_status))}</span>`:''}
    </div>
    ${p.text?`<div class="mcard-excerpt">${esc(p.text)}</div>`:''}
  </div>`;
}

function bindPostCards(){
  $$('#bench-meta .mcard[data-post]').forEach(el=>el.addEventListener('click',()=>openPost(+el.dataset.post)));
}

async function openPost(id){
  try{
    const d=await api(`/api/hub/bench/posts/${id}`);
    const p=d.post;
    const transcript = p.transcript?`<h3 style="margin-top:18px">视频转写</h3><div class="modal-text">${nl2br(p.transcript)}</div>`:'';
    $('#modal-body').innerHTML=`
      <h2>${esc(p.title||'（无标题）')}</h2>
      <div class="modal-meta">
        <span class="badge">${esc(platformName(p.platform))}</span>
        <span>${esc(p.account_name||'')}</span>
        <span>${fmtTime(p.published_at)}</span>
        ${p.likes?`<span>赞 ${fmtNum(p.likes)}</span>`:''}
        ${p.comments?`<span>评 ${fmtNum(p.comments)}</span>`:''}
        ${p.url?`<a href="${esc(p.url)}" target="_blank">原链接</a>`:''}
      </div>
      ${p.cover_path?`<img src="${mediaUrl(p.cover_path)}" style="max-width:100%;border-radius:10px;margin-bottom:12px">`:''}
      <div class="modal-text">${nl2br(p.text||'（没有正文）')}</div>
      ${transcript}`;
    $('#modal').classList.remove('hidden');
  }catch(e){ alert('打开失败：'+e.message); }
}
function closeModal(){ $('#modal').classList.add('hidden'); }

function renderReportOutput(){
  const r=state.report;
  if(!r) return renderBenchEmpty('选择一份报告','');
  $('#bench-output').innerHTML=`
    <div class="doc">
      <div class="doc-head">
        <div>
          <h2>${esc(r.title||r.report_date)}</h2>
          <div class="meta">
            <span>${esc(r.report_date||'')}</span>
            <span>窗口 ${esc((r.range_start||'').slice(0,16))} ~ ${esc((r.range_end||'').slice(0,16))}</span>
            <span>${r.post_count||0} 条内容</span>
          </div>
        </div>
        <div class="doc-actions">
          <a class="btn primary" href="/api/hub/bench/reports/${r.id}/download">下载报告</a>
        </div>
      </div>
      <div class="md">${renderMd(r.body_md)}</div>
      ${commentsHtml('bench','report',r.id,r.comments||[])}
    </div>`;
  bindCommentWidget();
}

function renderAccountOutput(){
  const a=state.account;
  if(!a) return renderBenchEmpty('选择一个账号','');
  const posts=state.accountPosts||[];
  const recent=posts.slice(0,5);
  $('#bench-output').innerHTML=`
    <div class="doc">
      <div class="profile">
        <div class="ph">${esc((a.name||'?').slice(0,1))}</div>
        <div>
          <h2>${esc(a.name)}</h2>
          <div class="sub">${esc(platformName(a.platform))} · ${esc(a.side||'C')}端 · ${esc(a.tier||'未分档')} · ${a.post_count||0} 条已采集</div>
        </div>
      </div>
      <div class="profile-stats">
        <div><b>${a.new_48h||0}</b>48 小时内</div>
        <div><b>${posts.length}</b>已入库内容</div>
        <div><b>${esc(a.followers||'—')}</b>粉丝/数据</div>
      </div>
      <p class="muted small">该账号的定位、可借鉴点与短板在左侧元数据；每日全库报告在「每日报告」里。</p>
      <h3 style="margin-top:20px">最近内容</h3>
      ${recent.length?recent.map(p=>`
        <div class="mcard">
          <div class="mcard-title">${esc(p.title||'（无标题）')}</div>
          <div class="mcard-sub"><span>${fmtTime(p.published_at)}</span>${p.likes?`<span>赞 ${fmtNum(p.likes)}</span>`:''}</div>
          ${p.text?`<div class="mcard-excerpt">${esc(p.text)}</div>`:''}
        </div>`).join(''):'<div class="empty">还没有采集到内容</div>'}
      ${commentsHtml('bench','account',a.id,[])}
    </div>`;
  api(`/api/hub/bench/comments?target_type=account&target_id=${a.id}`).then(d=>{
    const box=$('#bench-output .comments[data-target-id]');
    if(box && d.comments) box.outerHTML=commentsHtml('bench','account',a.id,d.comments);
    bindCommentWidget();
  }).catch(()=>{});
  bindCommentWidget();
}

function renderBenchEmpty(title,text){
  $('#bench-output').innerHTML=`<div class="center empty"><div><h3>${esc(title)}</h3><p>${esc(text||'')}</p></div></div>`;
}

async function scanBench(){
  await runAutomation('bench', $('#btn-bench-scan'));
}

/* ---------------------------------------------------------------- 飞书库 */
async function loadFeishu(){
  try{
    const status=$('#f-link-status')?.value||'', q=$('#f-link-q')?.value||'';
    const d=await api(`/api/hub/feishu/links?status=${encodeURIComponent(status)}&q=${encodeURIComponent(q)}&limit=300`);
    state.links=d.links||[];
    renderFeishuIndex();
    if(state.link && state.links.some(x=>x.id===state.link.id)) return;
    if(state.links.length) await selectLink(state.links[0].id);
    else renderFeishuEmpty();
  }catch(e){ $('#feishu-index').innerHTML=`<div class="empty">加载失败：${esc(e.message)}</div>`; }
}

function renderFeishuIndex(){
  const box=$('#feishu-index');
  if(!state.links.length){ box.innerHTML='<div class="empty">还没有链接</div>'; return; }
  box.innerHTML=state.links.map(l=>`
    <div class="li ${state.link&&state.link.id===l.id?'on':''}" data-link="${l.id}">
      <div class="li-title">${esc(l.title||l.url)}</div>
      <div class="li-sub">
        ${statusBadge(l.status)}
        ${l.site?`<span>${esc(l.site)}</span>`:''}
        <span>${fmtTime(l.sent_at||l.created_at)}</span>
        ${l.comments?`<span class="badge">${l.comments} 反馈</span>`:''}
      </div>
    </div>`).join('');
  $$('#feishu-index .li').forEach(el=>el.addEventListener('click',()=>selectLink(+el.dataset.link)));
}

async function selectLink(id){
  try{
    const d=await api(`/api/hub/feishu/links/${id}`);
    state.link=d.link;
    renderFeishuIndex(); renderFeishuMeta(); renderFeishuOutput();
  }catch(e){ $('#feishu-output').innerHTML=`<div class="center empty"><div><h3>打不开</h3><p>${esc(e.message)}</p></div></div>`; }
}

function renderFeishuMeta(){
  const l=state.link, box=$('#feishu-meta'), count=$('#feishu-meta-count');
  if(!l){ box.innerHTML='<div class="empty">左侧选择一条链接</div>'; count.textContent=''; return; }
  count.textContent = l.cjk_len?`${l.cjk_len} 汉字`:'';
  box.innerHTML=`
    <div class="mcard">
      <dl class="kv">
        <dt>标题</dt><dd>${esc(l.title||'—')}</dd>
        <dt>站点</dt><dd>${esc(l.site||'—')}</dd>
        <dt>作者</dt><dd>${esc(l.author||'—')}</dd>
        <dt>原文日期</dt><dd>${esc(l.published||'—')}</dd>
        <dt>投稿人</dt><dd>${esc(l.sender||'—')}</dd>
        <dt>消息时间</dt><dd>${fmtTime(l.sent_at||l.created_at)}</dd>
        <dt>抓取时间</dt><dd>${fmtTime(l.fetched_at)}</dd>
        <dt>正文</dt><dd>${l.cjk_len?l.cjk_len+' 汉字':'—'} ${l.en_words?'/ '+l.en_words+' 英文词':''}</dd>
        <dt>状态</dt><dd>${statusBadge(l.status)}</dd>
        <dt>原链接</dt><dd><a href="${esc(l.url)}" target="_blank">打开原文</a></dd>
        ${l.error?`<dt>错误</dt><dd class="muted">${esc(l.error)}</dd>`:''}
      </dl>
      <div style="margin-top:10px;display:flex;gap:6px">
        <button class="btn tiny" onclick="refetchLink(${l.id})">重新抓取</button>
      </div>
    </div>
    ${l.raw_text?`<div class="source-box"><div class="small muted" style="margin-bottom:6px">原文正文（本地）</div><div class="source-text">${esc(l.raw_text)}</div></div>`:''}`;
}

function renderFeishuOutput(){
  const l=state.link;
  if(!l){ renderFeishuEmpty(); return; }
  const rw=l.rewrite;
  if(!rw){
    const hint = l.status==='抓取失败' ? '抓取失败，可点左侧「重新抓取」。'
      : l.raw_text ? `正文已抓取，等待改写任务生成小红书图文（自动读取每 ${(state.auto&&state.auto.settings&&state.auto.settings.feishu_interval_hours)||2} 小时一次，也可点上方「立即读取」）。`
      : '还在等待抓取正文。';
    $('#feishu-output').innerHTML=`
      <div class="center empty"><div>
        <h3>${esc(l.title||'这条链接')}</h3>
        <p>${esc(hint)}</p>
        <p>${statusBadge(l.status)}</p>
        ${commentsHtml('feishu','link',l.id,l.comments||[])}
      </div></div>`;
    bindCommentWidget();
    return;
  }
  const imgs=(rw.images||[]).map(x=>typeof x==='string'?{path:x}:x).filter(x=>x&&x.path);
  $('#feishu-output').innerHTML=`
    <div class="doc">
      <div class="doc-head">
        <div>
          <h2>${esc(rw.title||'爆款图文')}</h2>
          <div class="meta">
            <span>${statusBadge(rw.status)}</span>
            <span>更新 ${fmtTime(rw.updated_at)}</span>
            ${rw.style_version?`<span>风格 ${esc(rw.style_version)}</span>`:''}
          </div>
        </div>
        <div class="doc-actions">
          <a class="btn primary" href="/api/hub/feishu/links/${l.id}/download">下载图文包</a>
        </div>
      </div>
      ${rw.tags?`<div style="margin-bottom:12px">${String(rw.tags).split(/[,，\s]+/).filter(Boolean).map(t=>`<span class="badge purple">#${esc(t.replace(/^#/,''))}</span>`).join(' ')}</div>`:''}
      ${imgs.length?`<div class="gallery">${imgs.map((im,i)=>`
        <figure><img src="${mediaUrl(im.thumb||im.path)}" data-full="${mediaUrl(im.path)}" alt="${esc(im.alt||'')}" onclick="window.open(this.dataset.full,'_blank')">
        <figcaption>${esc(im.alt||('第 '+(i+1)+' 张'))}</figcaption></figure>`).join('')}</div>`:''}
      <div class="md">${renderMd(rw.body_md)}</div>
      ${commentsHtml('feishu','link',l.id,l.comments||[])}
    </div>`;
  bindCommentWidget();
}

function renderFeishuEmpty(){
  $('#feishu-meta').innerHTML='<div class="empty">左侧选择一条链接</div>';
  $('#feishu-output').innerHTML='<div class="center empty"><div><h3>飞书链接库</h3><p>同事丢进飞书群的链接会在这里变成小红书图文。</p></div></div>';
}

async function scanFeishu(){
  await runAutomation('feishu', $('#btn-feishu-scan'));
}

async function addLink(){
  const url=(prompt('粘贴文章链接')||'').trim();
  if(!url) return;
  try{
    const d=await api('/api/hub/feishu/links',{method:'POST',body:JSON.stringify({url})});
    alert(d.duplicated?'这条链接已经在库里了':'已收下，正在后台抓取正文。');
    await loadFeishu();
    if(d.id) setTimeout(()=>selectLink(d.id),8000);
  }catch(e){ alert('添加失败：'+e.message); }
}

async function refetchLink(id){
  try{
    await api(`/api/hub/feishu/links/${id}/fetch`,{method:'POST',body:'{}'});
    alert('已开始重新抓取，约 10 秒后刷新。');
    setTimeout(()=>selectLink(id),9000);
  }catch(e){ alert('失败：'+e.message); }
}
window.refetchLink=refetchLink;

/* ---------------------------------------------------------------- 评论 */
function commentsHtml(which,targetType,targetId,list){
  return `<div class="comments" data-which="${which}" data-target-type="${esc(targetType)}" data-target-id="${targetId}">
    <h3>评价与反馈 <span class="muted small">${(list||[]).length} 条</span></h3>
    <div class="comment-form">
      <div class="stars" data-rating="0">${[1,2,3,4,5].map(i=>`<span data-v="${i}">★</span>`).join('')}</div>
      <div class="tags">${['选题','标题','正文','图片','口吻','其他'].map(t=>`<label><input type="checkbox" value="${t}">${t}</label>`).join('')}</div>
      <textarea placeholder="哪里好、哪里要改？写具体一点，agent 每天会读并吸收。"></textarea>
      <div class="row"><button class="btn primary btn-submit">提交反馈</button></div>
    </div>
    <div class="comment-list">${(list||[]).map(c=>commentItem(c)).join('')||'<div class="muted small">还没有反馈</div>'}</div>
  </div>`;
}

function commentItem(c){
  return `<div class="comment-item" data-comment="${c.id}">
    <div class="comment-top">
      <span class="comment-author">${esc(c.author||'匿名')}</span>
      <span>${fmtTime(c.created_at)}</span>
      ${c.rating?`<span style="color:#f59f00">${'★'.repeat(c.rating)}${'☆'.repeat(5-c.rating)}</span>`:''}
      ${c.resolved?'<span class="badge green">已吸收</span>':''}
    </div>
    <div class="comment-body">${esc(c.body)}</div>
    ${c.tags?`<div class="comment-tags">${String(c.tags).split(',').filter(Boolean).map(t=>`<span class="badge">${esc(t)}</span>`).join('')}</div>`:''}
    ${c.resolved?'':`<div class="comment-actions"><button class="link-btn resolve">标记已吸收</button></div>`}
  </div>`;
}

function bindCommentWidget(){
  $$('.comment-form .stars').forEach(st=>{
    if(st.dataset.bound) return; st.dataset.bound='1';
    st.addEventListener('click',e=>{
      const s=e.target.closest('span[data-v]'); if(!s)return;
      const v=+s.dataset.v; st.dataset.rating=v;
      $$('span',st).forEach(x=>x.classList.toggle('on',+x.dataset.v<=v));
    });
  });
}

function bindCommentEvents(){
  document.addEventListener('click', async e=>{
    const submit=e.target.closest('.btn-submit');
    if(submit){
      const box=submit.closest('.comments'); if(!box)return;
      const which=box.dataset.which, type=box.dataset.targetType, id=+box.dataset.targetId;
      const form=submit.closest('.comment-form');
      const body=$('textarea',form).value.trim();
      const rating=+($('.stars',form).dataset.rating||0);
      const tags=$$('input[type=checkbox]:checked',form).map(x=>x.value).join(',');
      if(!body){ alert('写点具体建议再提交'); return; }
      submit.disabled=true;
      try{
        await api(`/api/hub/${which}/comments`,{method:'POST',body:JSON.stringify({target_type:type,target_id:id,body,rating,tags})});
        reloadCurrent();
      }catch(err){ alert('提交失败：'+err.message); submit.disabled=false; }
      return;
    }
    const resolve=e.target.closest('.link-btn.resolve');
    if(resolve){
      const box=resolve.closest('.comments'); const item=resolve.closest('.comment-item');
      const which=box.dataset.which, cid=+item.dataset.comment;
      try{ await api(`/api/hub/${which}/comments/${cid}`,{method:'PATCH',body:JSON.stringify({resolved:1})}); reloadCurrent(); }
      catch(err){ alert('操作失败：'+err.message); }
    }
  });
}

function reloadCurrent(){
  if(state.view==='bench'){
    if(state.report) selectReport(state.report.id);
    else if(state.account) selectAccount(state.account.id);
  }else if(state.link) selectLink(state.link.id);
  loadSummary();
}

/* ---------------------------------------------------------------- 自动化 */
function transcriptLabel(s){
  if(s==='done'||s==='已完成') return '已转写';
  if(s==='running'||s==='转写中') return '转写中';
  return s;
}

function autoRunText(st){
  if(!st) return '';
  if(st.running) return `运行中${st.stage&&st.stages?`（${st.stage}/${st.stages}）`:''}`;
  if(!st.last_finished_at) return '还没跑过';
  const ok=st.last_rc===0;
  return `${ok?'上次完成':'上次异常'} ${fmtTime(st.last_finished_at)}${ok?'':(st.last_error?` · ${st.last_error}`:'')}`;
}

function renderAutomation(){
  const box=$('#auto-bar'); if(!box) return;
  const d=state.auto||{}, s=d.settings||{}, runs=d.runs||{};
  const opt=(list,cur)=>list.map(h=>`<option value="${h}" ${Number(cur)===h?'selected':''}>${h} 小时</option>`).join('');
  const state=(k)=>{
    const st=runs[k]||{};
    const bad=!!(st.last_finished_at&&st.last_rc!==0);
    const cls=st.running?'live':(bad?'err':'');
    const extra=(!st.running&&st.fail_streak>=2)?`（连续失败 ${st.fail_streak} 次）`:'';
    return `<span class="auto-state ${cls}" title="${esc(st.last_error||'')}">${esc(autoRunText(st)+extra)}</span>`;
  };
  const chosen=new Set(s.bench_platforms||['zhihu','facebook']);
  const plats=(d.scan_platforms||['zhihu','facebook','bilibili']).map(p=>
    `<label class="auto-plat" title="${p==='bilibili'?'B站风控较严，可能被拦成空列表':'已接入浏览器采集'}"><input type="checkbox" data-plat="${p}" ${chosen.has(p)?'checked':''}>${esc(platformName(p))}</label>`).join('');
  box.innerHTML=`
    <div class="auto-group"><span class="auto-title">对标扫描</span>${plats}
      <select data-set="bench_interval_hours">${opt([24,48,72], s.bench_interval_hours)}</select>
      <label class="auto-switch"><input type="checkbox" data-on="bench_auto" ${s.bench_auto?'checked':''}>自动</label>
      <button class="btn tiny" data-run="bench">立即扫描</button>
      <button class="btn tiny ghost" data-log="bench">日志</button>${state('bench')}</div>
    <div class="auto-group"><span class="auto-title">飞书读取</span>
      <select data-set="feishu_interval_hours">${opt([1,2,6,12,24], s.feishu_interval_hours)}</select>
      <label class="auto-switch"><input type="checkbox" data-on="feishu_auto" ${s.feishu_auto?'checked':''}>自动</label>
      <button class="btn tiny" data-run="feishu">立即读取</button>
      <button class="btn tiny ghost" data-log="feishu">日志</button>${state('feishu')}</div>
    <div class="auto-group"><label class="auto-switch" title="任务失败时发到素材投稿群"><input type="checkbox" data-on="notify_feishu" ${s.notify_feishu?'checked':''}>失败通知</label>
      <button class="btn tiny ghost" data-notify-test>测试</button></div>
    <div class="auto-group auto-tail">
      <button class="btn tiny" data-run="backup">立即备份</button>
      <button class="btn tiny ghost" data-log="backup">日志</button>${state('backup')}</div>`;
}

async function loadAutomation(){
  try{
    const d=await api('/api/hub/automation');
    state.auto=d; renderAutomation();
    const running=Object.values(d.runs||{}).some(r=>r&&r.running);
    clearTimeout(state.autoTimer);
    if(running) state.autoTimer=setTimeout(loadAutomation, 4000);
  }catch(e){
    const box=$('#auto-bar');
    if(box) box.innerHTML=`<span class="auto-state err">自动化设置加载失败：${esc(e.message)}</span>`;
  }
}

async function updateAutomation(patch){
  try{
    const d=await api('/api/hub/automation',{method:'POST',body:JSON.stringify({settings:patch})});
    state.auto=Object.assign({}, state.auto||{}, {settings:d.settings});
    renderAutomation();
    loadSummary();
  }catch(e){ alert('保存失败：'+e.message); loadAutomation(); }
}

async function testNotify(){
  try{
    const d=await api('/api/hub/notify/test',{method:'POST',body:'{}'});
    alert(d.sent?`已发送到飞书群（身份：${d.detail}）`:`发送失败：${d.detail}`);
  }catch(e){ alert('发送失败：'+e.message); }
}

async function openSystem(){
  try{
    const d=await api('/api/hub/system');
    const row=(k,v)=>`<tr><td>${esc(k)}</td><td style="text-align:right">${fmtBytes(v)}</td></tr>`;
    const dbs=Object.entries(d.dbs||{}).map(([k,v])=>row(k,v)).join('');
    $('#modal-body').innerHTML=`<h2>存储占用</h2>
      <div class="modal-meta"><span class="muted small">数据目录 studio/data</span></div>
      <table style="width:100%;border-collapse:collapse;font-size:13px">
        ${row('数据合计', d.data)}${row('媒体（图文/视频）', d.media)}${row('原始网页', d.raw)}
        ${row('备份', d.backups)}${row('登录态', d.profile)}${row('日志', d.logs)}${dbs}
      </table>
      <p class="muted small">磁盘剩余 ${fmtBytes((d.disk||{}).free||0)} / 共 ${fmtBytes((d.disk||{}).total||0)}</p>`;
    $('#modal').classList.remove('hidden');
  }catch(e){ alert('读取失败：'+e.message); }
}

async function openLog(kind){
  const names={bench:'对标扫描',feishu:'飞书读取',backup:'备份',studio:'服务',server:'服务输出'};
  try{
    const d=await api(`/api/hub/logs?name=${encodeURIComponent(kind)}&lines=200`);
    $('#modal-body').innerHTML=`<h2>${esc(names[kind]||kind)}日志</h2>
      <div class="modal-meta"><span class="muted small">最近 200 行 · 每次打开都读最新文件</span></div>
      <pre class="log">${esc(d.text||'（暂无日志）')}</pre>`;
    $('#modal').classList.remove('hidden');
  }catch(e){ alert('读取日志失败：'+e.message); }
}

async function runAutomation(kind, btn){
  if(btn) btn.disabled=true;
  try{
    const d=await api('/api/hub/automation',{method:'POST',body:JSON.stringify({action:kind})});
    const name={bench:'对标扫描',feishu:'飞书读取',backup:'备份'}[kind]||kind;
    alert(d.already?`${name}已经在跑了，等它结束即可。`:`已开始${name}，完成后这里会显示结果。`);
    loadAutomation();
    if(kind==='feishu') setTimeout(loadFeishu, 10000);
    if(kind==='bench') setTimeout(()=>{loadSummary();loadBenchIndex();}, 15000);
  }catch(e){ alert('启动失败：'+e.message); }
  finally{ if(btn) btn.disabled=false; }
}

/* ---------------------------------------------------------------- Markdown */
function safeUrl(u){ return /^(https?:\/\/[^\/]|\/(?!\/))/i.test(u)?u:''; }
function inline(s){
  s=esc(s);
  s=s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g,(m,alt,u)=>{const x=safeUrl(u);return x?`<img src="${esc(x)}" alt="${esc(alt)}">`:m;});
  s=s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g,(m,t,u)=>{const x=safeUrl(u);return x?`<a href="${esc(x)}" target="_blank">${t}</a>`:m;});
  s=s.replace(/`([^`]+)`/g,'<code>$1</code>');
  s=s.replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');
  s=s.replace(/(^|[^*])\*([^*\n]+)\*/g,'$1<em>$2</em>');
  return s;
}
function splitRow(line){
  let s=line.trim(); if(s.startsWith('|'))s=s.slice(1); if(s.endsWith('|'))s=s.slice(0,-1);
  return s.split('|').map(x=>x.trim());
}
function renderMd(src){
  if(!src) return '<p class="muted">（暂无内容）</p>';
  let text=String(src).replace(/\r\n/g,'\n');
  const codes=[];
  text=text.replace(/```[^\n]*\n([\s\S]*?)```/g,(m,code)=>{codes.push(code.replace(/\n$/,''));return `\n@@CODE${codes.length-1}@@\n`;});
  const lines=text.split('\n'); const out=[]; let i=0;
  const isBlock=(s)=>/^(#{1,6}\s|>\s?|\s*[-*]\s+|\s*\d+\.\s+|---)/.test(s)||/^@@CODE\d+@@$/.test(s.trim());
  while(i<lines.length){
    const line=lines[i]; const t=line.trim();
    if(!t){i++;continue;}
    let m=t.match(/^@@CODE(\d+)@@$/);
    if(m){out.push(`<pre><code>${esc(codes[+m[1]])}</code></pre>`);i++;continue;}
    if(/^---+$/.test(t)){out.push('<hr>');i++;continue;}
    if(m=line.match(/^(#{1,6})\s+(.*)$/)){const l=m[1].length;out.push(`<h${l}>${inline(m[2])}</h${l}>`);i++;continue;}
    if(/^>\s?/.test(line)){
      const buf=[]; while(i<lines.length&&/^>\s?/.test(lines[i])){buf.push(lines[i].replace(/^>\s?/,''));i++;}
      out.push(`<blockquote>${buf.map(inline).join('<br>')}</blockquote>`);continue;
    }
    if(line.includes('|')&&i+1<lines.length&&/^\s*\|?[\s:|-]+\|?\s*$/.test(lines[i+1])&&lines[i+1].includes('-')){
      const head=splitRow(line); const rows=[]; i+=2;
      while(i<lines.length&&lines[i].includes('|')){rows.push(splitRow(lines[i]));i++;}
      out.push(`<table><thead><tr>${head.map(h=>`<th>${inline(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr>${r.map(c=>`<td>${inline(c)}</td>`).join('')}</tr>`).join('')}</tbody></table>`);continue;
    }
    if(/^\s*[-*]\s+/.test(line)){
      const buf=[]; while(i<lines.length&&/^\s*[-*]\s+/.test(lines[i])){buf.push(lines[i].replace(/^\s*[-*]\s+/,''));i++;}
      out.push(`<ul>${buf.map(x=>`<li>${inline(x)}</li>`).join('')}</ul>`);continue;
    }
    if(/^\s*\d+\.\s+/.test(line)){
      const buf=[]; while(i<lines.length&&/^\s*\d+\.\s+/.test(lines[i])){buf.push(lines[i].replace(/^\s*\d+\.\s+/,''));i++;}
      out.push(`<ol>${buf.map(x=>`<li>${inline(x)}</li>`).join('')}</ol>`);continue;
    }
    const buf=[line]; i++;
    while(i<lines.length&&lines[i].trim()&&!isBlock(lines[i])){buf.push(lines[i]);i++;}
    out.push(`<p>${buf.map(inline).join('<br>')}</p>`);
  }
  return out.join('\n');
}

/* ---------------------------------------------------------------- init */
document.addEventListener('DOMContentLoaded', async ()=>{
  bindNav();
  await ensureMember();
  await loadSummary();
  await loadAutomation();
  await loadBenchIndex();
});