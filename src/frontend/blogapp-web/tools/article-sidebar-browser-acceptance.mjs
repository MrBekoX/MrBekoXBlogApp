/**
 * Real Next.js article layout acceptance with the local IDE fixture.
 *
 * In one terminal:
 *   IDE_MOCK_API_PORT=5117 node tools/ide-mock-api.mjs
 * In another:
 *   API_URL=http://127.0.0.1:5117/api/v1 REWRITE_URL=http://127.0.0.1:5117 \
 *     NEXT_PUBLIC_API_URL=/api/v1 NEXT_PUBLIC_SIGNALR_URL= npm run dev -- --hostname 127.0.0.1 --port 3015
 * Then:
 *   node tools/article-sidebar-browser-acceptance.mjs http://127.0.0.1:3015
 *
 * CHROME_BIN can select a locally installed Chrome or Chromium executable.
 */
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { mkdtemp } from 'node:fs/promises';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { connectCdp } from './agent-cdp.mjs';
import { launchIsolatedChrome } from './isolated-chrome.mjs';

const appUrl = new URL(process.argv[2] ?? 'http://127.0.0.1:3015');
assert(appUrl.protocol === 'http:' && appUrl.hostname === '127.0.0.1' && appUrl.port
  && !appUrl.username && !appUrl.password && appUrl.pathname === '/' && !appUrl.search && !appUrl.hash,
  'A loopback HTTP origin for the Next.js fixture is required.');
const appOrigin = appUrl.origin;
const require = createRequire(import.meta.url);
const ws = require('ws');
const WebSocket = ws.WebSocket ?? ws;
const chromeBin = [process.env.CHROME_BIN, '/usr/bin/chromium', '/usr/bin/google-chrome',
  '/usr/bin/google-chrome-stable', '/opt/google/chrome/chrome'].find(candidate => candidate && existsSync(candidate));
assert(chromeBin, 'Install Chrome/Chromium or provide CHROME_BIN.');
const browser = await launchIsolatedChrome({ executablePath: chromeBin,
  profilePath: await mkdtemp(path.join(os.tmpdir(), 'mrbekox-sidebar-chrome-')) });
