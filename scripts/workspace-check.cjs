const {chromium} = require('../.venv/browser/node_modules/playwright');
const fs = require('fs');
const base = process.env.BASE_URL || 'http://127.0.0.1:8000';
const assert = (value, message) => { if (!value) throw new Error(message); };

(async () => {
  const edge = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
  const browser = await chromium.launch(fs.existsSync(edge) ? {executablePath: edge} : {});
  const teacher = await browser.newContext({viewport: {width: 1440, height: 1000}, reducedMotion: 'reduce'});
  const pupil = await browser.newContext({viewport: {width: 390, height: 844}, reducedMotion: 'reduce'});
  const outsider = await browser.newContext();
  const page = await teacher.newPage(), student = await pupil.newPage();
  const errors = [];
  [page, student].forEach(p => p.on('pageerror', error => errors.push(error.message)));
  const stamp = Date.now(), email = `workspace-browser-${stamp}@example.test`;
  const initialTitle = `Ночное занятие ${stamp}`;
  const title = initialTitle + ' · готово';
  fs.mkdirSync('artifacts', {recursive: true});
  fs.writeFileSync('artifacts/workspace-account.json', JSON.stringify({email}));
  await page.goto(base + '/assessments/studio/');
  const bank = JSON.parse(await page.locator('#task-bank-data').textContent());
  async function add(id) {
    const task = bank.find(item => item.id === id);
    await page.locator('#bank-search').fill(task.title);
    await page.locator(`[data-task-id="${id}"] .task-add`).click();
  }
  await add('m-add-1'); await add('l-order-2');
  await page.locator('#route-title').fill(initialTitle);
  await page.locator('#save-draft').click();
  await page.locator('#draft-status').filter({hasText: 'Сохранён на сайте'}).waitFor();
  const draftId = new URL(page.url()).searchParams.get('draft');
  assert(draftId, 'Guest draft has a real server ID');
  await page.reload();
  assert(await page.locator('#selected-tasks .selected-task').count() === 2, 'Selection survives refresh');
  assert(await page.locator('#route-title').inputValue() === initialTitle, 'Draft metadata survives refresh');
  assert((await outsider.request.get(base + '/assessments/studio/?draft=' + draftId)).status() === 404, 'Draft private to original session');
  // A real signup must preserve a guest draft across the session rotation.
  await page.locator('#build-form .build-button').click();
  await page.waitForURL(/\/accounts\/login\//);
  await page.getByRole('link', {name: 'Зарегистрироваться', exact: true}).click();
  await page.locator('#id_first_name').fill('Проверка улучшений');
  await page.locator('#id_email').fill(email);
  await page.locator('#id_password1').fill('Pine!Clear583$Lamp');
  await page.locator('#id_password2').fill('Pine!Clear583$Lamp');
  await page.getByRole('button', {name: 'Создать аккаунт'}).click();
  await page.waitForURL(/\/assessments\/studio\//);
  assert(await page.locator('#selected-tasks .selected-task').count() === 2, 'Guest draft claimed after signup');
  await page.goto(base + '/assessments/');
  await page.locator('.new-folder > summary').click();
  await page.locator('#folder-name').fill('Чтение ' + stamp);
  await page.getByRole('button', {name: 'Создать папку', exact: true}).click();
  await page.waitForURL(/folder=\d+/);
  const folderId = new URL(page.url()).searchParams.get('folder');
  await page.getByRole('link', {name: initialTitle, exact: true}).click();
  await page.locator('#route-folder').selectOption(folderId);
  await page.locator('#save-draft').click();
  await page.locator('#draft-status').filter({hasText: 'Сохранён на сайте'}).waitFor();
  const otherTab = await teacher.newPage();
  otherTab.on('pageerror', error => errors.push(error.message));
  await otherTab.goto(page.url());
  await page.locator('#route-title').fill(title);
  await page.locator('#save-draft').click();
  await page.locator('#draft-status').filter({hasText: 'Сохранён на сайте'}).waitFor();
  await otherTab.locator('#route-instructions').fill('Не должна затереть новые изменения');
  await otherTab.locator('#save-draft').click();
  await otherTab.locator('#draft-status').filter({hasText: 'другом окне'}).waitFor();
  assert(await otherTab.locator('#draft-reopen').isVisible(), 'Conflict offers saved version without overwriting');
  await otherTab.close();
  await page.reload();
  assert(await page.locator('#route-title').inputValue() === title, 'Stale editor did not overwrite newer title');
  // Preserve parsed Word questions even before they are selected.
  await page.getByRole('tab', {name: 'Из Word'}).click();
  const word = await (await teacher.request.get(base + '/assessments/studio/example.docx')).body();
  await page.locator('#word-file').setInputFiles({name: 'workspace.docx',mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',buffer: word});
  await page.getByRole('button', {name: 'Разобрать документ'}).click();
  await page.locator('#word-status').filter({hasText: 'Разобрано заданий: 4'}).waitFor();
  await page.locator('#save-draft').click();
  await page.locator('#draft-status').filter({hasText: 'Сохранён на сайте'}).waitFor();
  await page.reload();
  assert(await page.locator('#word-list .bank-card').count() === 4, 'Word review pool survives refresh');
  await page.locator('#clear-imported').click();
  await page.locator('#route-title').fill(title);
  await page.locator('#save-route').click();
  await page.waitForURL(/\/assessments\/\d+\/$/);
  const overviewUrl = page.url();
  assert(await page.locator('.question-preview').count() === 2, 'Only selected questions built');
  assert((await teacher.request.get(base + '/assessments/studio/?draft=' + draftId)).status() === 404, 'Consumed draft removed');
  assert(await page.locator('#work-folder').inputValue() === folderId, 'Folder saved with built route');
  const pdfUrl = await page.getByRole('link', {name: 'Рабочий лист · PDF ↓', exact: true}).getAttribute('href');
  const handout = await teacher.request.get(base + pdfUrl);
  const answers = await teacher.request.get(base + pdfUrl + '?answers=1');
  assert(handout.status() === 200 && answers.status() === 200, 'Both printable PDFs generated');
  fs.writeFileSync('artifacts/workspace-handout.pdf', await handout.body());
  fs.writeFileSync('artifacts/workspace-answers.pdf', await answers.body());
  assert((await handout.body()).subarray(0,5).toString() === '%PDF-', 'Printable handout is a PDF');
  assert((await outsider.request.get(base + pdfUrl, {maxRedirects:0})).status() === 302, 'Private printable files require login');
  await page.locator('#id_group').fill('Проверка живой ведомости');
  await page.getByRole('button', {name: 'Начать приём ответов'}).click();
  await page.waitForURL(/\/assessments\/rooms\/\d+\/$/);
  const roomUrl = page.url();
  await student.goto(await page.locator('#join-url').inputValue());
  await student.locator('#id_participant').fill('Проверка обновлений');
  await student.getByRole('button', {name: 'Начать выполнение'}).click();
  await student.waitForURL(/\/assessments\/work\//);
  const studentUrl = student.url();
  await student.locator('#player-focus').check();
  await student.locator('#player-large').check();
  assert(!await student.locator('.header').isVisible(), 'Focus mode hides surrounding navigation');
  await student.locator('.journey-question').first().getByRole('radio', {name:'5',exact:true}).check();
  await student.locator('#save-answers').click();
  await student.locator('#save-status').filter({hasText:'Все ответы сохранены'}).waitFor();
  await student.locator('#next-step').click();
  const order = student.locator('.journey-question').nth(1);
  const expected = bank.find(task => task.id === 'l-order-2').correct_answer.split('\n');
  for (let index=0;index<expected.length;index++) {
    let position = (await order.locator('.order-list li > span').allTextContents()).indexOf(expected[index]);
    while(position>index) { await order.locator('.order-list li').nth(position).getByRole('button',{name:/^Выше:/}).click();position--; }
  }
  await order.getByRole('button',{name:'Подтвердить порядок'}).click();
  await student.locator('#save-answers').click();
  await student.locator('#save-status').filter({hasText:'Все ответы сохранены'}).waitFor();
  await student.reload();
  assert(await student.locator('.journey-question').nth(1).isVisible(),'Last step restored after refresh');
  assert(await student.locator('#player-large').isChecked() && await student.locator('#player-focus').isChecked(),'Comfort settings survive refresh');
  await page.locator('#room-refresh').click();
  await page.locator('tbody').filter({hasText:'Ответов: 2 из 2'}).waitFor();
  assert(await page.locator('#room-active').innerText()==='1','Live active counter');
  // Do not submit unsaved work while the connection is unavailable.
  await pupil.setOffline(true);
  await student.locator('#previous-step').click();
  await student.locator('.journey-question').first().getByRole('radio',{name:'6',exact:true}).check();
  await student.locator('#next-step').click(); await student.locator('#next-step').click();
  await student.locator('#submit-work').click();
  await student.locator('#save-status').filter({hasText:'Ответы пока не отправлены'}).waitFor();
  assert(student.url()===studentUrl,'Offline submission keeps answers on the page');
  await pupil.setOffline(false);
  await student.locator('#save-answers').click();
  await student.locator('#save-status').filter({hasText:'Все ответы сохранены'}).waitFor();
  await student.locator('#review-links button').first().click();
  await student.locator('.journey-question').first().getByRole('radio',{name:'5',exact:true}).check();
  await student.locator('#save-answers').click();
  await student.locator('#save-status').filter({hasText:'Все ответы сохранены'}).waitFor();
  await student.locator('#next-step').click(); await student.locator('#next-step').click();
  await student.locator('#submit-work').click();
  await student.getByRole('heading',{name:'Работа сдана',exact:true}).waitFor();
  assert((await student.locator('.receipt-counts').innerText()).includes('2'),'Receipt confirms received answers');
  await student.screenshot({path:'artifacts/workspace-receipt-mobile.png',fullPage:true});
  await page.locator('#room-refresh').click();
  await page.locator('#room-submitted').filter({hasText:'1'}).waitFor();
  assert(await page.locator('#room-active').innerText()==='0','Live submission counter');
  assert(await page.locator('#room-mean').innerText()==='100%','Only graded results contribute to mean');
  await page.locator('.question-insights > summary').click();
  await page.screenshot({path:'artifacts/workspace-room-desktop.png',fullPage:true});
  await page.goto(base+'/assessments/?folder='+folderId+'&q='+encodeURIComponent('НОЧНОЕ'));
  assert(await page.locator('.work-card').count()===1,'Folder and Cyrillic search combine');
  assert(await page.locator('.draft-row').count()===0,'Final work leaves no duplicate draft');
  for(const theme of ['light','dark']) {
    await page.emulateMedia({colorScheme:theme});
    for(const width of [320,390,768,1440]) {
      await page.setViewportSize({width,height:900});
      for(const url of [base+'/assessments/',overviewUrl,roomUrl]) {
        await page.goto(url);
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'No overflow: '+theme+' '+width+' '+url);
      }
    }
  }
  await page.setViewportSize({width:390,height:844});
  await page.goto(base+'/assessments/');
  await page.screenshot({path:'artifacts/workspace-cabinet-mobile.png',fullPage:true});
  const noJs = await browser.newContext({javaScriptEnabled:false,storageState:await teacher.storageState()});
  const fallback = await noJs.newPage();
  await fallback.goto(roomUrl);
  assert(await fallback.locator('tbody').getByRole('link',{name:'Проверить →'}).isVisible(),'Room remains useful without JavaScript');
  assert(errors.length===0,'No JavaScript errors: '+errors.join('; '));
  fs.writeFileSync('artifacts/workspace-browser-results.json',JSON.stringify({passed:true,email,jsErrors:errors,
    checks:['guest draft','refresh','signup continuation','draft privacy','folders','two-editor conflict','Word review restore',
      'build consumes draft','private PDFs','live progress','comfort preferences','resume step','offline submit protection',
      'receipt','graded summary','search','320/390/768/1440','light/dark','no-JS room']},null,2));
  console.log('Workspace, drafts, PDFs, live classroom and accessible player checks passed.');
  await browser.close();
})().catch(error=>{console.error(error);process.exit(1)});
