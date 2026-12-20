const {chromium} = require('../.venv/browser/node_modules/playwright');
const fs = require('fs');
const base = process.env.BASE_URL || 'http://127.0.0.1:8000';
const assert = (value, message) => { if (!value) throw new Error(message); };

(async () => {
  const edge = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
  const browser = await chromium.launch(fs.existsSync(edge) ? {executablePath: edge} : {});
  const teacher = await browser.newContext({viewport: {width: 1440, height: 1000}, reducedMotion: 'reduce'});
  const pupil = await browser.newContext({viewport: {width: 360, height: 850}, reducedMotion: 'reduce'});
  const visitor = await browser.newContext({viewport: {width: 1440, height: 1000}, reducedMotion: 'no-preference'});
  const page = await teacher.newPage(), student = await pupil.newPage(), guest = await visitor.newPage();
  const errors = [];
  [page, student, guest].forEach(p => p.on('pageerror', e => errors.push(String(e))));
  const stamp = Date.now(), email = `studio-browser-${stamp}@example.test`;
  fs.mkdirSync('artifacts', {recursive: true});
  const history = fs.existsSync('artifacts/studio-accounts.json') ? JSON.parse(fs.readFileSync('artifacts/studio-accounts.json')) : [];
  if (fs.existsSync('artifacts/studio-account.json')) history.push(JSON.parse(fs.readFileSync('artifacts/studio-account.json')).email);
  history.push(email);
  fs.writeFileSync('artifacts/studio-accounts.json', JSON.stringify([...new Set(history)]));
  fs.writeFileSync('artifacts/studio-account.json', JSON.stringify({email}));
  await guest.goto(base + '/assessments/studio/');
  const bank = JSON.parse(await guest.locator('#task-bank-data').textContent());
  assert(bank.length >= 150, 'At least 150 real task records');
  assert(new Set(bank.map(task => task.id)).size === bank.length, 'Unique task IDs');
  await guest.locator('#bank-search').fill('СЛОГИ');
  assert(await guest.locator('#bank-list .bank-card').count() === 8, 'Bank Cyrillic search');
  await guest.locator('#only-visual').check();
  assert(await guest.locator('#bank-list .bank-card').count() === 0, 'Bank filters combine');
  await guest.locator('#only-visual').uncheck();
  await guest.locator('#bank-search').fill('');
  await guest.screenshot({path: 'artifacts/studio-bank-desktop.png', fullPage: true});
  await guest.goto(base + '/assessments/demo/');
  const first = guest.locator('.journey-question').first();
  await first.locator('.scene-replay').click();
  await first.locator('.visual-scene.scene-played').waitFor();
  assert(await first.locator('.visual-scene').evaluate(el => el.classList.contains('scene-played')), 'Scene joins groups');
  assert(await first.locator('.scene-object').count() === 5, 'Scene reflects task numbers');
  await first.locator('.scene-object').first().click();
  assert((await first.locator('.scene-counter').textContent()).includes('1'), 'Tokens can be counted manually');
  await guest.locator('#player-motion').check();
  assert(await guest.locator('.player-shell').evaluate(el => el.classList.contains('motion-off')), 'Manual motion control');
  await first.getByRole('radio', {name: '5', exact: true}).check();
  await first.getByRole('button', {name: 'Проверить ответ'}).click();
  await first.locator('.demo-feedback[data-correct=true]').waitFor();
  await guest.locator('#player-large').check();
  await guest.screenshot({path: 'artifacts/studio-demo-desktop.png', fullPage: true});
  await guest.locator('#next-step').click();
  const subtraction = guest.locator('.journey-question').nth(1);
  await subtraction.locator('.scene-replay').click();
  await subtraction.locator('.visual-scene.scene-played').waitFor();
  assert(await subtraction.locator('.can-remove').count() === 3, 'Subtraction removes the right number of tokens');
  assert(await subtraction.locator('.can-remove').first().evaluate(el => getComputedStyle(el).opacity) === '0.18', 'Subtraction keeps remaining tokens distinct without motion');
  // Real teacher setup with CSRF, then build a mixed route through the UI.
  await page.goto(base + '/accounts/signup/');
  await page.locator('#id_first_name').fill('Проверка мастерской');
  await page.locator('#id_email').fill(email);
  await page.locator('#id_password1').fill('Studio-browser-test-923!');
  await page.locator('#id_password2').fill('Studio-browser-test-923!');
  await page.getByRole('button', {name: 'Создать аккаунт'}).click();
  await page.waitForURL(base + '/assessments/');
  await page.goto(base + '/assessments/studio/');
  async function add(id) {
    const task = bank.find(task => task.id === id);
    await page.locator('#bank-search').fill(task.title);
    const card = page.locator(`[data-task-id="${id}"]`);
    await card.getByRole('button', {name: /^Добавить:/}).click();
  }
  await add('m-add-1'); await add('l-order-2'); await add('r-read-1');
  await page.locator('#selected-tasks .selected-task').nth(2).getByRole('button', {name: /^Выше:/}).click();
  assert((await page.locator('#selected-tasks .selected-title').nth(1).textContent()).includes('Маленькая история'), 'Selection reorder');
  await page.locator('#selected-tasks .selected-title').nth(0).click();
  await page.locator('#task-hint').fill('Сосчитай все звёзды после показа.');
  await page.locator('#task-edit-form').getByRole('button', {name: 'Готово', exact: true}).click();
  await page.getByRole('tab', {name: 'Из Word'}).click();
  const sample = await (await teacher.request.get(base + '/assessments/studio/example.docx')).body();
  await page.locator('#word-file').setInputFiles({name: 'sample.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', buffer: sample});
  await page.getByRole('button', {name: 'Разобрать документ'}).click();
  await page.locator('#word-status').filter({hasText: 'Разобрано заданий: 4'}).waitFor();
  await page.locator('#word-list .bank-card').nth(3).getByRole('button', {name: /^Добавить:/}).click();
  await page.locator('#route-title').fill(`Живой маршрут ${stamp}`);
  await page.screenshot({path: 'artifacts/studio-word-and-selection.png', fullPage: true});
  await page.getByRole('button', {name: 'Сохранить маршрут'}).click();
  await page.waitForURL(/\/assessments\/\d+\/$/);
  const overviewUrl = page.url();
  assert(await page.locator('.question-preview').count() === 4, 'Four selected/imported questions saved');
  assert(!await page.getByRole('link', {name: 'Открыть прикреплённый файл'}).count(), 'Word with keys is not attached to student work');
  await page.getByRole('link', {name: 'Редактировать', exact: true}).click();
  assert((await page.locator('textarea[id$="-correct_answer"]').nth(2).inputValue()).split('\n').length === 4, 'Standard editor preserves sequence answer boundaries');
  await page.getByRole('button', {name: 'Сохранить контрольную'}).click();
  await page.waitForURL(overviewUrl);
  await page.getByRole('link', {name: 'Посмотреть как ученик'}).click();
  await page.waitForURL(/\/assessments\/\d+\/preview\/$/);
  await page.locator('.player-mode').filter({hasText: 'Предпросмотр'}).waitFor();
  assert(await page.locator('.journey-question:visible').count() === 1, 'Teacher preview shows one step');
  await page.goto(overviewUrl);
  await page.locator('#id_group').fill('Наш класс');
  await page.getByRole('button', {name: 'Начать приём ответов'}).click();
  await page.waitForURL(/\/assessments\/rooms\/\d+\/$/);
  const roomUrl = page.url(), invite = await page.locator('#join-url').inputValue();
  await student.goto(invite);
  await student.locator('#id_participant').fill('Путешественник');
  await student.getByRole('button', {name: 'Начать выполнение'}).click();
  await student.waitForURL(/\/assessments\/work\//);
  const workUrl = student.url();
  assert(await student.locator('#work-timer').count() === 0, 'Untimed route has no deadline clock');
  assert(!(await student.content()).includes('correct_answer'), 'No private answer keys in student markup');
  await student.locator('#work-form').evaluate(form => form.requestSubmit());
  await student.locator('#player-review').waitFor({state: 'visible'});
  await student.locator('#back-to-steps').click();
  await student.locator('.journey-question').nth(0).getByRole('radio', {name: '5', exact: true}).check();
  await student.locator('#next-step').click();
  await student.locator('.journey-question').nth(1).getByRole('radio', {name: 'Красный', exact: true}).check();
  await student.locator('#next-step').click();
  const orderQuestion = student.locator('.journey-question').nth(2);
  const expected = bank.find(task => task.id === 'l-order-2').correct_answer.split('\n');
  for (let index = 0; index < expected.length; index++) {
    let values = await orderQuestion.locator('.order-list li>span').allTextContents();
    let position = values.indexOf(expected[index]);
    while (position > index) { await orderQuestion.locator('.order-list li').nth(position).getByRole('button', {name: /^Выше:/}).click(); position--; }
  }
  await orderQuestion.getByRole('button', {name: 'Подтвердить порядок'}).click();
  await student.locator('#next-step').click();
  await student.locator('.journey-question').nth(3).locator('textarea').fill('Мне нравится замечать облака и деревья.');
  await student.getByRole('button', {name: 'Сохранить ответы', exact: true}).click();
  await student.locator('#save-status').filter({hasText: 'Все ответы сохранены'}).waitFor();
  await student.reload();
  assert(await student.locator('.journey-question').nth(3).isVisible(), 'Last student step survives reload');
  await student.locator('#step-navigation button').nth(0).click();
  assert(await student.locator('.journey-question').nth(0).getByRole('radio', {name: '5', exact: true}).isChecked(), 'Journey answers survive reload');
  await student.locator('#step-navigation button').nth(3).click();
  assert((await student.locator('.journey-question').nth(3).locator('textarea').inputValue()).includes('облака'), 'Free answer restored');
  await student.screenshot({path: 'artifacts/studio-work-mobile.png', fullPage: true});
  await student.locator('#next-step').click();
  await student.locator('#review-summary').filter({hasText: '4 из 4'}).waitFor();
  await pupil.storageState({path: 'artifacts/studio-student-state.json'});
  await student.getByRole('button', {name: 'Сдать работу', exact: true}).click();
  try { await student.getByRole('heading', {name: 'Работа сдана'}).waitFor({timeout: 10000}); }
  catch (error) { await student.screenshot({path: 'artifacts/studio-submit-failure.png', fullPage: true}); console.log(await student.locator('#work-form').evaluate(form => ({valid:form.checkValidity(), version:form.querySelector('[name=version]').value, status:document.getElementById('save-status').textContent, busy:form.getAttribute('aria-busy'), invalid:[...form.elements].filter(el=>el.validity&&!el.validity.valid).map(el=>el.name)}))); throw error; }
  await page.goto(roomUrl);
  assert((await page.locator('tbody').textContent()).includes('3 / 4'), 'Server grades scene/reading/order answers');
  await page.getByRole('link', {name: 'Проверить →'}).click();
  await page.locator('input[type=number]').nth(3).fill('1');
  await page.getByRole('button', {name: 'Сохранить проверку'}).click();
  await page.waitForURL(roomUrl);
  assert((await page.locator('tbody').textContent()).includes('4 / 4'), 'Teacher completes review');
  // Two real tabs must not silently overwrite each other's answer snapshot.
  await page.goto(overviewUrl);
  await page.locator('#id_group').fill('Проверка двух вкладок');
  await page.getByRole('button', {name: 'Начать приём ответов'}).click();
  await page.waitForURL(/\/assessments\/rooms\/\d+\/$/);
  await student.goto(await page.locator('#join-url').inputValue());
  await student.locator('#id_participant').fill('Путешественник');
  await student.getByRole('button', {name: 'Начать выполнение'}).click();
  await student.waitForURL(/\/assessments\/work\//);
  const secondTab = await pupil.newPage();
  await secondTab.goto(student.url());
  await secondTab.locator('.journey-question').first().getByRole('radio', {name: '5', exact: true}).check();
  await secondTab.getByRole('button', {name: 'Сохранить ответы', exact: true}).click();
  await secondTab.locator('#save-status').filter({hasText: 'Все ответы сохранены'}).waitFor();
  await student.locator('.journey-question').first().getByRole('radio', {name: '6', exact: true}).check();
  await student.getByRole('button', {name: 'Сохранить ответы', exact: true}).click();
  await student.locator('#save-status').filter({hasText: 'другой вкладке'}).waitFor();
  await student.reload();
  assert(await student.locator('.journey-question').first().getByRole('radio', {name: '5', exact: true}).isChecked(), 'Stale tab cannot overwrite newer server answer');
  await secondTab.close();
  // Every new surface fits on phones, tablets and desktop, in both themes.
  const fit = async p => assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `No overflow: ${p.url()}`);
  for (const scheme of ['light', 'dark']) {
    await guest.emulateMedia({colorScheme: scheme, reducedMotion: 'reduce'});
    await page.emulateMedia({colorScheme: scheme});
    for (const width of [360, 768, 1440]) {
      await guest.setViewportSize({width, height: 900}); await page.setViewportSize({width, height: 900});
      for (const path of ['/assessments/studio/', '/assessments/demo/']) { await guest.goto(base + path); await fit(guest); }
      await page.goto(overviewUrl.replace(/\/$/, '/preview/')); await fit(page);
    }
  }
  await guest.setViewportSize({width: 360, height: 900});
  await guest.goto(base + '/assessments/demo/');
  await guest.screenshot({path: 'artifacts/studio-demo-dark-mobile.png', fullPage: true});
  await guest.goto(base + '/assessments/studio/');
  await guest.locator('.bank-card').first().getByRole('button', {name: /^Добавить:/}).click();
  await guest.locator('#mobile-builder-shortcut').click();
  assert(await guest.locator('#route-title').isVisible(), 'Mobile shortcut reaches builder');
  await guest.screenshot({path: 'artifacts/studio-builder-dark-mobile.png', fullPage: true});
  const noJs = await browser.newContext({javaScriptEnabled: false});
  const fallback = await noJs.newPage();
  await fallback.goto(base + '/assessments/demo/');
  assert(await fallback.locator('.journey-question:visible').count() === 4, 'No-JS player keeps all tasks visible');
  assert(await fallback.locator('textarea[data-order-options]').isVisible(), 'No-JS sequence has text fallback');
  assert((await visitor.request.get(workUrl)).status() === 404, 'Private attempt remains session-bound');
  assert(errors.length === 0, 'No JS errors: ' + errors.join('; '));
  fs.writeFileSync('artifacts/studio-browser-results.json', JSON.stringify({passed: true, email, bankCount: bank.length, jsErrors: errors,
    checks: ['bank search and filters', 'addition and subtraction scenes', 'manual counting', 'motion and large type', 'demo server check', 'selection and reorder',
      'edit', 'DOCX import', 'draft review', 'build', 'no answer-key attachment', 'teacher preview', 'student journey', 'order controls',
      'autosave and reload', 'review before submit', 'server grading', 'teacher review', 'two-tab conflict', '360/768/1440', 'light/dark', 'no-JS fallback']}, null, 2));
  console.log('Workshop, Word import and student journey checks passed.');
  await browser.close();
})().catch(error => { console.error(error); process.exit(1); });
