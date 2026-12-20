// npm install --prefix .venv/browser playwright
// Start Django, then run: node scripts/assessment-check.cjs
const {chromium} = require('../.venv/browser/node_modules/playwright');
const fs = require('fs');

function samplePdf() {
  const stream = 'BT /F1 20 Tf 50 760 Td (Percentages - control work) Tj 0 -40 Td /F1 14 Tf (1. Find 25% of 80.) Tj 0 -30 Td (2. Select the fraction equal to one half.) Tj 0 -30 Td (3. Explain your solution below.) Tj ET';
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>', `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`];
  let pdf = '%PDF-1.4\n'; const offsets = [0];
  objects.forEach((object, i) => { offsets.push(pdf.length); pdf += `${i + 1} 0 obj\n${object}\nendobj\n`; });
  const start = pdf.length;
  pdf += `xref\n0 6\n0000000000 65535 f \n${offsets.slice(1).map(n => String(n).padStart(10, '0') + ' 00000 n \n').join('')}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${start}\n%%EOF`;
  return Buffer.from(pdf);
}

(async () => {
  const edge = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
  const browser = await chromium.launch(fs.existsSync(edge) ? {executablePath: edge, headless: true} : {headless: true});
  const base = process.env.BASE_URL || 'http://127.0.0.1:8000';
  const teacher = await browser.newContext({viewport: {width: 1440, height: 1000}});
  const pupil = await browser.newContext({viewport: {width: 360, height: 800}});
  const page = await teacher.newPage();
  const student = await pupil.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  student.on('pageerror', e => errors.push(String(e)));
  const assert = (value, message) => { if (!value) throw new Error(message); };
  const fit = async (target, message) => assert(await target.evaluate(() => document.documentElement.scrollWidth <= innerWidth), message);
  fs.mkdirSync('artifacts', {recursive: true});
  const email = `assessment-browser-${Date.now()}@example.test`;
  fs.writeFileSync('artifacts/assessment-account.json', JSON.stringify({email}));
  await page.goto(base + '/accounts/signup/?next=/assessments/');
  await page.locator('#id_first_name').fill('Учитель тест');
  await page.locator('#id_email').fill(email);
  await page.locator('#id_password1').fill('Granite!Willow927$Lantern');
  await page.locator('#id_password2').fill('Granite!Willow927$Lantern');
  await page.getByRole('button', {name: 'Создать аккаунт'}).click();
  try { await page.waitForURL(base + '/assessments/'); }
  catch (error) {
    console.log('Registration check:', page.url(), await page.locator('.form-errors').allTextContents());
    await page.screenshot({path: 'artifacts/assessment-registration-failure.png', fullPage: true});
    throw error;
  }
  await page.getByRole('link', {name: '+ Создать контрольную', exact: true}).click();
  await page.locator('#id_title').fill('Дроби и проценты');
  await page.locator('#id_subject').fill('Математика');
  await page.locator('#id_grade').fill('6 класс');
  await page.locator('#id_instructions').fill('Решите задания. Запишите ход решения в последнем вопросе.');
  await page.locator('#id_file').setInputFiles({name: 'control.pdf', mimeType: 'application/pdf', buffer: samplePdf()});
  await page.locator('#id_questions-0-prompt').fill('Сколько будет 25% от 80?');
  await page.locator('#id_questions-0-kind').selectOption('short');
  await page.locator('#id_questions-0-correct_answer').fill('20');
  await page.locator('#id_questions-0-points').fill('3');
  await page.getByRole('button', {name: '+ Добавить задание'}).click();
  await page.locator('#id_questions-1-prompt').fill('Выберите дробь, равную половине');
  await page.locator('#id_questions-1-kind').selectOption('choice');
  await page.locator('#id_questions-1-options').fill('1/2\n1/3\n1/4');
  await page.locator('#id_questions-1-correct_answer').fill('1/2');
  await page.locator('#id_questions-1-points').fill('2');
  await page.getByRole('button', {name: '+ Добавить задание'}).click();
  await page.locator('#id_questions-2-prompt').fill('Объясните, как вы нашли процент числа');
  await page.locator('#id_questions-2-points').fill('5');
  await page.screenshot({path: 'artifacts/assessment-editor.png', fullPage: true});
  await page.getByRole('button', {name: 'Сохранить контрольную'}).click();
  await page.waitForURL(/\/assessments\/\d+\/$/);
  assert(await page.locator('.question-preview').count() === 3, 'Three questions saved');
  await page.locator('#id_group').fill('6 «А»');
  await page.getByRole('button', {name: 'Начать приём ответов'}).click();
  await page.waitForURL(/\/assessments\/rooms\/\d+\/$/);
  const roomUrl = page.url();
  const invite = await page.locator('#join-url').inputValue();
  await page.screenshot({path: 'artifacts/assessment-room-desktop.png', fullPage: true});
  await student.goto(invite);
  await fit(student, 'Join fits mobile');
  await student.locator('#id_participant').fill('Ученик 01');
  await student.getByRole('button', {name: 'Начать выполнение'}).click();
  await student.waitForURL(/\/assessments\/work\//);
  const workUrl = student.url();
  const fields = student.locator('.answer-field');
  await fields.nth(0).locator('input').fill('20');
  await fields.nth(1).locator('select').selectOption('1/2');
  await fields.nth(2).locator('textarea').fill('80 умножаем на 25 и делим на 100.');
  await student.getByRole('button', {name: 'Сохранить ответы', exact: true}).click();
  await student.getByRole('status').filter({hasText: 'Все ответы сохранены'}).waitFor();
  await student.reload();
  assert(await fields.nth(0).locator('input').inputValue() === '20', 'Autosave survives reload');
  await fit(student, 'Work fits mobile');
  await student.screenshot({path: 'artifacts/assessment-work-mobile.png', fullPage: true});
  await student.getByRole('button', {name: 'Сдать работу', exact: true}).click();
  await student.getByRole('heading', {name: 'Работа сдана'}).waitFor();
  await page.goto(roomUrl);
  assert((await page.locator('tbody').innerText()).includes('5 / 10'), 'Automatic score shown');
  await page.getByRole('link', {name: 'Проверить →'}).click();
  const scores = page.locator('input[type=number]');
  await scores.nth(2).fill('4');
  await page.getByRole('button', {name: 'Сохранить проверку'}).click();
  await page.waitForURL(roomUrl);
  assert((await page.locator('tbody').innerText()).includes('9 / 10'), 'Manual score shown');
  assert((await page.locator('tbody').innerText()).includes('Проверено'), 'Review complete');
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('link', {name: 'Скачать CSV'}).click();
  const download = await downloadPromise;
  await download.saveAs('artifacts/assessment-results.csv');
  assert(fs.readFileSync('artifacts/assessment-results.csv', 'utf8').includes('Ученик 01'), 'CSV contains participant');
  for (const width of [360, 768, 1440]) {
    await page.setViewportSize({width, height: 1000});
    await fit(page, `Room fits ${width}`);
    await page.getByRole('link', {name: '← К контрольной'}).click();
    await fit(page, `Overview fits ${width}`);
    await page.goto(base + '/assessments/');
    await fit(page, `Dashboard fits ${width}`);
    await page.goto(base + '/assessments/new/');
    await fit(page, `Editor fits ${width}`);
    await page.goto(roomUrl);
  }
  await page.getByRole('button', {name: 'Включить тёмную тему'}).click();
  await page.screenshot({path: 'artifacts/assessment-room-dark.png', fullPage: true});
  await page.getByRole('button', {name: 'Завершить приём работ'}).click();
  await page.waitForURL(roomUrl);
  assert(await page.locator('.room-code').count() === 0, 'Code hidden after closing');
  await student.goto(invite);
  await student.locator('#id_participant').fill('Повторный вход');
  await student.getByRole('button', {name: 'Начать выполнение'}).click();
  assert((await student.locator('.form-errors').allTextContents()).join(' ').includes('Код не найден'), 'Closed room rejects join');
  const stranger = await browser.newPage();
  assert((await stranger.goto(workUrl)).status() === 404, 'Attempt hidden from other browser');
  assert(errors.length === 0, 'No JS errors: ' + errors.join('; '));
  fs.writeFileSync('artifacts/assessment-browser-results.json', JSON.stringify({passed: true, email, jsErrors: errors, checks: ['registration', 'PDF upload', 'dynamic questions', 'launch', 'join', 'autosave', 'resume', 'submission', 'automatic grading', 'manual grading', 'CSV', 'mobile layout', 'dark theme', 'close', 'private attempts']}, null, 2));
  console.log(JSON.stringify({passed: true, email, jsErrors: errors.length}));
  await browser.close();
})().catch(error => { console.error(error); process.exit(1); });
