/* Run the current workspace in Chromium with an isolated browser and SQLite archive. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {performance} = require('node:perf_hooks');
const {chromium} = require(process.env.KPL_PLAYWRIGHT || 'playwright');

const root = path.resolve(__dirname, '..');
const output = process.env.KPL_BROWSER_OUTPUT || path.join(root, 'outputs', 'bp-browser-acceptance-20261111');
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'kpl-browser-'));
const python = process.env.KPL_PYTHON || path.join(root, '.venv-v7', 'Scripts', 'python.exe');
const fixtureServer = [
  'from pathlib import Path',
  'import os',
  'import sys',
  'if os.getenv("KPL_RUNTIME_TRACE"):',
  '    workspace = Path.cwd()',
  '    trace = open(os.environ["KPL_RUNTIME_TRACE"], "w", encoding="utf-8", buffering=1)',
  '    seen = set()',
  '    def track_reads(event, args):',
  '        if event != "open" or not isinstance(args[0], str) or args[2] & (os.O_WRONLY | os.O_RDWR):',
  '            return',
  '        candidate = Path(os.path.abspath(args[0]))',
  '        if candidate.is_relative_to(workspace) and candidate.is_file() and candidate not in seen:',
  '            seen.add(candidate)',
  '            print(candidate.relative_to(workspace).as_posix(), file=trace)',
  '    sys.addaudithook(track_reads)',
  'import bp_server_v8_11 as m',
  'from kpl_bp.strategy_v8_9 import Evidence',
  'with m.ThreadingHTTPServer(("127.0.0.1", 0), m.make_handler(Evidence.audited(m.ROOT), db_path=Path(sys.argv[1]))) as s:',
  '    print(s.server_port, flush=True)',
  '    s.serve_forever()',
].join('\n');

async function main() {
  fs.mkdirSync(output, {recursive: true});
  const server = spawn(python, ['-B', '-X', 'utf8', '-c', fixtureServer, path.join(temp, 'test.sqlite3')],
    {cwd: root, windowsHide: true});
  let serverErrors = '';
  server.stderr.on('data', chunk => { serverErrors += chunk; });
  let browser;
  try {
    const port = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(Error('Local test server did not start')), 30000);
      server.once('error', reject);
      server.once('exit', code => reject(Error(`Local test server exited ${code}: ${serverErrors}`)));
      server.stdout.once('data', data => {clearTimeout(timer); resolve(Number(data.toString().trim()));});
    });
    browser = await chromium.launch({executablePath: process.env.KPL_BROWSER, headless: true});
    const context = await browser.newContext({viewport: {width: 1440, height: 960}, acceptDownloads: true});
    const page = await context.newPage();
    page.setDefaultTimeout(12000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const origin = `http://127.0.0.1:${port}`;
    const ready = stage => page.waitForFunction(n => state.actions.length === n &&
      latest?.stage === n && latest.recommendations.length === 8 && !busy, stage);
    const click = id => page.locator('#' + id).click();
    const open = id => page.locator('#' + id + '[open]').waitFor();
    const prospective = action => page.locator(`dialog[open] [data-action="${action}"]`);
    const field = name => page.locator(`dialog[open] [data-field="${name}"]`);
    const setup = async () => {
      await open('setup');
      assert.equal(await page.locator('#blueRoster select').count(), 5);
      assert.equal(await page.locator('#redRoster select').count(), 5);
      for (const select of await page.locator('#blueRoster select, #redRoster select').all()) {
        if (!(await select.inputValue())) await select.selectOption({index: 1});
      }
      await click('saveMatch');
      await page.locator('#setup').waitFor({state: 'hidden'});
    };
    const shots = [];
    const screenshot = async name => {
      await page.screenshot({path: path.join(output, name)});
      shots.push(name);
    };
    await page.goto(origin + '/kpl_bp_strategy.html');
    await open('setup');
    await page.locator('#bo').selectOption('3');
    assert.equal(await page.locator('#bpRuleProfile').inputValue(), 'kpl_2026_jan');
    const coldStart = performance.now();
    await setup();
    await ready(0);
    const firstPredictionMs = Math.round(performance.now() - coldStart);
    assert.equal(await page.evaluate(() => latest.predictor), 'ban_residual');
    await page.locator('#dashboardReplayScore').filter({hasText: '65.54%'}).waitFor();
    await click('configure');
    await page.locator('.match-advanced > summary').click();
    await page.locator('#bpRuleProfile').selectOption('observed_10ban');
    await setup();
    await ready(0);
    assert.equal(await page.evaluate(() => state.ruleProfile), 'observed_10ban');
    await click('useThesisConfig');
    await page.waitForFunction(() => latest?.predictor === 'ban_residual_recent');
    assert.equal(await page.evaluate(() => state.ruleProfile), 'kpl_2026_jan');
    await page.locator('#dashboardReplayScore').filter({hasText: '54 场 BO · Top8 69.10%'}).waitFor();
    await page.locator('#dashboardActiveModel').filter({hasText: '历史截至 2026-11-08'}).waitFor();
    assert.equal(await page.locator('#useThesisConfig').getAttribute('aria-pressed'), 'true');
    const configBottom = await page.locator('#dashboardReplayScore').evaluate(el => el.getBoundingClientRect().bottom);
    const firstCandidate = await page.locator('#recommendations .rec-compact').first().boundingBox();
    assert(configBottom <= firstCandidate.y, 'replay score should be above the first candidate');
    await screenshot('thesis-config.png');

    for (const width of [390, 807, 1440]) {
      await page.setViewportSize({width, height: 860});
      const dimensions = await page.evaluate(() => {
        const pool = document.querySelector('#heroPool');
        const style = getComputedStyle(pool);
        const confirm = document.querySelector('#confirm').getBoundingClientRect();
        return {
          viewport: innerWidth, page: document.documentElement.scrollWidth,
          confirm: [confirm.left, confirm.right, confirm.bottom],
          pool: pool.clientHeight, row: parseFloat(style.gridAutoRows), gap: parseFloat(style.rowGap),
        };
      });
      assert(dimensions.page <= dimensions.viewport, 'dashboard overflows at ' + width);
      assert(dimensions.confirm[0] >= 0 && dimensions.confirm[1] <= width && dimensions.confirm[2] <= 860,
        'confirmation is outside the window at ' + width);
      assert(Math.abs(dimensions.pool - (4 * dimensions.row + 3 * dimensions.gap)) <= 1,
        'hero pool no longer shows four rows at ' + width);
    }
    await page.locator('#recommendations [data-inspect]').first().click();
    await page.locator('#analysisBody .dashboard-focus').waitFor();
    await page.locator('[data-back-to-options]').click();
    assert.equal(await page.locator('#analysisBody [data-adopt]').count(), 8);
    const reportFor = async (model, seriesCount, top8) => {
      if (await page.locator('#predictor').inputValue() !== model) {
        await page.locator('#predictor').selectOption(model);
        await page.waitForFunction(id => latest?.predictor===id, model);
      }
      await click('openPredictionReport');
      await page.locator('#predictionReportBody').filter({hasText: seriesCount + ' 场 BO'}).waitFor();
      assert.equal(await page.locator('.dashboard-metrics strong').first().innerText(), top8);
    };
    await reportFor('ban_residual', 54, '65.54%');
    await click('closePredictionReport');
    await reportFor('ban_residual_recent', 54, '69.10%');
    await screenshot('annual-finals-report.png');
    await page.locator('#dashboardSeries > summary').click();
    await page.locator('.dashboard-series').first().waitFor();
    assert.equal(await page.locator('.dashboard-series').count(), 54);
    await page.locator('.dashboard-series > summary').first().click();
    await page.locator('.dashboard-series').first().getByRole('table').waitFor();
    await click('closePredictionReport');
    await reportFor('reference', 53, '63.83%');
    await click('closePredictionReport');
    await click('closeDetails');
    await click('useThesisConfig');
    await page.waitForFunction(() => latest?.predictor==='ban_residual_recent');
    await page.setViewportSize({width: 1440, height: 960});

    const series = 'fixture:browser';
    await click('openProspective');
    await field('series').fill(series);
    await field('source').fill('https://pvp.qq.com/');
    await prospective('plan').click();
    await field('message').filter({hasText: '本场采集范围和模型配方已登记'}).waitFor();
    await prospective('close').click();

    const doubleTimes = [];
    for (let stage = 0; stage < 17; stage++) {
      await ready(stage);
      const action = await page.evaluate(() => latest.recommendations[0].heroes);
      const choose = hero => page.locator(`#heroPool [data-hero="${hero}"]`).click();
      let doubleLockTime;
      if (stage === 5) {
        await click('openProspective');
        await field('before').check();
        const locked = page.waitForResponse('**/api/prospective/lock');
        await prospective('lock').click();
        doubleLockTime = Date.parse((await (await locked).json()).lockedAt);
        await field('message').filter({hasText: '已锁定第 1 局第 6 阶段'}).waitFor();
        await prospective('close').click();
      }
      if (action.length === 2) {
        await choose(action[0]);
        assert(await page.locator('#confirm').isDisabled(), 'single member cannot submit a double pick');
        await choose(action[1]);
        if (stage === 5) {
          await new Promise(resolve => setTimeout(resolve, 1400));
          await click('openProspective');
          await field('revealedSecond').waitFor({state: 'visible'});
          const localTime = utc => new Date(utc + 8 * 3600000).toISOString().slice(0, 19);
          await field('revealed').fill(localTime(doubleLockTime - 1000));
          await field('revealedSecond').fill(localTime(doubleLockTime + 1200));
          await prospective('actual').click();
          await field('message').filter({hasText: '预测必须早于第一位英雄公开'}).waitFor();
          await field('revealed').fill(localTime(doubleLockTime + 1200));
          await prospective('actual').click();
          await field('message').filter({hasText: '已登记'}).waitFor();
          await prospective('close').click();
        }
      } else if (stage === 0) {
        await click('openProspective');
        await field('before').check();
        await prospective('lock').click();
        await field('message').filter({hasText: '已锁定第 1 局第 1 阶段'}).waitFor();
        await prospective('close').click();
        await choose(action[0]);
        await new Promise(resolve => setTimeout(resolve, 1200));
        await click('openProspective');
        await prospective('now').click();
        await prospective('actual').click();
        await field('message').filter({hasText: '已登记'}).waitFor();
        await prospective('close').click();
      } else {
        await choose(action[0]);
      }
      if (stage === 5) await screenshot('double-pick.png');
      const started = performance.now();
      await click('confirm');
      await page.waitForFunction(n => state.actions.length === n && !busy, stage + 1);
      if (stage < 16) {
        await ready(stage + 1);
        if ([5, 6, 15].includes(stage + 1)) doubleTimes.push(Math.round(performance.now() - started));
      }
      if (stage === 0) {
        assert(await page.locator('#blueBans img').count(), 'Ban portrait appears');
        await page.reload();
        await ready(1);
        assert.equal(await page.evaluate(() => state.actions[0][0]), action[0]);
        assert.equal(await page.evaluate(() => latest.predictor), 'ban_residual_recent');
      }
      if (stage === 6) {
        await click('undo');
        await ready(6);
        for (const hero of action) await choose(hero);
        await click('confirm');
        await ready(7);
      }
    }
    assert(await page.locator('#bluePlayers img').count(), 'picked player portrait appears');
    assert.equal(await page.locator('#blueBans img, #redBans img').count(), 10);
    assert(await page.locator('#showMore').isHidden(), 'no stale expansion button at end of game');
    await screenshot('game-complete.png');
    const before = await page.evaluate(() => ({
      teams: {...state.teams}, redHero: picks('red')[0], blueHero: picks('blue')[0],
    }));
    assert(await page.locator('#next').isDisabled());
    await page.locator('#winner').selectOption(before.teams.blue);
    await page.locator('#swap').check();
    await click('next');
    await setup();
    await ready(0);
    assert.equal(await page.evaluate(() => state.teams.red), before.teams.blue);
    assert(await page.locator(`#heroPool [data-hero="${before.blueHero}"]`).isDisabled(),
      'the opponent’s previous hero cannot be banned after sides swap');
    assert.equal(await page.evaluate(() => wins(state.teams.red)), 1);

    await click('openReview');
    const exported = page.waitForEvent('download');
    await click('exportReviewJson');
    const replay = JSON.parse(fs.readFileSync(await (await exported).path(), 'utf8'));
    assert(JSON.stringify(replay).includes(before.teams.blue), 'export includes team history');
    await click('closeReview');
    await click('openProspective');
    const download = page.waitForEvent('download');
    await prospective('export').click();
    const data = JSON.parse(fs.readFileSync(await (await download).path(), 'utf8'));
    assert.equal(data.locked, 2);
    assert.equal(data.labeled, 2);
    assert.equal(data.labels[1].heroReveals.length, 2);
    assert.equal(data.plans[0].studyProtocol.primaryArm, 'ban_residual_recent');
    assert.deepEqual(data.predictions[0].choices.ban_residual.length, 8);
    assert.equal(data.predictions[0].choices.ban_residual_recent.length, 8);
    assert.equal(data.plans[0].recipe.recentHistory.through, '2026-11-08');
    assert.equal(data.predictions[0].dataCutoffByArm.ban_residual_recent, '2026-11-08');
    await prospective('close').click();

    const failure = '**/api/recommend';
    await page.route(failure, route => route.fulfill({status: 503, json: {error: '测试：模型暂不可用'}}));
    await click('quickRefresh');
    await page.locator('#recommendations').filter({hasText: '模型暂不可用'}).waitFor();
    assert.equal(await page.evaluate(() => latest), null);
    await page.unroute(failure);
    await click('quickRefresh');
    await ready(0);
    for (let stage = 0; stage < 4; stage++) {
      const [hero] = await page.evaluate(() => latest.recommendations[0].heroes);
      await page.locator(`#heroPool [data-hero="${hero}"]`).click();
      await click('confirm');
      await ready(stage + 1);
    }
    assert(await page.locator(`#heroPool [data-hero="${before.redHero}"]`).isDisabled(),
      'the acting team cannot pick its previous hero after sides swap');
    await page.evaluate(() => {
      const select = document.getElementById('predictor');
      select.value = 'ban_residual_recent';
      select.dispatchEvent(new Event('change'));
    });
    await page.waitForFunction(() => latest?.predictor === 'ban_residual_recent' && !busy);
    assert.equal(await page.evaluate(() => latest.metadata.cutoff), '2026-11-08');
    await page.locator('#recommendations [data-inspect]').first().click();
    await page.locator('#analysisBody details[open]').filter({hasText: 'S45重排前第'}).first().waitFor();
    assert.deepEqual(errors, []);
    const result = {
      browser: browser.version(), viewport: [1440, 960], profile: 'kpl_2026_jan', predictor: 'ban_residual_recent',
      evidence: 'simulated draft in an isolated browser and SQLite archive',
      stages: 17, doubleStages: 3, reload: true, undo: true, portraits: true, resultAndSwap: true,
      usedHeroRestriction: true, replayExport: true, prospectiveLockAndLabelExport: true,
      modelErrorAndRetry: true, hidesCompletedStageSuggestions: true,
      recentHistoryAndEvidence: true, thesisConfigAndReplayScore: true,
      firstPredictionMs, doubleTransitionsMs: doubleTimes, screenshotFiles: shots,
    };
    fs.writeFileSync(path.join(output, 'verification.json'), JSON.stringify(result, null, 2) + '\n');
    console.log(JSON.stringify(result));
  } finally {
    if (browser) await browser.close();
    server.kill();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
