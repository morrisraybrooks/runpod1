// The page, driven the way a person drives it. See playwright.config.js.
const { test, expect } = require('@playwright/test');
const fs = require('fs'), path = require('path');
const { execSync } = require('child_process');
const WS = path.join(process.env.QC_TEST_DIR, 'ws');
const read = f => fs.readFileSync(path.join(WS, f), 'utf8');

let errors;
test.beforeEach(async ({ page }) => {
  execSync('git checkout -q . && git clean -fdq', { cwd: WS });
  errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  if (process.env.CDN_DIR)
    await page.route('https://cdn.jsdelivr.net/npm/**', r => {
      const f = new URL(r.request().url()).pathname.replace('/npm/', '').replace(/@[\d.]+\//, '/');
      return r.fulfill({ path: path.join(process.env.CDN_DIR, f), headers: { 'access-control-allow-origin': '*' } });
    });
  await page.goto('/#t=testtoken');
  await expect(page.locator('#dot')).toHaveClass('on');
});
test.afterEach(() => expect(errors).toEqual([]));

const file = (page, name) => page.locator('#tree .open', { hasText: name });
const say = async (page, text) => { await page.fill('#input', text); await page.press('#input', 'Enter'); };
const finished = page => expect(page.locator('#send')).toBeVisible({ timeout: 15000 });

test('the token in the link logs in and leaves the address bar', async ({ page }) => {
  await expect(page.locator('#login')).toBeHidden();
  expect(page.url()).not.toContain('testtoken');
  await expect(page.locator('#modelName')).toHaveText('Qwen-Coder-Stand-in-Q8');
});

test('a wrong token is explained, and the right one gets in', async ({ page }) => {
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.fill('#loginToken', 'nope'); await page.press('#loginToken', 'Enter');
  await expect(page.locator('#loginErr')).toHaveText("That token didn't work.");
  await page.fill('#loginToken', 'testtoken'); await page.press('#loginToken', 'Enter');
  await expect(page.locator('#login')).toBeHidden();
  await expect(file(page, 'calc.py')).toBeVisible();
});

test('open, edit and save a file', async ({ page }) => {
  await file(page, 'calc.py').click();
  await expect(page.locator('.monaco-editor .view-lines')).toContainText('def');
  await expect(page.locator('#saveBtn')).toBeDisabled();
  await page.keyboard.press('Control+Home');
  await page.keyboard.type('# hello\n');
  await expect(page.locator('.tab .dirty')).toBeVisible();
  await page.keyboard.press('Control+s');
  await expect(page.locator('#toast')).toHaveText('Saved calc.py');
  expect(read('calc.py')).toBe('# hello\ndef add(a, b):\n    return a + b\n');
  await expect(page.locator('#changeCount')).toHaveText('1');
});

test('Windows line endings survive a save', async ({ page }) => {
  await file(page, 'src').click(); await file(page, 'main.cpp').click();
  await expect(page.locator('.monaco-editor .view-lines')).toContainText('main');
  await page.keyboard.press('Control+Home'); await page.keyboard.type('//');
  await page.click('#saveBtn');
  await expect(page.locator('#toast')).toHaveText('Saved main.cpp');
  expect(read('src/main.cpp')).toBe('//#include <iostream>\r\n\r\nint main() {\r\n    std::cout << "hi";\r\n}\r\n');
});

test('a save does not silently replace a newer version', async ({ page }) => {
  await file(page, 'calc.py').click();
  await expect(page.locator('.monaco-editor .view-lines')).toContainText('def');
  await page.keyboard.type('x');
  fs.writeFileSync(path.join(WS, 'calc.py'), 'newer\n');
  await page.click('#saveBtn');
  await expect(page.locator('#askTitle')).toHaveText('Replace the newer version?');
  await page.click('#askNo');
  expect(read('calc.py')).toBe('newer\n');
  await page.click('#saveBtn'); await page.click('#askYes');
  await expect(page.locator('#toast')).toHaveText('Saved calc.py');
  expect(read('calc.py')).toContain('xdef add');
});

test('files still open when the editor cannot be downloaded', async ({ page }) => {
  await page.route('**/monaco-editor**', r => r.abort());
  await file(page, 'calc.py').click();
  await expect(page.locator('#plain')).toHaveValue(/def add/);
  await page.fill('#plain', 'plain = 1\n'); await page.click('#saveBtn');
  await expect.poll(() => read('calc.py')).toBe('plain = 1\n');
});

test('a picture file is refused instead of opened as text', async ({ page }) => {
  await file(page, 'logo.png').click();
  await expect(page.locator('#toast')).toContainText('not a text file');
});

test('make, rename and delete a file', async ({ page }) => {
  await page.click('#addBtn'); await page.click('#menu >> text=New file');
  await page.fill('#newName', 'notes.txt'); await page.press('#newName', 'Enter');
  await expect(page.locator('.tab.cur')).toContainText('notes.txt');
  await page.click('[aria-label="More for notes.txt"]'); await page.click('#menu >> text=Rename or move');
  await page.fill('#askInput', 'todo.txt'); await page.click('#askYes');
  await expect(page.locator('.tab.cur')).toContainText('todo.txt');
  await page.click('[aria-label="More for todo.txt"]'); await page.click('#menu >> text=Delete');
  await page.click('#askYes');
  await expect(file(page, 'todo.txt')).toHaveCount(0);
  expect(fs.existsSync(path.join(WS, 'todo.txt'))).toBe(false);
});

test('a reply is laid out, and a reload keeps the chat', async ({ page }) => {
  await say(page, 'explain this'); await finished(page);
  const ai = page.locator('.ai');
  await expect(ai.locator('h4')).toHaveText('What it does');
  await expect(ai.locator('ol > li')).toHaveCount(2);
  await expect(ai.locator('ol > li ul > li')).toHaveCount(2);
  await expect(ai.locator('td').first()).toHaveText('calc.py');
  await expect(ai.locator('.code pre')).toContainText('def add(a: int');
  await expect(ai.locator('.code pre [class^=mtk]').first()).toBeVisible();
  await page.reload();
  await expect(page.locator('.me')).toHaveText('explain this');
  await expect(page.locator('.ai h4')).toHaveText('What it does');
});

test('the model edits a file you have open', async ({ page }) => {
  await file(page, 'calc.py').click();
  await expect(page.locator('.monaco-editor .view-lines')).toContainText('def');
  await say(page, 'edit it'); await finished(page);
  await expect(page.locator('details.step')).toHaveCount(3);
  await expect(page.locator('.step .diff .a').first()).toContainText('# checked');
  await expect(page.locator('details.step').nth(2)).toContainText('Done');
  await expect(page.locator('.ai')).toContainText('gives 5');
  await expect(page.locator('.monaco-editor .view-lines')).toContainText('checked');
  await page.click('[data-nav=changes]');
  await expect(page.locator('#changeList .a')).toContainText('# checked');
  await page.click('#undoBtn'); await page.click('#askYes');
  await expect(page.locator('#changeList')).toContainText('Nothing has changed');
  expect(read('calc.py')).not.toContain('checked');
});

test('Stop ends the reply, and the next message knows what was said', async ({ page, request }) => {
  await say(page, 'slow please');
  await expect(page.locator('.ai')).toContainText('word9 ');
  await page.click('#stop'); await finished(page);
  await expect(page.locator('.note')).toHaveText('Stopped.');
  await expect.poll(async () => (await (await request.get('http://127.0.0.1:8091/seen')).json()).at(-1)).toBe('hung up');
  await say(page, 'explain'); await finished(page);
  const sent = (await (await request.get('http://127.0.0.1:8091/seen')).json()).at(-1);
  expect(sent.map(m => m.role)).toEqual(['system', 'user', 'assistant', 'user']);
  expect(sent[2].content).toContain('word9 ');
});

const lastSeen = async request => (await (await request.get('http://127.0.0.1:8091/seen')).json()).at(-1);

test('Stop frees the model while it is writing a file', async ({ page, request }) => {
  await say(page, 'story');
  await expect(page.locator('#busyWhat')).toHaveText('Writing a file');
  await page.click('#stop'); await finished(page);
  await expect.poll(() => lastSeen(request), { timeout: 3000 }).toBe('hung up');
  expect(fs.existsSync(path.join(WS, 'story.md'))).toBe(false);
  await say(page, 'explain'); await finished(page);
  await expect(page.locator('.ai h4')).toBeVisible();
});

test('Stop frees the model before its first word', async ({ page, request }) => {
  await say(page, 'ponder');
  await expect.poll(async () => JSON.stringify(await lastSeen(request))).toContain('ponder');
  await page.click('#stop'); await finished(page);
  await expect.poll(() => lastSeen(request), { timeout: 3000 }).toBe('hung up');
});

test('Stop also ends the command that is running', async ({ page }) => {
  const running = () => execSync("pgrep -fc '^sleep 47.11' || true").toString().trim();
  await say(page, 'sleep');
  await expect.poll(running).toBe('1');
  await page.click('#stop');
  await expect.poll(running).toBe('0');
  await finished(page);
  await expect(page.locator('.step .tag')).toHaveText('Stopped');
  await say(page, 'explain'); await finished(page);      // the history is still valid
  await expect(page.locator('.ai h4')).toBeVisible();
});

test('a model error is shown in words, with a way to retry', async ({ page }) => {
  await say(page, 'break'); await finished(page);
  await expect(page.locator('.note.bad')).toContainText('the request is too long');
  await expect(page.locator('.note.bad button')).toHaveText('Try again');
});

test('HTML in a reply stays text', async ({ page }) => {
  await say(page, 'hostile'); await finished(page);
  await expect(page.locator('.ai')).toContainText('<img src=x');
  await expect(page.locator('.ai img, .ai a')).toHaveCount(0);
  expect(await page.evaluate(() => window.pwned)).toBeUndefined();
});

test('a picture reaches the model as a picture', async ({ page, request }) => {
  const png = await page.screenshot();
  await page.setInputFiles('#imgPick', { name: 'a.png', mimeType: 'image/png', buffer: png });
  await expect(page.locator('#pending img')).toBeVisible();
  await say(page, 'look'); await finished(page);
  const last = (await (await request.get('http://127.0.0.1:8091/seen')).json()).at(-1).at(-1);
  expect(last.content[0]).toEqual({ type: 'text', text: 'look' });
  expect(last.content[1].image_url.url).toMatch(/^data:image\/jpeg;base64,/);
});

test('the terminal is a real one', async ({ page }) => {
  await page.click('[data-nav=terminal]');
  await expect(page.locator('#termState')).toHaveText('Connected');
  const rows = page.locator('.xterm-rows');
  await page.keyboard.type('tty; echo size $(stty size); sleep 60\n');
  await expect(rows).toContainText('/dev/pts/');
  await expect(rows).not.toContainText('size 24 80');
  await page.keyboard.press('Control+c');
  await page.keyboard.type('echo back$((1+1))\n');
  await expect(rows).toContainText('back2');
  await page.keyboard.type('exit\n');
  await expect(page.locator('#termState')).toHaveText('Disconnected');
  await page.click('#termAgain');
  await expect(page.locator('#termState')).toHaveText('Connected');
});

test('settings save only what changed', async ({ page }) => {
  await page.click('#settingsBtn');
  await expect(page.locator('#setWorkspace')).toHaveValue(WS);
  await page.click('#setTest');
  await expect(page.locator('#setMsg')).toContainText('It works');
  await page.fill('#setBackend', 'http://127.0.0.1:9/v1'); await page.click('#setTest');
  await expect(page.locator('#setMsg')).toContainText('Nothing is answering');
  await page.fill('#setBackend', 'http://127.0.0.1:8091/v1');
  await page.fill('#setWorkspace', '/no/such/place'); await page.click('#setYes');
  await expect(page.locator('#setMsg')).toContainText('there is no folder');
  await page.fill('#setWorkspace', WS); await page.fill('#setSteps', '25');
  const sent = page.waitForRequest(r => r.url().endsWith('/api/config') && r.method() === 'POST');
  await page.click('#setYes');
  expect((await sent).postDataJSON()).toEqual({ max_steps: '25' });
  await expect(page.locator('#settings')).toBeHidden();
});

test('ready-made commands run without the model', async ({ page }) => {
  await page.click('#cmdBtn'); await page.click('#menu >> text=Where am I');
  await expect(page.locator('details.step')).toContainText('workspace: ' + WS);
});

test('a past chat can be opened again', async ({ page }) => {
  await say(page, 'explain this'); await finished(page);
  await page.click('#newChat');
  await expect(page.locator('#hello')).toBeVisible();
  await page.click('#pastBtn'); await page.click('#menu >> text=explain this');
  await expect(page.locator('.ai h4')).toBeVisible();
});

test('search finds files and folders at any depth', async ({ page }) => {
  fs.mkdirSync(path.join(WS, 'a/b/c/d/e/widgets'), { recursive: true });
  fs.writeFileSync(path.join(WS, 'a/b/c/d/e/widget.py'), 'w = 1\n');
  await page.fill('#filter', 'WIDGET');
  await expect(page.locator('#tree .row')).toHaveCount(2);
  await expect(file(page, 'widget.py')).toContainText('a/b/c/d/e');
  await file(page, 'widget.py').click();
  await expect(page.locator('.tab.cur')).toContainText('widget.py');
  await file(page, 'widgets').click();                  // a folder is shown in place
  await expect(page.locator('#filter')).toHaveValue('');
  await expect(page.locator('#tree .row.into .open[title="a/b/c/d/e/widgets"]')).toBeVisible();
  await page.fill('#filter', 'zzz');
  await expect(page.locator('#tree')).toContainText('No file or folder');
});

test('a new folder can be put anywhere by searching', async ({ page }) => {
  await page.click('#addBtn'); await page.click('#menu >> text=New folder');
  await page.fill('#newName', 'util');
  await page.fill('#newFind', 'main.c');                // a file stands for its folder
  await page.click('#newList >> text=main.cpp');
  await expect(page.locator('#newWhere')).toHaveText('src');
  await page.click('#create >> text=Create');
  await expect(page.locator('#tree .row.into .open')).toHaveAttribute('title', 'src/util');
  expect(fs.statSync(path.join(WS, 'src/util')).isDirectory()).toBe(true);
});

test('a folder on the computer can be found, used and taken off again', async ({ page }) => {
  const real = path.join(process.env.QC_TEST_DIR, 'home/Projects/robot arm');
  await page.click('#addBtn'); await page.click('#menu >> text=Add a folder from this computer');
  await expect(page.locator('#addYes')).toBeDisabled();
  await page.fill('#addFind', 'servo');                 // finding a file adds its folder
  await page.locator('#addList button', { hasText: 'servo.cpp' }).first().click();
  await expect(page.locator('#addPick')).toHaveText(real);
  await page.click('#addYes');
  await expect(page.locator('#tree .row.into')).toContainText('robot arm');
  await file(page, 'servo.cpp').click();
  await expect(page.locator('.monaco-editor .view-lines')).toContainText('angle');
  await page.keyboard.press('Control+Home'); await page.keyboard.type('// real');
  await page.keyboard.press('Control+s');
  await expect.poll(() => fs.readFileSync(path.join(real, 'servo.cpp'), 'utf8')).toBe('// realint angle = 90;\n');
  await page.click('[aria-label="More for robot arm"]'); await page.click('#menu >> text=Remove from this page');
  await expect(file(page, 'robot arm')).toHaveCount(0);
  expect(fs.existsSync(path.join(real, 'servo.cpp'))).toBe(true);
});

test('on a pod, a folder is uploaded and can be downloaded again', async ({ page }) => {
  await page.route('**/api/config', async r => r.fulfill({ json: { ...(await (await r.fetch()).json()), on_pod: true } }));
  await page.reload();
  const src = path.join(process.env.QC_TEST_DIR, 'send/game');
  fs.mkdirSync(path.join(src, 'lib'), { recursive: true }); fs.mkdirSync(path.join(src, 'node_modules'), { recursive: true });
  fs.writeFileSync(path.join(src, 'main.py'), 'go = 1\n'); fs.writeFileSync(path.join(src, 'lib/x.py'), 'x = 1\n');
  fs.writeFileSync(path.join(src, 'node_modules/big.js'), 'no');
  fs.mkdirSync(path.join(src, 'my-env/lib'), { recursive: true });
  fs.writeFileSync(path.join(src, 'my-env/pyvenv.cfg'), 'home = /usr'); fs.writeFileSync(path.join(src, 'my-env/lib/y.py'), 'no');
  fs.writeFileSync(path.join(src, '.hidden'), 'h'); fs.writeFileSync(path.join(src, 'empty \u00e9.txt'), '');
  await expect(page.locator('#where')).toHaveText('On the pod');
  await expect(page.locator('#podNote')).toBeVisible();
  await expect(async () => {
    await page.keyboard.press('Escape'); await page.click('#addBtn');
    await expect(page.locator('#menu')).toContainText('Upload a folder', { timeout: 500 });
  }).toPass();
  await page.setInputFiles('#dirPick', src);
  await expect(page.locator('#askBody')).toContainText('4 files');
  await expect(page.locator('#askBody')).toContainText('my-env');
  await page.click('#askYes');
  await expect(page.locator('#toast')).toHaveText('Uploaded game');
  expect(read('game/lib/x.py')).toBe('x = 1\n');
  expect(read('game/.hidden')).toBe('h'); expect(read('game/empty \u00e9.txt')).toBe('');
  expect(fs.existsSync(path.join(WS, 'game/node_modules'))).toBe(false);
  expect(fs.existsSync(path.join(WS, 'game/my-env'))).toBe(false);
  await page.click('[aria-label="More for game"]');
  const down = page.waitForEvent('download');
  await page.click('#menu >> text=Download as a zip');
  expect((await down).suggestedFilename()).toBe('game.zip');
});

test('a folder of thousands of files uploads quickly and shows its progress', async ({ page }) => {
  await page.route('**/api/config', async r => r.fulfill({ json: { ...(await (await r.fetch()).json()), on_pod: true } }));
  let n = 0;
  await page.route('**/api/upload_pack*', async r => {       // one drop, and the distance to a pod
    if (++n === 2) return r.abort();
    await new Promise(ok => setTimeout(ok, 150)); return r.continue();
  });
  await page.reload();
  const src = path.join(process.env.QC_TEST_DIR, 'send/big');
  for (let i = 0; i < 4000; i++) {
    if (i % 100 === 0) fs.mkdirSync(path.join(src, 'd' + i / 100), { recursive: true });
    fs.writeFileSync(path.join(src, 'd' + Math.floor(i / 100), i + '.txt'), 'file ' + i);
  }
  await page.setInputFiles('#dirPick', src);
  await page.click('#askYes');
  await expect(page.locator('#sendText')).toContainText(/Uploading big: [1-9][\d,]* of 4,000 files/);
  await expect(page.locator('#toast')).toHaveText('Uploaded big', { timeout: 15000 });
  await expect(page.locator('#sending')).toBeHidden();
  expect(read('big/d39/3999.txt')).toBe('file 3999');
  expect(execSync('find big -type f | wc -l', { cwd: WS }).toString().trim()).toBe('4000');
  await expect(page.locator('#tree .open[title="big/d0"]')).toBeVisible();
});

test('an upload can be stopped', async ({ page }) => {
  await page.route('**/api/upload_pack*', () => {});
  await page.setInputFiles('#upPick', [{ name: 'a.txt', mimeType: 'text/plain', buffer: Buffer.from('a') }]);
  await page.click('#sendStop');
  await expect(page.locator('#toast')).toContainText('0 of 1 file arrived');
  await expect(page.locator('#sending')).toBeHidden();
});

test('a question that failed still says so after a reload', async ({ page }) => {
  await say(page, 'break'); await finished(page);
  await page.reload();
  await expect(page.locator('.note.bad')).toContainText('got no answer');
  await expect(page.locator('.note.bad button')).toHaveText('Try again');
});

test('code is tested after the model changes it, and the person sees how it went', async ({ page }) => {
  fs.writeFileSync(path.join(WS, 'test_calc.py'),
    'import unittest\nfrom calc import add\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n');
  await say(page, 'make a mistake'); await finished(page);
  const runs = page.locator('.step', { hasText: 'Run the tests' });
  await expect(runs).toHaveCount(2);
  await expect(runs.nth(0).locator('.tag')).toHaveText('Failed');
  await expect(runs.nth(1).locator('.tag')).toHaveText('Passed');
  await expect(page.locator('.note')).toContainText('passed after the last change');
  expect(read('calc.py')).toContain('b + a');
});

test('a page the model makes is opened, and its pictures are shown', async ({ page }) => {
  test.skip(!process.env.CHROMIUM && !process.env.QWEN_BROWSER, 'needs a browser for the server');
  await say(page, 'make a webpage'); await finished(page);
  const look = page.locator('.step', { hasText: 'Look at the page' });
  await expect(look.locator('.tag')).toHaveText('No problems found');
  await expect(look.locator('img')).toHaveCount(2);
  await expect(look.locator('img').first()).toBeVisible();
  await expect(page.locator('.note').last()).toContainText('Opened hello.html at computer and phone size');
  await page.screenshot({ path: path.join(process.env.QC_TEST_DIR, 'look.png') });
});
