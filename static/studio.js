(() => {
  const studio = document.getElementById('studio');
  if (!studio) return;
  const allTasks = JSON.parse(document.getElementById('task-bank-data').textContent);
  const interleave = groups => { const result = []; let index = 0; while (groups.some(group => group[index])) { groups.forEach(group => { if (group[index]) result.push(group[index]); }); index++; } return result; };
  const subjects = [...new Set(allTasks.map(task => task.subject))];
  const bank = interleave(subjects.map(subject => {
    const tasks = allTasks.filter(task => task.subject === subject);
    const topics = [...new Set(tasks.map(task => task.topic))];
    return interleave(topics.map(topic => tasks.filter(task => task.topic === topic)));
  }));
  const selected = [];
  let imported = [], subject = '', limit = 12, editIndex = null, editingNew = false;
  const uuid = () => window.crypto?.randomUUID ? crypto.randomUUID() : 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => { const r = window.crypto?.getRandomValues ? crypto.getRandomValues(new Uint8Array(1))[0] % 16 : Math.floor(Math.random() * 16); return (c === 'x' ? r : (r & 3) | 8).toString(16); });
  let key = uuid();
  const dialog = document.getElementById('task-dialog');
  const previewContent = document.getElementById('task-preview-content');
  const editForm = document.getElementById('task-edit-form');
  const token = document.querySelector('#build-form [name=csrfmiddlewaretoken]').value;
  let draftId = null, draftRevision = 0, draftChanges = 0, draftSaved = 0;
  let draftReady = false, draftConflict = false, draftTimer, building = false, leaving = false, editDirty = false;
  let draftPending = Promise.resolve(true);
  const draftStatus = document.getElementById('draft-status');
  const draftButton = document.getElementById('save-draft');
  function payload() {
    return {title: document.getElementById('route-title').value.trim(), subject: document.getElementById('route-subject').value,
      grade: document.getElementById('route-grade').value, duration: document.getElementById('route-untimed').checked ? 40 : (document.getElementById('route-duration').value === '' ? null : Number(document.getElementById('route-duration').value)),
      untimed: document.getElementById('route-untimed').checked, instructions: document.getElementById('route-instructions').value.trim(),
      folder: Number(document.getElementById('route-folder')?.value) || null,
      imported: imported.map(task => JSON.parse(JSON.stringify(task))), tasks: selected.map(task => JSON.parse(JSON.stringify(task)))};
  }
  function draftMessage(message, error = false) { draftStatus.textContent = message; draftStatus.dataset.error = String(error); }
  function scheduleDraft() {
    if (!draftReady || building || leaving) return;
    draftChanges++;
    draftMessage('Есть несохранённые изменения');
    clearTimeout(draftTimer); draftTimer = setTimeout(() => persistDraft(), 900);
  }
  function persistDraft() {
    clearTimeout(draftTimer);
    draftPending = draftPending.catch(() => false).then(async () => {
      if (draftConflict) return false;
      if (draftId && draftChanges === draftSaved) return true;
      const revision = draftChanges;
      draftButton.disabled = true; draftMessage('Сохраняем черновик…');
      try {
        const response = await fetch(studio.dataset.draftUrl, {method: 'POST', credentials: 'same-origin',
          headers: {'Content-Type': 'application/json', 'X-CSRFToken': token},
          body: JSON.stringify({id: draftId, creation_key: key, revision: draftRevision, payload: payload()})});
        const data = await response.json();
        if (!response.ok) {
          if (data.conflict) {
            draftConflict = true;
            const reopen = document.getElementById('draft-reopen');
            const url = new URL(location.href);
            if (data.id || draftId) url.searchParams.set('draft', data.id || draftId);
            url.searchParams.delete('new');
            reopen.href = url; reopen.hidden = false;
          }
          throw new Error(data.error || 'Не удалось сохранить черновик.');
        }
        draftId = data.id; key = data.id; draftRevision = data.revision; draftSaved = revision;
        const url = new URL(location.href); url.searchParams.set('draft', draftId); url.searchParams.delete('new');
        history.replaceState(null, '', url);
        const time = new Date(data.updated_at).toLocaleTimeString('ru-RU', {hour: '2-digit', minute: '2-digit'});
        draftMessage(draftSaved === draftChanges ? 'Сохранён на сайте в ' + time : 'Есть несохранённые изменения');
        return true;
      } catch (error) {
        draftMessage((error instanceof SyntaxError ? 'Не удалось связаться с сайтом.' : error.message) + ' Страница сохраняет ваши изменения, пока вы её не закрыли.', true);
        return false;
      } finally { draftButton.disabled = false; }
    });
    return draftPending;
  }
  const clone = value => JSON.parse(JSON.stringify(value));
  const text = (tag, value, className = '') => { const element = document.createElement(tag); element.textContent = value; element.className = className; return element; };
  const button = (label, className, action) => { const element = text('button', label, className); element.type = 'button'; element.addEventListener('click', action); return element; };
  const normalize = value => value.toLocaleLowerCase('ru-RU').replaceAll('ё', 'е').trim();
  editForm.addEventListener('input', () => { editDirty = true; });
  editForm.addEventListener('change', () => { editDirty = true; });
  dialog.addEventListener('close', () => { editDirty = false; });
  function showStatus(message) { document.getElementById('selection-status').textContent = message; }
  function showDialog() {
    if (!dialog.open) {
      dialog.showModal();
      window.OrbitaWidgets.animate(dialog, [{opacity: 0, transform: 'translateY(12px) scale(.985)'}, {opacity: 1, transform: 'translateY(0) scale(1)'}], {duration: 240, easing: 'cubic-bezier(.2,.7,.2,1)'});
    }
  }
  dialog.querySelector('.dialog-close').addEventListener('click', () => dialog.close());
  dialog.querySelector('.dialog-cancel').addEventListener('click', () => dialog.close());
  function preview(task) {
    editForm.hidden = true; previewContent.hidden = false; previewContent.replaceChildren();
    document.getElementById('dialog-eyebrow').textContent = `${task.subject} · ${task.grade} класс`;
    previewContent.append(text('h2', task.prompt, 'preview-prompt'));
    if (task.scene?.kind) previewContent.append(window.OrbitaWidgets.createScene(task.scene));
    if (task.options?.length) { const list = document.createElement('ol'); list.className = 'preview-options'; task.options.forEach(value => list.append(text('li', value))); previewContent.append(list); }
    if (task.hint) previewContent.append(text('p', `Подсказка: ${task.hint}`, 'help'));
    const answer = document.createElement('details'); answer.className = 'preview-key'; answer.append(text('summary', 'Ответ для проверки'), text('p', task.kind === 'text' ? 'Ответ проверяет учитель.' : task.correct_answer || 'Нужно указать ответ перед сохранением.'));
    previewContent.append(answer);
    const add = button(selected.some(value => value.id === task.id) ? 'Уже в маршруте' : '＋ Добавить в маршрут', 'primary', () => { addTask(task); dialog.close(); });
    add.disabled = selected.some(value => value.id === task.id); previewContent.append(add); showDialog();
  }
  function addTask(task) {
    if (selected.length >= 100) { showStatus('В одном маршруте может быть до 100 заданий.'); return; }
    if (selected.some(value => value.id === task.id)) return;
    selected.push(clone(task)); drawSelection(); renderBank(); renderImported(); showStatus(`Добавлено: ${task.title}`);
    const row = document.querySelector('#selected-tasks .selected-task:last-child');
    if (row) window.OrbitaWidgets.animate(row, [{opacity: .3, transform: 'translateY(9px)'}, {opacity: 1, transform: 'translateY(0)'}], {duration: 300, easing: 'ease-out'});
  }
  function card(task) {
    const article = document.createElement('article'); article.className = 'bank-card';
    article.dataset.taskId = task.id;
    const category = ['Математика', 'Русский язык', 'Окружающий мир', 'Логика'].indexOf(task.subject);
    const thumbnail = text('div', '', `task-thumb thumb-${['math', 'reading', 'world', 'logic'][category] || 'custom'}`);
    thumbnail.setAttribute('aria-hidden', 'true');
    const mark = task.scene?.kind ? String(task.scene.left) : ['2+3', 'Аа', '', '△'][category] || '✎';
    thumbnail.append(text('span', mark));
    if (category === 2) {
      thumbnail.replaceChildren();
      const leaf = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); leaf.setAttribute('viewBox', '0 0 60 70'); leaf.setAttribute('aria-hidden', 'true'); leaf.setAttribute('fill', 'none');
      const drawing = document.createElementNS(leaf.namespaceURI, 'path'); drawing.setAttribute('d', 'M29 61V29m0 14C8 42 5 25 9 15c18 0 23 11 20 28Zm0 10C25 29 38 13 54 15c1 23-8 35-25 38ZM14 21l15 22m0 10 18-30M18 61h23'); drawing.setAttribute('stroke', 'currentColor'); drawing.setAttribute('stroke-width', '2'); drawing.setAttribute('stroke-linecap', 'round'); leaf.append(drawing); thumbnail.append(leaf);
    }
    if (task.scene?.kind) thumbnail.append(text('i', task.scene.kind === 'addition' ? '+' : task.scene.kind === 'takeaway' ? '−' : '✳'));
    const copy = text('div', '', 'bank-card-copy');
    const top = text('div', '', 'bank-card-top');
    top.append(text('span', task.topic, 'bank-topic'), text('span', `${task.grade} класс`));
    if (task.scene?.kind) top.append(text('span', 'Наглядно', 'scene-badge'));
    copy.append(top, text('h2', task.title), text('p', task.prompt));
    article.append(thumbnail, copy);
    const actions = document.createElement('div'); actions.className = 'bank-card-actions';
    const look = button('', 'task-look', () => preview(task)); look.setAttribute('aria-label', `Посмотреть: ${task.title}`); look.title = 'Посмотреть задание';
    const eye = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); eye.setAttribute('viewBox', '0 0 24 24'); eye.setAttribute('fill', 'none'); eye.setAttribute('stroke', 'currentColor'); eye.setAttribute('stroke-width', '1.6'); eye.setAttribute('aria-hidden', 'true');
    const outline = document.createElementNS(eye.namespaceURI, 'path'); outline.setAttribute('d', 'M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z');
    const pupil = document.createElementNS(eye.namespaceURI, 'circle'); pupil.setAttribute('cx', '12'); pupil.setAttribute('cy', '12'); pupil.setAttribute('r', '2.5'); eye.append(outline, pupil); look.append(eye);
    const already = selected.some(value => value.id === task.id);
    const add = button(already ? '✓' : '+', 'task-add', () => addTask(task)); add.disabled = already; add.setAttribute('aria-label', `${already ? 'В маршруте' : 'Добавить'}: ${task.title}`); add.title = already ? 'В маршруте' : 'Добавить в маршрут'; article.classList.toggle('is-selected', already);
    actions.append(look, add); article.append(actions); return article;
  }
  function renderBank() {
    const query = normalize(document.getElementById('bank-search').value);
    const grade = document.getElementById('bank-grade').value;
    const visual = document.getElementById('only-visual').checked;
    const filtered = bank.filter(task => (!subject || task.subject === subject) && (!grade || String(task.grade) === grade)
      && (!visual || task.scene?.kind) && (!query || normalize(`${task.title} ${task.prompt} ${task.subject} ${task.topic}`).includes(query)));
    const list = document.getElementById('bank-list');
    const focusedId = document.activeElement?.closest?.('.bank-card')?.dataset.taskId;
    list.replaceChildren();
    filtered.slice(0, limit).forEach(task => list.append(card(task)));
    if (!filtered.length) list.append(text('p', 'Таких заданий пока нет. Измените запрос или выберите другой предмет.', 'empty-bank'));
    document.getElementById('bank-count').textContent = `Найдено: ${filtered.length} · показано: ${Math.min(limit, filtered.length)}`;
    document.getElementById('bank-more').hidden = filtered.length <= limit;
    if (focusedId) [...list.querySelectorAll('.bank-card')].find(card => card.dataset.taskId === focusedId)?.querySelector('.task-look')?.focus({preventScroll: true});
  }
  function drawSelection(focusIndex = null) {
    const list = document.getElementById('selected-tasks'); list.replaceChildren();
    document.getElementById('selection-count').textContent = `${selected.length} / 100`;
    const shortcut = document.getElementById('mobile-builder-shortcut'); shortcut.hidden = selected.length === 0; shortcut.querySelector('span').textContent = `Заданий: ${selected.length}`;
    document.getElementById('selection-empty').hidden = selected.length > 0;
    selected.forEach((task, index) => {
      const row = document.createElement('li'); row.className = 'selected-task';
      row.append(text('span', String(index + 1).padStart(2, '0'), 'selected-number'));
      const title = button(task.title, 'selected-title', () => openEdit(index)); title.setAttribute('aria-label', `Изменить задание ${index + 1}: ${task.title}`); row.append(title);
      const actions = document.createElement('div'); actions.className = 'selected-actions';
      [-1, 1].forEach(delta => { const move = button(delta < 0 ? '↑' : '↓', 'small-action', () => { [selected[index], selected[index + delta]] = [selected[index + delta], selected[index]]; drawSelection(index + delta); showStatus('Порядок заданий изменён.'); }); move.disabled = index + delta < 0 || index + delta >= selected.length; move.setAttribute('aria-label', `${delta < 0 ? 'Выше' : 'Ниже'}: ${task.title}`); actions.append(move); });
      const remove = button('×', 'small-action remove-task', () => { selected.splice(index, 1); drawSelection(); renderBank(); renderImported(); showStatus('Задание убрано из маршрута.'); }); remove.setAttribute('aria-label', `Убрать: ${task.title}`); actions.append(remove); row.append(actions); list.append(row);
      if (focusIndex === index) title.focus({preventScroll: true});
    });
    scheduleDraft();
  }
  const sources = [...document.querySelectorAll('[data-source]')];
  function activateSource(tab, focus = false) {
    sources.forEach(button => { const active = button === tab; button.setAttribute('aria-selected', String(active)); button.tabIndex = active ? 0 : -1; document.getElementById(button.dataset.source).hidden = !active; }); if (focus) tab.focus();
  }
  sources.forEach((tab, index) => { tab.addEventListener('click', () => activateSource(tab)); tab.addEventListener('keydown', event => { if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) { event.preventDefault(); const target = event.key === 'Home' ? 0 : event.key === 'End' ? sources.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : -1) + sources.length) % sources.length; activateSource(sources[target], true); } }); });
  document.querySelectorAll('[data-subject]').forEach(chip => chip.addEventListener('click', () => { subject = chip.dataset.subject; document.querySelectorAll('[data-subject]').forEach(button => { button.classList.toggle('is-active', button === chip); button.setAttribute('aria-pressed', String(button === chip)); }); limit = 12; renderBank(); }));
  ['bank-search', 'bank-grade', 'only-visual'].forEach(id => document.getElementById(id).addEventListener(id === 'bank-search' ? 'input' : 'change', () => { limit = 12; renderBank(); }));
  document.getElementById('bank-more').addEventListener('click', () => { limit += 12; renderBank(); });
  document.getElementById('route-untimed').addEventListener('change', event => {
    document.getElementById('duration-field').hidden = event.target.checked;
    document.getElementById('route-duration').disabled = event.target.checked;
  });
  function updateEditFields() { const kind = document.getElementById('task-kind').value; document.getElementById('task-options-field').hidden = !['choice', 'order'].includes(kind); document.getElementById('task-answer-field').hidden = kind === 'text'; }
  document.getElementById('task-kind').addEventListener('change', updateEditFields);
  function openEdit(index, newTask = null) {
    editDirty = false;
    editIndex = index; editingNew = newTask !== null;
    const task = newTask || selected[index];
    previewContent.hidden = true; editForm.hidden = false; document.getElementById('dialog-eyebrow').textContent = editingNew ? 'ВАШЕ НОВОЕ ЗАДАНИЕ' : `ЗАДАНИЕ ${index + 1} · МОЖНО ИЗМЕНИТЬ`;
    const values = {prompt: task.prompt, kind: task.kind, points: task.points, options: task.options.join('\n'), answer: task.correct_answer, hint: task.hint || '', scene: task.scene?.kind || '', left: task.scene?.left || 3, right: task.scene?.right ?? 2, symbol: task.scene?.symbol || 'star'};
    Object.entries(values).forEach(([name, value]) => document.getElementById(`task-${name}`).value = value);
    document.getElementById('task-error').textContent = ''; updateEditFields(); showDialog();
  }
  document.getElementById('new-custom-task').addEventListener('click', () => openEdit(null, {prompt: '', kind: 'choice', points: 1, options: [], correct_answer: '', hint: '', scene: {}}));
  editForm.addEventListener('submit', event => {
    event.preventDefault();
    const value = id => document.getElementById(`task-${id}`).value.trim();
    const kind = value('kind');
    const options = ['choice', 'order'].includes(kind) ? value('options').split('\n').map(line => line.trim()).filter(Boolean) : [];
    const answer = kind === 'text' ? '' : value('answer');
    let error = '';
    if (['choice', 'order'].includes(kind) && (options.length < 2 || options.length > 10 || new Set(options).size !== options.length)) error = 'Добавьте от 2 до 10 разных вариантов, каждый с новой строки.';
    if (kind === 'choice' && !options.includes(answer)) error = 'Правильный ответ должен совпадать с одним из вариантов.';
    if (kind === 'short' && !answer) error = 'Укажите ответ для автоматической проверки.';
    if (kind === 'order') { const ordered = answer.split('\n').map(line => line.trim()).filter(Boolean); if (ordered.length !== options.length || new Set(ordered).size !== options.length || !ordered.every(line => options.includes(line))) error = 'В ключе перечислите каждый элемент ровно один раз, каждый с новой строки.'; }
    const sceneKind = value('scene');
    const left = Number(value('left')), right = sceneKind === 'count' ? 0 : Number(value('right'));
    if (sceneKind && (!Number.isInteger(left) || !Number.isInteger(right) || left < 1 || left > 12 || right < 0 || right > 12 || (sceneKind === 'takeaway' && right > left) || (['addition', 'compare'].includes(sceneKind) && (right < 1 || left + right > 20)))) error = 'Проверьте сцену: до 12 предметов в группе, до 20 вместе; убрать можно не больше, чем было.';
    if (error) { document.getElementById('task-error').textContent = error; return; }
    const task = {id: editingNew ? `custom-${uuid()}` : selected[editIndex].id, title: value('prompt').split('\n')[0].slice(0, 75), prompt: value('prompt'), kind, options, correct_answer: answer, hint: value('hint'), points: Number(value('points')), scene: sceneKind ? {kind: sceneKind, left, right, symbol: value('symbol')} : {}, subject: 'Своё задание', grade: 1, topic: 'Моя идея'};
    if (editingNew) addTask(task); else { selected[editIndex] = task; drawSelection(); }
    dialog.close(); showStatus('Задание готово. Сохраните маршрут, чтобы записать изменения.');
  }, true);
  function renderImported() { const list = document.getElementById('word-list'); list.replaceChildren(); imported.forEach(task => list.append(card(task))); }
  document.getElementById('word-form').addEventListener('submit', async event => {
    event.preventDefault(); const input = document.getElementById('word-file'), file = input.files[0]; const status = document.getElementById('word-status'); const submit = event.target.querySelector('button[type=submit]');
    if (!submit) return;
    if (!file || !/\.docx$/i.test(file.name) || !file.size || file.size > 5 * 1024 * 1024) { status.textContent = 'Выберите непустой DOCX до 5 МБ.'; return; }
    submit.disabled = true; status.textContent = 'Разбираем текст документа…';
    try {
      const response = await fetch(studio.dataset.importUrl, {method: 'POST', credentials: 'same-origin', headers: {'X-CSRFToken': token}, body: new FormData(event.target)});
      if (response.redirected) throw new Error('Войдите в аккаунт и попробуйте ещё раз.');
      const data = await response.json(); if (!response.ok) throw new Error(data.error || 'Не удалось прочитать документ.');
      const batch = uuid(); imported = data.tasks.map(task => ({...task, id: `${batch}-${task.id}`}));
      const warnings = document.getElementById('word-warnings'); warnings.replaceChildren(); warnings.hidden = !data.warnings.length;
      data.warnings.forEach(warning => warnings.append(text('p', warning)));
      document.getElementById('word-actions').hidden = false; document.getElementById('route-title').value = data.title; scheduleDraft();
      renderImported(); status.textContent = `Разобрано заданий: ${imported.length}. Их можно посмотреть, добавить и изменить.`;
    } catch (error) { status.textContent = error.message || 'Не удалось разобрать файл. Попробуйте образец.'; }
    finally { submit.disabled = false; }
  }, true);
  document.getElementById('add-imported').addEventListener('click', () => { imported.forEach(task => { if (selected.length < 100 && !selected.some(value => value.id === task.id)) selected.push(clone(task)); }); drawSelection(); renderBank(); renderImported(); showStatus('Черновики добавлены. Нажмите на задание в маршруте, чтобы проверить и изменить его.'); });
  document.getElementById('build-form').addEventListener('submit', async event => {
    event.preventDefault(); const save = document.getElementById('save-route'); if (!save) return;
    const status = document.getElementById('build-status');
    if (!selected.length) { status.textContent = 'Сначала добавьте хотя бы одно задание.'; return; }
    save.disabled = true; building = true; studio.inert = true; status.textContent = 'Сохраняем ваш маршрут…';
    try {
      if (!await persistDraft()) throw new Error('Сначала сохраните черновик: ' + draftStatus.textContent);
      const response = await fetch(studio.dataset.buildUrl, {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-CSRFToken': token}, body: JSON.stringify({...payload(), creation_key: key, draft_id: draftId, draft_revision: draftRevision})});
      if (response.redirected) throw new Error('Войдите в аккаунт и попробуйте ещё раз.');
      const data = await response.json();
      if (!response.ok) {
        if (Number.isInteger(data.question) && selected[data.question]) openEdit(data.question);
        const details = Object.values(data.fields || {}).flat().map(error => error.message).join(' ');
        throw new Error([data.error, details].filter(Boolean).join(' ') || 'Не удалось сохранить маршрут.');
      }
      leaving = true; location.replace(data.url);
    } catch (error) { status.textContent = error.message || 'Проверьте подключение и повторите сохранение.'; save.disabled = false; building = false; studio.inert = false; }
  }, true);
  const entry = new URLSearchParams(location.search);
  if (entry.get('source') === 'word') activateSource(document.getElementById('word-tab'));
  const initialSubject = [...document.querySelectorAll('[data-subject]')].find(chip => chip.dataset.subject && chip.dataset.subject === entry.get('subject'));
  if (initialSubject) initialSubject.click();
  const initialDraft = JSON.parse(document.getElementById('studio-draft-data').textContent);
  if (initialDraft) {
    draftId = initialDraft.id; key = draftId; draftRevision = initialDraft.revision;
    selected.push(...initialDraft.payload.tasks); imported = initialDraft.payload.imported || [];
    ['title', 'subject', 'grade', 'duration', 'instructions', 'folder'].forEach(name => {
      const field = document.getElementById('route-' + name); if (field) field.value = initialDraft.payload[name] ?? '';
    });
    document.getElementById('route-untimed').checked = initialDraft.payload.untimed;
    document.getElementById('duration-field').hidden = initialDraft.payload.untimed;
    draftMessage('Продолжение черновика · изменения сохраняются на сайте');
    if (imported.length) {
      renderImported(); document.getElementById('word-actions').hidden = false;
      document.getElementById('word-status').textContent = 'Восстановлено заданий из Word: ' + imported.length;
      activateSource(document.getElementById('word-tab'));
    }
  }
  document.getElementById('route-duration').disabled = document.getElementById('route-untimed').checked;
  renderBank(); drawSelection(); draftReady = true;
  draftButton.hidden = false; draftButton.addEventListener('click', () => persistDraft());
  document.getElementById('clear-imported').addEventListener('click', () => {
    imported = []; renderImported(); document.getElementById('word-actions').hidden = true;
    document.getElementById('word-status').textContent = 'Список разбора очищен. Добавленные задания остались в маршруте.';
    scheduleDraft();
  });
  document.getElementById('build-form').addEventListener('input', scheduleDraft);
  document.getElementById('build-form').addEventListener('change', scheduleDraft);
  window.addEventListener('online', () => { if (draftChanges !== draftSaved) persistDraft(); });
  window.addEventListener('beforeunload', event => {
    if (!leaving && (draftChanges !== draftSaved || (editDirty && dialog.open))) { event.preventDefault(); event.returnValue = ''; }
  });
  document.querySelectorAll('a[href*="/accounts/login/"], a[href*="/accounts/signup/"], #new-route').forEach(link => {
    link.addEventListener('click', async event => {
      if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || (!selected.length && draftChanges === draftSaved)) return;
      event.preventDefault();
      if (await persistDraft()) { leaving = true; location.assign(link.href); }
    });
  });
})();
