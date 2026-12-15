/* Supplemental public evidence; no stored game/model reset or automatic AI calls. */
(() => {
 'use strict';
 const percent=x=>Number.isFinite(x)?`${(100*x).toFixed(2)}%`:'—';
 const originalCard=window.BPV81.card,originalPanel=window.BPV81.panel;
 const evidenceCard=rows=>`<details class="player-history-evidence"><summary>选手历史使用记录</summary>${rows.map(e=>
  `<p><b>${esc(e.player||'名单未知')} · ${esc(e.hero)}</b><br>${e.identity?`公开使用 ${e.games} 次 · 近90日 ${e.recent90} 次<br>最近使用：${esc(e.lastUsed||'未观测')}<br>明确在${esc(e.role)}使用 ${e.roleHeroGames} 次；分路不明 ${e.unknownRoleHeroGames} 次`:'选手身份未匹配，经验未知'}<br><small>仅使用 ${esc(e.asOf)} 之前的记录${e.sources?.[0]?.url?.startsWith('https://pvp.qq.com/')?` · <a href="${esc(e.sources[0].url)}" target="_blank" rel="noopener noreferrer">公开比赛来源示例</a>`:''}</small></p>`).join('')}<p class="data-note">公开使用经验不等于训练赛熟练度；未观测不等于不会玩。跨队身份未核实的记录暂不合并。</p></details>`;
 window.BPV81.card=(r,i,expanded)=>{
  let html=originalCard(r.modelVersion==='v8.6'?{...r,modelVersion:'v8.4'}:r,i,expanded);
  if(r.modelVersion==='v8.6')html=html.replace('V8.4 ·','V8.6 ·');
  if(!r.playerEvidence?.length)return html;
  const end=html.lastIndexOf('</article>');
  return html.slice(0,end)+evidenceCard(r.playerEvidence)+html.slice(end);
 };
 window.BPV81.panel=r=>{
  const history=r.metadata?.playerHistory;if(!history)return originalPanel(r);
  const intro=r.predictor==='v86'?`${matchRecommendationContext(r)}<p>已切换选手历史实验排序。旧开发整体未提升，建议与原版对照。</p>`:originalPanel(r);
  return intro+`<p class="data-note">选手公开记录截至 ${esc(history.cutoff||'无记录')}，包含 ${history.observations||0} 条历史使用记录。${history.rankingEnabled?'本次排序使用扩展画像。':'本次仅补充依据，原排序保持。'}</p><button type="button" data-player-history-report>查看选手历史扩展对照</button>`;
 };
 document.addEventListener('click',async event=>{
  if(!event.target.closest('[data-player-history-report]'))return;
  $('predictionReport').showModal();$('predictionReportBody').textContent='读取固定对照结果…';
  try{
   const response=await fetch('/api/player-history/report');const report=await response.json();
   if(!response.ok)throw new Error(report.error||'报告不可用');
   predictionReportData=report;$('exportPredictionReport').disabled=false;
   const rows=[['all','整体'],['ban','Ban'],['single','单选'],['double','双选整组']].map(([key,name])=>
    `<tr><th>${name}</th><td>${percent(report.baseline[key].top8)}</td><td>${percent(report.updated[key].top8)}</td></tr>`).join('');
   const ai=report.deepseek,aiText=ai?`<p>另取相同30个旧开发局面：原模型命中 ${ai.metrics.all.baseline.hits}/30，之前DeepSeek ${ai.previousMetrics.all.aiPolicy.hits}/30，补充选手记录后DeepSeek ${ai.metrics.all.aiPolicy.hits}/30，25%融合 ${ai.metrics.all.hybrid.hits}/30。不是3128题的成绩。</p>`:'';
   const retrain=report.retraining;
   const retrainText=retrain?`<h3>进一步检查：重新训练能否利用选手信息</h3><p>同一批旧开发题。两组采用相同训练参数，区别只是是否增加32个选手特征。</p><div class="review-table"><table><thead><tr><th>阶段</th><th>原线上模型</th><th>同方案重训</th><th>重训＋选手信息</th></tr></thead><tbody>${[['all','整体'],['ban','Ban'],['single','单选'],['double','双选整组']].map(([k,name])=>`<tr><th>${name}</th><td>${percent(retrain.reference[k].top8)}</td><td>${percent(retrain.arms.retrained_control[k].top8)}</td><td>${percent(retrain.arms.retrained_player[k].top8)}</td></tr>`).join('')}</tbody></table></div><p>选手信息相对同方案重训：${(100*retrain.deltaVsMatchedControl).toFixed(2)}个百分点；95%区间 ${(100*retrain.intervalVsMatchedControl[0]).toFixed(2)} 至 ${(100*retrain.intervalVsMatchedControl[1]).toFixed(2)}。相对原线上模型：${(100*retrain.deltaVsDeployed).toFixed(2)}个百分点。</p><p>未调用AI，未使用新赛事或保留校准集，默认模型未自动替换。</p>`:'';
   $('predictionReportBody').innerHTML=`<h3>补充2022年以来选手记录：固定对照</h3><p>同一批45场BO、3128个步骤，按BO等权统计；双选两人整组一致才算命中。</p><div class="review-table"><table><thead><tr><th>阶段</th><th>原版</th><th>扩展选手历史</th></tr></thead><tbody>${rows}</tbody></table></div><p>整体差值95%区间：${(100*report.deltaInterval95[0]).toFixed(2)} 至 ${(100*report.deltaInterval95[1]).toFixed(2)} 个百分点。没有证据证明整体提升，默认排序未替换。</p><p>保留 ${report.sourceAudit.games} 小局、${report.sourceAudit.observations} 条选手使用记录；最近数据 ${esc(report.sourceAudit.throughDate)}。旧8Ban比赛仅用于选手经验，不混入当前BP顺序。</p>${aiText}${retrainText}<p class="notice">这是旧开发集诊断，尚未独立新赛事验证，也不能证明80%。当前版本补丁、跨队转会身份及训练赛能力仍需补充。</p>`;
  }catch(e){$('predictionReportBody').textContent=e.message;}
 });
})();
