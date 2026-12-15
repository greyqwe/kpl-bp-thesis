/* Evidence display only: no paid calls, no BP commits, no automatic patch selection. */
(() => {
 'use strict';
 const e=esc, pct=x=>Number.isFinite(x)?(100*x).toFixed(2)+'%':'未知';
 const safeURL=u=>{try{const x=new URL(u);return x.protocol==='https:'&&!x.username&&!x.password?x.href:null;}catch{return null;}};
 const source=f=>{const url=safeURL(f.source?.url);return url?`<a href="${e(url)}" target="_blank" rel="noopener noreferrer">${e(f.source.title)}</a>`:'来源未核实';};
 const background=f=>`<div class="season-fact"><b>${e(f.season)} · ${e(f.subject)}</b><p>${e(f.summary)}</p><p class="data-note">${e(f.limitations)}</p><small>${source(f)} · 发布 ${e(f.source.publishedAt)} · 核验收录 ${e(f.source.retrievedAt)}<br>发布背景资料，不代表已确认当前KPL版本或强度增幅。</small></div>`;
 const phaseRow=f=>`<tr><th>${e(f.hero)}</th><td>${f.early.toFixed(4)}</td><td>${f.mid.toFixed(4)}</td><td>${f.late.toFixed(4)}</td></tr>`;
 const phaseTable=rows=>`<div class="season-table"><table><thead><tr><th>英雄</th><th>前期指标</th><th>中期指标</th><th>后期指标</th></tr></thead><tbody>${rows.map(phaseRow).join('')}</tbody></table></div>`;
 const phasePreview=p=>`<details class="season-phase"><summary>${e(p.title)} · ${e(p.snapshotDate)} · ${p.rows.length}条预览</summary><p>${e(p.notice)}</p>${phaseTable(p.rows)}<p class="data-note">分段：${e(p.tier||'页面未显示')} · 样本量：${p.sampleGames??'未公开'} · ${p.algorithmTesting?'算法测试中':'算法状态未确认'} · ${source(p)}</p></details>`;
 const fact=f=>`<div class="season-fact"><b>${e(f.hero)}${f.target?' → '+e(f.target):''}</b><p>${e(f.summary)}</p>${f.kind==='ladder'?`<p>顶端巅峰赛：胜率 ${pct(f.winRate)} · 出场率 ${pct(f.pickRate)}<br>窗口 ${e(f.windowStart)} 至 ${e(f.windowEnd)} · 样本 ${f.sampleGames??'未公开'}<br>出场率口径：${e(f.pickRateDefinition)}。巅峰赛数据不等于KPL胜率。</p>`:''}<p>适用环境：${f.scope==='kpl'?'职业比赛服':'正式服'} · 版本 ${e(f.patchId)}<br>条件：${f.conditions.length?e(f.conditions.join('；')):'无额外登记条件'}${f.conditionsMet===false?'（尚未确认，不计入特征）':''}</p><small>${source(f)} · 发布 ${e(f.source.publishedAt)} · 收录 ${e(f.source.retrievedAt)}</small></div>`;
 const priorCard=window.BPV81.card,priorPanel=window.BPV81.panel;
 window.BPV81.card=(r,i,expanded)=>{
  const html=priorCard(r,i,expanded),facts=r.seasonEvidence?.facts||[],phases=r.seasonEvidence?.phaseEvidence||[];
  if(!facts.length&&!phases.length)return html;
  const end=html.lastIndexOf('</article>');if(end<0)return html;
  return html.slice(0,end)+`<details class="season-evidence"><summary>版本与克制依据（${facts.length+phases.length}条）</summary>${facts.map(fact).join('')}${phases.length?`<p>营地时段指标公开预览：${e(phases[0].snapshotDate)}；分段未显示、算法测试中。原始指标不按胜率解释。</p>${phaseTable(phases)}`:''}<p class="data-note">本轮仅补充依据，未改变预测排序。</p></details>`+html.slice(end);
 };
 window.BPV81.panel=r=>{
  const s=r.metadata?.seasonEvidence;
  return priorPanel(r)+(s?`<p class="data-note">研究目标：${e(s.targetSeason||'未指定')}。赛季依据：${s.patchConfirmed?`${e(s.patchId)}，${s.availableCount}条可用`:'比赛版本未确认'}；${s.pendingCount}项待核验。${e(s.notice)}</p>${s.releaseBackground?.length?`<details><summary>预测日前已获知的赛季发布说明</summary>${s.releaseBackground.map(background).join('')}</details>`:''}`:'');
 };
 const originalState=apiState;
 let patchId=null;
 apiState=function(){return {...originalState(),seasonContext:{patchId}};};
 const dialog=document.createElement('dialog');dialog.id='seasonEvidenceDialog';
 dialog.innerHTML='<div class="analysis-head"><h2>赛季强度与克制资料</h2><button type="button" id="closeSeasonEvidence">关闭</button></div><div id="seasonEvidenceBody"></div>';
 document.body.append(dialog);
 document.getElementById('closeSeasonEvidence').onclick=()=>dialog.close();
 document.getElementById('openSeasonEvidence').onclick=async()=>{
  dialog.showModal();const body=document.getElementById('seasonEvidenceBody');body.textContent='读取资料状态…';
  try{
   const response=await fetch('/api/season-evidence');const data=await response.json();if(!response.ok)throw Error(data.error||'读取失败');
   body.innerHTML=`<p class="notice">${e(data.notice||'资料需与当前比赛服版本匹配。')}</p><h3>研究目标：${e(data.targetSeason||'未指定')}</h3><label>本场比赛服版本 <select id="seasonPatch"><option value="">尚未确认</option>${data.patches.map(p=>`<option value="${e(p.id)}">${e(p.label)} · ${e(p.effectiveAt)}</option>`).join('')}</select></label><p class="data-note">只在有依据时选择对应版本；不会自动把正式服版本当作KPL比赛服版本。选择仅保留在当前页面。</p><h3>已核实发布说明：${data.contextFacts?.length||0}条</h3>${(data.contextFacts||[]).map(background).join('')}<h3>版本匹配的统计与克制记录：${data.records.length}条</h3>${data.records.length?data.records.map(fact).join(''):'<p>尚无可用于排序的营地统计与当前版本克制记录，Top8排序保持原样。</p>'}<details class="season-pending"><summary>待核验与已发现的资料线索（${data.pending.length}项）</summary>${data.pending.map(p=>`<div class="season-fact"><b>${e(p.claim)}</b><p>需要：${e(p.needs)}</p>${(p.sources||[]).map(s=>`<p>${source({source:s})}</p>`).join('')}<small>线索未经当前版本核验，未参与模型排序</small></div>`).join('')}</details><p class="data-note">克制按有方向的直接关系记录；A克制B、B克制C，不会推导A克制C。装备增强也不会让所有同位置英雄统一加分。</p>`;
   const previews=(data.phaseSnapshots||[]).map(phasePreview).join('');
   if(previews)body.insertAdjacentHTML('afterbegin',`<section class="season-phase-data"><h3>已读取的王者营地公开数据</h3>${previews}</section>`);
   const select=document.getElementById('seasonPatch');select.value=patchId||'';
   select.onchange=()=>{patchId=select.value||null;window.BPAI?.invalidate();analyse();};
  }catch(error){body.textContent=error.message;}
 };
})();
