import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const backend = fileURLToPath(new URL('../backend/', import.meta.url));
const python = [join(backend, '.venv/bin/python'), join(backend, '../.venv/bin/python')].find(existsSync) || 'python3';
const root = mkdtempSync(join(tmpdir(), 'interview-e2e-'));
const options = {
  cwd: backend,
  stdio: 'inherit',
  env: {
    ...process.env,
    APP_ENV: 'development',
    DATABASE_URL: `sqlite:///${join(root, 'test.db')}`,
    LLM_PROVIDER: 'mock',
    GROQ_TRANSCRIPTION_ENABLED: 'false',
    AUTH_EMAIL_PROVIDER: 'disabled',
    AUTH_REQUIRE_VERIFIED_EMAIL: 'false',
    AUTH_REQUIRE_EXISTING_EMAIL_VERIFICATION: 'false',
    AUTH_COOKIE_SECURE: 'false',
    AUTH_COOKIE_SAMESITE: 'lax',
    AUTH_REQUIRE_ADMIN_MFA: 'false',
    ELEVENLABS_API_KEY: '',
    STORAGE_ENDPOINT: '',
    STORAGE_LOCAL_ROOT: join(root, 'uploads'),
  },
};
const seed = spawnSync(python, ['-c', `
from app.core.security import hash_password
from app.db.database import SessionLocal, engine
from app.db.models import Base
from app.db.models.user import User, UserRole

Base.metadata.create_all(bind=engine)
with SessionLocal() as db:
    db.add(User(email="e2e-admin@example.com", full_name="Browser Test Admin", role=UserRole.ADMIN,
                password_hash=hash_password("correct horse battery")))
    db.commit()
`], options);
if (seed.status !== 0) {
  if (seed.error) console.error(seed.error.message);
  rmSync(root, { recursive: true, force: true });
  process.exit(1);
}
const child = spawn(python, ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', process.env.E2E_PORT || '8010'], options);

for (const signal of ['SIGTERM', 'SIGINT']) process.once(signal, () => child.kill(signal));
child.on('error', error => console.error(error.message));
child.on('close', code => {
  rmSync(root, { recursive: true, force: true });
  process.exitCode = code ?? 1;
});
