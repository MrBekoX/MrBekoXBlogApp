/**
 * Real Next.js article and About page acceptance with the local IDE fixture.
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

  const excludedProfileData = /about-fixture-excluded-|a9b8c7d6e5f4|Profil sürümü r94177/i;
  const aboutSourceResponse = await fetch(`${appOrigin}/about`, { redirect: 'error' });
  assert.equal(aboutSourceResponse.status, 200, 'The direct About response succeeds');
  const aboutSource = await aboutSourceResponse.text();
  assert.equal(excludedProfileData.test(aboutSource), false, 'Excluded fixture fields are absent from the raw response');
  assert.equal(/"@type"\s*:\s*"Person"/.test(aboutSource), false, 'Person JSON-LD is absent from the raw response');
  assert.equal(aboutSource.includes('Bilgisayar mühendisliği mezunu. Web ve mobil uygulamalar geliştiriyor.'), false,
    'The previous default intro is absent from the raw response');

  const aboutArticle = query('main article');
  const profileAgent = query('main article [data-testid="profile-agent-panel"]');
  const advisorSummary = `${profileAgent}?.closest('details')?.querySelector('summary')`;
  const profileProject = query('main article #fixture-status-dashboard');
  const projectNotes = `${profileProject}?.closest('details')`;
  const projectNotesSummary = `${projectNotes}?.querySelector('summary')`;
  const portfolioLinks = 'main article section[aria-labelledby="about-projects-title"] a[href]';
  const socialLinks = 'main article header nav[aria-label="Sosyal hesaplar"] a[href]';
  const expectedRepositoryUrls = [
    'Causoryn', 'agentic-sdlc', 'root-agent-skill-framework', 'dsh-remote-control',
    'MrBekoXBlogApp', 'LearnX.Microservices', 'BusinessCardMobile', 'adhan-time',
  ].map((repository) => `https://github.com/MrBekoX/${repository}`).sort();
  const robotsMeta = query('meta[name="robots"]');
  const verifyAboutPage = async () => {
    await waitFor(`${query('main article h1')}?.textContent.trim() === 'Hakkımda'
      && ${robotsMeta}?.content.split(',').some(value => value.trim() === 'noindex')`,
    'The About heading and noindex metadata are present');
    const introParagraphs = await cdp.evaluate(`Array.from(document.querySelectorAll('main article #kisa-profil p'),
      paragraph => paragraph.textContent.trim())`);
    assert.deepEqual(introParagraphs, [
      'Merhaba, ben Berkay. Ağırlıklı olarak .NET ile backend sistemleri geliştiriyorum. ' +
      'Yazılım güvenliğine olan ilgim, geliştirdiğim sistemlere farklı bir gözle bakmamı sağlıyor. ' +
      'Bir özelliği tasarlarken kimin hangi işlemi yapabileceğini ve bir sorun çıktığında geriye dönüp izini nasıl süreceğimi de hesaba katıyorum. ' +
      'Açık kaynak projelerimde ise yapay zekâ destekli kod araçlarının bir projeyi nasıl anlayabileceği üzerine çalışıyorum.',
    ], 'The About intro matches the approved paragraph');
    assert.equal(await cdp.evaluate(`${query('main article #about-projects-title')}.textContent.trim()`), 'Projeler');
    const repositoryUrls = await cdp.evaluate(`Array.from(document.querySelectorAll(${JSON.stringify(portfolioLinks)}), link => link.href).sort()`);
    assert.deepEqual(repositoryUrls, expectedRepositoryUrls, 'The portfolio links to the eight approved repositories');
    const socialUrls = await cdp.evaluate(`Object.fromEntries(Array.from(document.querySelectorAll(${JSON.stringify(socialLinks)}),
      link => [link.getAttribute('aria-label') ?? link.textContent.trim(), link.href]))`);
    assert.equal(socialUrls.GitHub, 'https://github.com/MrBekoX');
    assert.equal(socialUrls.LinkedIn, 'https://www.linkedin.com/in/berkay-kaplan-133b35245/');
    assert.equal(socialUrls.X, 'https://x.com/mrbeko_');
    assert.equal(await cdp.evaluate(`Array.from(document.querySelectorAll(${JSON.stringify(`${portfolioLinks}, ${socialLinks}`)}))
      .every(link => link.target === '_blank' && link.relList.contains('noopener') && link.relList.contains('noreferrer'))`), true,
    'External portfolio links do not share the opener or referrer');
    assert.equal(await cdp.evaluate(`${projectNotesSummary}.textContent.trim()`), 'Profildeki proje notları');
    assert.equal(await cdp.evaluate(`${projectNotes}.open`), false, 'Canonical project notes start collapsed');
    assert.equal(await cdp.evaluate(`${query('main article #fixture-status-dashboard h3')}.textContent.trim()`),
      'Durum panosu örneği');
    assert.equal(await cdp.evaluate(`${aboutArticle}.textContent.includes('Tarayıcı testi için örnek bir durum panosu.')`), true);
    assert.equal(await cdp.evaluate(`${excludedProfileData}.test(document.documentElement.outerHTML)`), false,
      'Excluded fixture fields are absent from the rendered document');
    assert.equal(await cdp.evaluate(`${aboutArticle}.textContent.includes('Mimari Yaklaşımlar')`), false);
    assert.equal(await cdp.evaluate(`${query('meta[name="author"], meta[name="creator"], meta[name="publisher"]')} === null`), true);
    assert.equal(await cdp.evaluate(`Array.from(document.querySelectorAll('script[type="application/ld+json"]'))
      .some(script => JSON.parse(script.textContent)['@type'] === 'Person')`), false, 'Person JSON-LD is omitted');
    assert.equal(await cdp.evaluate(`new URL(${query('link[rel="canonical"]')}.href).pathname`), '/about');
    assert.equal(await cdp.evaluate(visible(agentTab)), false, 'Article Agent tab is article-only');
    assert.equal(await cdp.evaluate(`${advisorSummary}.textContent.trim()`), 'Profil asistanı');
    assert.equal(await cdp.evaluate(`${profileAgent}.closest('details').open`), false, 'The profile agent starts collapsed');
  };

  await dimensions(1366, 900, false);
  await waitFor('!document.querySelector("dialog:modal")', 'Mobile dialog closes at desktop width');
  await click(query('a[href="/about"]'), 'Navigate to About from the explorer');
  await verifyAboutPage();
  await navigate('/about');
  await verifyAboutPage();
  await navigate('/about#fixture-status-dashboard');
  await waitFor(`${projectNotes}.open && ${visible(profileProject)}`, 'The canonical section anchor reveals its project notes');
  await click(projectNotesSummary, 'Collapse the project notes');
  await waitFor(`!${projectNotes}.open`, 'The project notes close when toggled');
  await click(projectNotesSummary, 'Expand the canonical project notes');
  await waitFor(visible(profileProject), 'The canonical project remains visible when notes are expanded');
  await click(advisorSummary, 'Expand the optional profile agent');
  await waitFor(visible(profileAgent), 'The optional profile agent is available when expanded');
  console.log('About portfolio, social links, profile disclosures, metadata and raw response verified.');
} finally {
  cdp?.close();
  await browser.stop();
}
