'use strict';
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const state = {
  project: localStorage.getItem('zhiliao-project') || 'ai', epoch: 0, navigation: 0, view: 'library', creationMode: 'selected', kind: '', category: '', offset: 0,
  selectedOffset: 0, selectedKeys: [], creationKeys: null, stats: null, results: null, questionKeys: [], exportText: '', explorationChoice: null, explorationRendered: null,
  referenceRecord: null, referenceOffset: 0, referenceGeneration: 0, activeRecord: null, searchGeneration: 0, askGeneration: 0, selectedGeneration: 0,
  adminCategory: 'resource', adminOffset: 0, adminGeneration: 0, jobs: new Map(), jobsGeneration: 0, askJob: null, openJob: null, pollTimer: null
};
if (!['ai', 'parenting'].includes(state.project)) state.project = 'ai';
const names = {library: '素材库', ask: '问资料', studio: '创作', selected: '创作', creation: '创作', connect: '采集与接入'};
const jobKinds = {materials:'按题找材料', ask: '问答记录', dissect: '参考作品分析', topics: '选题', draft: '口播稿', capture: '采集记录'};
const jobStatuses = {queued: '排队中', running: '处理中', completed: '已完成', failed: '失败', blocked: '需要处理', cancelled: '已取消'};
const active = job => ['queued', 'running'].includes(job.status);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
const safeURL = v => {try {const u = new URL(v); return ['https:', 'http:'].includes(u.protocol) ? esc(u.href) : '';} catch {return '';}};
const num = v => {if (v === null || v === undefined || v === '' || v === '未获取') return '未获取'; const n = Number(v); return Number.isFinite(n) && n >= 10000 ? (n / 10000).toFixed(1).replace(/\.0$/, '') + '万' : esc(v);};
const snapshot = () => ({project: state.project, epoch: state.epoch});
const current = s => s.project === state.project && s.epoch === state.epoch;
let toastTimer;
function toast(message) {$('#toast').textContent = message; $('#toast').classList.add('visible'); clearTimeout(toastTimer); toastTimer = setTimeout(() => $('#toast').classList.remove('visible'), 4000);}
function error(exc) {if (exc.epoch !== undefined && (exc.epoch !== state.epoch || exc.project !== state.project)) return; toast(exc.message || String(exc));}
async function api(path, data, project = state.project) {
  const epoch = state.epoch;
  try {const response = await fetch(path, data !== undefined ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({...data, project})} : undefined);
    const result = await response.json();
    if (!response.ok) {const exc = new Error(typeof result.error === 'string' ? result.error : result.error?.message || '操作失败'); exc.status = response.status; throw exc;}
    return result;
  } catch (exc) {exc.epoch = epoch; exc.project = project; throw exc;}
}
async function clipboard(text) {
  try {await navigator.clipboard.writeText(text); toast('已复制');}
  catch {state.exportText = text; $('#export-text').value = text; if (!$('#export-dialog').open) $('#export-dialog').showModal(); $('#export-text').focus(); $('#export-text').select(); toast('浏览器未允许复制，请选中文本手动复制');}
}
function download(text, label = '创作材料') {const url = URL.createObjectURL(new Blob([text], {type: 'text/markdown;charset=utf-8'})); const a = document.createElement('a'); a.href = url; a.download = `知料-${label}-${state.project}-${new Date().toISOString().slice(0,10)}.md`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);}
function empty(text, desc = '') {return `<div class="empty"><span>⌕</span><h3>${esc(text)}</h3><p>${esc(desc)}</p></div>`;}
function accountName() {return $('#project').selectedOptions[0]?.textContent || '我的账号';}
function categoryItems() {
  const labels = {peer:'对标账号', idea:'我的点子', published:accountName(), resource:'创作资料', system:'资料目录', archive:'历史资料'};
  const received = Array.isArray(state.stats?.categories) ? state.stats.categories : [];
  return Object.entries(labels).map(([id,label]) => ({id,label,...received.find(item => item.id === id),count:received.find(item => item.id === id)?.count ?? 0}));
}
function renderCategories() {
  const categories = categoryItems();
  const button = item => `<button class="tab ${state.category === item.id ? 'active' : ''}" data-category="${esc(item.id)}">${esc(item.label)} <span>${Number(item.count).toLocaleString()}</span></button>`;
  $('#category-tabs').innerHTML = button({id:'',label:'全部素材',count:materialTotal()}) + categories.filter(c => ['peer','idea','published'].includes(c.id)).map(button).join('');
  const descriptions = {peer:'对标账号的原作和采集内容，按原作者保留出处。',idea:'你在备忘录、浮墨、得到笔记等地方留下的临时灵感，一条点子一张卡。',published:`${accountName()} 已发布作品的文稿、作品记录和可核对的数据。`,resource:'写内容时可以查的方法、过程记录、数据和复盘决定。',system:'知识库入口、索引和维护说明，按需查看，不混入日常素材。',archive:'历史版本和归档资料，保留原有状态，不作为当前结论。'};
  $('#category-description').textContent = descriptions[state.category] || '从对标账号、自己的点子和已发布作品里找素材。';
  $('#creator').classList.toggle('hidden', state.category !== 'peer');
}
function materialTotal() {return state.stats?.material_total ?? categoryItems().filter(c => ['peer','idea','published'].includes(c.id)).reduce((n,c) => n + c.count, 0);}
async function loadStats() {
  const s = snapshot(), stats = await api(`/api/stats?project=${s.project}`);
  if (!current(s)) return;
  state.stats = stats;
  $('#nav-count').textContent = materialTotal().toLocaleString(); $('#star-count').textContent = stats.selected;
  const categories = categoryItems(), count = id => categories.find(c => c.id === id)?.count || 0;
  const items = [['▤', materialTotal(), '条日常创作素材'], ['✧', count('idea'), '条我的点子'], ['▣', count('published'), '篇已发布作品'], ['☆', stats.selected, '条星标收藏']];
  $('#stats').innerHTML = items.map(([icon, n, label]) => `<div class="stat"><span class="stat-icon">${icon}</span><div><strong>${n.toLocaleString()}</strong><small>${label}</small></div></div>`).join('');
  const creator = $('#creator').value;
  $('#creator').innerHTML = '<option value="">全部对标账号</option>' + stats.creators.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('');
  if (stats.creators.includes(creator)) $('#creator').value = creator;
  renderCategories(); updateCreationSelection();
}
function updateCreationSelection() {
  const count = state.stats?.selected || 0;
  if ($('#creation-kind').value === 'dissect' && !$('#creation-selected').checked) {
    $('#creation-selection-count').textContent = state.referenceRecord ? '本次只分析上面选中的这篇原作。' : '点「查找原作」选择一篇，也可以勾选星标收藏进行分析。';
    return;
  }
  $('#creation-selection-count').textContent = !$('#creation-selected').checked
    ? `当前账号收藏了 ${count} 条。本次会按主题检索知识库。`
    : state.creationKeys ? `本次使用你从选材页带来的 ${state.creationKeys.length} 条材料。` : `本次最多使用当前账号的前 ${Math.min(count,24)} 条收藏。`;
}
function updateCreationHelp() {
  const kind = $('#creation-kind').value;
  const descriptions = {topics:'根据你的点子和参考作品提出新角度。想找博主原题，可以直接在素材库按对标账号查。',draft:'把你确实做过的事写成一篇能直接念的待确认口播稿；没有的经历不会替你编。',dissect:'看选中作品怎样开头、按什么顺序讲、在哪里结束，并说明哪些做法可以借用。不会把别人的故事改成你的故事。'};
  $('#creation-help').textContent = descriptions[kind];
  $('#reference-selection').hidden = kind !== 'dissect';
  renderReference();
  updateCreationSelection();
  $('#creation-submit').textContent = {topics:'生成选题方向',draft:'生成口播稿',dissect:'分析参考作品'}[kind];
  $('#creation-brief-label').textContent = kind === 'dissect' ? '这次主要想研究什么（可选）' : '主题和具体要求';
  $('#creation-brief').required = kind !== 'dissect';
  $('#creation-brief').placeholder = kind === 'dissect' ? '例如：它为什么这样开头？中间怎样让人继续听？哪些地方适合我借鉴？' : kind === 'draft' ? '例如：把我这次搭工作台的真实过程，写成一篇自然的口播。' : '例如：围绕一个人用 AI 做内容，找出适合我实测的选题。';
}
function renderReference() {
  const r = state.referenceRecord;
  $('#reference-chosen').innerHTML = r
    ? `<strong>${esc(r.title)}</strong><p class="fine">${esc(r.creator)} · ${esc(r.body_status || '')}</p><div class="action-group"><button class="plain" type="button" data-read="${esc(r.key)}">查看原文</button><button class="plain" id="reference-clear" type="button">移除选择</button></div>`
    : '<p class="fine">尚未选择原作。</p>';
  $('#reference-open').textContent = r ? '换一篇原作' : '查找原作';
}
async function openReference() {
  state.referenceOffset = 0;
  if (!$('#reference-picker').open) $('#reference-picker').showModal();
  $('#reference-query').focus();
  await searchReference();
}
async function searchReference() {
  const s = snapshot(), request = ++state.referenceGeneration;
  $('#reference-results').textContent = '正在查找…'; $('#reference-pages').replaceChildren();
  try {
    const result = await api('/api/search?' + new URLSearchParams({project:s.project, scope:'materials', category:$('#reference-category').value, q:$('#reference-query').value.trim(), body:'available', offset:state.referenceOffset, limit:10}));
    if (!current(s) || request !== state.referenceGeneration || !$('#reference-picker').open) return;
    $('#reference-results').innerHTML = result.items.map(r => `<article class="reference-result"><strong>${esc(r.title)}</strong><p class="fine">${esc(r.creator)} · ${esc(r.body_status || '')}</p><p>${esc(r.excerpt || '')}</p><div class="action-group"><button class="plain" type="button" data-read="${esc(r.key)}">查看原文</button><button class="secondary" type="button" data-reference-pick="${esc(r.key)}">选择这篇</button></div></article>`).join('') || '<p class="fine">没有找到有正文的原作，试试其他关键词或来源。</p>';
    if (result.total > 10) $('#reference-pages').innerHTML = `<button class="secondary" data-reference-step="-10" ${state.referenceOffset ? '' : 'disabled'}>上一页</button><span>${Math.floor(state.referenceOffset/10)+1} / ${Math.ceil(result.total/10)}</span><button class="secondary" data-reference-step="10" ${state.referenceOffset+10 >= result.total ? 'disabled' : ''}>下一页</button>`;
  } catch (exc) {if (current(s) && request === state.referenceGeneration && $('#reference-picker').open) $('#reference-results').textContent = exc.message;}
}
function card(record) {
  const category = record.category || (record.kind === 'video' ? 'peer' : 'resource');
  const label = record.category_label || categoryItems().find(c => c.id === category)?.label || '创作资料';
  const displayCreator = category === 'idea' ? (record.origin || '我的点子') : category === 'published' ? accountName() : record.creator;
  const status = record.body_status || (record.has_transcript ? '本地逐字稿' : '笔记原文');
  const metrics = record.metrics || {}, hasMetrics = Object.values(metrics).some(v => v !== null && v !== undefined && v !== '' && v !== '未获取');
  return `<article class="card" data-key="${esc(record.key)}"><div class="card-meta"><span class="creator-avatar">${esc(String(displayCreator || label).slice(0,1))}</span><span class="creator-name">${esc(displayCreator || label)}</span><button class="save ${record.selected ? 'saved' : ''}" data-save="${esc(record.key)}" aria-label="${record.selected ? '取消星标收藏' : '星标收藏'}" aria-pressed="${record.selected}">${record.selected ? '★' : '☆'}</button></div><button class="card-title" data-read="${esc(record.key)}">${esc(record.title)}</button><p class="card-excerpt">${esc(record.excerpt || '')}</p>${record.ai_tags?.length ? `<div class="ai-tags">${record.ai_tags.slice(0,3).map(t => `<span>${esc(t)}</span>`).join('')}</div>` : ''}<div class="card-bottom"><span class="badge category-${esc(category)}">${esc(['peer','idea','published'].includes(category) || String(record.section || '').includes('/') ? label : record.section || label)}</span><span class="card-date">${esc(record.published_at && record.published_at !== '未获取' ? record.published_at.slice(0,10) : '')}</span></div><p class="card-evidence">${esc(status)}</p>${hasMetrics ? `<div class="metrics">点赞 ${num(metrics.likes)} · 评论 ${num(metrics.comments)} · 历史快照</div>` : ''}</article>`;
}
function filters() {return new URLSearchParams({project: state.project, scope:'materials', q: $('#search').value.trim(), category:state.category, creator: state.category === 'peer' ? $('#creator').value : '', body: $('#body-filter').value, format: state.kind, sort: $('#sort').value, offset: state.offset, limit: 24});}
async function setCategory(category) {state.category = ['peer','idea','published'].includes(category) ? category : ''; state.offset = 0; state.kind = ''; $('#creator').value = ''; $('#kind-filter').value = ''; $('#body-filter').value = ''; if (category !== 'peer' && $('#sort').value === 'likes') $('#sort').value = 'relevance'; renderCategories(); await go('library');}
async function loadLibrary() {
  const s = snapshot(), generation = ++state.searchGeneration;
  $('#results-label').textContent = '正在检索…';
  let result;
  try {result = await api('/api/search?' + filters());}
  catch (exc) {
    if (!current(s) || generation !== state.searchGeneration) return;
    $('#cards').innerHTML = empty('素材加载失败', exc.message);
    $('#results-label').textContent = '未能读取本次结果';
    $('#pagination').innerHTML = '';
    return;
  }
  if (!current(s) || generation !== state.searchGeneration) return;
  state.results = result;
  $('#results-label').textContent = `${$('#search').value.trim() ? '找到 ' : '全部 '}${result.total.toLocaleString()} 条材料`;
  $('#cards').innerHTML = result.items.map(card).join('') || empty('暂时没有匹配材料', '试试更短的关键词，或在采集与接入中添加来源。');
  const pages = Math.ceil(result.total / 24);
  $('#pagination').innerHTML = pages > 1 ? `<button class="secondary" id="previous" ${state.offset === 0 ? 'disabled' : ''}>上一页</button><span>${Math.floor(state.offset/24)+1} / ${pages}</span><button class="secondary" id="next" ${state.offset + 24 >= result.total ? 'disabled' : ''}>下一页</button>` : '';
}
async function loadSelected() {
  const s = snapshot(), generation = ++state.selectedGeneration;
  state.selectedKeys = [];
  for (const id of ['export-selected','batch-analyze','selected-to-studio']) $('#'+id).disabled = true;
  $('#selected-pagination').innerHTML = '';
  $('#selected-cards').innerHTML = empty('正在读取选材…');
  let result;
  try {result = await api(`/api/search?project=${s.project}&selected=true&limit=24&offset=${state.selectedOffset}`);}
  catch (exc) {
    if (current(s) && generation === state.selectedGeneration) $('#selected-cards').innerHTML = empty('选材加载失败', exc.message);
    return;
  }
  if (!current(s) || generation !== state.selectedGeneration) return;
  if (!result.items.length && result.total && state.selectedOffset) {state.selectedOffset = 0; return loadSelected();}
  state.selectedKeys = result.items.map(r => r.key);
  $('#selected-cards').innerHTML = result.items.map(card).join('') || empty('先留住一条想用的材料', '点素材卡上的星标，原作和你的笔记就会保存在这里。');
  $('#export-selected').disabled = !result.total;
  $('#export-selected').textContent = `导出${result.total > 24 ? '本页' : ''}创作材料（${result.items.length} 条）`;
  $('#selected-page-label').textContent = result.total > 24 ? `共 ${result.total} 条选材，本页 ${result.items.length} 条；按页分批导出完整原文。` : '';
  $('#batch-analyze').disabled = !result.items.length;
  $('#selected-to-studio').disabled = !result.items.length;
  const pages = Math.ceil(result.total/24);
  $('#selected-pagination').innerHTML = pages > 1 ? `<button class="secondary" data-selected-page="previous" ${!state.selectedOffset ? 'disabled' : ''}>上一页</button><span>${Math.floor(state.selectedOffset/24)+1} / ${pages}</span><button class="secondary" data-selected-page="next" ${state.selectedOffset+24 >= result.total ? 'disabled' : ''}>下一页</button>` : '';
}
async function go(view) {
  if (view === 'creation') view = state.creationMode;
  if (!names[view]) return;
  state.navigation++;
  if (state.view === 'selected' && view !== 'selected') topicBoard.leave();
  const inCreation = ['studio','selected'].includes(view);
  if (inCreation) state.creationMode = view;
  if (inCreation || ['#studio','#selected','#creation'].includes(location.hash)) history.replaceState(null, '', location.pathname + location.search + (inCreation ? '#' + view : ''));
  $('#creation-modes').hidden = !inCreation;
  $$('#creation-modes [data-view]').forEach(button => button.classList.toggle('active', button.dataset.view === view));
  state.view = view;
  $$('.view').forEach(el => el.classList.toggle('hidden', el.id !== 'view-' + view));
  $$('.nav').forEach(el => el.classList.toggle('active', el.dataset.view === view || el.dataset.view === 'creation' && inCreation));
  $('#breadcrumb').textContent = '工作区 / ' + names[view] + (inCreation ? ' / ' + (view === 'studio' ? '先找方向' : '按题推进') : '');
  if (view === 'library') await loadLibrary();
  if (view === 'selected') {await topicBoard.open(); if ($('#legacy-selections').open) await loadSelected();}
  if (view === 'connect') await loadConnections();
  if (['studio', 'connect', 'ask'].includes(view)) await loadJobs();
}
async function toggleSave(key) {
  const s = snapshot(), r = await api(`/api/record?project=${s.project}&key=${encodeURIComponent(key)}`);
  if (!current(s)) return;
  await api('/api/annotation', {key, selected: !r.selected}, s.project);
  if (!current(s)) return;
  await loadStats();
  if (state.view === 'library') await loadLibrary();
  if (state.view === 'selected') await loadSelected();
  if (state.view === 'connect' && $('#materials-admin').open) await loadAdmin();
  $$('#ask-results [data-save]').filter(b => b.dataset.save === key).forEach(b => b.textContent = r.selected ? '☆ 星标收藏' : '★ 已收藏');
  if (current(s) && state.activeRecord?.key === key && $('#reader').open) {
    state.activeRecord.selected = !r.selected;
    $('#reader-body [data-save]').textContent = r.selected ? '☆ 星标收藏' : '★ 已收藏';
  }
  if (current(s)) toast(r.selected ? '已取消星标收藏' : '已存入「我的选材」的星标收藏');
}
function sourceEntrances(record) {
  const links = Array.isArray(record.source_links) ? record.source_links : [];
  if (!links.length) return '<p class="fine">这条材料尚未留存平台入口，可以核对下方已保存的原文。</p>';
  return '<h3>平台与笔记入口</h3>' + links.map(link => {
    const url = safeURL(link.url);
    if (!url) return '';
    const reported = link.reported_unavailable;
    const accessIssue = ['not_found', 'redirected'].includes(link.check_result);
    const message = reported ? '你已反馈这个链接无法打开，可先核对下方原文或使用其他已留存入口。' : link.check_detail || link.notice || '';
    const label = accessIssue ? '查看留存链接（访问异常）' : link.label || '打开来源';
    return `<div class="source-item"><div class="action-group"><a class="button secondary" href="${url}" target="_blank" rel="noopener noreferrer">${esc(label)}</a><button class="plain" type="button" data-source-report="${esc(record.key)}" data-source-url="${url}" data-source-unavailable="${reported ? 'false' : 'true'}">${reported ? '撤销打不开标记' : '链接打不开？标记'}</button></div><p class="fine">${esc(message)}</p></div>`;
  }).join('');
}
async function showReader(key, open = true) {
  const s = snapshot(), r = await api(`/api/record?project=${s.project}&key=${encodeURIComponent(key)}`);
  if (!current(s)) return;
  state.activeRecord = r;
  $('#reader-label').textContent = r.category_label || (r.kind === 'note' ? '材料原文' : '视频文字材料');
  $('#reader-body').innerHTML = `<h2>${esc(r.title)}</h2><p class="meta">${esc(r.creator)} · ${esc(r.published_at)}<br>证据状态：${esc(r.body_status)}<br>采集 / 更新：${esc(r.captured_at || '未记录')}<br>${esc(r.provenance)}</p><div class="reader-actions"><button class="secondary" data-dissect="${esc(r.key)}">✦ 分析这篇作品</button>${['peer','idea','published'].includes(r.category) ? `<button class="primary" data-topic-assign="${esc(r.key)}">放入选题</button>` : ''}<button class="secondary" data-save="${esc(r.key)}">${r.selected ? '★ 已收藏' : '☆ 星标收藏'}</button><button class="secondary" id="reader-export">导出原文</button></div>${sourceEntrances(r)}<h3>${r.has_transcript || r.text_kind === 'transcript' && !!r.body ? '本地逐字稿' : r.text_kind === 'observation' ? '采集文字（非逐字稿）' : '材料原文'}</h3><div class="reader-text">${esc(r.body || r.caption)}</div>${r.has_transcript || r.text_kind === 'transcript' && !!r.body ? `<p class="fine">本地转写可能有错字。引用关键表述前，请对照原视频核验。</p><p class="meta">互动快照：点赞 ${num(r.metrics.likes)} · 评论 ${num(r.metrics.comments)} · 收藏 ${num(r.metrics.favorites)} · 转发 ${num(r.metrics.shares)}</p>` : ''}${r.top_comments.length ? '<h3>采集时可见高赞评论</h3>' + r.top_comments.map(c => `<div class="reader-comment"><strong>${esc(c.nickname)}</strong> · 赞 ${num(c.likes)}<br>${esc(c.comment)}<br><span class="fine">${esc(c.meta)}</span></div>`).join('') : ''}<h3>我的选材笔记</h3><label class="fine" for="reader-note">写你看到的做法、可借用的地方或自己的经历，不改动原文。</label><textarea class="note-editor" id="reader-note" rows="3" placeholder="这条材料对我的下一条内容有什么用？">${esc(r.note)}</textarea><button class="secondary" id="save-note">保存笔记</button><details><summary class="fine">查看本地出处</summary><p class="meta">${esc(r.source_path)}${r.transcript_source_path ? '<br>逐字稿：' + esc(r.transcript_source_path) + '<br>' + esc(r.transcript_captured_at || '') : ''}</p></details>`;
  if (open && !$('#reader').open) $('#reader').showModal();
}
async function searchEvidence() {
  const question = $('#question').value.trim(); if (!question) return toast('先输入一个问题或关键词');
  const s = snapshot(), generation = ++state.askGeneration;
  state.askJob = null; state.questionKeys = []; $('#ask-results').innerHTML = empty('正在查找相关原文…');
  let result;
  try {result = await api('/api/search?' + new URLSearchParams({project: s.project, q: question, limit: 8, body: 'available', selected: $('#ask-selected').checked}));}
  catch (exc) {
    if (current(s) && generation === state.askGeneration) $('#ask-results').innerHTML = empty('原文查询失败', exc.message);
    return;
  }
  if (!current(s) || generation !== state.askGeneration) return;
  state.questionKeys = result.items.map(r => r.key);
  if (!result.total) {$('#ask-results').innerHTML = empty('没有找到足够相关的原文', '请缩短关键词，或先补采材料。'); return;}
  $('#ask-results').innerHTML = `<div class="evidence-header"><div><h3>找到 ${result.total} 条相关材料</h3><p>以下是原文摘录；需要综合判断时，点击「让 AI 回答」。</p></div><button class="secondary" id="export-question">导出这些原文</button></div>` + result.items.map((r, i) => `<article class="evidence"><div class="evidence-top"><span class="citation">材料 ${i+1}</span><h3><button data-read="${esc(r.key)}">${esc(r.title)}</button></h3></div><blockquote>${esc(r.excerpt)}</blockquote><div class="evidence-footer"><span>${esc(r.creator)}</span><span>${esc(r.published_at)}</span><button data-read="${esc(r.key)}">读完整原文</button><button data-save="${esc(r.key)}">${r.selected ? '★ 已收藏' : '☆ 星标收藏'}</button></div></article>`).join('');
}
async function selectedKeys(s = snapshot()) {
  const result = await api(`/api/search?project=${s.project}&selected=true&limit=24`);
  if (!current(s)) return null;
  return result.items.map(r => r.key);
}
async function ask() {
  const question = $('#question').value.trim(); if (!question) return toast('先输入一个问题');
  const s = snapshot(), generation = ++state.askGeneration;
  const button = $('#ask-submit'); button.disabled = true;
  try {
    const useSelected = $('#ask-selected').checked;
    const keys = useSelected ? await selectedKeys(s) : [];
    if (!current(s) || generation !== state.askGeneration) return;
    if (useSelected && !keys.length) return toast('当前账号还没有选材。先收藏材料，或取消勾选来问整个知识库。');
    const job = await api('/api/jobs', {kind: 'ask', payload: {question, ...(keys.length ? {keys} : {})}}, s.project);
    if (!current(s)) return;
    rememberJob(job);
    if (generation === state.askGeneration) {state.askJob = String(job.id); renderAskJob();}
    await loadJobs();
  } finally {if (current(s)) button.disabled = false;}
}
async function exportPack(keys, question, mode) {const s = snapshot(), r = await api('/api/export', {keys, question, mode}, s.project); if (!current(s)) return; state.exportText = r.markdown; $('#export-text').value = r.markdown; if (!$('#export-dialog').open) $('#export-dialog').showModal();}
async function loadAIStatus() {
  const s = snapshot();
  try {const r = await api(`/api/ai-status?project=${s.project}`); if (!current(s)) return; const available = r.available ?? r.ready; $('#ai-status').textContent = available ? '使用当前 Codex 登录' : 'AI 暂不可用'; $('#ai-status').classList.toggle('missing', !available); $('#ai-status').title = r.detail || r.label || '';}
  catch (exc) {if (current(s)) {$('#ai-status').textContent = 'AI 连接未就绪'; $('#ai-status').classList.add('missing'); $('#ai-status').title = exc.message;}}
}
function rememberJob(job) {if (job && (!job.project || job.project === state.project)) state.jobs.set(String(job.id), job);}
function isTestJob(job) {return String(job.id).startsWith('qa-') || !!job.payload?.verification_artifact || job.payload?.is_test === true || String(job.payload?.brief || '').includes('真实模型功能验收');}
function filteredJobs(jobs, filter = $('#job-filter').value, includeTests = $('#show-test-jobs').checked) {
  return jobs.filter(job => (includeTests || !isTestJob(job)) && (filter === 'all' || filter === 'creation' && !job.payload?.topic_id && ['topics','draft','dissect'].includes(job.kind) || job.kind === filter));
}
function progressText(job) {if (!job.progress) return active(job) ? '任务已保存，正在等待处理。' : ''; return typeof job.progress === 'string' ? job.progress : job.progress.message || JSON.stringify(job.progress);}
function jobLabel(job) {if (job.kind === 'materials') return '按题找材料'; return job.payload?.topic_id ? (job.kind === 'draft' ? '本题口播稿' : '本题材料分析') : jobKinds[job.kind] || job.kind;}
function jobCard(job) {
  const label = jobLabel(job);
  const id = esc(job.id), status = esc(job.status), retry = ['failed','blocked','cancelled'].includes(job.status);
  const preview = job.status === 'completed' ? String(job.result?.markdown || job.result?.message || '').replace(/[#*]/g,'').slice(0,180) : '';
  return `<article class="job-card"><div class="job-card-top"><strong>${esc(label)}${isTestJob(job) ? ' · 测试记录' : ''}</strong><span class="job-status ${status}">${esc(jobStatuses[job.status] || job.status)}</span></div><p class="job-title">${esc(job.result?.title || job.payload?.question || job.payload?.brief || job.payload?.url || '尚未填写主题')}</p>${preview ? `<p class="job-preview">${esc(preview)}</p>` : `<p class="job-progress">${esc(job.error || progressText(job))}</p>`}<div class="job-card-footer"><span>${esc((job.updated_at || job.created_at || '').replace('T',' ').slice(0,19))}</span><div><button data-job="${id}" class="plain">${job.status === 'completed' ? '打开结果' : active(job) ? '查看进度' : '查看详情'}</button>${active(job) ? `<button data-cancel="${id}" class="plain">取消</button>` : ''}${retry ? `<button data-retry="${id}" class="plain">重试</button>` : ''}</div></div></article>`;
}
function markdownHTML(text, sources = []) {
  let safe = esc(text);
  safe = safe.replace(/^####? (.+)$/gm, '<h4>$1</h4>').replace(/^## (.+)$/gm, '<h3>$1</h3>').replace(/^# (.+)$/gm, '<h2>$1</h2>').replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  return safe.replace(/\[(S\d+)\]/g, (match, id) => {const source = sources.find(s => s.source_id === id); return source?.key ? `<button class="inline-citation" data-read="${esc(source.key)}">[${esc(id)}]</button>` : match;});
}
function canStoreExploration(job) {return job.status === 'completed' && job.result && job.result.status !== 'insufficient_evidence' && !job.payload?.topic_id && ['topics','draft','dissect'].includes(job.kind);}
function resultHTML(job) {
  if (job.status !== 'completed' || !job.result) return `<div class="job-state-panel"><span class="job-status ${esc(job.status)}">${esc(jobStatuses[job.status] || job.status)}</span><h3>${esc(jobLabel(job) || '任务')}</h3><p>${esc(job.error || progressText(job))}</p>${active(job) ? '<p class="fine">任务在本机服务中继续执行，可以离开此页面，稍后回来查看。</p>' : ''}<div class="action-group">${active(job) ? `<button class="secondary" data-cancel="${esc(job.id)}">取消任务</button>` : ''}${['failed','blocked','cancelled'].includes(job.status) ? `<button class="secondary" data-retry="${esc(job.id)}">重试任务</button>` : ''}</div></div>`;
  const r = job.result, sources = Array.isArray(r.sources) ? r.sources : [], citations = Array.isArray(r.citations) ? r.citations : [];
  const insufficient = r.status === 'insufficient_evidence';
  return `<article class="ai-result"><div class="ai-result-heading"><span class="badge ${insufficient ? 'missing' : ''}">${insufficient ? '材料不足 · 尚未生成' : job.kind === 'capture' ? '采集结果' : 'AI 生成 · 待确认'}</span><h2>${esc(r.title || jobKinds[job.kind] || '任务结果')}</h2></div><div class="result-actions"><button class="secondary" data-copy-result="${esc(job.id)}">复制结果</button><button class="secondary" data-download-result="${esc(job.id)}">下载 Markdown</button>${canStoreExploration(job) ? `<button class="primary" data-explore-topic="${esc(job.id)}">存为选题继续</button>` : ''}</div>${r.tags?.length ? `<div class="ai-tags">${r.tags.map(t => `<span>${esc(t)}</span>`).join('')}</div>` : ''}<div class="ai-markdown">${markdownHTML(r.markdown || r.message || '任务已完成。', sources)}</div>${r.works_count !== undefined ? `<p class="fine">本次作品记录：${esc(r.works_count)} 条</p>` : ''}${r.missing_facts?.length ? `<section class="missing-facts"><h3>还需要核对的材料</h3><ul>${r.missing_facts.map(f => `<li>${esc(f)}</li>`).join('')}</ul></section>` : ''}${sources.length ? `<section class="result-sources"><h3>${job.kind === 'capture' ? '采集作品' : '原文依据'}</h3>${sources.map(s => {const quotes = citations.filter(c => c.source_id === s.source_id); const url = s.key ? '' : safeURL(s.url); return `<div class="result-source">${s.source_id ? `<span class="citation">${esc(s.source_id)}</span>` : ''}<div><strong>${s.key ? `<button data-read="${esc(s.key)}">${esc(s.title)}</button>` : esc(s.title)}</strong><p class="fine">${esc(s.creator || '')}${s.key ? ` · <button class="plain" data-read="${esc(s.key)}">查看原文与平台入口</button>` : url ? ` · <a href="${url}" target="_blank" rel="noopener noreferrer">打开留存来源链接</a>` : ''}</p>${quotes.map(c => `<blockquote>${esc(c.quote)}</blockquote>`).join('')}${s.key ? `<button class="plain" data-read="${esc(s.key)}">核对完整原文</button>` : ''}</div></div>`;}).join('')}</section>` : ''}</article>`;
}
function resultText(job) {
  const r = job.result || {};
  const parts = [`# ${r.title || jobKinds[job.kind] || '任务结果'}`, r.markdown || r.message || ''];
  if (r.missing_facts?.length) parts.push('## 待核对', r.missing_facts.map(f => '- ' + f).join('\n'));
  if (r.sources?.length) {
    parts.push('## 来源');
    for (const source of r.sources) {
      const quotes = (r.citations || []).filter(c => c.source_id === source.source_id).map(c => '> ' + c.quote.replace(/\n/g, '\n> '));
      const title = [source.source_id && `[${source.source_id}]`, source.title, source.creator && '· ' + source.creator].filter(Boolean).join(' ');
      parts.push([title, source.url, source.source_path || (!source.url && source.key), ...quotes].filter(Boolean).join('\n\n'));
    }
  }
  return parts.join('\n\n');
}
function validArtifact(job) {
  return job.status === 'completed' && job.result && job.result.status !== 'insufficient_evidence' && !!String(job.result.markdown || job.result.message || '').trim();
}
function foregroundResultHTML(job) {
  const html = resultHTML(job);
  const indexes = ['<section class="missing-facts">','<section class="result-sources">'].map(marker => html.indexOf(marker)).filter(index => index >= 0);
  if (!indexes.length) return html;
  const start = Math.min(...indexes), end = html.lastIndexOf('</article>');
  return html.slice(0,start) + '<details class="artifact-evidence"><summary>查看原文依据与待核对事项</summary>' + html.slice(start,end) + '</details>' + html.slice(end);
}
function artifactStatus(jobs, label) {
  const latest = jobs[0];
  if (!latest) return '';
  if (active(latest)) {
    const started = Date.parse(latest.created_at), seconds = Math.max(0, Math.floor((Date.now() - started) / 1000));
    return `${latest.progress || `正在${label}`} ${Number.isFinite(started) ? `· 本次已用时 ${seconds} 秒` : ''}`.trim();
  }
  if (['failed','blocked','cancelled'].includes(latest.status)) return `${label}${latest.status === 'cancelled' ? '已取消' : '尚未完成'}。${latest.error || ''} 可在「处理记录」中查看详情或重试。`;
  if (latest.result?.status === 'insufficient_evidence') return '本次材料不足，可在处理记录查看具体缺口。已有版本继续显示。';
  return '';
}
function renderExploration(jobs) {
  const all = jobs.filter(job => !job.payload?.topic_id && job.kind === 'topics' && ($('#show-test-jobs').checked || !isTestJob(job)));
  const completed = all.filter(validArtifact);
  const current = completed.find(job => String(job.id) === state.explorationChoice) || completed[0] || all.find(job => job.status === 'completed' && job.result);
  const selector = $('#exploration-version');
  selector.hidden = completed.length < 2;
  selector.innerHTML = completed.map(job => `<option value="${esc(job.id)}">${esc(job.result.title || jobKinds[job.kind])} · ${esc(String(job.created_at || '').replace('T',' ').slice(0,16))}</option>`).join('');
  if (current) selector.value = String(current.id);
  $('#exploration-status').textContent = artifactStatus(all, '生成');
  const stamp = current ? String(current.id) + ':' + String(current.updated_at || '') : 'empty';
  if (state.explorationRendered !== stamp) {
    $('#exploration-current').innerHTML = current ? foregroundResultHTML(current) : empty('从一个想做的方向开始', '输入主题后，生成的选题方向会显示在这里。');
    state.explorationRendered = stamp;
  }
}
function renderJobs() {
  const jobs = [...state.jobs.values()].sort((a,b) => String(b.created_at || b.id).localeCompare(String(a.created_at || a.id)));
  const filter = $('#job-filter').value, shown = filteredJobs(jobs,filter);
  const labels = {creation:'探索结果',topics:'我的选题',draft:'我的口播稿',dissect:'参考作品分析',ask:'问答记录',capture:'采集记录',all:'全部记录'};
  $('#history-heading').textContent = labels[filter] || '探索记录';
  renderExploration(jobs);
  $('#history-description').textContent = filter === 'ask' ? '这里保存你在「问资料」提交的问题和回答。' : filter === 'capture' ? '这里显示视频采集的进度、入库结果和需要处理的问题。' : filter === 'dissect' ? '查看参考作品的开头、内容顺序、结尾和可以借用的做法。' : '选题构思保存在这里。选定后可以存为选题，继续分析和写稿。';
  $('#jobs-list').innerHTML = shown.map(jobCard).join('') || empty(filter === 'creation' ? '还没有探索结果' : '这里还没有记录', filter === 'creation' ? '先输入主题生成方向，确定后可以存为选题继续。' : '完成一次相应操作后，就能在这里回来查看。');
  const captures = jobs.filter(j => j.kind === 'capture' && !isTestJob(j));
  $('#capture-jobs').innerHTML = captures.slice(0,8).map(jobCard).join('') || '<p class="fine">开始采集后，这里会显示真实进度和结果。</p>';
  renderAskJob();
  if (state.openJob && $('#job-dialog').open) {const job = state.jobs.get(state.openJob); if (job) {$('#job-dialog-label').textContent = `${jobLabel(job) || '任务'} · ${jobStatuses[job.status] || job.status}`; $('#job-dialog-body').innerHTML = resultHTML(job);}}
}
function renderAskJob() {if (state.askJob) {const job = state.jobs.get(state.askJob); if (job) $('#ask-results').innerHTML = resultHTML(job);}}
function schedulePoll() {
  clearTimeout(state.pollTimer);
  if ([...state.jobs.values()].some(active) && !document.hidden) state.pollTimer = setTimeout(() => loadJobs().catch(error), 3000);
}
async function loadJobs() {
  const s = snapshot(), generation = ++state.jobsGeneration;
  let result;
  try {result = await api(`/api/jobs?project=${s.project}`);}
  catch (exc) {
    if (!current(s) || generation !== state.jobsGeneration) return;
    schedulePoll();
    throw exc;
  }
  if (!current(s) || generation !== state.jobsGeneration) return;
  const items = Array.isArray(result) ? result : result.items || [];
  const newlyCompleted = items.some(j => j.status === 'completed' && state.jobs.has(String(j.id)) && state.jobs.get(String(j.id)).status !== 'completed');
  const finishedCapture = items.some(j => j.kind === 'capture' && !active(j) && active(state.jobs.get(String(j.id)) || {}));
  items.forEach(rememberJob); renderJobs(); schedulePoll();
  if (state.view === 'selected') await topicBoard.refreshJobs();
  if (finishedCapture && !newlyCompleted && state.view === 'connect') await loadConnections(false);
  if (newlyCompleted) {await loadStats(); if (!current(s)) return; if (state.view === 'library') await loadLibrary(); if (state.view === 'selected') await loadSelected(); if (state.view === 'connect') await loadConnections(false);}
}
async function showJob(id) {
  const s = snapshot(), job = await api(`/api/job?project=${s.project}&id=${encodeURIComponent(id)}`);
  if (!current(s)) return;
  rememberJob(job); state.openJob = String(job.id); renderJobs();
  $('#job-dialog-label').textContent = `${jobLabel(job) || '任务'} · ${jobStatuses[job.status] || job.status}`;
  $('#job-dialog-body').innerHTML = resultHTML(job);
  if (!$('#job-dialog').open) $('#job-dialog').showModal(); schedulePoll();
}
async function startJob(kind, payload) {
  const s = snapshot(), job = await api('/api/jobs', {kind, payload}, s.project);
  if (!current(s)) return;
  if (['topics','draft','dissect'].includes(kind)) $('#job-filter').value = 'creation';
  rememberJob(job);
  if (state.view === 'studio') {
    state.explorationChoice = null;
    await loadJobs();
    toast('已提交，生成结果会显示在当前页面');
  } else {
    await showJob(job.id); await loadJobs();
  }
  return job;
}
async function createContent(e) {
  e.preventDefault(); const s = snapshot(), button = $('#creation-submit'); button.disabled = true;
  try {
    const kind = $('#creation-kind').value, brief = $('#creation-brief').value.trim(), experience = $('#creation-experience').value.trim();
    if (!brief && kind !== 'dissect') return toast('先写下主题或具体要求');
    const useSelected = $('#creation-selected').checked;
    let keys;
    if (kind === 'dissect' && state.referenceRecord && !useSelected) {
      keys = [state.referenceRecord.key];
    } else {
      keys = useSelected ? state.creationKeys || await selectedKeys(s) : [];
    }
    if (!current(s) || keys === null) return;
    if (useSelected && !keys.length) {if (kind === 'dissect') {toast('星标收藏为空，请在这里选择原作'); return await openReference();} return toast('当前账号还没有选材。先收藏材料，或取消勾选来使用知识库。');}
    if (kind === 'dissect' && !keys.length) return await openReference();
    if (kind === 'dissect' && keys.length > 1) {const batch = await api('/api/batch-analyze', {keys, brief}, s.project); if (!current(s)) return; $('#job-filter').value = 'dissect'; (batch.items || []).forEach(rememberJob); await loadJobs(); return toast(`已加入 ${(batch.items || []).length} 篇参考作品，右侧可查看结果。${batch.skipped ? `另有 ${batch.skipped} 条缺正文已跳过。` : ''}`);}
    await startJob(kind, {brief, question: brief, experience, ...(keys.length ? {keys} : {})});
  } finally {if (current(s)) button.disabled = false;}
}
async function loadConnections(withSettings = true) {
  const s = snapshot(), calls = [api(`/api/requests?project=${s.project}`), api(`/api/pending?project=${s.project}`)];
  if (withSettings) calls.push(api(`/api/settings?project=${s.project}`));
  const connection = api(`/api/capture-status?project=${s.project}`).catch(() => null);
  const [requests, pending, settings] = await Promise.all(calls);
  const captureStatus = await connection;
  if (!current(s)) return;
  $('#capture-status').textContent = captureStatus?.installed === false ? '采集工具未就绪，仍可先保存链接。' : captureStatus?.available === false ? `上次采集连接受阻，仍可先保存链接。
${captureStatus.detail || ''}` : captureStatus ? (captureStatus.detail || '') : '暂未读到采集连接状态。';
  $('#requests').innerHTML = requests.map(r => `<div class="request-item"><span class="badge ${r.status === '待采集' ? 'missing' : ''}">${esc(r.status)}${r.status === '已入库' && !r.has_transcript ? ' · 缺少逐字稿' : ''}</span><p><a href="${safeURL(r.url)}" target="_blank" rel="noopener noreferrer">${esc(r.url)}</a></p><p>${esc(r.note)}</p><span class="fine">${esc(r.created_at)}</span><div class="request-actions"><button class="secondary" data-capture-request="${esc(r.id)}" data-force-refresh="${r.status === '已入库' || r.status === '已保存主页'}" data-capture-url="${esc(r.url)}" data-capture-note="${esc(r.note)}">${r.status === '已入库' || r.status === '已保存主页' ? '检查更新' : '开始采集'}</button></div>${r.needs_link ? `<details><summary class="fine">关联已有采集结果</summary><input id="resolve-${r.id}" placeholder="作品直链或 ID" aria-label="已采集作品直链"><button class="secondary" data-resolve="${r.id}">核对并关联</button></details>` : ''}</div>`).join('') || '<p class="fine">还没有保存的采集链接。</p>';
  const health = state.stats?.health || {};
  const vault = state.stats?.source_inventory?.vault || health.source_inventory?.vault;
  $('#source-coverage').innerHTML = vault ? `<div><strong>Obsidian 已接入 ${Number(vault.indexed_files || 0).toLocaleString()} / ${Number(vault.files || 0).toLocaleString()} 份文件</strong><p>日常素材按对标账号、我的点子和已发布作品查看；辅助资料和来源记录在下方按需管理。</p></div><button class="secondary" data-goto="library">查看素材分类</button>` : '<div><strong>本地知识库与博主采集资料</strong><p>日常素材按对标账号、我的点子和已发布作品查找；创作依据与来源记录在下方管理。</p></div>';
  $('#sources').innerHTML = (health.sources || []).filter(source => source.project === s.project).map(source => `<div class="source-item"><strong>${esc(source.name)}</strong> <span class="badge">${Number(source.count || 0).toLocaleString()} ${esc(source.unit || '条')}</span><p>${esc(source.status)}</p><details><summary>查看来源路径</summary><p>${esc(source.path)}</p></details></div>`).join('');
  $('#warnings').innerHTML = (health.warnings || []).map(w => `<div class="warning">${esc(w)}</div>`).join('') + `<p class="fine">索引刷新：${esc(health.refreshed_at || '尚未刷新')}<br>两个账号分开检索、选材和导出。</p>`;
  $('#pending').innerHTML = pending.map(p => `<p>${esc(p.name)}<br>${esc(p.notice)}<br>${esc(p.path)}</p>`).join('') || '<p>当前项目没有连接历史采集队列。</p>';
  if ($('#materials-admin').open) await loadAdmin();
  if (!current(s)) return;
  if (settings) {$('#settings-submit').disabled = false; $('#auto-refresh').checked = !!settings.auto_refresh; $('#auto-analyze').checked = !!settings.auto_analyze; $('#auto-capture').checked = !!settings.auto_capture; $('#settings-detail').textContent = settings.detail || '本机服务运行时检测来源变化；可开启新材料自动拆解，历史材料可批量处理。增量更新需手动运行 maintenance.py --once 或自行设置定时任务。';}
}
async function capture(url, note, requestId, forceRefresh = false) {
  const s = snapshot(), job = await api('/api/capture', {url: url.replace(/\\:/g, ':'), note, ...(requestId ? {request_id: requestId} : {}), ...(forceRefresh ? {force_refresh: true} : {})}, s.project);
  if (!current(s)) return;
  rememberJob(job); await loadConnections(); if (!current(s)) return; await showJob(job.id); await loadJobs(); return job;
}
async function loadAdmin() {
  if (!$('#materials-admin').open) return;
  const s = snapshot(), generation = ++state.adminGeneration;
  const result = await api('/api/search?' + new URLSearchParams({project:s.project, category:state.adminCategory, offset:state.adminOffset, limit:12}));
  if (!current(s) || generation !== state.adminGeneration) return;
  const labels = {resource:'创作依据',system:'来源目录与维护',archive:'旧版资料'};
  const descriptions = {resource:'方法、数据和复盘供问库与 AI 创作按需取用，不需要你逐份挑选。',system:'用于核对来源、查看完整合集和维护记录，不是待创作的选题。',archive:'保留知识库的旧版入口和规则，供追溯改动；不是历史发布作品。'};
  $('#admin-tabs').innerHTML = Object.entries(labels).map(([id,label]) => `<button type="button" class="tab ${state.adminCategory===id ? 'active' : ''}" data-admin-category="${id}">${label} <span>${categoryItems().find(c=>c.id===id)?.count || 0}</span></button>`).join('');
  $('#admin-description').textContent = `${descriptions[state.adminCategory]} 共 ${result.total} 条。`;
  $('#admin-cards').innerHTML = result.items.map(card).join('') || empty('当前没有这类资料');
  const pages = Math.ceil(result.total/12);
  $('#admin-pagination').innerHTML = pages>1 ? `<button type="button" class="secondary" data-admin-page="previous" ${state.adminOffset===0?'disabled':''}>上一页</button><span>${Math.floor(state.adminOffset/12)+1} / ${pages}</span><button type="button" class="secondary" data-admin-page="next" ${state.adminOffset+12>=result.total?'disabled':''}>下一页</button>` : '';
}
async function switchProject() {
  state.referenceRecord = null; state.referenceOffset = 0; state.referenceGeneration++;
  if ($('#reference-picker').open) $('#reference-picker').close();
  $('#reference-results').replaceChildren(); renderReference();
  topicBoard.reset();
  state.explorationChoice = null; state.explorationRendered = null; $('#exploration-current').replaceChildren(); $('#exploration-status').textContent = ''; $('#exploration-processing').open = false;
  clearTimeout(state.pollTimer); state.epoch++; state.project = $('#project').value; localStorage.setItem('zhiliao-project', state.project);
  state.offset = 0; state.selectedOffset = 0; state.kind = ''; state.category = ''; state.questionKeys = []; state.selectedKeys = []; state.creationKeys = null; state.activeRecord = null; state.askJob = null; state.openJob = null; state.jobs.clear(); state.searchGeneration++;
  state.stats = null; state.results = null; state.exportText = '';
  ['search','creator','kind-filter','body-filter','question','brief-question','creation-brief','creation-experience','request-url','request-note','export-text'].forEach(id => $('#'+id).value = '');
  for (const id of ['ask-selected','creation-selected','auto-refresh','auto-analyze','auto-capture']) $('#'+id).checked = false;
  for (const id of ['ask-submit','creation-submit','capture-submit']) $('#'+id).disabled = false;
  for (const id of ['export-selected','selected-to-studio','batch-analyze','settings-submit']) $('#'+id).disabled = true;
  for (const id of ['stats','sources','pending','warnings','pagination','selected-pagination','admin-description','reader-body','job-dialog-body']) $('#'+id).innerHTML = '';
  for (const id of ['capture-status','settings-detail','selected-page-label','creation-selection-count']) $('#'+id).textContent = '';
  $('#source-coverage').textContent = '正在读取当前账号的接入情况…';
  $('#nav-count').textContent = '—'; $('#star-count').textContent = '—';
  $('#results-label').textContent = '正在读取材料…'; $('#sort').value = 'relevance';
  $('#materials-admin').open = false;
  state.adminCategory = 'resource'; state.adminOffset = 0; state.adminGeneration++; $('#admin-cards').innerHTML = ''; $('#admin-pagination').innerHTML = '';
  ['reader','job-dialog','export-dialog','explore-topic-dialog'].forEach(id => {if ($('#'+id).open) $('#'+id).close();});
  $('#cards').innerHTML = empty('正在切换账号…'); $('#selected-cards').innerHTML = ''; $('#jobs-list').innerHTML = ''; $('#requests').innerHTML = ''; $('#capture-jobs').innerHTML = '';
  $('#ask-results').innerHTML = empty('从这个账号的一个问题开始'); $('#job-filter').value = 'creation'; $('#show-test-jobs').checked = false; renderCategories();
  const s = snapshot(); await Promise.all([loadStats(), loadAIStatus()]); if (!current(s)) return; await go(state.view);
}
document.addEventListener('click', async e => {
  try {
    const admin = e.target.closest('[data-admin-category]'); if (admin) {state.adminCategory=admin.dataset.adminCategory; state.adminOffset=0; return await loadAdmin();}
    const adminPage = e.target.closest('[data-admin-page]'); if (adminPage) {state.adminOffset += adminPage.dataset.adminPage==='next' ? 12 : -12; return await loadAdmin();}
    const nav = e.target.closest('[data-view]'); if (nav) return await go(nav.dataset.view);
    const goto = e.target.closest('[data-goto]'); if (goto) return await go(goto.dataset.goto);
    const category = e.target.closest('[data-category]'); if (category) return await setCategory(category.dataset.category);
    const sourceReport = e.target.closest('[data-source-report]');
    if (sourceReport) {
      const s = snapshot(), key = sourceReport.dataset.sourceReport;
      const note = state.activeRecord?.key === key ? $('#reader-note')?.value : null;
      sourceReport.disabled = true;
      try {
        await api('/api/source-link-report', {key, url:sourceReport.dataset.sourceUrl, unavailable:sourceReport.dataset.sourceUnavailable === 'true'}, s.project);
        if (!current(s)) return;
        if (state.activeRecord?.key === key && $('#reader').open) {
          await showReader(key, false);
          if (current(s) && state.activeRecord?.key === key && note !== null) $('#reader-note').value = note;
        }
        toast('来源链接反馈已保存');
      } finally {if (sourceReport.isConnected) sourceReport.disabled = false;}
      return;
    }
    const read = e.target.closest('[data-read]'); if (read) {if (read.closest('#job-dialog')) {$('#job-dialog').close(); state.openJob = null;} return await showReader(read.dataset.read);}
    const chooseReference = e.target.closest('[data-reference-pick]');
    if (chooseReference) {
      const s = snapshot(), request = state.referenceGeneration;
      const r = await api(`/api/record?project=${s.project}&key=${encodeURIComponent(chooseReference.dataset.referencePick)}`);
      if (!current(s) || request !== state.referenceGeneration || !$('#reference-picker').open) return;
      if (!r.body) return toast('这篇还没有可分析正文，请换一篇或先补齐原文');
      state.referenceRecord = r; $('#creation-selected').checked = false; renderReference(); updateCreationSelection(); $('#reference-picker').close(); return;
    }
    const referencePage = e.target.closest('[data-reference-step]');
    if (referencePage) {state.referenceOffset = Math.max(0, state.referenceOffset + Number(referencePage.dataset.referenceStep)); return await searchReference();}
    const save = e.target.closest('[data-save]'); if (save) return await toggleSave(save.dataset.save);
    const dissect = e.target.closest('[data-dissect]'); if (dissect) return await startJob('dissect', {keys: [dissect.dataset.dissect]});
    const resolve = e.target.closest('[data-resolve]'); if (resolve) {const s = snapshot(); await api('/api/resolve-request', {id: Number(resolve.dataset.resolve), url: $('#resolve-' + resolve.dataset.resolve).value}, s.project); if (current(s)) {await loadConnections(); toast('已按实际入库作品关联');} return;}
    const captureButton = e.target.closest('[data-capture-request]'); if (captureButton) return await capture(captureButton.dataset.captureUrl, captureButton.dataset.captureNote, Number(captureButton.dataset.captureRequest), captureButton.dataset.forceRefresh === 'true');
    const page = e.target.closest('[data-selected-page]'); if (page) {state.selectedOffset += page.dataset.selectedPage === 'next' ? 24 : -24; return await loadSelected();}
    const question = e.target.closest('[data-question]'); if (question) {$('#question').value = question.dataset.question; return await ask();}
    const exploreTopic = e.target.closest('[data-explore-topic]'); if (exploreTopic) return topicBoard.fromJob(state.jobs.get(exploreTopic.dataset.exploreTopic));
    const jobButton = e.target.closest('[data-job]'); if (jobButton) return await showJob(jobButton.dataset.job);
    const cancel = e.target.closest('[data-cancel]'); if (cancel) {const s = snapshot(); await api('/api/job-cancel', {id: cancel.dataset.cancel}, s.project); if (current(s)) await loadJobs(); return;}
    const retry = e.target.closest('[data-retry]'); if (retry) {const s = snapshot(), job = await api('/api/job-retry', {id: retry.dataset.retry}, s.project); if (current(s)) {rememberJob(job); if (state.askJob === retry.dataset.retry) state.askJob = String(job.id); if ($('#job-dialog').open) state.openJob = String(job.id); await loadJobs();} return;}
    const copyResult = e.target.closest('[data-copy-result]'); if (copyResult) return await clipboard(resultText(state.jobs.get(copyResult.dataset.copyResult)));
    const downloadResult = e.target.closest('[data-download-result]'); if (downloadResult) return download(resultText(state.jobs.get(downloadResult.dataset.downloadResult)), 'AI结果');
    if (e.target.id === 'next' || e.target.id === 'previous') {state.offset += e.target.id === 'next' ? 24 : -24; await loadLibrary(); $('#search-form').scrollIntoView({behavior: 'smooth'});}
    if (e.target.id === 'save-note') {const s = snapshot(); await api('/api/annotation', {key: state.activeRecord.key, note: $('#reader-note').value}, s.project); if (current(s)) toast('选材笔记已保存');}
    if (e.target.id === 'reader-export') await exportPack([state.activeRecord.key], '', '单条原文');
    if (e.target.id === 'export-question') await exportPack(state.questionKeys, $('#question').value, '问库材料');
  } catch (exc) {error(exc);}
});
$('#search-form').addEventListener('submit', e => {e.preventDefault(); state.offset = 0; loadLibrary().catch(error);});
$('#ask-form').addEventListener('submit', e => {e.preventDefault(); ask().catch(error);});
$('#search-evidence').addEventListener('click', () => searchEvidence().catch(error));
$('#creation-form').addEventListener('submit', e => createContent(e).catch(error));
$('#refresh-jobs').addEventListener('click', () => loadJobs().catch(error));
$('#exploration-version').addEventListener('change', () => {state.explorationChoice = $('#exploration-version').value; renderJobs();});
$('#job-filter').addEventListener('change', renderJobs);
$('#show-test-jobs').addEventListener('change', renderJobs);
$('#materials-admin').addEventListener('toggle', () => {if ($('#materials-admin').open) loadAdmin().catch(error);});
$('#kind-filter').addEventListener('change', () => {state.kind = $('#kind-filter').value; state.offset = 0; loadLibrary().catch(error);});
['creator','body-filter','sort'].forEach(id => $('#'+id).addEventListener('change', () => {state.offset = 0; loadLibrary().catch(error);}));
$('#project').value = state.project; $('#project').addEventListener('change', () => switchProject().catch(error));
$('#refresh').addEventListener('click', async () => {const s = snapshot(), button = $('#refresh'); button.disabled = true; button.textContent = '正在刷新…'; try {await api('/api/refresh', {}, s.project); if (!current(s)) return; await loadStats(); await go(state.view); toast('本地素材已刷新，选材和笔记保留');} catch(exc) {error(exc);} finally {button.disabled = false; button.textContent = '↻ 刷新本地素材';}});
$('#sync-vault').addEventListener('click', () => $('#refresh').click());
$('#view-capture-history').addEventListener('click', () => {$('#job-filter').value = 'capture'; go('studio').catch(error);});
$('#request-form').addEventListener('submit', async e => {e.preventDefault(); const button = $('#capture-submit'), s = snapshot(); button.disabled = true; try {await capture($('#request-url').value, $('#request-note').value); if (current(s)) {$('#request-url').value = ''; $('#request-note').value = '';}} catch(exc) {error(exc);} finally {button.disabled = false;}});
$('#save-request').addEventListener('click', async () => {const s = snapshot(); try {await api('/api/request', {url: $('#request-url').value.replace(/\\:/g, ':'), note: $('#request-note').value}, s.project); if (!current(s)) return; $('#request-url').value = ''; $('#request-note').value = ''; await loadConnections(); toast('链接已保存，尚未启动采集');} catch(exc) {error(exc);}});
$('#settings-form').addEventListener('submit', async e => {e.preventDefault(); const s = snapshot(); try {await api('/api/settings', {auto_refresh: $('#auto-refresh').checked, auto_analyze: $('#auto-analyze').checked, auto_capture: $('#auto-capture').checked}, s.project); if (current(s)) {await loadConnections(); toast('更新设置已保存');}} catch(exc) {error(exc);}});
$('#import-file').addEventListener('change', async e => {const file = e.target.files[0], s = snapshot(); if (!file) return; try {if (file.size > 18_000_000) throw new Error('文件超过 18MB，请拆分后导入'); const text = await file.text(); if (!current(s)) return; const payload = /\.json$/i.test(file.name) ? JSON.parse(text) : {format: 'markdown', text}; await api('/api/import', {filename: file.name, payload}, s.project); if (!current(s)) return; await loadStats(); await go('library'); await loadJobs(); toast('材料已导入当前账号');} catch(exc) {error(exc);} finally {e.target.value = '';}});
$('#export-selected').addEventListener('click', () => exportPack(state.selectedKeys, $('#brief-question').value, '创作材料包').catch(error));
$('#selected-to-studio').addEventListener('click', () => {$('#creation-brief').value = $('#brief-question').value; $('#creation-selected').checked = true; state.creationKeys = [...state.selectedKeys]; updateCreationSelection(); go('studio').catch(error);});
$('#batch-analyze').addEventListener('click', async () => {const s = snapshot(), button = $('#batch-analyze'); button.disabled = true; try {const r = await api('/api/batch-analyze', {keys: state.selectedKeys, brief: $('#brief-question').value.trim()}, s.project); if (!current(s)) return; $('#job-filter').value = 'dissect'; (r.items || []).forEach(rememberJob); await go('studio'); toast(`已加入 ${(r.items || []).length} 篇参考分析${r.skipped ? `，跳过 ${r.skipped} 条` : ''}`);} catch(exc) {error(exc);} finally {if (current(s)) button.disabled = !state.selectedKeys.length;}});
$('#close-reader').addEventListener('click', () => {$('#reader').close(); state.activeRecord = null;});
$('#close-export').addEventListener('click', () => $('#export-dialog').close());
$('#close-job').addEventListener('click', () => {$('#job-dialog').close(); state.openJob = null;});
$('#job-dialog').addEventListener('close', () => {state.openJob = null;});
$('#copy-export').addEventListener('click', () => clipboard(state.exportText));
$('#download-export').addEventListener('click', () => download(state.exportText));
$('#reference-open').addEventListener('click', () => openReference().catch(error));
$('#reference-close').addEventListener('click', () => $('#reference-picker').close());
$('#reference-picker').addEventListener('close', () => {state.referenceGeneration++;});
$('#reference-search').addEventListener('submit', e => {e.preventDefault(); state.referenceOffset = 0; searchReference().catch(error);});
$('#reference-category').addEventListener('change', () => {state.referenceOffset = 0; searchReference().catch(error);});
$('#reference-chosen').addEventListener('click', e => {if (e.target.closest('#reference-clear')) {state.referenceRecord = null; renderReference(); updateCreationSelection();}});
$('#creation-kind').addEventListener('change', updateCreationHelp);
$('#creation-selected').addEventListener('change', () => {if ($('#creation-selected').checked) {state.referenceRecord = null; renderReference();} updateCreationSelection();});
document.addEventListener('visibilitychange', () => {if (!document.hidden) loadJobs().catch(error); else clearTimeout(state.pollTimer);});
topicBoard.init();
updateCreationHelp();
const startup = {...snapshot(), navigation:state.navigation};
Promise.resolve().then(async () => {const config = await api('/api/projects'); if (!current(startup)) return; $('#project').innerHTML = Object.entries(config.projects).map(([id,name]) => `<option value="${esc(id)}">${esc(name)}</option>`).join(''); $('#project').value = state.project; await Promise.all([loadStats(), loadAIStatus()]); if (!current(startup)) return; if (state.navigation === startup.navigation) await go(names[location.hash.slice(1)] ? location.hash.slice(1) : 'library'); await loadJobs();}).catch(exc => {$('#cards').innerHTML = empty('暂时无法连接本地服务', '请重新运行「start.command（macOS）或 start.bat（Windows）」。'); error(exc);});
