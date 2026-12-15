/* V8.3 remains optional; no silent migration of stored model or predictions. */
(() => {
 'use strict';
 const percent=x=>Number.isFinite(x)?`${(100*x).toFixed(2)}%`:'—';
 const previousCard=window.BPV81.card,previousPanel=window.BPV81.panel;
 window.BPV81.card=(r,i,expanded)=>r.modelVersion!=='v8.3'?previousCard(r,i,expanded):
  previousCard(r,i,expanded).replace('V8.1 ·','V8.3 ·');
 window.BPV81.panel=result=>{
  if(result.predictor!=='v83')return previousPanel(result);
  const m=result.metadata,c=m.rollingComparison;
  return `<section class="behaviour-panel"><h3>V8.3 · 滚动历史预测</h3><p>参数训练截止：${esc(m.parameterTrainBefore)}之前；历史统计更新至：${esc(m.cutoff)}。不读取预测日及之后的比赛。</p><p>本阶段评估 ${result.candidateCount} 个完整合法动作，只显示Top8；双选两名一起确认。</p>${c?`<p>同批45场旧开发BO：原版 ${percent(c.baseline.all.top8)} → 滚动版 ${percent(c.updated.all.top8)}，约+${(100*c.deltaTop8).toFixed(2)}个百分点。</p><p class="notice">差值95%区间 ${(100*c.deltaInterval95[0]).toFixed(2)} 至 ${(100*c.deltaInterval95[1]).toFixed(2)}个百分点，跨0；不能确认稳定提升，也不是新赛事成绩。</p>`:''}<p class="data-note">只更新已知公开历史，不虚构补丁强度或选手训练赛能力。原V5/V8.1仍可切回；本轮结果见“V8.3新旧对照”。</p></section>`;
 };
 const button=document.createElement('button');button.id='openV83Report';button.textContent='V8.3新旧对照';
 $('openV8Report').after(button);
 button.addEventListener('click',async()=>{
  $('predictionReport').showModal();$('predictionReportBody').textContent='读取固定新旧对照…';
  try{
   const response=await fetch('/api/v83-report');const r=await response.json();if(!response.ok)throw new Error(r.error||'报告不可用');
   predictionReportData=r;$('exportPredictionReport').disabled=false;
   const rows=[['all','整体'],['ban','Ban'],['single','单选'],['double','双选整组']].map(([k,label])=>
    `<tr><th>${label}</th><td>${percent(r.baseline[k].top8)}</td><td>${percent(r.updated[k].top8)}</td><td>${(100*(r.updated[k].top8-r.baseline[k].top8)).toFixed(2)}个百分点</td></tr>`).join('');
   $('predictionReportBody').innerHTML=`<h3>V8.3滚动历史：原版与新版</h3><p>45场旧开发BO、3128个阶段，按整场BO等权统计；双选两人整组一致才算命中。固定一次比较，旧基线已逐题精确复现。</p><div class="review-table"><table><thead><tr><th>类型</th><th>原版</th><th>滚动版</th><th>差值</th></tr></thead><tbody>${rows}</tbody></table></div><p class="notice">整体差值区间 ${(100*r.deltaInterval95[0]).toFixed(2)} 至 ${(100*r.deltaInterval95[1]).toFixed(2)}个百分点，跨0：点估计略好，但尚不能确认稳定提升；单选有所下降，未达到80%。</p><p>后续日期的预测允许使用此前已公开的比赛历史，属于按时间逐步更新的评估，不是完全不更新信息的静态测试。参数与训练截止未变。</p><p>这次没有调用DeepSeek，不能把结果算作AI收益。尚未保存新本地密钥；真实AI对照另行执行。独立新赛事仍待封存验证。</p>`;
  }catch(e){$('predictionReportBody').textContent=e.message;}
 });
})();
