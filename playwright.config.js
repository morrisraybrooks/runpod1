// Starts a stand-in model and the real server on a throwaway workspace.
//   npx playwright test
// PYTHON        interpreter with requirements.txt installed (default .venv)
// CDN_DIR       a node_modules folder to serve the editor and terminal from,
//               for machines that cannot reach cdn.jsdelivr.net
const fs = require('fs'), os = require('os'), path = require('path');
const { execSync } = require('child_process');
const py = process.env.PYTHON || path.join(__dirname, '.venv/bin/python');

// Workers load this file too, and must see the same folder.
if (!process.env.QC_TEST_DIR) {
  const dir = process.env.QC_TEST_DIR = fs.mkdtempSync(path.join(os.tmpdir(), 'qc-page-'));
  const repo = path.join(dir, 'ws');
  fs.mkdirSync(path.join(repo, 'src'), { recursive: true });
  const mine = path.join(dir, 'home/Projects/robot arm');
  fs.mkdirSync(mine, { recursive: true });
  fs.writeFileSync(path.join(mine, 'servo.cpp'), 'int angle = 90;\n');
  fs.writeFileSync(path.join(repo, 'calc.py'), 'def add(a, b):\n    return a + b\n');
  fs.writeFileSync(path.join(repo, 'src/main.cpp'), '#include <iostream>\r\n\r\nint main() {\r\n    std::cout << "hi";\r\n}\r\n');
  fs.writeFileSync(path.join(repo, '.gitignore'), '__pycache__/\n');
  fs.writeFileSync(path.join(repo, 'README.md'), '# Demo\n');
  fs.writeFileSync(path.join(repo, 'logo.png'), Buffer.from([137, 80, 78, 71, 0, 1, 2]));
  execSync('git init -q -b work && git add -A && git -c user.name=t -c user.email=t@example.com commit -qm start', { cwd: repo });
}
const dir = process.env.QC_TEST_DIR;

module.exports = {
  testDir: './tests',
  testMatch: '*.spec.js',
  workers: 1,
  use: {
    baseURL: 'http://127.0.0.1:8090',
    viewport: { width: 1440, height: 900 },
    launchOptions: process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {},
  },
  webServer: [
    { command: `"${py}" tests/fake_model.py 8091`, url: 'http://127.0.0.1:8091/props' },
    { command: `"${py}" server.py`, url: 'http://127.0.0.1:8090/',
      env: { ...process.env, QWEN_PORT: '8090', QWEN_TOKEN: 'testtoken', QWEN_WORKSPACE: path.join(dir, 'ws'),
             QWEN_BASE_URL: 'http://127.0.0.1:8091/v1', QWEN_BACKEND_FILE: path.join(dir, 'backend'),
             QWEN_BACKUP_DIR: path.join(dir, 'backups'), QWEN_FOLDERS_FILE: path.join(dir, 'folders.json'),
             HOME: path.join(dir, 'home'), QWEN_BROWSER: process.env.QWEN_BROWSER || process.env.CHROMIUM || '', RUNPOD_POD_ID: '' } },
  ],
};