let cdp;
try {
  const response = await fetch(browser.origin + '/json/new?about:blank', { method: 'PUT' });
  const target = await response.json();
  cdp = await connectCdp(WebSocket, target.webSocketDebuggerUrl, 5000, browser.origin);
  await cdp.send('Page.enable');
  await cdp.send('Fetch.enable', { patterns: [{ urlPattern: '*', requestStage: 'Request' }] });
  cdp.on('Fetch.requestPaused', ({ request, requestId }) => {
    const allowed = request.url.startsWith(appOrigin + '/') || request.url.startsWith('data:');
    void (allowed ? cdp.send('Fetch.continueRequest', { requestId })
      : cdp.send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' })).catch(() => {});
  });
  const tabs = 'Array.from(document.querySelectorAll("[role=tab]"))';
  const infoTab = tabs + '.find(el => el.textContent.trim() === "INSPECTORS & INFO")';
  const agentTab = tabs + '.find(el => el.textContent.trim() === "AI Agent")';
  const query = (selector) => 'document.querySelector(' + JSON.stringify(selector) + ')';
  const agent = query('[data-testid="agent-panel"]');
  const textArea = query('[data-testid="agent-panel"] textarea');
  const log = query('[data-testid="agent-panel"] [role="log"]');
  const outline = query('[data-testid="ide-outline"]');
  const visible = (expression) => 'Boolean((' + expression + ')?.checkVisibility({ visibilityProperty: true }))';
  const selected = (expression) => '(' + expression + ')?.getAttribute("aria-selected") === "true"';

  const waitFor = async (expression, label) => {
    const deadline = Date.now() + 30000;
    while (Date.now() < deadline) {
      if (await cdp.evaluate(expression)) return;
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    const details = await cdp.evaluate(`({ title: document.title, tabs: ${tabs}.map(el => [el.textContent, el.getAttribute("aria-selected")]), h1: document.querySelector('h1')?.textContent ?? null })`);
    throw new Error(label + ': ' + JSON.stringify(details));
  };
  const click = async (expression, label) => {
    await waitFor(visible(expression), label);
    const { x, y } = await cdp.evaluate(`(() => {
      const button = ${expression};
      button.scrollIntoView({ block: "nearest" });
      const { x, y, width, height } = button.getBoundingClientRect();
      return { x: x + width / 2, y: y + height / 2 };
    })()`);
    await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 });
    await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 });
  };
  const dimensions = (width, height, mobile) => cdp.send('Emulation.setDeviceMetricsOverride',
    { width, height, deviceScaleFactor: 1, mobile });
  const navigate = (route) => cdp.send('Page.navigate', { url: appOrigin + route }, 30000);

  await dimensions(1366, 900, false);
  await navigate('/posts/ide-outline-demo');
  await waitFor(selected(infoTab) + ' && ' + visible(outline), 'Desktop shows selected Inspector and article outline');
  assert.equal(await cdp.evaluate(visible(agent)), false, 'Agent must start hidden');
  assert.equal(await cdp.evaluate('document.querySelector("article [data-testid=agent-panel]") === null'), true,
    'Agent must be outside the article');
  await click(agentTab, 'Visible desktop Agent tab');
  await waitFor(selected(agentTab) + ' && ' + visible(textArea), 'Desktop Agent selected with composer');
  assert.equal(await cdp.evaluate(visible(outline)), false, 'Outline content removed from the selected tab');
  assert.equal(await cdp.evaluate('Boolean((' + agent + ')?.closest("[role=tabpanel]"))'), true,
    'Right sidebar chat belongs to its selected tab panel');
  assert.equal(await cdp.evaluate(
    '(' + agent + ').getBoundingClientRect().left >= document.querySelector("main").getBoundingClientRect().right',
  ), true, 'Desktop sidebar is beside the article editor');
  await click(textArea, 'Desktop composer');
  await cdp.send('Input.insertText', { text: 'Unsent draft remains' });
  await waitFor('(' + textArea + ')?.value === "Unsent draft remains"', 'Desktop draft typed');
  await click(infoTab, 'Desktop Inspector selected again');
  await waitFor(selected(infoTab) + ' && ' + visible(outline), 'Outline still accessible');
  await cdp.evaluate(`(() => {
    const content = document.createElement('div');
    content.style.height = '2000px';
    content.dataset.testid = 'hidden-agent-update';
    (${log}).append(content);
  })()`);
  await click(agentTab, 'Switch back to Desktop Agent');
  await waitFor('(' + textArea + ')?.value === "Unsent draft remains"', 'Desktop draft kept across tab switch');
  await waitFor(`(() => {
    const { scrollHeight, scrollTop, clientHeight } = ${log};
    return clientHeight > 0 && scrollTop > 0 && scrollHeight - scrollTop - clientHeight < 2;
  })()`, 'Agent follows new content received while hidden');
  await cdp.evaluate(`${query('[data-testid="hidden-agent-update"]')}.remove()`);
  console.log('Desktop sidebar tabs, outline, chat draft and hidden update scroll verified.');

  await click(query('a[href="/posts/docker-tips"]'), 'Open the second fixture article from the explorer');
  await waitFor('document.querySelector("h1")?.textContent?.includes("Docker İpuçları")',
    'The second fixture article loaded');
  await waitFor(selected(infoTab) + ' && ' + visible(outline), 'New article returns to Inspector');
  await dimensions(390, 844, true);
  const ask = 'Array.from(document.querySelectorAll("button")).find(el => el.textContent.trim() === "Bu yazıya sor")';
  await click(ask, 'New article’s mobile ask button');
  await waitFor(selected(agentTab) + ' && ' + visible(textArea), 'CTA opens mobile Agent tab');
  assert.equal(await cdp.evaluate('(' + textArea + ').value'), '', 'Draft must be scoped to its article');
  await click(textArea, 'Mobile composer');
  await cdp.send('Input.insertText', { text: 'Mobile draft' });
  await waitFor('(' + textArea + ')?.value === "Mobile draft"', 'Mobile draft typed');
  await click(infoTab, 'Mobile Inspector tab');
  await waitFor(selected(infoTab) + ' && ' + visible(outline), 'Mobile outline available');
  await click(agentTab, 'Mobile Agent tab');
  await waitFor(selected(agentTab) + ' && (' + textArea + ')?.value === "Mobile draft"', 'Mobile draft kept between tabs');
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
  await waitFor('!' + visible(agentTab), 'Escape closes mobile drawer');
  await click(ask, 'Mobile CTA reopens sidebar');
  await waitFor(selected(agentTab) + ' && (' + textArea + ')?.value === "Mobile draft"', 'Mobile draft kept after closing');
  assert.equal(await cdp.evaluate('document.querySelectorAll("[data-testid=agent-panel]").length'), 1,
    'Only one chat instance is mounted');
  console.log('Mobile drawer and article-scoped draft verified.');

  await dimensions(1366, 900, false);
  await navigate('/about');
  await waitFor(visible(query('[data-testid="profile-agent-panel"]')), 'About keeps profile Agent inline');
  assert.equal(await cdp.evaluate(visible(agentTab)), false, 'Article Agent tab is article-only');
  console.log('About profile layout verified.');
} finally {
  cdp?.close();
  await browser.stop();
}
