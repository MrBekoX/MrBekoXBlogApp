/**
 * Exercise the real admin editor on a loopback Next.js server.
 * Run: node tools/admin-editor-browser-acceptance.mjs http://127.0.0.1:3017
 * Use NEXT_PUBLIC_API_URL=/api/v1 when starting Next.js. The browser fulfills
 * API requests from an in-memory fixture and blocks external requests.
 */
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { existsSync } from 'node:fs';
import { mkdtemp } from 'node:fs/promises';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { connectCdp } from './agent-cdp.mjs';
import { launchIsolatedChrome } from './isolated-chrome.mjs';

const appUrl = new URL(process.argv[2] ?? 'http://127.0.0.1:3017');
assert(appUrl.protocol === 'http:' && appUrl.hostname === '127.0.0.1' && appUrl.port
  && !appUrl.username && !appUrl.password && appUrl.pathname === '/' && !appUrl.search && !appUrl.hash,
  'A loopback HTTP origin for the Next.js fixture is required.');
const require = createRequire(import.meta.url);
const ws = require('ws');
const WebSocket = ws.WebSocket ?? ws;
const chromeBin = [process.env.CHROME_BIN, '/usr/bin/chromium', '/usr/bin/google-chrome',
  '/usr/bin/google-chrome-stable', '/opt/google/chrome/chrome'].find(candidate => candidate && existsSync(candidate));
assert(chromeBin, 'Install Chrome/Chromium or provide CHROME_BIN.');

const user = { id: '22222222-2222-2222-2222-222222222222', userName: 'fixture_author', role: 'Author' };
const publishedPost = {
  id: '11111111-1111-1111-1111-111111111111', slug: 'published-fixture',
  title: 'Published fixture title', content: 'Published fixture body.', excerpt: 'Published fixture excerpt.',
  status: 'Published', publishedAt: '2026-01-01T00:00:00Z', createdAt: '2026-01-01T00:00:00Z',
  author: user, tags: [], viewCount: 0,
};
const draftTitle = 'Private fixture draft title';
const draftContent = 'Private fixture **draft body**.';
const autosavedTitle = 'Autosaved fixture draft title';
const newTitle = 'Unsaved new fixture title';
const postApiPath = `/api/v1/posts/${publishedPost.id}`;
const editorPath = `/mrbekox-console/dashboard/posts/edit?id=${publishedPost.id}`;
const newEditorPath = '/mrbekox-console/dashboard/posts/new';
const publicUpdates = [];
const draftUpdates = [];
const createdPosts = [];
let draft = null;
let holdDraftWrite = false;
let releaseDraftWrite;

const browser = await launchIsolatedChrome({ executablePath: chromeBin,
  profilePath: await mkdtemp(path.join(os.tmpdir(), 'mrbekox-admin-editor-chrome-')) });
