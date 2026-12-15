(() => {
 'use strict';
 const dialog = document.createElement('dialog');
 dialog.innerHTML = `
  <div class="analysis-head"><h2>事前预测对照</h2><button data-action="close">关闭</button></div>
  <p>赛前登记整场，在任何一位实际英雄的身份公开前锁定预测。赛后按录像复核首次公开时间与官方比分。</p>
  <p><label>赛事ID:场次ID <input data-field="series" list="prospectiveSeries" placeholder="赛事ID:场次ID" maxlength="100"></label><datalist id="prospectiveSeries"></datalist></p>
  <p><label>赛事或回放链接 <input data-field="source" type="url" maxlength="1000"></label></p>
  <p><button data-action="plan">登记本场采集计划</button> <small>按 KPL 2026 年 1 月规则新登记时，锁定名单包含更新历史方案。</small></p>
  <p data-field="modelScope"></p>
  <p><label><input data-field="before" type="checkbox"> 本阶段的实际英雄均未公开，前面的动作已按实际BP录入</label></p>
  <p><button data-action="lock" class="primary">锁定各版本Top8</button></p>
  <p><label><span data-field="firstLabel">首次公开时间（北京时间）</span> <input data-field="revealed" type="datetime-local" step="1"></label></p>
  <p data-field="secondTime" hidden><label><span data-field="secondLabel"></span> <input data-field="revealedSecond" type="datetime-local" step="1"></label></p>
  <p data-field="stage"></p>
  <p><button data-action="actual">登记当前待选英雄为实际动作</button> <button data-action="now">填入当前北京时间</button></p>
  <details>
   <summary>赛后复核与结算</summary>
   <p data-field="finalTeams"></p>
   <p><label>第一队胜局 <input data-field="firstWins" type="number" min="0" max="4" step="1"></label>
      <label>第二队胜局 <input data-field="secondWins" type="number" min="0" max="4" step="1"></label></p>
   <p><label>无效登记（可选，每行一条，格式如 2/10 录像时间无法确认）<br>
      <textarea data-field="invalid" rows="2"></textarea></label></p>
   <p><label><input data-field="reviewed" type="checkbox"> 已按上方赛事或回放链接核对最终比分、已登记动作和公开时间。</label></p>
   <p><button data-action="finish">结算本场并封存记录</button></p>
  </details>
  <p role="status" data-field="message"></p>
  <div data-field="scores"></div>
  <p><button data-action="export">导出对照档案</button></p>`;
 document.body.append(dialog);
 const field = name => dialog.querySelector(`[data-field="${name}"]`);
 const button = name => dialog.querySelector(`[data-action="${name}"]`);
 const labels = {v84:'V8.4 历史基线（对照）', v89:'S45 全量资料（对照）', rates:'仅三率', tempo:'仅时段', counter:'仅克制',
  without_rates:'去掉三率', without_tempo:'去掉时段', without_counter:'S45 英雄强度（三率＋时段，主结果）',
  v84_filtered:'V8.4 启用Ban分路筛选', v89_filtered:'S45 启用Ban分路筛选',
  reference:'年总回放参考模型', ban_residual:'年总实验 Ban 重排', double_residual:'年总实验双选重排',
  ban_residual_recent:'年总实验 Ban 重排（更新历史）'};
 const actions = ['plan','lock','actual','finish','export'];
 let coverage = [];

 function selectedPlan() {
  return coverage.find(plan => plan.series === field('series').value.trim());
 }

 function showTeams() {
  const plan = selectedPlan();
  field('finalTeams').textContent = plan ? plan.scope.teams.map((team, i) => `第${i + 1}队 ${team}`).join(' · ') : '请先选择已登记的场次。';
  const displayed = apiState().predictor;
  const arms = plan?.recipe?.matchedRanking?.arms || [];
  const frozen = plan ? (arms.length ? arms.map(arm => labels[arm]).join('、') : '历史与 S45 对照') : '登记后显示';
  const cutoff = plan?.recipe?.recentHistory?.through;
  const protocol = plan?.studyProtocol;
  field('modelScope').textContent = `页面模型 ${labels[displayed] || displayed || '未选择'}。本场年总方案 ${frozen}。`
   + (cutoff ? `年总统计快照截止 ${cutoff}。` : '')
   + (protocol ? `主模型为${labels[protocol.primaryArm]}，对照为${labels[protocol.controlArm]}。按BO等权统计完整动作Top8。` : '');
  const separateTimes = Boolean(protocol && pending.length === 2);
  field('firstLabel').textContent = separateTimes
   ? `${pending[0]}首次公开时间（北京时间）` : '动作首次公开时间（北京时间）';
  field('secondTime').hidden = !separateTimes;
  field('secondLabel').textContent = separateTimes ? `${pending[1]}首次公开时间（北京时间）` : '';
  button('now').hidden = separateTimes;
 }

 async function request(path, payload) {
  const options = payload ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)} : {};
  const response = await fetch('/api/prospective/' + path, options);
  const result = await response.json();
  if (!response.ok) throw Error(result.error || '读取或保存失败');
  return result;
 }

 async function refresh() {
  const result = await request('report');
  coverage = result.seriesCoverage;
  dialog.querySelector('#prospectiveSeries').replaceChildren(...coverage.map(plan => {
   const option = document.createElement('option');
   option.value = plan.series;
   option.label = plan.scope.teams.join(' vs ');
   return option;
  }));
  if (coverage.length === 1 && !field('series').value) {
   field('series').value = coverage[0].series;
   field('source').value = coverage[0].source;
  }
  showTeams();
  const status = document.createElement('p');
  status.textContent = `已登记 ${coverage.length} 场BO · 全档案锁定 ${result.locked} 个阶段 · 登记 ${result.labeled} 个真实动作。`;
  field('scores').replaceChildren(status);
  for (const plan of coverage) {
   const item = document.createElement('p');
   const identity = `${plan.series} · ${plan.scope.teams.join(' vs ')} · BO${plan.scope.bo}`;
   const counts = `锁定 ${plan.locked} · 登记 ${plan.labeled}`;
   item.textContent = plan.closed
    ? `${identity} · 应采 ${plan.expectedGames} 局 / ${plan.expectedStages} 阶段 · ${counts} · 已复核 ${plan.audited} · 无效 ${plan.invalid} · 未锁定 ${plan.missedLocks} · 整局未锁定 ${plan.missingGames.join('、') || '无'}`
    : `${identity} · ${counts} · 待赛后核对和结算`;
   field('scores').append(item);
  }
  for (const comparison of result.registeredComparisons || []) {
   const summary = document.createElement('p');
   const interval = comparison.pairedInterval95;
   const difference = comparison.pairedDifference;
   summary.textContent = `登记主比较 · ${comparison.scoredSeries}/${comparison.series} 场BO有复核阶段 · ${comparison.audited}/${comparison.expected} 阶段`
    + (difference === null ? ' · 待复核' : ` · 更新历史与固定历史的Top8差值 ${(100 * difference).toFixed(2)} 个百分点`)
    + (interval ? ` · 95%区间 ${interval.map(value => (100 * value).toFixed(2)).join(' 至 ')} 个百分点` : '');
   field('scores').append(summary);
  }
  for (const cohort of result.verifiedComparisons) {
   if (!cohort.scores) continue;
   const caption = document.createElement('p');
   caption.textContent = `配方 ${cohort.recipeId.slice(0, 8)} · ${cohort.series} 场BO · 复核 ${cohort.audited}/${cohort.expected} 阶段 · 已复核阶段按BO等权的Top8`;
   field('scores').append(caption);
   const list = document.createElement('ul');
   const scores = Object.entries(cohort.scores);
   const primaryArm = cohort.scores.ban_residual_recent ? 'ban_residual_recent'
    : cohort.scores.ban_residual ? 'ban_residual' : 'without_counter';
   scores.sort(([a], [b]) => Number(b === primaryArm) - Number(a === primaryArm));
   for (const [arm, score] of scores) {
    const line = document.createElement('li');
    line.textContent = `${labels[arm]}：` + [['all','整体'],['ban','禁用'],['single','单选'],['double','双选']]
      .map(([key, label]) => `${label} ${score[key].states ? (100 * score[key].top8).toFixed(1) + '%' : '待采集'}`).join(' · ')
      + ` · 已命中/应采 ${score.all.hit8}/${cohort.expected}`;
    list.append(line);
   }
   field('scores').append(list);
  }
 }

 function bind(action, run) {
  button(action).onclick = async () => {
   for (const name of actions) button(name).disabled = true;
   field('message').textContent = '正在处理…';
   try { field('message').textContent = await run(); }
   catch (error) { field('message').textContent = error.message; }
   finally { for (const name of actions) button(name).disabled = false; }
  };
 }

 const identifiers = () => ({series:field('series').value.trim(), source:field('source').value.trim()});
 field('series').onchange = () => {
  const plan = selectedPlan();
  if (plan) field('source').value = plan.source;
  for (const name of ['firstWins','secondWins','invalid']) field(name).value = '';
  for (const name of ['revealed','revealedSecond']) field(name).value = '';
  field('reviewed').checked = false;
  showTeams();
 };
 $('openProspective').onclick = () => {
  if (!state || !data) return;
  field('stage').textContent = `第 ${state.history.length + 1} 局 · 第 ${state.actions.length + 1} 阶段 · 待选 ${pending.join(' + ') || '空'}`;
  field('before').checked = false;
  field('revealed').value = '';
  field('revealedSecond').value = '';
  field('message').textContent = '';
  dialog.showModal();
  refresh().catch(error => { field('message').textContent = error.message; });
 };
 button('close').onclick = () => dialog.close();
 button('now').onclick = () => { field('revealed').value = new Date(Date.now() + 8 * 3600000).toISOString().slice(0,19); };
 bind('plan', async () => {
  await request('plan', {...identifiers(), state:apiState()});
  await refresh();
  return '本场采集范围和模型配方已登记。下一手公开前可锁定预测。';
 });
 bind('lock', async () => {
  if (over()) throw Error(endLabel());
  if (pending.length) throw Error('请在点选实际英雄前锁定预测');
  const result = await request('lock', {...identifiers(), state:apiState(), beforeReveal:field('before').checked, requirePlan:true});
  field('before').checked = false;
  await refresh();
  return `已锁定第 ${result.game} 局第 ${result.stage + 1} 阶段 · ${new Date(result.lockedAt).toLocaleString('zh-CN', {timeZone:'Asia/Shanghai'})}`;
 });
 bind('finish', async () => {
  const plan = selectedPlan();
  if (!plan || plan.closed) throw Error('请选择待结算的场次');
  const wins = ['firstWins','secondWins'].map(name => field(name).valueAsNumber);
  if (wins.some(n => !Number.isInteger(n))) throw Error('请填入两队的实际胜局');
  const score = Object.fromEntries(plan.scope.teams.map((team, i) => [team, wins[i]]));
  const invalidStages = field('invalid').value.trim().split('\n').filter(line => line.trim()).map(line => {
   const match = line.trim().match(/^(\d+)\/(\d+)\s+(.+)$/);
   if (!match) throw Error('无效登记请按“局号/阶段号 原因”逐行填写');
   return {game:Number(match[1]), stage:Number(match[2])-1, reason:match[3]};
  });
  await request('close', {...identifiers(), score, invalidStages, reviewed:field('reviewed').checked});
  await refresh();
  return '本场已结算，复核结果、漏采记录和原始预测均可导出。';
 });
 bind('actual', async () => {
  const protocol = selectedPlan()?.studyProtocol;
  const times = [field('revealed').value];
  if (protocol && pending.length === 2) times.push(field('revealedSecond').value);
  if (times.some(time => !time)) throw Error('请填写每位实际英雄的首次公开时间');
  const result = await request('actual', {...identifiers(), game:state.history.length + 1, stage:state.actions.length,
    heroes:[...pending], state:apiState(), revealedAt:times[0] + '+08:00',
    ...(protocol ? {heroReveals:pending.map((hero, index) => ({hero, at:times[index] + '+08:00'}))} : {})});
  await refresh();
  return `已登记 ${result.expected.join(' + ')}。关闭后点击“确认”，进入下一阶段。`;
 });
 bind('export', async () => {
  const result = await request('export');
  const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], {type:'application/json'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'kpl-bp-prospective.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return '已导出预测与标签档案';
 });
})();
