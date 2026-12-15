/* Live evidence context only; no BP reset, committed action or paid API invocation. */
(() => {
 'use strict';
 const oldState=apiState;
 apiState=function(){const r=oldState();return state.predictor==='v89'?{...r,predictionContext:{mode:'live'}}:r;};
 const oldCard=window.BPV81.card,oldPanel=window.BPV81.panel;
 window.BPV81.card=(r,i,expanded)=>{
  let html=oldCard(r.modelVersion==='v8.9'?{...r,modelVersion:'v8.4'}:r,i,expanded);
  if(r.modelVersion!=='v8.9')return html;
  html=html.replace('V8.4 ·','V8.9 ·');const d=r.contextEvidence;
  if(!d)return html;
  const end=html.lastIndexOf('</article>');if(end<0)return html;
  const rows=d.heroes.map(f=>`<p><b>${esc(f.hero)}</b>${f.rates?`<br>展示胜率 ${(100*f.rates.winRate).toFixed(1)}% · 出场 ${(100*f.rates.pickRate).toFixed(1)}% · 禁用 ${(100*f.rates.banRate).toFixed(1)}%`:''}${f.phases?`<br>前/中/后指标：${f.phases.map(x=>x.toFixed(4)).join(' / ')}`:''}</p>`).join('');
  const relations=d.relations.filter(x=>x.weight>0).slice(0,6).map(x=>`<p><b>${esc(x.source)} → ${esc(x.target)}【${esc(x.kind)}】</b><br>${esc(x.reason)}<br><small>条件尚未确认；作为潜在针对，不是实测对位胜率。</small></p>`).join('');
  return html.slice(0,end)+`<details class="season-evidence"><summary>为什么改变排序：原模型第${d.baseRank}名 · 查看计算依据</summary><p>原模型名次85% ＋ S45资料15%；仅在原模型前64个完整方案内重排。三率/条件针对/时段适配分：${['market','counter','tempo'].map(k=>d.components[k].toFixed(3)).join(' / ')}。这些分数不是命中概率。</p>${rows}${relations}<p class="data-note">胜率含较低分段样本；时段原始指标定义与样本量未公开。推演关系不计分，重复或互为镜像的关系不累计。</p></details>`+html.slice(end);
 };
 window.BPV81.panel=r=>{
  if(r.predictor!=='v89')return oldPanel(r);
  const s=r.metadata?.predictionContext;
  return `${matchRecommendationContext(r)}<p><strong>V8.9：${s?.rankingEnabled?'S45三率、时段强度、条件克制已参与排序':'新增资料未满足日期或校验条件，沿用原排序'}</strong></p><p>展示8个完整方案，双选两名英雄一起计算、一起提交。原模型名次占85%，新增先验占15%；这组权重未经新赛事拟合，尚无独立命中率。</p><p class="data-note">收录 ${esc(s?.knownAt||'未知')} · 133个英雄形态 · 702组有方向关系。旧比赛回放禁止使用事后资料。${esc(s?.error||'卡片中的“查看计算依据”可展开原始指标与成立条件。')}</p>`;
 };
 // Existing evidence dialog reports the older registry: label its scope explicitly.
 const evidenceButton=document.getElementById('openSeasonEvidence'),priorOpen=evidenceButton?.onclick;
 if(evidenceButton&&priorOpen)evidenceButton.onclick=async event=>{
  await priorOpen(event);
   const body=document.getElementById('seasonEvidenceBody');if(!body)return;
   body.querySelector('[data-context-v89]')?.remove();
   const p=document.createElement('p');p.dataset.contextV89='';p.className='notice';
   p.textContent='V8.9另外加载了本次上传的133条三率、133条时段曲线、702组条件关系；这些是实验先验，已用于V8.9重排。以下旧登记表只列正式核验资料，不包含该实验包。';body.prepend(p);
 };
})();
