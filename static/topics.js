'use strict';

const topicBoard = (() => {
  const groups = {idea: '我的点子', peer: '对标原作', published: '我已发布的相关作品'};
  let items = [], editor = null, generation = 0, composing = null, picker = null, exploration = null;
  const saves = new Map();
  const tabId = sessionStorage.getItem('zhiliao-writer') || crypto.randomUUID();
  sessionStorage.setItem('zhiliao-writer', tabId);

  const lastKey = project => 'zhiliao-last-topic:' + project;
  const backupPrefix = doc => 'zhiliao-unfinished:' + doc.project + ':' + doc.id + ':';
  const docKey = doc => doc.project + ':' + doc.id;
  const hasChanges = doc => doc.title !== doc.savedTitle || doc.draft !== doc.savedDraft;
  const activeDoc = doc => editor === doc && state.project === doc.project;

  // Keep the latest keystroke locally until the server confirms it. Separate tabs
  // have separate backups so two writers can compare changes after a conflict.
  function remember(doc) {
    const key = backupPrefix(doc) + tabId;
    try {
      if (hasChanges(doc)) {
        localStorage.setItem(key, JSON.stringify({title:doc.title, draft:doc.draft, revision:doc.revision, time:Date.now()}));
      } else {
        localStorage.removeItem(key);
      }
      doc.backedUp = true;
    } catch {
      doc.backedUp = false;
    }
  }
  function restore(doc) {
    const prefix = backupPrefix(doc);
    const entries = [];
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (!key || !key.startsWith(prefix)) continue;
      try {
        const data = JSON.parse(localStorage.getItem(key));
        if (typeof data.title === 'string' && typeof data.draft === 'string') entries.push({key, data});
      } catch {}
    }
    entries.sort((a,b) => b.data.time - a.data.time);
    const entry = entries.find(x => x.key === prefix + tabId) || entries[0];
    if (!entry) return;
    if (entry.data.title === doc.savedTitle && entry.data.draft === doc.savedDraft) {
      localStorage.removeItem(entry.key);
      return;
    }
    doc.title = entry.data.title;
    doc.draft = entry.data.draft;
    doc.recovered = entry;
    if (entry.data.revision !== doc.revision) doc.conflict = {title:doc.savedTitle, draft:doc.savedDraft, revision:doc.revision};
    remember(doc);
  }
  function setStatus(doc, message) {
    if (!activeDoc(doc)) return;
    $('#topic-save-status').textContent = message;
    $('#topic-conflict').hidden = !doc.conflict;
    $('#topic-save').textContent = doc.conflict ? '保存编辑框里的版本' : '保存草稿';
    if (doc.conflict) {
      $('#topic-server-title').textContent = doc.conflict.title;
      $('#topic-server-draft').textContent = doc.conflict.draft || '（空白草稿）';
    }
  }
  async function write(doc) {
    while (hasChanges(doc) && !doc.conflict) {
      if (!doc.title.trim()) {setStatus(doc, '填写选题名称后可保存'); return;}
      const sent = {id:doc.id, revision:doc.revision, title:doc.title.trim(), draft:doc.draft};
      const originalTitle = doc.title;
      setStatus(doc, '正在保存…');
      let result;
      try {
        result = await api('/api/topic-save', sent, doc.project);
      } catch (exc) {
        if (exc.status === 409) {
          try {
            doc.conflict = await api('/api/topic?' + new URLSearchParams({project:doc.project,id:doc.id}));
            setStatus(doc, '另一窗口已修改。请核对最新版本再保存。');
          } catch {setStatus(doc, '未同步，请重试保存。');}
        } else {
          setStatus(doc, doc.backedUp ? '已暂存此浏览器，点击重试保存。' : '尚未保存，点击重试。');
        }
        return;
      }
      doc.revision = result.revision;
      doc.savedTitle = result.title;
      doc.savedDraft = result.draft;
      if (doc.title === originalTitle) {
        doc.title = result.title;
        if (activeDoc(doc)) $('#topic-title').value = doc.title;
      }
      if (doc.recovered && doc.recovered.key !== backupPrefix(doc) + tabId) {
        const original = localStorage.getItem(doc.recovered.key);
        if (original === JSON.stringify(doc.recovered.data)) localStorage.removeItem(doc.recovered.key);
      }
      doc.recovered = null;
      remember(doc);
      if (activeDoc(doc)) {updateItem(doc.id, {title:doc.savedTitle, updated_at:result.updated_at});}
    }
    if (!doc.conflict) setStatus(doc, '已保存到工作台');
  }
  function save(doc = editor, resolveConflict = false) {
    if (!doc) return Promise.resolve();
    clearTimeout(doc.timer);
    if (doc.conflict && resolveConflict) {
      doc.revision = doc.conflict.revision;
      doc.savedTitle = doc.conflict.title;
      doc.savedDraft = doc.conflict.draft;
      doc.conflict = null;
      remember(doc);
    }
    if (doc.conflict) return Promise.resolve();
    const key = docKey(doc);
    if (!saves.has(key)) {
      const promise = write(doc).finally(() => {if (saves.get(key) === promise) saves.delete(key);});
      saves.set(key, promise);
    }
    return saves.get(key);
  }
  function edit() {
    const doc = editor;
    if (!doc) return;
    doc.title = $('#topic-title').value;
    doc.draft = $('#topic-draft').value;
    remember(doc);
    clearTimeout(doc.timer);
    if (doc.conflict) return;
    setStatus(doc, doc.backedUp ? '等待保存…' : '正在同步，暂勿关闭页面');
    doc.timer = setTimeout(() => save(doc), 550);
  }
  function leave() {
    const doc = editor;
    if (doc) doc.jobsGeneration = (doc.jobsGeneration || 0) + 1;
    if (doc && hasChanges(doc)) save(doc);
    editor = null;
    generation++;
  }
  function reset() {
    leave();
    items = [];
    composing = picker = null;
    $('#topic-workspace').hidden = true;
    $('#topic-empty').hidden = false;
    $('#topic-empty').innerHTML = '<h2>正在读取选题…</h2>';
    $('#topic-title').value = $('#topic-draft').value = '';
    $('#topic-list').replaceChildren();
    $('#topic-materials').replaceChildren();
    $('#topic-ai-jobs').replaceChildren();
    $('#topic-find-status').textContent = '';
    $('#topic-processing').open = false;
    for (const id of ['topic-analysis-body','topic-generated-body']) $('#'+id).replaceChildren();
    for (const id of ['topic-analysis-status','topic-draft-status']) $('#'+id).textContent = '';
    for (const id of ['topic-analysis-version','topic-draft-version']) {$('#'+id).replaceChildren(); $('#'+id).hidden = true;}
    $('#topic-ai-brief').value = '';
    $('#topic-ai-status').textContent = '';
    $('#topic-ai-analyze').disabled = $('#topic-ai-draft').disabled = true;
    $('#legacy-selections').open = false;
    for (const selector of ['#topic-compose','#topic-picker','#explore-topic-dialog']) if ($(selector).open) $(selector).close();
  }

  function renderList() {
    $('#topic-list').innerHTML = items.map(item =>
      `<button type="button" class="topic-row" data-topic-id="${esc(item.id)}" aria-current="${String(editor?.id) === String(item.id) ? 'true' : 'false'}"><strong>${esc(item.title)}</strong><small>${Number(item.material_count)} 份材料</small></button>`
    ).join('');
  }
  function updateItem(id, fields) {
    const row = items.find(item => String(item.id) === String(id));
    if (row) Object.assign(row, fields);
    else items.unshift({id, ...fields});
    renderList();
  }
  function renderMaterials(doc) {
    if (!activeDoc(doc)) return;
    $('#topic-materials').innerHTML = Object.entries(groups).map(([category,label]) => {
      const records = doc.materials.filter(r => r.category === category);
      const rows = records.map(r =>
        `<li><div>${r.available ? `<button class="topic-source" data-read="${esc(r.key)}">${esc(r.title)}</button>` : `<strong>${esc(r.title)}</strong>`}<small>${esc(category === 'idea' ? r.origin || r.creator : r.creator)}${r.available ? '' : ' · 当前原文不可用'}${r.selection_body_status ? ' · ' + esc(r.selection_body_status) : ''}</small>${r.selection_origin === 'ai' ? `<div class="topic-selection-note"><span>AI 自动选入</span>${r.selection_reason ? `<div>${esc(r.selection_reason)}</div>` : ''}${r.selection_quote ? `<blockquote>${esc(r.selection_quote)}</blockquote>` : ''}</div>` : ''}</div><button class="plain" data-topic-remove="${esc(r.key)}" aria-label="从本题移出 ${esc(r.title)}">移出</button></li>`
      ).join('');
      return `<section class="topic-group" data-topic-group="${category}"><header><h3>${esc(label)} <small>${records.length}</small></h3><button class="plain" data-topic-pick="${category}">补充材料</button></header>${rows ? `<ul>${rows}</ul>` : ''}</section>`;
    }).join('');
  }
  async function select(id) {
    leave();
    const s = snapshot(), request = ++generation;
    const key = s.project + ':' + id;
    $('#topic-sheet').hidden = true;
    for (const id of ['topic-analysis-body','topic-generated-body']) $('#'+id).innerHTML = '<p class="fine">正在读取本题内容…</p>';
    for (const id of ['topic-analysis-status','topic-draft-status']) $('#'+id).textContent = '';
    for (const id of ['topic-analysis-version','topic-draft-version']) {$('#'+id).replaceChildren(); $('#'+id).hidden = true;}
    if (saves.has(key)) await saves.get(key);
    const detail = await api('/api/topic?' + new URLSearchParams({project:s.project,id}));
    if (!current(s) || request !== generation || state.view !== 'selected') return;
    const doc = {...detail, project:s.project, savedTitle:detail.title, savedDraft:detail.draft};
    editor = doc;
    localStorage.setItem(lastKey(s.project), String(id));
    restore(doc);
    $('#topic-title').value = doc.title;
    $('#topic-draft').value = doc.draft;
    $('#topic-empty').hidden = true;
    $('#topic-workspace').hidden = $('#topic-sheet').hidden = false;
    updateItem(doc.id, {title:detail.title, updated_at:detail.updated_at, material_count:detail.materials.length});
    renderMaterials(doc);
    $('#topic-ai-brief').value = readBrief(doc);
    $('#topic-ai-analyze').disabled = $('#topic-ai-draft').disabled = false;
    $('#topic-ai-status').textContent = '草稿可以留空，先用本题材料分析要讲什么。';
    $('#topic-processing').open = false;
    $('#topic-ai-jobs').innerHTML = '<p class="fine">正在读取本题结果…</p>';
    refreshJobs(doc).catch(error);
    if (doc.conflict) setStatus(doc, '已找回未同步的草稿，请核对工作台里的最新版本。');
    else if (hasChanges(doc)) save(doc);
    else setStatus(doc, '已保存到工作台');
  }
  async function open() {
    const s = snapshot(), request = ++generation;
    const result = await api('/api/topics?' + new URLSearchParams({project:s.project}));
    if (!current(s) || request !== generation || state.view !== 'selected') return;
    items = result.items;
    const last = localStorage.getItem(lastKey(s.project));
    if (items.length) return select(items.find(item => String(item.id) === last)?.id ?? items[0].id);
    leave();
    const emptyRequest = generation;
    $('#topic-workspace').hidden = true;
    $('#topic-empty').hidden = false;
    $('#topic-empty').innerHTML = '<h2>创建你的第一个选题</h2><p class="subtle">点「新建选题」写下题名，系统会先查找相关材料。</p>';
    const ideas = await api('/api/search?' + new URLSearchParams({project:s.project, category:'idea', scope:'materials', limit:3}));
    if (!current(s) || emptyRequest !== generation || state.view !== 'selected' || !ideas.items.length) return;
    $('#topic-empty').insertAdjacentHTML('beforeend', '<h3>也可以从我的点子开始</h3><div class="topic-suggestions">' + ideas.items.map(r =>
      `<button data-topic-start="${esc(r.key)}" data-title="${esc(r.title)}"><span>${esc(r.title)}</span><small>${esc(r.origin || '我的点子')}　＋ 建选题</small></button>`
    ).join('') + '</div>');
  }
  function changeTarget() {
    const useExisting = composing?.assign && $('#topic-target').value !== '';
    $('#topic-name-field').hidden = !!useExisting;
    $('#topic-new-title').required = !useExisting;
    $('#topic-assign-submit').textContent = useExisting ? '加入选题' : '新建并放入';
    $('#topic-compose-error').textContent = '';
  }
  async function compose(key = '', title = '', assign = false) {
    const s = snapshot();
    const context = {key,title,assign,requestId:crypto.randomUUID(),...s};
    composing = context;
    $('#topic-new-title').value = title.slice(0,180);
    $('#topic-create-submit').hidden = assign;
    $('#topic-assign-submit').hidden = !assign;
    $('#topic-create-submit').disabled = $('#topic-assign-submit').disabled = assign;
    $('#topic-compose-label').textContent = assign ? '放入选题' : '新建选题';
    $('#topic-source-name').textContent = key ? '材料 · ' + title : '';
    $('#topic-source-name').hidden = !key;
    $('#topic-target-field').hidden = !assign;
    $('#topic-target').innerHTML = '';
    changeTarget();
    $('#topic-compose').showModal();
    if (assign) {
      try {
        const result = await api('/api/topics?' + new URLSearchParams({project:s.project}));
        if (!current(s) || composing !== context || !$('#topic-compose').open) return;
        $('#topic-target').innerHTML = result.items.map(item => `<option value="${esc(item.id)}">${esc(item.title)}</option>`).join('') + '<option value="">＋ 新建选题</option>';
        const last = localStorage.getItem(lastKey(s.project));
        if (result.items.some(row => String(row.id) === last)) $('#topic-target').value = last;
        $('#topic-assign-submit').disabled = false;
        changeTarget();
      } catch (exc) {if (current(s) && composing === context) $('#topic-compose-error').textContent = exc.message;}
    }
    if (!$('#topic-name-field').hidden) $('#topic-new-title').focus();
  }
  async function submit(event) {
    event.preventDefault();
    const c = composing;
    if (!c || !current(c) || c.busy) return;
    const id = c.assign ? $('#topic-target').value : '';
    const title = $('#topic-new-title').value.trim();
    if (!id && !title) return $('#topic-new-title').focus();
    if (c.sentTitle && c.sentTitle !== title) c.requestId = crypto.randomUUID();
    c.sentTitle = title;
    c.busy = true;
    const button = $(c.assign ? '#topic-assign-submit' : '#topic-create-submit');
    button.disabled = true;
    try {
      const result = id ? await api('/api/topic-material', {id, key:c.key, add:true}, c.project)
                        : await api('/api/topic-create', {title, request_id:c.requestId, ...(c.key ? {key:c.key} : {})}, c.project);
      if (!current(c) || composing !== c) return;
      $('#topic-compose').close();
      if (!c.assign || !editor) localStorage.setItem(lastKey(c.project), String(result.id));
      updateItem(result.id, {title:result.title, updated_at:result.updated_at, material_count:result.materials.length});
      if (c.assign && $('#reader').open) {
        toast('已放入选题「' + result.title + '」');
        if (activeDoc(editor || {}) && String(editor.id) === String(result.id)) {
          editor.materials = result.materials; renderMaterials(editor);
        }
      } else {
        await go('selected');
      }
      if (!id && current(c)) {
        try {
          const job = await api('/api/topic-find', {id:result.id, revision:result.revision, brief:''}, c.project);
          if (!current(c)) return;
          rememberJob(job); schedulePoll();
          if (editor?.id === result.id) await refreshJobs(editor);
          toast('选题已创建，正在自动查找相关材料');
        } catch (exc) {
          if (current(c)) {
            toast('选题已保存，自动查找未启动，可在题内点「按题找材料」重试');
            if (editor?.id === result.id) $('#topic-find-status').textContent = exc.message;
          }
        }
      }
    } catch (exc) {
      if (current(c)) {
        if (composing === c) $('#topic-compose-error').textContent = exc.message;
        else error(exc);
      }
    } finally {if (composing === c) {c.busy = false; button.disabled = false;}}
  }
  async function searchPicker() {
    const p = picker;
    if (!p || !activeDoc(p.doc)) return;
    const request = ++p.generation;
    $('#topic-results').textContent = '正在检索…';
    $('#topic-picker-pages').replaceChildren();
    try {
      const result = await api('/api/search?' + new URLSearchParams({project:p.doc.project, scope:'materials', category:p.category, q:p.query, offset:p.offset, limit:10}));
      if (picker !== p || request !== p.generation || !activeDoc(p.doc)) return;
      const included = new Set(p.doc.materials.map(r => r.key));
      $('#topic-results').innerHTML = result.items.map(row => {
        const added = included.has(row.key);
        return `<div class="topic-result"><div><button class="topic-source" data-read="${esc(row.key)}">${esc(row.title)}</button><small>${esc(row.category === 'idea' ? row.origin || row.creator : row.creator)}</small></div><button class="secondary" data-topic-add="${esc(row.key)}" ${added ? 'disabled' : ''}>${added ? '已加入' : '加入'}</button></div>`;
      }).join('') || '<p class="subtle">这一类里没有匹配的材料。</p>';
      if (result.total > 10) $('#topic-picker-pages').innerHTML = `<button class="secondary" data-picker-step="-10" ${p.offset ? '' : 'disabled'}>上一页</button><span>${Math.floor(p.offset / 10)+1} / ${Math.ceil(result.total /10)}</span><button class="secondary" data-picker-step="10" ${p.offset+10 >= result.total ? 'disabled' : ''}>下一页</button>`;
    } catch (exc) {if (picker === p && request === p.generation) $('#topic-results').textContent = exc.message;}
  }
  async function pick(category) {
    if (!editor || !groups[category]) return;
    picker = {doc:editor,category,offset:0,query:'',generation:0};
    $('#topic-picker-title').textContent = '添加' + groups[category];
    $('#topic-query').value = '';
    $('#topic-picker').showModal();
    await searchPicker();
  }
  async function changeMaterial(doc,key,add,button) {
    if (!doc) return;
    button.disabled = true;
    try {
      const result = await api('/api/topic-material', {id:doc.id,key,add}, doc.project);
      if (!activeDoc(doc)) return;
      // Apply only this action. An older response may not include a concurrent add.
      doc.materials = doc.materials.filter(row => row.key !== key);
      if (add) {
        const material = result.materials.find(row => row.key === key);
        if (material) doc.materials.push(material);
      }
      renderMaterials(doc);
      updateItem(doc.id,{material_count:doc.materials.length});
      if (add && picker?.doc === doc) button.textContent = '已加入';
    } catch (exc) {button.disabled = false; error(exc);}
  }
  function briefKey(doc) {return 'zhiliao-topic-brief:' + docKey(doc);}
  function readBrief(doc) {
    try {return localStorage.getItem(briefKey(doc)) || '';}
    catch {return '';}
  }
  function renderTopicArtifact(doc, kind, choice, selectorId, statusId, bodyId, label) {
    const jobs = (doc.jobs || []).filter(job => job.kind === kind);
    const completed = jobs.filter(validArtifact);
    const selected = completed.find(job => String(job.id) === doc[choice]) || completed[0] || jobs.find(job => job.status === 'completed' && job.result);
    const selector = $('#'+selectorId);
    selector.hidden = completed.length < 2;
    selector.innerHTML = completed.map(job => `<option value="${esc(job.id)}">${esc(job.result.title || label)} · ${esc(String(job.created_at || '').replace('T',' ').slice(0,16))}</option>`).join('');
    if (selected) selector.value = String(selected.id);
    $('#'+statusId).textContent = artifactStatus(jobs, label);
    const stamp = selected ? String(selected.id) + ':' + String(selected.updated_at || '') : 'empty';
    doc.artifactStamps = doc.artifactStamps || {};
    if (doc.artifactStamps[bodyId] !== stamp) {
      $('#'+bodyId).innerHTML = selected ? foregroundResultHTML(selected) : `<p class="fine">${kind === 'ask' ? '选入材料后，点「分析本题材料」，这里会直接显示这道题可以怎么讲。' : '点「用本题材料写稿」，生成的稿件会直接显示在这里。'}</p>`;
      doc.artifactStamps[bodyId] = stamp;
    }
  }
  function renderTopicJobs(doc) {
    if (!activeDoc(doc)) return;
    renderTopicArtifact(doc, 'ask', 'analysisChoice', 'topic-analysis-version', 'topic-analysis-status', 'topic-analysis-body', '分析');
    renderTopicArtifact(doc, 'draft', 'draftChoice', 'topic-draft-version', 'topic-draft-status', 'topic-generated-body', '写稿');
    $('#topic-processing-count').textContent = (doc.jobs || []).length ? `（${doc.jobs.length} 次）` : '';
    $('#topic-ai-jobs').innerHTML = (doc.jobs || []).map(jobCard).join('') || '<p class="fine">分析和写稿的每次结果都会保存在这条题里，随时回来查看。</p>';
  }
  async function refreshJobs(doc = editor) {
    if (!doc || !activeDoc(doc) || state.view !== 'selected') return;
    const request = doc.jobsGeneration = (doc.jobsGeneration || 0) + 1;
    try {
      const result = await api('/api/topic-jobs?' + new URLSearchParams({project:doc.project,id:doc.id}));
      if (!activeDoc(doc) || request !== doc.jobsGeneration || state.view !== 'selected') return;
      doc.jobs = result.items;
      doc.jobs.forEach(rememberJob);
      const findings = doc.jobs.filter(job => job.kind === 'materials');
      const latestFinding = findings[0];
      const stamp = findings.map(job => job.id + ':' + job.status).join('|');
      if (stamp !== doc.findingStamp && findings.some(job => job.status === 'completed')) {
        const detail = await api('/api/topic?' + new URLSearchParams({project:doc.project,id:doc.id}));
        if (!activeDoc(doc) || request !== doc.jobsGeneration || state.view !== 'selected') return;
        doc.materials = detail.materials;
        doc.findingStamp = stamp;
        renderMaterials(doc);
        updateItem(doc.id, {material_count:doc.materials.length});
      }
      renderFindingStatus(doc, latestFinding);
      renderTopicJobs(doc);
      renderJobs();
      schedulePoll();
    } catch (exc) {
      if (activeDoc(doc) && request === doc.jobsGeneration) {
        $('#topic-ai-jobs').innerHTML = '<p class="fine">本题结果暂未加载，请点刷新重试。</p>';
        schedulePoll();
      }
      throw exc;
    }
  }
  function renderFindingStatus(doc, job) {
    if (!activeDoc(doc)) return;
    $('#topic-find').textContent = doc.materials.length ? '补找相关材料' : '按题找材料';
    $('#topic-find').disabled = !!doc.launching || !!job && active(job);
    let message = doc.materials.length ? '可以直接分析本题材料，也可以继续补找或手动补充。' : '只有题名也能开始，点「按题找材料」让系统先查库。';
    if (job && active(job)) message = '正在按题查库、筛选相关材料，完成后会自动放在下方。';
    if (job?.status === 'completed') {
      const application = job.result?.material_application;
      if (application?.status === 'applied') message = `本次自动加入 ${application.added?.length || 0} 条材料，可展开原文和入选理由核对。`;
      if (application?.status === 'stale') message = '查找期间题名或材料发生变化，建议结果已保留。点「补找相关材料」按当前内容重新查找。';
      if (application?.status === 'insufficient_evidence' || job.result?.status === 'insufficient_evidence') message = '没有找到足够相关的材料。可以补充具体要求后再找，或手动补充来源。';
    }
    if (job && ['failed','blocked','cancelled'].includes(job.status)) message = job.error || '本次查找尚未完成，可在结果中重试。';
    $('#topic-find-status').textContent = message;
  }
  async function runTopic(kind) {
    const doc = editor;
    if (!doc || doc.launching) return;
    doc.launching = true;
    const brief = $('#topic-ai-brief').value.trim();
    if (kind !== 'materials' && !doc.materials.some(material => material.available)) kind = 'materials';
    $('#topic-find').disabled = true;
    $('#topic-ai-analyze').disabled = $('#topic-ai-draft').disabled = true;
    $('#topic-ai-status').textContent = '正在保存本题…';
    try {
      await save(doc);
      if (!activeDoc(doc) || state.view !== 'selected') return;
      if (doc.conflict || hasChanges(doc)) {
        $('#topic-ai-status').textContent = '请先保存当前稿件并处理版本冲突，再开始创作。';
        return;
      }
      $('#topic-ai-status').textContent = kind === 'materials' ? '正在启动按题查找…' : '正在提交本题材料…';
      const job = await api(kind === 'materials' ? '/api/topic-find' : '/api/topic-run', {id:doc.id, revision:doc.revision, kind, brief}, doc.project);
      if (!activeDoc(doc) || state.view !== 'selected') return;
      rememberJob(job);
      doc.jobs = [job, ...(doc.jobs || []).filter(item => String(item.id) !== String(job.id))];
      renderTopicJobs(doc);
      schedulePoll();
      $('#topic-ai-status').textContent = kind === 'materials' ? '已开始按题找材料。完成后可以继续分析和写稿。' : '已提交，完成后会直接显示在下方对应区域。';
      await refreshJobs(doc);
    } catch (exc) {
      if (activeDoc(doc)) {
        if (exc.status === 409) {
          const latest = await api('/api/topic?' + new URLSearchParams({project:doc.project,id:doc.id}));
          if (!activeDoc(doc)) return;
          doc.conflict = latest;
          setStatus(doc, '另一窗口已修改，请核对工作台里的最新版本。');
        }
        $('#topic-ai-status').textContent = exc.message || '提交失败，请重试。';
      }
    } finally {
      doc.launching = false;
      if (activeDoc(doc)) {$('#topic-ai-analyze').disabled = $('#topic-ai-draft').disabled = false; renderFindingStatus(doc, (doc.jobs || []).find(job => job.kind === 'materials'));}
    }
  }
  function fromJob(job) {
    if (!job || !canStoreExploration(job)) return;
    exploration = {job, requestId:crypto.randomUUID(), ...snapshot()};
    $('#explore-topic-title').value = String(job.result.title || job.payload?.brief || '').slice(0,180);
    $('#explore-topic-error').textContent = '';
    $('#explore-topic-submit').disabled = false;
    if ($('#job-dialog').open) $('#job-dialog').close();
    $('#explore-topic-dialog').showModal();
    $('#explore-topic-title').focus();
  }
  async function storeExploration(event) {
    event.preventDefault();
    const context = exploration;
    if (!context || !current(context) || context.busy) return;
    const title = $('#explore-topic-title').value.trim();
    if (!title) return;
    if (context.sentTitle && context.sentTitle !== title) context.requestId = crypto.randomUUID();
    context.sentTitle = title;
    context.busy = true;
    $('#explore-topic-submit').disabled = true;
    try {
      const result = await api('/api/topic-create', {title, from_job_id:context.job.id, request_id:context.requestId}, context.project);
      if (!current(context) || exploration !== context) return;
      $('#explore-topic-dialog').close();
      localStorage.setItem(lastKey(context.project), String(result.id));
      await go('selected');
      toast('本次结果已存为选题，可以继续分析和写稿');
    } catch (exc) {
      if (current(context)) {
        if (exploration === context) $('#explore-topic-error').textContent = exc.message;
        else error(exc);
      }
    } finally {
      if (exploration === context) {context.busy = false; $('#explore-topic-submit').disabled = false;}
    }
  }
  function init() {
    $('#topic-analysis-version').onchange = () => {if (editor) {editor.analysisChoice = $('#topic-analysis-version').value; renderTopicJobs(editor);}};
    $('#topic-draft-version').onchange = () => {if (editor) {editor.draftChoice = $('#topic-draft-version').value; renderTopicJobs(editor);}};
    $('#topic-find').onclick = () => runTopic('materials').catch(error);
    $('#explore-topic-form').onsubmit = storeExploration;
    $('#explore-topic-close').onclick = () => $('#explore-topic-dialog').close();
    $('#explore-topic-dialog').addEventListener('close', () => {exploration = null;});
    $('#topic-ai-analyze').onclick = () => runTopic('ask').catch(error);
    $('#topic-ai-draft').onclick = () => runTopic('draft').catch(error);
    $('#topic-ai-refresh').onclick = () => refreshJobs().catch(error);
    $('#topic-ai-brief').oninput = () => {if (editor) {try {localStorage.setItem(briefKey(editor), $('#topic-ai-brief').value);} catch {}}};
    $('#topic-new').onclick = () => compose().catch(error);
    $('#topic-compose-close').onclick = () => $('#topic-compose').close();
    $('#topic-picker-close').onclick = () => $('#topic-picker').close();
    $('#topic-picker').addEventListener('close', () => {picker = null;});
    $('#topic-compose').addEventListener('close', () => {composing = null;});
    $('#topic-target').onchange = changeTarget;
    $('#topic-compose-form').onsubmit = submit;
    $('#topic-title').oninput = $('#topic-draft').oninput = edit;
    $('#topic-save').onclick = () => save(editor, true);
    $('#topic-search').onsubmit = e => {e.preventDefault(); if (picker) {picker.offset = 0; picker.query = $('#topic-query').value.trim(); searchPicker();}};
    $('#legacy-selections').addEventListener('toggle', () => {if ($('#legacy-selections').open) loadSelected().catch(error);});
    document.addEventListener('visibilitychange', () => {if (document.hidden && editor) save(editor);});
    window.addEventListener('beforeunload', e => {if (editor && hasChanges(editor) && !editor.backedUp) {e.preventDefault(); e.returnValue = '';}} );
    document.addEventListener('click', async e => {
      try {
        const b = e.target.closest('button');
        if (!b) return;
        if (b.hasAttribute('data-topic-id')) return await select(b.dataset.topicId);
        if (b.hasAttribute('data-topic-start')) return await compose(b.dataset.topicStart,b.dataset.title);
        if (b.hasAttribute('data-topic-assign')) return await compose(b.dataset.topicAssign,state.activeRecord?.title || '',true);
        if (b.hasAttribute('data-topic-pick')) return await pick(b.dataset.topicPick);
        if (b.hasAttribute('data-topic-add')) return await changeMaterial(picker?.doc,b.dataset.topicAdd,true,b);
        if (b.hasAttribute('data-topic-remove')) return await changeMaterial(editor,b.dataset.topicRemove,false,b);
        if (b.hasAttribute('data-picker-step') && picker) {picker.offset = Math.max(0,picker.offset + Number(b.dataset.pickerStep)); await searchPicker();}
      } catch (exc) {error(exc);}
    });
  }
  return {init, open, leave, reset, refreshJobs, fromJob};
})();
