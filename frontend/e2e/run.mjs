import { spawn, spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const root = path.dirname(frontend)
const backend = path.join(root, 'backend')
const python = path.join(root, '.venv', 'Scripts', 'python.exe')
const temp = mkdtempSync(path.join(tmpdir(), 'farming-e2e-'))
const db = path.join(temp, 'test.db').split(path.sep).join('/')
const env = { ...process.env, FARM_E2E_DATABASE: db, FARM_DATABASE_URL: 'sqlite:///' + db,
  FARM_API_PROXY: 'http://127.0.0.1:18000', PYTHONPATH: backend }
const children = []
function launch(file, args, cwd) {
  const child = spawn(file, args, { cwd, env, stdio: 'inherit', windowsHide: true })
  children.push(child)
  return child
}
async function ready(url) {
  for (let i = 0; i < 100; i++) {
    try { const r = await fetch(url); if (r.ok) return } catch {}
    await new Promise(resolve => setTimeout(resolve, 200))
  }
  throw new Error('Server did not start: ' + url)
}
try {
  const seed = spawnSync(python, ['tests/e2e_seed.py'], { cwd: backend, env, stdio: 'inherit' })
  if (seed.status !== 0) throw new Error('Test database setup failed')
  launch(python, ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '18000'], backend)
  await ready('http://127.0.0.1:18000/api/v1/health')
  launch(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1',
    '--port', '15173', '--strictPort'], frontend)
  await ready('http://127.0.0.1:15173')
  const test = launch(process.execPath, ['node_modules/@playwright/test/cli.js', 'test'], frontend)
  const code = await new Promise(resolve => test.on('exit', resolve))
  process.exitCode = code ?? 1
} finally {
  for (const child of children) if (child.exitCode === null) child.kill()
  // Only the directory created by mkdtemp above is removed.
  try { rmSync(temp, { recursive: true, force: true }) } catch {}
}
