// Minimal headless-Chrome screenshot via the DevTools protocol (no npm deps).
// usage: node tools/shot.js <url> <out.png> <chrome.exe> [waitMs]
const { spawn } = require('child_process');
const fs = require('fs');

const [url, out, chromePath, waitMsArg, jsArg] = process.argv.slice(2);
const waitMs = Number(waitMsArg || 7000);
const port = 9300 + Math.floor(Math.random() * 300);

const proc = spawn(chromePath, [
  '--headless=new', '--disable-gpu', '--enable-unsafe-swiftshader',
  `--remote-debugging-port=${port}`, '--window-size=1680,1000',
  '--hide-scrollbars', '--no-first-run', '--no-default-browser-check',
  '--disable-extensions', '--mute-audio', 'about:blank',
], { stdio: 'ignore' });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function devtoolsTarget() {
  for (let i = 0; i < 80; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      const page = list.find((t) => t.type === 'page');
      if (page) return page.webSocketDebuggerUrl;
    } catch { /* not up yet */ }
    await sleep(150);
  }
  throw new Error('devtools did not start');
}

(async () => {
  const wsUrl = await devtoolsTarget();
  const ws = new WebSocket(wsUrl);
  let seq = 0;
  const pending = new Map();
  const logs = [];
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      pending.get(msg.id)(msg.result || {});
      pending.delete(msg.id);
      return;
    }
    if (msg.method === 'Runtime.consoleAPICalled') {
      logs.push(`[console.${msg.params.type}] ` +
        msg.params.args.map((a) => a.value ?? a.description ?? '').join(' '));
    }
    if (msg.method === 'Runtime.exceptionThrown') {
      logs.push(`[exception] ${msg.params.exceptionDetails.text} ` +
        (msg.params.exceptionDetails.exception?.description || ''));
    }
  };
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  const send = (method, params = {}) => new Promise((res) => {
    const id = ++seq;
    pending.set(id, res);
    ws.send(JSON.stringify({ id, method, params }));
  });

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Log.enable');
  const w = 1680; const h = 1000;
  await send('Emulation.setDeviceMetricsOverride', {
    width: w, height: h, deviceScaleFactor: 1, mobile: false,
  });
  await send('Page.navigate', { url });
  await sleep(waitMs);
  if (jsArg) {
    const res = await send('Runtime.evaluate', {
      expression: jsArg, awaitPromise: true, returnByValue: true,
    });
    if (res.exceptionDetails) logs.push(`[eval] ${res.exceptionDetails.text}`);
    await sleep(1800);
  }
  const shot = await send('Page.captureScreenshot', { format: 'png' });
  fs.writeFileSync(out, Buffer.from(shot.data, 'base64'));
  fs.writeFileSync(out.replace(/\.png$/, '.log.txt'), logs.join('\n') || '(no console output)');
  console.log(`saved ${out} (${fs.statSync(out).size} bytes)`);
  if (logs.length) console.log(logs.slice(0, 20).join('\n'));
  ws.close();
  proc.kill();
  process.exit(0);
})().catch((err) => {
  console.error('shot failed:', err.message);
  try { proc.kill(); } catch { /* ignore */ }
  process.exit(1);
});
