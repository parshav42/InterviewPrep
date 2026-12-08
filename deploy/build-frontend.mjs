import { cp, mkdir, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const dist = join(root, 'dist');
let api;
try {
  api = new URL(process.env.INTERVIEW_API_BASE);
} catch {
  throw new Error('Set INTERVIEW_API_BASE to the Railway API URL, ending in /api.');
}
const localHttp = process.env.VERCEL !== '1' && api.protocol === 'http:' &&
  ['localhost', '127.0.0.1'].includes(api.hostname);
if ((!localHttp && api.protocol !== 'https:') || !/^[a-z0-9.-]+$/i.test(api.hostname) ||
    api.username || api.password || api.search || api.hash ||
    !['/', '/api', '/api/'].includes(api.pathname)) {
  throw new Error('INTERVIEW_API_BASE must be an HTTPS origin or HTTPS URL ending in /api.');
}

const policy = [
  "default-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  `connect-src 'self' ${api.origin} https://api.razorpay.com https://lumberjack.razorpay.com https://checkout.razorpay.com https://cdn.razorpay.com`,
  "img-src 'self' data: blob: https://*.razorpay.com",
  "media-src 'self' blob:",
  "script-src 'self' https://checkout.razorpay.com https://cdn.razorpay.com",
  "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.razorpay.com",
  "font-src 'self' https://fonts.gstatic.com data:",
  'frame-src https://api.razorpay.com https://checkout.razorpay.com',
].join('; ');

await rm(dist, { recursive: true, force: true });
await mkdir(join(dist, 'js'), { recursive: true });
await cp(join(root, 'css'), join(dist, 'css'), { recursive: true, filter: file => !file.endsWith('.md') });
await cp(join(root, 'favicon.svg'), join(dist, 'favicon.svg'));
await cp(join(root, 'admin.js'), join(dist, 'admin.js'));

for (const file of await readdir(join(root, 'js'))) {
  if (/\.(m?js)$/.test(file) && !/\.test\.m?js$/.test(file)) {
    await cp(join(root, 'js', file), join(dist, 'js', file));
  }
}
await writeFile(join(dist, 'js', 'runtime-config.mjs'),
  `export const interviewApiBase = ${JSON.stringify(`${api.origin}/api`)};\n`);

for (const file of ['index.html', 'admin.html']) {
  const html = await readFile(join(root, file), 'utf8');
  const secured = html.replace(/<meta charset="UTF-8"\s*\/?\s*>/i,
    tag => `${tag}\n  <meta http-equiv="Content-Security-Policy" content="${policy}">`);
  await writeFile(join(dist, file), secured);
}
