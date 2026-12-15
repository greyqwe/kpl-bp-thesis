/* V8.1 evidence and same-cohort development results, never fabricated live odds. */
(() => {
 'use strict';
 const percent=x=>Number.isFinite(x)?`${(100*x).toFixed(1)}%`:'—';
 window.BPV81={
  card(r,i,expanded){return `<article class="rec prediction-rec"><div class="rec-head"><span>V8.1 · 方案 ${i+1}</span><span class="score">排序 ${r.rankingScore.toFixed(3)}</span></div><h3>${r.heroes.map(h=>`${image(h)}${esc(h)}`).join(' + ')}</h3><button class="primary" data-adopt="${i}">带入${r.heroes.length===2?'这组双选':'该英雄'}</button><details ${expanded?'open':''}><summary>推荐依据与缺失信息</summary>${r.reasons.map(x=>`<p>${esc(x)}</p>`).join('')}${r.risks.map(x=>`<p class="data-note">${esc(x)}</p>`).join('')}</details>${caseEvidence(r)}</article>`;},
  panel(result){const m=result.metadata,d=m.development?.all;return `<section class="behaviour-panel"><h3>V8.1完整动作预测</h3><p>当前保留 ${result.candidateCount} 个候选，固定展示前8个完整方案；双选两位同时确认。</p><p>历史统计截止 ${esc(m.cutoff)}。${d?`旧开发集 ${d.series} 场BO、${d.states}阶段的Top8为 ${percent(d.top8)}。`:''}${m.developmentIncludesBanFilter?'此历史分数包含Ban分路筛选。':'此历史分数未包含Ban分路筛选。'}</p><p class="data-note">开发成绩来自历史10Ban档案，不自动等于本地跨局禁用限制下的成绩。当前分数用于排序，独立新赛事验证与当前版本资料仍待补齐。完整对照见“本轮升级实验”。</p></section>`;}
 };
 $('openV8Report').onclick=async()=>{
  $('predictionReport').showModal();$('predictionReportBody').textContent='读取本轮升级实验…';
  try{
   const response=await fetch('/api/v8-report');const report=await response.json();if(!response.ok)throw new Error(report.error||'读取失败');
   if(!report.available){$('predictionReportBody').textContent='实验正在准备，完成的配置会逐项出现在这里。';return;}
   predictionReportData=report;$('exportPredictionReport').disabled=false;
   const rows=report.runs.map(r=>`<tr><th>${esc(r.name)}</th><td>${percent(r.metrics.all.top8)}</td><td>${percent(r.metrics.ban.top8)}</td><td>${percent(r.metrics.single.top8)}</td><td>${percent(r.metrics.double.top8)}</td></tr>`).join('');
   const c=report.calibration;
   $('predictionReportBody').innerHTML=`<h3>本轮Top8升级实验</h3><p class="notice">${esc(report.notice)}</p><p>各项采用同一批旧开发题；表中为BO等权命中率，双选需整组命中。新范围与旧V7报告不同，不能把百分比直接当作升级差值。</p><div class="review-table"><table><thead><tr><th>配置</th><th>整体</th><th>Ban</th><th>单选</th><th>双选整组</th></tr></thead><tbody>${rows}</tbody></table></div>${report.selected?`<p>当前预选：${esc(report.selected.name)}；${report.selected.targetReached?'旧开发点估计达到80%，仍需独立新数据确认。':'旧开发目标80%尚未达到。'}</p>`:''}${c?`<p>预留旧BO检查：${c.checkMetrics.all.series}场、${c.checkMetrics.all.states}阶段，Top8 ${percent(c.checkMetrics.all.top8)}。${c.preciseProbabilityEnabled?'':'当前不显示逐次精确概率。'}</p>`:''}<p>DeepSeek：${report.ai?'已准备离线重排输入':'离线接口已接入，效果实验待准备'}；本轮API付费调用为0，未得出AI提升结论；GPT未接入。</p>`;
  }catch(e){$('predictionReportBody').textContent=e.message;}
 };
})();
