'use strict';

const dashboard = (() => {
 const labels = {
  reference:'年总回放参考模型', ban_residual:'Ban 重排（固定历史）',
  ban_residual_recent:'Ban 重排（更新历史）', double_residual:'双选重排',
  frequency:'阶段频次基线',
 };
 const kinds = {all:'整体', ban:'Ban', single:'单选', double:'双选整组'};
 const primary = new Set(Object.keys(labels).filter(key=>key!=='frequency'));
 const percent = value => (100*value).toFixed(2)+'%';
 const points = value => (value>=0?'+':'−')+(100*Math.abs(value)).toFixed(2);
 let reportRequest;
 let configKey;

 async function read(path) {
  const response = await fetch(path, {cache:'no-cache'});
  if (!response.ok) throw new Error('无法读取本地评测资料（HTTP '+response.status+'）');
  return response.json();
 }

 function reportData() {
  if (!reportRequest) reportRequest = read('/bp_dashboard_report.json').catch(error => {
   reportRequest = undefined;
   throw error;
  });
  return reportRequest;
 }

 function replayArm(source, model, profile) {
  if (profile === 'kpl_2026_jan') {
   return source.combined[model] || source.january[model];
  }
  if (profile === 'observed_10ban') return source.archived[model];
 }

 function showConfig(state, result) {
  const model = result?.predictor || state.predictor;
  const cutoff = result?.metadata?.cutoff;
  const profile = state.ruleProfile;
  const name = labels[model] || result?.metadata?.model || predictorLabel(model);
  const matched = state.ranking === 'prediction' && primary.has(model) &&
   (profile === 'kpl_2026_jan' || profile === 'observed_10ban');
  $('dashboardActiveModel').textContent = `${result?'本阶段':'已选'}模型 ${name} · ${cutoff?'历史截至 '+cutoff:'历史截止待生成'}`;
  $('useThesisConfig').setAttribute('aria-pressed', String(model === 'ban_residual_recent' &&
   profile === 'kpl_2026_jan' && state.ranking === 'prediction'));
  const key = JSON.stringify([model, profile, matched]);
  if (configKey === key) return;
  configKey = key;
  const target = $('dashboardReplayScore');
  target.textContent = matched ? '正在读取年总回放' : '';
  if (!matched) return;
  reportData().then(source => {
   if (configKey !== key) return;
   const metrics = replayArm(source, model, profile)?.all;
   target.textContent = metrics ? `年总历史回放 · ${metrics.series} 场 BO · Top8 ${percent(metrics.top8)}` : '';
  }).catch(() => {
   if (configKey === key) {
    configKey = undefined;
    target.textContent = '年总回放暂不可读';
   }
  });
 }

 function configureModels() {
  const select = $('predictor');
  // Keep the original options and values so restored drafts retain their model.
  const currentModel = select.value;
  const common = new Set(primary);
  common.add(currentModel);
  const archive = $('dashboardHistory').open;
  for (const option of select.options) {
   if (labels[option.value]) option.textContent = labels[option.value];
   option.hidden = !archive && !common.has(option.value);
  }
  for (const id of ['openV7Report','openV8Report','openV83Report','openV86Report']) {
   const button = $(id);
   if (button&&button.parentElement!==$('dashboardHistoryTools')) $('dashboardHistoryTools').append(button);
  }
 }

 document.addEventListener('DOMContentLoaded', ()=>{
  $('dashboardHistory').addEventListener('toggle', configureModels);
  $('predictor').addEventListener('change', configureModels);
  configureModels();
 });

 function table(headers, rows) {
  return `<div class="review-table"><table><thead><tr>${headers.map(h=>`<th scope="col">${h}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`;
 }

 function compare(arms, selected) {
  return table(['模型','整体 Top8','Ban','单选','双选整组'], Object.entries(arms).map(([arm, metrics])=>
   `<tr class="${arm===selected?'current-model':''}"><th scope="row">${esc(labels[arm])}</th>${Object.keys(kinds).map(k=>`<td>${percent(metrics[k].top8)}</td>`).join('')}</tr>`));
 }

 async function seriesDetails(details, arm) {
  details.querySelector('p').textContent='正在读取逐场记录…';
  try {
   const groups = await read(`/bp_dashboard_${arm}.json`);
   details.querySelector('p').textContent='逐场显示命中阶段数。展开比赛查看真实动作与未命中的 Top8。';
   const sorted = Object.entries(groups).sort((a,b)=>b[1].date.localeCompare(a[1].date));
   details.insertAdjacentHTML('beforeend', sorted.map(([id,g])=>
    `<details class="dashboard-series"><summary>${esc(g.date)} · ${esc(id.split(':').at(-1))} · ${g.hits}/${g.states}（${percent(g.hits/g.states)}）</summary></details>`).join(''));
   details.querySelectorAll('.dashboard-series').forEach((match,i)=>{
    match.addEventListener('toggle', ()=>{
     if (!match.open) return;
     const action = heroes => esc(heroes.join(' + '));
     const rows = sorted[i][1].misses.map(([game,stage,kind,truth,choices])=>
      `<tr><th scope="row">第${game}局 · 第${stage}手</th><td>${kinds[kind]}</td><td>${action(truth)}</td><td>${choices.map(action).join(' / ')}</td></tr>`);
     match.insertAdjacentHTML('beforeend',rows.length?table(['阶段','类型','真实动作','当时的 Top8'],rows):'<p>本场全部命中。</p>');
    }, {once:true});
   });
  } catch(e) { details.querySelector('p').textContent=e.message; }
 }

 async function report(model, profile, ranking, name) {
  const knownProfile = ['kpl_2026_jan','observed_10ban'].includes(profile);
  if (!primary.has(model)||!knownProfile||ranking!=='prediction') {
   $('predictionReportBody').innerHTML=`<p class="notice">${esc(name)} · 当前规则和用途组合暂无对应的年总回放报告。可在分析面板的“历史模型与实验”查看其他实验。</p>`;
   return null;
  }
  const source = await reportData();
  const january = profile==='kpl_2026_jan';
  const combined = january && Object.hasOwn(source.combined, model);
  const arm = replayArm(source, model, profile);
  if (!arm) {
   $('predictionReportBody').textContent='当前模型在此规则档案下暂无评测。';
   return null;
  }
  const cohort = combined ? '2026-10-02 至 11-14 · 54 场 BO · 236 局' : '2026-10-02 至 11-08 · 53 场 BO · 230 局';
  const d = source.diagnostic;
  const pair = (a,b,interval) => `<p>整体 Top8 配对差值 ${points(a.all.top8-b.all.top8)} 个百分点，95% 区间 ${points(interval[0])} 至 ${points(interval[1])}。</p>`;
  const matched = january ? {...source.january,ban_residual_recent:source.rolling,frequency:source.frequency} : source.archived;
  const overview = Object.entries(kinds).map(([key,label])=>
   `<div><span>${label} Top8</span><strong>${percent(arm[key].top8)}</strong><small>${arm[key].states.toLocaleString()} 个阶段</small></div>`).join('');
  $('predictionReportBody').innerHTML=`
   <section class="dashboard-report-intro"><h3>${esc(labels[model])}</h3>
   <p>${cohort} · ${arm.all.states.toLocaleString()} 个阶段<br>${january?'KPL 2026 年 1 月规则':'赛事归档规则'} · 历史回放 · BO 等权</p>
   <div class="dashboard-metrics">${overview}</div>
   <p>整体 Top1 ${percent(arm.all.top1)} · 整体 Top8 研究目标 80%<br>双选按两名英雄整组命中，忽略组内顺序。年总错例参与过方案开发，独立赛事验证待完成。</p></section>
   ${combined?`<h3>截至决赛的同批比较</h3>${compare(source.combined,model)}
   ${pair(source.combined.ban_residual_recent,source.combined.ban_residual,source.paired.combined)}
   <details><summary>11 月 14 日决赛 · 6 局常规 BP</summary>${compare(source.final,model)}</details>`:''}
   <details ${combined?'':'open'}><summary>截至 11 月 8 日的同批比较 · 53 场 BO</summary>${compare(matched,model)}
   ${january?'<p>固定历史 Ban 重排与参考模型</p>'+pair(source.january.ban_residual,source.january.reference,source.paired.ban)
    +'<p>更新历史与固定历史 Ban 重排</p>'+pair(source.rolling,source.january.ban_residual,source.paired.rolling):''}</details>
   ${january?'<details id="dashboardSeries"><summary>逐场结果与漏猜阶段</summary><p></p></details>':''}
   <details><summary>双选错误诊断 · 归档规则双选重排实验</summary>
   <p>共 ${d.states} 个双选阶段。正确组合未进入 Top96 的漏猜有 ${d.outside96} 次，进入 Top96 但未进入 Top8 的漏猜有 ${d.inside96} 次。</p></details>`;
  const details = $('dashboardSeries');
  details?.querySelector('summary').addEventListener('click', ()=>seriesDetails(details,model), {once:true});
  return {available:true,model,profile,cohort,metrics:arm,matched,combined:combined?source.combined:undefined,
   final:combined?source.final:undefined,paired:january?source.paired:undefined,diagnostic:source.diagnostic,sources:source.sources};
 }

 return {configureModels, report, showConfig};
})();
