// Browser smoke test: opens every tab of the dashboard in Chromium, on a computer and a phone,
// in English and French, and fails on any page error or any untranslated text.
//   python tests/browser/sample_server.py 8799 &
//   node tests/browser/smoke.js http://localhost:8799 [screenshot folder]
const { chromium } = require('playwright');
const fs = require('fs');

const URL = process.argv[2] || 'http://localhost:8799';
let AXE = null;   // accessibility checker (npm install axe-core); skipped when not installed
try { AXE = require.resolve('axe-core/axe.min.js', { paths: [process.cwd(), __dirname] }); } catch (e) {}
const OUT = process.argv[3] || '';
const TABS = ['add', 'songs', 'organize', 'device', 'dupes', 'settings'];
const problems = [];

async function waitForServer() {
  for (let i = 0; i < 60; i++) {
    try { const r = await fetch(URL + '/api/version'); if (r.ok) return; } catch (e) {}
    await new Promise(r => setTimeout(r, 500));
  }
  throw new Error('the dashboard did not start at ' + URL);
}

async function check(page, where) {
  // a translation key on screen ("cards.title") means a missing translation
  const raw = await page.evaluate(() => {
    const keys = Object.keys(I18N.en);
    const text = document.body.innerText;
    return keys.filter(k => new RegExp('(^|\\s)' + k.replace('.', '\\.') + '($|\\s)').test(text));
  });
  if (raw.length) problems.push(`${where}: untranslated ${raw.join(', ')}`);
  // nothing wider than the screen (no sideways scrolling)
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  if (wide > 2) problems.push(`${where}: page is ${wide}px wider than the screen`);
  // accessibility (WCAG 2 A and AA): serious and critical problems fail the test
  if (AXE) {
    await page.addScriptTag({ path: AXE });
    const bad = await page.evaluate(async () => (await axe.run(document, { runOnly: ['wcag2a', 'wcag2aa'] })).violations
      .filter(v => ['serious', 'critical'].includes(v.impact)).map(v => `${v.id}: ${v.nodes[0].html.slice(0, 100)}`));
    for (const b of bad) problems.push(`${where}: accessibility ${b}`);
  }
}

(async () => {
  await waitForServer();
  const browser = await chromium.launch();
  const sizes = { computer: { viewport: { width: 1280, height: 800 } }, phone: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } };
  for (const [sizeName, size] of Object.entries(sizes)) {
    for (const locale of ['en-US', 'fr-FR']) {
      const ctx = await browser.newContext({ ...size, locale });
      const page = await ctx.newPage();
      const tag = `${sizeName}/${locale}`;
      page.on('pageerror', e => problems.push(`${tag}: page error: ${e.message}`));
      page.on('console', m => { if (m.type() === 'error') problems.push(`${tag}: console error: ${m.text()}`); });
      page.on('dialog', d => d.dismiss());
      // the sample's YouTube videos are made up: show a stand-in thumbnail instead of asking YouTube
      await page.route('https://i.ytimg.com/**', r => r.fulfill({ contentType: 'image/gif', body: Buffer.from('R0lGODlhAQABAAAAACwAAAAAAQABAAA=', 'base64') }));
      await page.goto(URL);
      await page.waitForFunction(() => window.LIB && document.querySelector('#cards .card'), null, { timeout: 15000 }).catch(() => {});
      for (const tab of TABS) {
        await page.evaluate(t => showTab(t), tab);
        await page.waitForTimeout(600);
        await check(page, `${tag} ${tab}`);
        if (OUT) await page.screenshot({ path: `${OUT}/${sizeName}-${locale}-${tab}.png`, fullPage: true });
      }
      // the playlists: cards, open one, picture chooser
      await page.evaluate(() => showTab('songs'));
      await page.evaluate(() => showCards());
      const cards = await page.locator('#cards .card').count();
      if (cards !== 3) problems.push(`${tag}: expected 3 playlist cards, found ${cards}`);
      await page.locator('#cards .card').first().click();
      await page.waitForTimeout(500);
      if (!(await page.locator('#hero').isVisible())) problems.push(`${tag}: opening a playlist shows no header`);
      if ((await page.locator('#songs tr').count()) < 1) problems.push(`${tag}: opening a playlist shows no songs`);
      await check(page, `${tag} playlist`);
      await page.evaluate(() => openPictures(CURRENT));
      await page.waitForSelector('#pic-body .tile, #pic-body .notice', { timeout: 10000 }).catch(() => problems.push(`${tag}: picture chooser stays empty`));
      await check(page, `${tag} pictures`);
      await page.evaluate(() => $('pic-dlg').close());
      // duplicates: the sample has one
      await page.evaluate(() => showTab('dupes'));
      await page.waitForTimeout(500);
      if ((await page.locator('#dupes .group').count()) !== 1) problems.push(`${tag}: the duplicate song is not listed`);
      // adding music without a link explains what to do (and doesn't crash)
      await page.evaluate(() => showTab('add'));
      await page.click('#find-btn');
      await page.waitForTimeout(300);
      if (!(await page.locator('#toast.show').count())) problems.push(`${tag}: no message when "Find songs" has no link`);
      // a Spotify playlist: each song shows the YouTube video that will be downloaded, and can be changed
      await page.fill('#urls', 'https://open.spotify.com/playlist/sample');
      await page.click('#find-btn');
      await page.waitForSelector('#pv-controls:not(.hidden)', { timeout: 15000 }).catch(() => problems.push(`${tag}: Spotify preview never finished`));
      if ((await page.locator('#pv-rows .ytm a').count()) !== 2) problems.push(`${tag}: Spotify songs show no YouTube match`);
      if (!(await page.locator('#pv-live .fa-scissors').count())) problems.push(`${tag}: no notice for a playlist cut at 100 songs`);
      await check(page, `${tag} spotify preview`);
      if (OUT) await page.screenshot({ path: `${OUT}/${sizeName}-${locale}-spotify-preview.png`, fullPage: true });
      await page.locator('#pv-rows [data-yt]').first().click();
      await page.waitForSelector('#yt-dlg[open] .yt-list li', { timeout: 5000 }).catch(() => problems.push(`${tag}: the match chooser is empty`));
      await check(page, `${tag} match chooser`);
      if (OUT) await page.screenshot({ path: `${OUT}/${sizeName}-${locale}-match-chooser.png` });
      await page.locator('#yt-list [data-pick]').first().click();
      const picked = await page.evaluate(() => PV.items[0].video_id);
      if (picked === 'topic1abcde') problems.push(`${tag}: choosing another video didn't change the match`);
      await page.evaluate(() => openSpotifySearch());
      await page.waitForTimeout(300);
      await check(page, `${tag} spotify search`);
      await page.evaluate(() => $('sp-dlg').close());
      await ctx.close();
    }
  }
  await browser.close();
  if (!AXE) console.log('(accessibility not checked: npm install axe-core to include it)');
  if (problems.length) {
    console.error('Problems found:\n- ' + problems.join('\n- '));
    process.exit(1);
  }
  console.log('Browser smoke test passed: every tab, computer and phone, English and French' + (AXE ? ', accessibility included.' : '.'));
})().catch(e => { console.error(e); process.exit(1); });
