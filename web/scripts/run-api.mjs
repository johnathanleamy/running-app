// Starts the Python API with the virtual environment in ../api/.venv if it exists.
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const apiDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../api');
const venvPython = process.platform === 'win32'
  ? path.join(apiDir, '.venv', 'Scripts', 'python.exe')
  : path.join(apiDir, '.venv', 'bin', 'python');
const python = existsSync(venvPython) ? venvPython : (process.platform === 'win32' ? 'python' : 'python3');

// API_PORT picks the port (default 8001, so Google sign-in can use 8000). Keep in step with vite.config.ts.
const port = process.env.API_PORT || '8001';
if (!/^\d+$/.test(port) || Number(port) < 1 || Number(port) > 65535) {
  console.error(`API_PORT must be a port number from 1 to 65535, not "${port}".`);
  process.exit(1);
}

const child = spawn(python, ['-m', 'uvicorn', 'main:app', '--reload', '--port', port], {
  cwd: apiDir,
  stdio: 'inherit',
});
child.on('exit', (code) => process.exit(code ?? 0));