let cdp;
try {
  const response = await fetch(browser.origin + '/json/new?about:blank', { method: 'PUT' });
  const target = await response.json();
  cdp = await connectCdp(WebSocket, target.webSocketDebuggerUrl, 5000, browser.origin);
  await cdp.send('Page.enable');
  await cdp.send('Fetch.enable', { patterns: [{ urlPattern: '*', requestStage: 'Request' }] });

  const fulfillJson = (requestId, data, responseCode = 200) => cdp.send('Fetch.fulfillRequest', {
    requestId, responseCode,
    responseHeaders: [{ name: 'Content-Type', value: 'application/json' }],
    body: Buffer.from(JSON.stringify({ success: responseCode < 400, data })).toString('base64'),
  });
  const intercept = async ({ request, requestId }) => {
    const url = new URL(request.url);
    if (url.origin !== appUrl.origin && url.protocol !== 'data:') {
      return cdp.send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' });
    }
    if (!url.pathname.startsWith('/api/v1/')) return cdp.send('Fetch.continueRequest', { requestId });
    if (request.method === 'GET') {
      switch (url.pathname) {
        case '/api/v1/auth/me': return fulfillJson(requestId, user);
        case '/api/v1/csrf-token': return fulfillJson(requestId, { token: 'fixture-only-token' });
        case '/api/v1/categories':
        case '/api/v1/tags': return fulfillJson(requestId, []);
        case '/api/v1/posts':
        case '/api/v1/posts/my': return fulfillJson(requestId, { items: [publishedPost], totalCount: 1 });
        case postApiPath: return fulfillJson(requestId, publishedPost);
        case `${postApiPath}/editor-draft`: return fulfillJson(requestId, draft);
        default: return fulfillJson(requestId, null, 404);
      }
    }
    if (request.method === 'PUT') {
      if (url.pathname === postApiPath) {
        publicUpdates.push(JSON.parse(request.postData));
        return fulfillJson(requestId, { postId: publishedPost.id });
      }
      if (url.pathname === `${postApiPath}/editor-draft`) {
        const update = JSON.parse(request.postData);
        draftUpdates.push(update);
        if (holdDraftWrite) {
          holdDraftWrite = false;
          await new Promise(resolve => { releaseDraftWrite = resolve; });
        }
        if ((update.expectedVersion ?? null) !== (draft?.version ?? null)) {
          return fulfillJson(requestId, null, 409);
        }
        draft = { snapshot: update.snapshot, version: randomUUID(), updatedAt: new Date().toISOString() };
        return fulfillJson(requestId, draft);
      }
    }
    if (request.method === 'POST' && url.pathname === '/api/v1/posts') {
      const created = JSON.parse(request.postData);
      createdPosts.push(created);
      return fulfillJson(requestId, { ...publishedPost, ...created, id: randomUUID() }, 201);
    }
    throw new Error(`Unexpected local fixture request ${request.method} ${url.pathname}`);
  };
  let fixtureError;
  cdp.on('Fetch.requestPaused', event => {
    void intercept(event).catch(error => { if (!cdp.closed) fixtureError = error; });
  });

  const waitFor = async (condition, label) => {
    const deadline = Date.now() + 25000;
    while (Date.now() < deadline) {
      if (fixtureError) throw fixtureError;
      if (await condition()) return;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    const detail = await cdp.evaluate('({ path: location.pathname, heading: document.querySelector("main h1")?.textContent })');
    assert.fail(`${label}: ${JSON.stringify(detail)}`);
  };
  const query = selector => `document.querySelector(${JSON.stringify(selector)})`;
  const titleInput = query('main input#title');
  const contentArea = query('main .w-md-editor textarea');
  const button = label => `Array.from(document.querySelectorAll("main button")).find(el => el.textContent.trim() === ${JSON.stringify(label)})`;
  const setText = async (element, text) => {
    const { x, y } = await cdp.evaluate(`(() => {
      const input = ${element};
      input.scrollIntoView({ block: 'center' });
      const rect = input.getBoundingClientRect();
      return { x: rect.left + rect.width / 2, y: rect.top + Math.min(rect.height / 2, 20) };
    })()`);
    await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 });
    await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 });
    await cdp.evaluate(`(${element}).select()`);
    await cdp.send('Input.insertText', { text });
    assert.equal(await cdp.evaluate(`(${element}).value`), text, 'The editor accepts input');
  };
  const navigate = async (route = editorPath) => {
    const previousDocument = await cdp.evaluate('performance.timeOrigin');
    await cdp.send('Page.navigate', { url: appUrl.origin + route }, 30000);
    await waitFor(() => cdp.evaluate(`performance.timeOrigin !== ${previousDocument}`), 'The editor opens a new document');
  };
  const titleIs = text => cdp.evaluate(`(${titleInput})?.value === ${JSON.stringify(text)}`);
  const showsSaved = () => cdp.evaluate('Array.from(document.querySelectorAll("[role=status], main p")).some(el => el.textContent.includes("Taslak kaydedildi"))');

  await navigate();
  await waitFor(() => titleIs(publishedPost.title), 'The published article loads in the editor');
  await waitFor(() => cdp.evaluate(`(${contentArea})?.value === ${JSON.stringify(publishedPost.content)}`),
    'The published Markdown loads in the editor');
  await setText(titleInput, draftTitle);
  await setText(contentArea, draftContent);
  const saveDraftButton = button('Taslak Kaydet');
  await waitFor(() => cdp.evaluate(`(${saveDraftButton})?.disabled === false`), 'The draft action is available');
  await cdp.evaluate(`(${saveDraftButton}).click()`);
  await waitFor(() => publicUpdates.length || draftUpdates.length, 'Save persists an editor snapshot');
  assert.equal(publicUpdates.length, 0, 'Saving a private draft must never update or unpublish the public article');
  assert.equal(draftUpdates.at(-1).snapshot.title, draftTitle, 'The saved snapshot contains the edited title');
  assert.equal(draftUpdates.at(-1).snapshot.content, draftContent, 'The saved snapshot contains the edited Markdown');
  await waitFor(() => cdp.evaluate('Array.from(document.querySelectorAll("[data-sonner-toast] [data-title]")).some(el => el.textContent.trim() === "Taslak kaydedildi")'),
    'The manual save action acknowledges a successful save');
  await waitFor(showsSaved, 'The editor confirms the saved snapshot');
  assert.equal(await cdp.evaluate('location.pathname'), new URL(editorPath, appUrl).pathname, 'Saving leaves the editor open');

  await navigate();
  await waitFor(() => titleIs(draftTitle), 'Reopening restores the private draft title');
  await waitFor(() => cdp.evaluate(`(${contentArea})?.value === ${JSON.stringify(draftContent)}`),
    'Reopening restores the private draft Markdown');

  const restoredVersion = draft.version;
  holdDraftWrite = true;
  await setText(titleInput, autosavedTitle);
  await waitFor(() => Boolean(releaseDraftWrite), 'Editing schedules a private autosave without pressing save');
  assert.equal(draftUpdates.at(-1).expectedVersion, restoredVersion, 'Autosave is conditional on the restored snapshot version');

  let dialogType;
  cdp.on('Page.javascriptDialogOpening', ({ type }) => { dialogType = type; });
  const interruptedReload = cdp.send('Page.reload', {}, 30000).catch(error => error);
  await waitFor(() => Boolean(dialogType), 'A pending unsaved change prompts before reloading');
  assert.equal(dialogType, 'beforeunload', 'The browser presents the native unsaved changes prompt');
  await cdp.send('Page.handleJavaScriptDialog', { accept: false });
  const reloadResult = await interruptedReload;
  if (reloadResult instanceof Error) throw reloadResult;
  assert.equal(await titleIs(autosavedTitle), true, 'Canceling the reload keeps the pending edit');

  dialogType = undefined;
  const backLink = query('main a[aria-label="Yazılara dön"]');
  const interruptedNavigation = cdp.evaluate(`(${backLink}).click()`, 30000).catch(error => error);
  await waitFor(() => Boolean(dialogType), 'In-app navigation also prompts before discarding pending edits');
  assert.equal(dialogType, 'confirm', 'The editor asks before leaving through the back link');
  await cdp.send('Page.handleJavaScriptDialog', { accept: false });
  const navigationResult = await interruptedNavigation;
  if (navigationResult instanceof Error) throw navigationResult;
  assert.equal(await titleIs(autosavedTitle), true, 'Canceling in-app navigation keeps the pending edit');

  releaseDraftWrite();
  await waitFor(showsSaved, 'Autosave acknowledgement clears the pending change');

  await navigate();
  await waitFor(() => titleIs(autosavedTitle), 'Reopening restores the autosaved draft title');
  const previewButton = button('Önizle');
  await waitFor(() => cdp.evaluate(`Boolean(${previewButton})`), 'The preview action is available');
  await cdp.evaluate(`(${previewButton}).click()`);
  await waitFor(() => cdp.evaluate('Array.from(document.querySelectorAll("[role=dialog], dialog")).some(el => el.checkVisibility() && el.textContent.includes("Taslak önizlemesi") && el.querySelector("strong")?.textContent === "draft body")'),
    'The private preview renders the draft Markdown');
  assert.equal(publicUpdates.length, 0, 'Reopening the editor does not change the public article');

  await navigate(newEditorPath);
  await waitFor(() => titleIs(''), 'A new post starts empty');
  await waitFor(() => cdp.evaluate(`Boolean(${contentArea})`), 'The new editor Markdown is ready');
  await setText(titleInput, newTitle);
  await setText(contentArea, draftContent);
  await waitFor(showsSaved, 'Changes to a new post are automatically saved locally');
  assert.equal(createdPosts.length, 0, 'Autosaving does not create a post');

  await navigate(newEditorPath);
  await waitFor(() => titleIs(newTitle), 'Reopening restores the new post title');
  await waitFor(() => cdp.evaluate(`(${contentArea})?.value === ${JSON.stringify(draftContent)}`),
    'Reopening restores the new post Markdown');
  await cdp.evaluate(`(${saveDraftButton}).click()`);
  await waitFor(() => createdPosts.length === 1, 'Explicit save creates one draft');
  assert.equal(createdPosts[0].status, 'Draft');
  assert.equal(createdPosts[0].title, newTitle);
  await waitFor(() => cdp.evaluate('location.pathname === "/mrbekox-console/dashboard/posts"'), 'Successful save returns to the list');
  await navigate(newEditorPath);
  await waitFor(() => titleIs(''), 'A successful explicit save clears local recovery');
  console.log('Private draft save, autosave, reload guard, restoration, preview and local new-post recovery verified.');
} finally {
  cdp?.close();
  await browser.stop();
}
