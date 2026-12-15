/* Real local recommendation API. No static MCTS CSV or invented reasons. */
'use strict';
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const KEY = 'kpl-evidence-bp-v1';
const review=window.BPReview;
let data, state, pending = [], previewAssignment = null, lane = '全部', latest = null, requestNumber = 0, controller, busy = false, expandedRecs = false;
const initial = () => ({version:1, bo:5, teams:{blue:'成都AG超玩会',red:'佛山DRG'}, rosters:{}, actions:[], history:[], ranking:'prediction',predictor:'learned',predictionUiVersion:6,yuanliuPolicy:'same_team_one'});
const predictorLabel = mode => ({learned:'V5 分阶段预测',v8:'V8.1 新版开发候选',v7:'V7 联合排序（实验）',v4:'学习型 V4 对照',baseline:'旧版基线'}[mode]||mode);
const policyLabel = mode => ({baseline:'沿用 V4',v4:'沿用 V4',stage_only:'阶段权重',role_only:'对应分路与选手',conditional_only:'条件双选',combined:'分路与条件证据组合'}[mode]||mode);
function save() { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch { $('hint').textContent='浏览器未允许保存，当前记录仅保留在本页'; } }
function apiState() { const {bo,teams,rosters,actions,history,ranking,predictor}=state;return {bo,teams,rosters,actions,history,ranking,predictor:predictor||'learned',yuanliuPolicy:state.yuanliuPolicy||'legacy',ruleProfile:state.ruleProfile||'local',...(['v7','v8'].includes(predictor)?{draftDate:new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date())}:{})}; }
const isYuanliu = h => data?.heroes?.find(x=>x.name===h)?.familyId==='yuanliu'||h?.startsWith('元流之子(');
function familyOverflow(heroes){return state.yuanliuPolicy==='same_team_one'&&heroes.filter(isYuanliu).length>1;}
function current() { return data.stages[state.actions.length]; }
function picks(side, actions=state.actions) { return actions.flatMap((hs,i) => data.stages[i][0]===side && data.stages[i][1]==='pick' ? hs : []); }
function bans(side) { return state.actions.flatMap((hs,i) => data.stages[i][0]===side && data.stages[i][1]==='ban' ? hs : []); }
function used(team) { return state.history.flatMap(g => picks(Object.keys(g.teams).find(s=>g.teams[s]===team),g.actions)); }
function wins(team) { return state.history.filter(g=>g.winner===team).length; }
function over() { return Object.values(state.teams).some(t=>wins(t)>=Math.floor(state.bo/2)+1) || state.history.length>=state.bo; }
function blockedReason(h) {
 if(!current() || over()) return '本局或系列赛已完成';
 const [side,type]=current(), opp=side==='blue'?'red':'blue';
 if(bans('blue').includes(h)||bans('red').includes(h)) return '本局已禁用';
 if(picks('blue').includes(h)||picks('red').includes(h)) return '本局已选';
 if(type==='pick' && used(state.teams[side]).includes(h)) return '本队在本系列赛已使用，不能重复选择';
 if(type==='ban' && state.ruleProfile!=='observed_10ban' && used(state.teams[opp]).includes(h)) return '对方本系列已使用，无需再禁';
 if(type==='pick'&&familyOverflow([...picks(side),h]))return '当前本地规则：同队每局只选一个元流之子职业';
 return '';
}
function image(h) { const path=window.KPL_HERO_ASSETS?.[h]; return path ? `<img src="${esc(path)}" alt="${esc(h)}" loading="lazy" decoding="async">` : esc(h?.[0]||'?'); }
document.addEventListener('error', e=>{if(e.target instanceof HTMLImageElement){const t=document.createElement('span');t.textContent=e.target.alt?.[0]||'?';e.target.replaceWith(t);}},true);
function stageName() { const s=current(); return s ? `${s[0]==='blue'?'蓝方':'红方'} · ${s[1]==='ban'?'禁用':'选择'} ${s[2]} 名英雄${s[2]===2?'（同时提交）':''}` : '本局 BP 完成'; }
function renderPool() {
 const filtered=data.heroes.filter(h=>lane==='全部'||h.roles.includes(lane));
 $('tabs').innerHTML=['全部',...data.roles].map(r=>`<button data-lane="${esc(r)}" class="${r===lane?'on':''}">${esc(r)}</button>`).join('');
 $('heroPool').innerHTML=filtered.map(({name:h})=>{const reason=blockedReason(h)||(!pending.includes(h)&&current()?.[1]==='pick'&&familyOverflow([...picks(current()[0]),...pending,h])?'待选中已有元流职业，请先取消':''); return `<button class="hero ${pending.includes(h)?'selected':''}" data-hero="${esc(h)}" aria-pressed="${pending.includes(h)}" ${reason?'disabled':''} title="${esc(reason||h)}"><span class="portrait">${image(h)}</span><span class="name">${esc(h)}</span></button>`;}).join('');
 $('poolCount').textContent=`${lane} · ${filtered.filter(h=>!blockedReason(h.name)).length} 可用 / ${filtered.length} 名`;
}
function assignment(heroes) {
 let result=null;
 function walk(i, taken, map) { if(result) return; if(i===heroes.length){result=map;return;} const h=heroes[i]; for(const r of data.heroes.find(x=>x.name===h)?.roles||[]){if(!taken.includes(r))walk(i+1,[...taken,r],{...map,[h]:r});} }
 walk(0,[],{});
 // Manual off-meta lineups must still show every locked portrait. Slots in
 // this fallback are display positions, not a claim of valid lane coverage.
 return result||Object.fromEntries(heroes.map((h,i)=>[h,data.roles[i]]));
}
function renderPlayers() {
 for(const side of ['blue','red']) {
  const team=state.teams[side], locked=picks(side), preview=current()?.[0]===side && current()?.[1]==='pick'?pending:[], hs=[...locked,...preview];
  const map=(preview.length?(previewAssignment||assignment(hs)):(state.assignments?.[side]||assignment(hs))), roster=state.rosters[side]||{};
  $(''+side+'Players').innerHTML=`<div class="team-name">${esc(team)} · ${wins(team)}胜</div>`+data.roles.map(r=>{const h=hs.find(h=>map[h]===r);return `<div class="player ${preview.includes(h)?'active':''}"><div class="portrait">${image(h)}</div><div>${esc((roster[r]||'待配置选手').split('.').pop())}<small>${esc(r)} · ${esc(h||'待选择')}${preview.includes(h)?' · 待确认':''}</small></div></div>`;}).join('')+`<div class="history-title">本队系列赛已用 · ${used(team).length}</div><div class="used">${used(team).map(h=>`<span title="本队不能再选">${image(h)}${esc(h)}</span>`).join('')||'暂无'}</div><p class="history-note">这些英雄本队后续不能再选，对方无需再禁。记录跟随战队，不随红蓝换边重置。</p>`;
  if(state.ruleProfile==='observed_10ban')$(side+'Players').innerHTML=$(side+'Players').innerHTML.replace('对方无需再禁。','历史实验档案允许对方继续禁用。');
  $(side+'BanTitle').textContent=`${team} · 本局禁用`;
  const bh=bans(side); $(side+'Bans').innerHTML=Array.from({length:5},(_,i)=>`<div class="ban ${bh[i]?'filled':''}" title="${esc(bh[i]||'待禁用')}">${bh[i]?image(bh[i]):i+1}</div>`).join('');
 }
}
function render() {
 $('seriesLabel').textContent=`BO${state.bo} · 第${Math.min(state.history.length+(over()?0:1),state.bo)}局 · ${wins(state.teams.blue)} : ${wins(state.teams.red)}`;
 $('stageLabel').textContent=over()?'系列赛结束':`${stageName()} · 阶段 ${Math.min(state.actions.length+1,17)}/17`;
 $('confirm').hidden=!current()||over(); $('confirm').disabled=busy||pending.length!==current()?.[2];
 $('undo').disabled=busy||!state.actions.length||over(); $('finish').hidden=!!current()||over();
 for(const id of ['configure','ranking','predictor','recCount','refresh','quickRefresh','next','reset'])$(id).disabled=busy;
 $('winner').innerHTML=Object.values(state.teams).map(t=>`<option>${esc(t)}</option>`).join('');
 $('hint').textContent=over()?'系列赛已结束，可在设置中开始新系列赛':!current()?'请登记实际胜方（推荐评分不决定比赛胜负）':`${stageName()} · ${pending.join(' + ')||'尚未选择'} · ${pending.length}/${current()[2]}`;
 const phase=state.actions.length<4?0:state.actions.length<8?1:state.actions.length<14?2:3;
 $('phaseRail').innerHTML=['首轮禁用','首轮选人','次轮禁用','末轮选人'].map((label,i)=>`<span class="${!current()||i<phase?'done':i===phase?'active':''}">${label}</span>`).join('');
 const next=data.stages[state.actions.length+1];
 $('nextStage').textContent=over()?'系列赛结束':!current()?'本局 BP 完成，请登记实际胜方':next?`接下来：${next[0]==='blue'?'蓝方':'红方'}${next[1]==='ban'?'禁用':'选择'} ${next[2]} 名${next[2]===2?'（同时提交）':''}`:'接下来：确认最后一手并登记本局胜方';
 $('ruleStamp').textContent=state.yuanliuPolicy==='same_team_one'?'本地职业约束：同队每局最多一位元流；不同职业不连锁禁用。':'兼容旧存档：沿用职业ID规则。可在新系列赛设置中启用同队限一位。';
 if(state.ruleProfile==='observed_10ban')$('ruleStamp').textContent+=' 历史20动作实验：允许Ban对手已用英雄；未核验完整赛事规则。';
 renderPool(); renderPlayers();
}
function choose(h) {
 if(blockedReason(h)||busy) return;
 if(!pending.includes(h)&&current()?.[1]==='pick'&&familyOverflow([...picks(current()[0]),...pending,h])){$('hint').textContent='待选中已有元流职业，请先取消该职业';return;}
 previewAssignment=null;
 const n=current()[2];
 if(pending.includes(h)) pending=pending.filter(x=>x!==h);
 else if(n===1) pending=[h];
 else if(pending.length<n) pending.push(h);
 else { $('hint').textContent='已选满两名，请先取消其中一名或直接带入另一组方案'; return; }
 render();
}
function adopt(i) {
 const rec=latest?.recommendations[i]; if(!rec||busy||rec.heroes.some(blockedReason))return;
 if(current()?.[1]==='pick'&&familyOverflow([...picks(current()[0]),...rec.heroes])){$('hint').textContent='这组方案不符合当前元流同队约束，请重新分析';return;}
 pending=[...rec.heroes]; state.assistContext=review.context(apiState());save();previewAssignment=rec.assignment; render(); $('analysis').close();
 $('hint').textContent=`已带入 ${pending.join(' + ')}，点击“确认”一次提交本阶段`;
}
function recCard(r,i,expanded=false) {
 const parts=Object.entries(r.scoreParts||{}).map(([name,value])=>`<div><span>${esc(name)}</span><b>${value>=0?'+':''}${value.toFixed(3)}</b></div>`).join('');
 if(r.predictionShare!==undefined)return predictionCard(r,i,expanded,parts);
 return `<article class="rec"><div class="rec-head"><span>方案 ${String(i+1).padStart(2,'0')}</span><span class="score">决策评分 ${(r.decisionScore??r.evidenceScore).toFixed(3)}</span></div><h3>${r.heroes.map(h=>`${image(h)}${esc(h)}`).join(' + ')}</h3><p>${esc(Object.entries(r.assignment).filter(([h])=>r.heroes.includes(h)).map(([h,role])=>h+' → '+role).join('；'))}</p><button class="primary" data-adopt="${i}">一键带入${r.heroes.length===2?'这组双选':'该英雄'}</button><p class="decision-reason">${esc(r.reasons[0])}</p><details ${expanded?'open':''}><summary>为什么这样选 · 分数拆解 · 证据与风险</summary><p>推荐评分与历史选择倾向独立，不代表胜率。${latest?.ranking==='search'?'当前采用回应推演实验排序，增加的推演项不等于已验证收益。':''}</p><div class="score-parts">${parts}</div>${latest?.ranking==='search'?`<p>回应推演增量：${((r.decisionScore??r.evidenceScore)-r.evidenceScore).toFixed(3)}</p>`:''}${r.reasons.slice(1).map(x=>`<p>${esc(x)}</p>`).join('')}${r.risks.map(x=>`<p class="risk">注意：${esc(x)}</p>`).join('')}</details>${caseEvidence(r)}<div class="prediction"><small>若采用此方案，${r.responses[0]?.side===current()?.[0]?'本方下一阶段':'对方下一手'}可能：</small>${r.responses.map(x=>`<span>${x.type==='ban'?'Ban':'Pick'} ${esc(x.heroes.join(' + '))} · 相对倾向 ${(x.share*100).toFixed(1)}%</span>`).join('')||'<span>本局已无后续动作</span>'}<p class="data-note">独立行为模型：在全部合法候选内归一化，基于训练期公开记录，未校准概率。未展示选项仍有概率质量。</p></div></article>`;
}
function predictionCard(r,i,expanded,parts) {
 if(r.modelVersion==='v8.1')return window.BPV81?.card(r,i,expanded)||'';
 const side=current()?.[0],team=state.teams[side]||'',typ=current()?.[1]==='ban'?'禁用':'选择';
 if(r.rankingScore!==undefined)return `<article class="rec prediction-rec"><div class="rec-head"><span>V7 实验 · 第 ${i+1} 组</span><span class="score">排序评分 ${r.rankingScore.toFixed(3)}</span></div><h3>${r.heroes.map(h=>`${image(h)}${esc(h)}`).join(' + ')}</h3><p>${esc(Object.entries(r.assignment||{}).filter(([h])=>r.heroes.includes(h)).map(([h,role])=>h+' → '+role).join('；'))}</p><button class="primary" data-adopt="${i}">带入${r.heroes.length===2?'这组双选':'该英雄'}</button><details ${expanded?'open':''}><summary>公开证据与限制</summary>${r.reasons.map(x=>`<p>${esc(x)}</p>`).join('')}${r.risks.map(x=>`<p class="risk">${esc(x)}</p>`).join('')}<p class="data-note">以上是公开统计依据，不是模型因果解释；排序评分不是选择概率或胜率。需要后续路径时点击“条件流程推演”。</p></details>${caseEvidence(r)}</article>`;
 return `<article class="rec prediction-rec ${i===0?'top-prediction':''}"><div class="rec-head"><span>预测 ${i+1}${i===0?' · 首选':''}</span><span class="score">相对倾向 ${(r.predictionShare*100).toFixed(1)}%</span></div><h3>${r.heroes.map(h=>`${image(h)}${esc(h)}`).join(' + ')}</h3><p>预测 ${esc(team)} 本阶段${typ}${r.heroes.length===2?'这组英雄（两位同时确认）':'该英雄'}。</p><button class="primary" data-adopt="${i}">带入这${r.heroes.length===2?'组预测':'个预测'}</button><details ${expanded?'open':''}><summary>预测依据与历史支持</summary>${r.reasons.map(x=>`<p>${esc(x)}</p>`).join('')}<div class="score-parts">${parts}</div><p class="data-note">各项是对模型倾向的贡献，不是胜率。比例尚未做概率校准。</p>${r.risks.map(x=>`<p class="risk">${esc(x)}</p>`).join('')}</details>${caseEvidence(r)}<div class="prediction"><small>如果本次预测发生，后续可能：</small>${r.responses.map(x=>`<span>${x.side==='blue'?'蓝方':'红方'} ${x.type==='ban'?'Ban':'Pick'} ${esc(x.heroes.join(' + '))} · ${(x.share*100).toFixed(1)}%</span>`).join('')||'<span>本局已无后续阶段</span>'}</div></article>`;
}
function caseEvidence(rec) {
 const rows=rec.historicalCases||[];
 const source=row=>/^https:\/\/pvp\.qq\.com\/matchdata\/scheduleDetails\.html\?league_id=\d+&match_id=\d+$/.test(row.sourceURL||'')?` · <a href="${esc(row.sourceURL)}" target="_blank" rel="noopener noreferrer">官方来源入口</a>`:'';
 return `<details class="case-evidence"><summary>核对历史比赛案例 · ${rows.length} 条</summary><p>${esc(rec.historicalCaseNotice||'此服务版本未提供可追溯案例。')}</p>${rows.map(row=>`<div class="case-row"><b>${esc(row.date)} · ${esc(row.team)} vs ${esc(row.opponent)}</b><p>阶段 ${row.stage} ${row.type==='ban'?'禁用':'选择'}：${esc(row.heroes.join(' + '))}；${row.sameTeam?'同队':'其他队伍'}记录，已公开选人重合 ${row.sharedRevealedHeroes} 名。</p><p>当时本方已选：${esc(row.own.join('、')||'无')}<br>对方已选：${esc(row.enemy.join('、')||'无')}</p><small>比赛ID ${esc(row.match)} · 小局ID ${esc(row.battle)}${source(row)}</small></div>`).join('')}<p class="data-note">历史案例来自当前训练快照，不等于最优决策；同阶段记录不代表当时版本与今天一致。</p></details>`;
}
function predictionPanel() {
 const options=latest?.currentPrediction||[];
 if(!options.length)return '';
 if(latest.predictor==='v8')return window.BPV81?.panel(latest)||'';
 if(latest.fallback)return `<p class="notice">V7本次未执行，实际使用V5：${esc(latest.fallback.reason)}。本次候选按V5生成，不能作为V7预测结果。</p>`;
 if(latest.predictor==='v7'){
  const comparison=latest.metadata.v7?.developmentComparison;
  return `<section class="behaviour-panel"><h3>V7 联合动作排序 · 实验</h3><p>完整评估 ${latest.candidateCount} 组合法方案，双选两人同时提交。历史特征截至 ${esc(latest.metadata.cutoff)}；权重训练截至 ${esc(latest.metadata.predictorFit?.trainThrough)}。</p><p class="notice">当前分数用于排序，尚未校准为真实选择概率；新比赛事前验证尚未完成。开发对照请点击“V7开发对照”。</p>${comparison?`<p class="notice">同批开发Top1：V7 ${(100*comparison.M4.top1).toFixed(1)}%，统计对照 ${(100*comparison.B1.top1).toFixed(1)}%。${comparison.M4.top1<=comparison.B1.top1?'本版未超过统计对照，默认V5保留。':'开发结果仍需新比赛确认。'}</p>`:''}<p>规则档案：${state.ruleProfile==='observed_10ban'?'历史20动作实验':'工作台自定义'}；当前首发名单及补丁需核验。</p></section>`;
 }
 const stats=review.summary(state,data.stages);
 const feedback=`本系列已提交 ${stats.committed} 个阶段，其中 ${stats.recorded} 个有新版可核对记录。采用建议 ${stats.assisted} 个；撤回/替代留档 ${stats.inactive} 个。详情可在“回放与导出”查看。`;
 const mass=latest.predictionSummary;
 const predictionFirst=latest.ranking==='prediction';
 return `<details class="behaviour-panel" ${predictionFirst?'open':''}><summary>下一阶段预测 · ${esc(options[0].heroes.join(' + '))} 等 ${options.length} 组（未校准）</summary><div class="advice-head"><h3>${esc(state.teams[current()?.[0]]||'')} · ${esc(stageName())}</h3><span class="data-note">条件路径在上方“条件流程推演”查看</span></div><p>${predictionFirst?'下方按真实选择倾向排序，可切换 V4 或旧版基线对照。':'下方决策建议与本阶段预测采用不同排序。'}评估了 ${latest.candidateCount} 组合法方案；历史数据截止 ${esc(latest.metadata.cutoff)}。</p>${latest.stagePolicy?`<p class="data-note">当前模型：${esc(predictorLabel(state.predictor))}；本阶段${state.predictor==='baseline'?'使用旧版基线':`使用${esc(policyLabel(latest.stagePolicy))}`}。阶段策略只在训练期内部选定，不按这批历史验证结果更换。</p>`:''}${mass?`<p class="notice">预测前 ${mass.shownCount} 组占模型倾向 ${(mass.shownMass*100).toFixed(1)}%；其他组合合计 ${(mass.otherMass*100).toFixed(1)}%。</p>`:''}${predictionFirst?'':`<div class="forecast-options">${options.map((x,i)=>`<div><b>${i+1}.</b> ${x.heroes.map(h=>`${image(h)}${esc(h)}`).join(' + ')}<small>相对倾向 ${(x.share*100).toFixed(1)}% · 本队同阶段 ${x.rawTeamSamples??'未知'} 场原始记录</small></div>`).join('')}</div>`}<p class="data-note">双选按整组预测；相对倾向不是命中率。实际 Top1/Top3/Top8 可在“真实比赛历史对照”查看。</p><p class="data-note">${esc(feedback)}</p></details>`;
}
function recordPrediction(snapshot,heroes,stage) {
 const request=apiState();
 return review.record(state,snapshot,heroes,stage,request,{assisted:state.assistContext===review.context(request)});
}
function renderAdvice() {
 const recs=latest?.recommendations||[],shown=expandedRecs?recs:recs.slice(0,3);
 const banPolicy=latest?.banRolePolicy;
 $('banRoleNote').hidden=!banPolicy?.applicable;
 $('banRoleNote').textContent=banPolicy?.applicable?banPolicy.notice:'';
 $('recommendations').innerHTML=shown.map((r,i)=>compactRecCard(r,i)).join('')||(latest?.completed?'<p>本局或系列赛已完成。</p>':'<p class="notice">暂无符合当前规则与分路约束的方案，请检查选人或撤回。</p>');
 $('showMore').hidden=recs.length<=3;$('showMore').textContent=expandedRecs?'收起，只看前3组':`展开其余 ${Math.max(0,recs.length-3)} 组方案`;
 $('adviceSummary').textContent=latest?.completed?'本局已结束':`${stageName()} · ${recs.length} 组候选${expandedRecs?'':'，先看前3组'}`;
 $('analysisSummary').innerHTML=predictionPanel()+(banPolicy?.applicable?`<details class="behaviour-panel"><summary>Ban分路筛选 · 排除 ${banPolicy.excludedCount} 位</summary><p>${esc(banPolicy.notice)}</p><p>本次排除：${esc(banPolicy.excluded.join('、')||'无')}</p><p class="notice">筛选后尚未单独评测，旧版命中率不能作为本版成绩；模型原分数未重新归一化。</p></details>`:'');
 $('analysisBody').innerHTML=(latest?.recommendations||[]).map((r,i)=>recCard(r,i,true)).join('');
}
function compactRecCard(r,i){
 const score=r.rankingScore!==undefined?`排序 ${r.rankingScore.toFixed(3)}`:r.predictionShare!==undefined?`相对倾向 ${(100*r.predictionShare).toFixed(1)}%`:`决策评分 ${(r.decisionScore??r.evidenceScore).toFixed(3)}`;
 const roles=Object.entries(r.assignment||{}).filter(([h])=>r.heroes.includes(h)).map(([h,role])=>`${h} → ${role}`).join('；');
 const reason=r.banRoleReason||(r.predictionShare!==undefined?(r.reasons?.[2]||r.reasons?.[0]):r.reasons?.[0]);
 return `<article class="rec-compact"><div class="compact-head"><span>方案 ${String(i+1).padStart(2,'0')}${i===0?' · 首选':''}</span><b>${esc(score)}</b></div><div class="compact-heroes">${r.heroes.map(h=>`<span>${image(h)}${esc(h)}</span>`).join('')}</div><p class="compact-role">${esc(roles||'禁用目标')}</p><p class="compact-reason">${esc(reason||'请查看完整依据')}</p><div class="compact-actions"><button class="primary" data-adopt="${i}">带入${r.heroes.length===2?'这组双选':'该英雄'}</button><button data-inspect="${i}">依据</button></div></article>`;
}
async function post(path, extra={}) {
 const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...apiState(),...extra})});
 const body=await response.json(); if(!response.ok)throw new Error(body.error||'请求失败'); return body;
}
async function analyse() {
 if(busy)return;
 window.BPAI?.invalidate();
 const id=++requestNumber; controller?.abort(); controller=new AbortController(); latest=null;
 const request=apiState();
 expandedRecs=false;$('showMore').hidden=true;$('adviceSummary').textContent='正在计算当前阶段…';
 $('banRoleNote').hidden=true;$('banRoleNote').textContent='';
 $('adviceTitle').textContent=state.ranking==='prediction'?(current()?.[2]===2?'下一阶段双选预测':'下一阶段真实选择预测'):(current()?.[2]===2?'双英雄组合 · 全量分路检查':'决策建议 · 公开证据');
 if($('forecastDialog').open)$('forecastDialog').close();
 $('recommendations').innerHTML='<p>正在按当前 BP 状态重新搜索…</p>';
 $('analysisBody').innerHTML='<p>正在重新搜索…</p>';
 $('analysisSummary').innerHTML='';
 try {
  const response=await fetch('/api/recommend',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...request,limit:Number($('recCount').value)}),signal:controller.signal});
  const body=await response.json(); if(!response.ok)throw new Error(body.error||'分析失败'); if(id!==requestNumber)return;
  latest={...body,receivedAt:new Date().toISOString()};review.capture(state,latest,request,latest.receivedAt);save();if(body.assignments){state.assignments=body.assignments;renderPlayers();} const m=body.metadata;
  const activePredictor=body.predictor||state.predictor;
  $('dataNote').textContent=`${m.season} · 历史数据 ${m.valid_bp_games} 局，截至 ${m.cutoff} · ${activePredictor==='learned'?m.predictionStatus||predictorLabel('learned'):predictorLabel(activePredictor)}。${state.ranking==='prediction'?'按下一阶段真实选择倾向排序':state.ranking==='search'?'回应推演实验':'按阵容决策评分排序'}。${m.missing.join('；')}。`;
  if(body.fallback)$('dataNote').textContent=`V7未执行，已明确回退到V5：${body.fallback.reason}。`+$('dataNote').textContent;
  renderAdvice();window.BPAI?.ready();
 } catch(e) { if(e.name==='AbortError'||id!==requestNumber)return; $('adviceSummary').textContent='分析未完成';$('recommendations').innerHTML=`<p class="error">推荐未生成：${esc(e.message)}。请检查本地服务；不会用静态候选冒充实时推荐。</p>`;$('analysisBody').innerHTML=`<p class="error">${esc(e.message)}</p>`; }
}
function fillRosters(side, team, saved) {
 $(side+'Roster').innerHTML=data.roles.map(r=>`<label>${esc(r)}<input data-role="${esc(r)}" value="${esc(saved?.[r]||data.rosters[team]?.[r]||'')}" placeholder="完整选手名，例如 成都AG.一诺"></label>`).join('');
}
function openSetup() {
 if(busy)return;
 $('bo').value=state.bo;
 for(const side of ['blue','red']) {$(side+'Team').innerHTML=data.teams.map(t=>`<option ${t===state.teams[side]?'selected':''}>${esc(t)}</option>`).join('');fillRosters(side,state.teams[side],state.rosters[side]);$(side+'Team').disabled=!!state.actions.length||!!state.history.length;}
 $('bo').disabled=!!state.actions.length||!!state.history.length;
 $('yuanliuPolicy').value=state.yuanliuPolicy||'legacy';$('yuanliuPolicy').disabled=!!state.actions.length||!!state.history.length;
 $('bpRuleProfile').value=state.ruleProfile||'local';$('bpRuleProfile').disabled=!!state.actions.length||!!state.history.length;
 $('setup').showModal();
}
$('tabs').addEventListener('click',e=>{const b=e.target.closest('[data-lane]');if(b){lane=b.dataset.lane;renderPool();$('heroPool').scrollTop=0;}});
$('heroPool').addEventListener('click',e=>{const b=e.target.closest('[data-hero]');if(b)choose(b.dataset.hero);});
for(const id of ['recommendations','analysisBody']) $(id).addEventListener('click',e=>{const b=e.target.closest('[data-adopt]');if(b){adopt(Number(b.dataset.adopt));return;}const inspect=e.target.closest('[data-inspect]');if(!inspect)return;const i=Number(inspect.dataset.inspect),r=latest?.recommendations[i];if(r){$('analysisBody').innerHTML=recCard(r,i,true);$('analysis').showModal();}});
$('showMore').onclick=()=>{expandedRecs=!expandedRecs;renderAdvice();};
$('confirm').addEventListener('click',async()=>{if(busy||pending.length!==current()?.[2])return;busy=true;const snapshot=state.frozenPrediction,submitted=[...pending],stage=state.actions.length;let accepted=false;render();try{const result=await post('/api/validate',{pending:submitted});recordPrediction(snapshot,submitted,stage);state.actions=result.actions;state.assignments=result.assignments;state.frozenPrediction=null;state.assistContext=null;pending=[];previewAssignment=null;save();accepted=true;}catch(e){$('hint').textContent=e.message;}finally{busy=false;if(accepted){render();analyse();}else{for(const id of ['configure','ranking','predictor','recCount','refresh','quickRefresh','next','reset'])$(id).disabled=false;$('confirm').disabled=pending.length!==current()?.[2];$('undo').disabled=!state.actions.length;}}});
$('undo').addEventListener('click',()=>{if(busy||!state.actions.length)return;state.actions.pop();review.undo(state,state.history.length+1,state.actions.length);state.assistContext=null;state.assignments=null;pending=[];previewAssignment=null;save();render();analyse();});
$('next').addEventListener('click',()=>{if(busy||current()||over())return;state.history.push({teams:{...state.teams},actions:state.actions,winner:$('winner').value});state.actions=[];state.assignments=null;state.frozenPrediction=null;state.assistContext=null;if($('swap').checked){[state.teams.blue,state.teams.red]=[state.teams.red,state.teams.blue];[state.rosters.blue,state.rosters.red]=[state.rosters.red,state.rosters.blue];}pending=[];previewAssignment=null;save();render();analyse();});
$('configure').onclick=()=>data&&openSetup();$('cancelSetup').onclick=()=>$('setup').close();
for(const side of ['blue','red']) $(side+'Team').onchange=e=>fillRosters(side,e.target.value);
$('setupForm').onsubmit=e=>{e.preventDefault();if(busy)return;if($('blueTeam').value===$('redTeam').value)return alert('请选择两支不同队伍');state.bo=Number($('bo').value);if(!state.actions.length&&!state.history.length){state.yuanliuPolicy=$('yuanliuPolicy').value;state.ruleProfile=$('bpRuleProfile').value;}for(const side of ['blue','red']){state.teams[side]=$(side+'Team').value;state.rosters[side]=Object.fromEntries([...$(side+'Roster').querySelectorAll('input')].map(x=>[x.dataset.role,x.value.trim()]));}pending=[];state.frozenPrediction=null;state.assistContext=null;save();$('setup').close();render();analyse();};
$('reset').onclick=()=>{if(busy||!window.confirm('确定清空此页面保存的系列赛及回放记录？建议先在“回放与导出”备份，此操作不能撤销。'))return;state=initial();pending=[];previewAssignment=null;$('ranking').value='prediction';$('predictor').value='learned';save();$('setup').close();render();analyse();openSetup();};
$('ranking').onchange=()=>{state.ranking=$('ranking').value;if(state.ranking!=='prediction'&&['v7','v8'].includes(state.predictor)){state.predictor='learned';$('predictor').value='learned';}save();analyse();};
$('predictor').onchange=()=>{if(busy)return;state.predictor=$('predictor').value;if(['v7','v8'].includes(state.predictor)){state.ranking='prediction';$('ranking').value='prediction';}save();analyse();};
$('refresh').onclick=analyse;$('quickRefresh').onclick=analyse;$('recCount').onchange=analyse;$('openDetails').onclick=()=>{renderAdvice();$('analysis').showModal();};$('closeDetails').onclick=()=>$('analysis').close();
$('openCatalog').onclick=()=>{if(data){renderCatalog();$('catalogDialog').showModal();}};
$('closeCatalog').onclick=()=>$('catalogDialog').close();
function renderCatalog(){
 const catalog=data.metadata?.catalog;
 if(!catalog){$('catalogBody').textContent='当前服务未提供身份目录，请重启服务。';return;}
 const metric=(n,label)=>`<div><strong>${n}</strong><small>${label}</small></div>`;
 const group=row=>`<section class="catalog-group"><h3>${esc(row.label)}</h3><div class="catalog-portraits">${row.members.map(h=>{const hero=data.heroes.find(x=>x.name===h);return `<span>${image(h)}${esc(h)} · ID ${esc(hero?.bpId||'?')}</span>`;}).join('')}</div><p>${esc(row.note)}</p></section>`;
 $('catalogBody').innerHTML=`<p>目录核对：${esc(catalog.checkedOn)}。可选条目、角色分组和赛事准入是三种不同口径。</p><div class="catalog-metrics">${metric(catalog.entries,'可选 BP 身份')}${metric(catalog.families,'展示角色组，非禁选身份')}${metric(catalog.portraitFiles,'本地头像文件')}</div><p class="notice">${esc(catalog.limitations)}</p>${catalog.groups.map(group).join('')}<section class="catalog-group"><h3>新增：${esc(catalog.additions.join('、'))}</h3><div class="catalog-portraits">${catalog.additions.map(h=>`<span>${image(h)}${esc(h)}</span>`).join('')}</div><p>目录和头像已补齐；没有虚构职业比赛样本或当前版本强度。赛事资格需以具体赛事公告核验。</p></section><p class="data-note">${esc(catalog.source)}<br>目录指纹：${esc(catalog.fingerprint)}</p>`;
}
let predictionReportData=null;
function renderPredictionReport(report) {
 if(!report.available){$('predictionReportBody').innerHTML=`<p>${esc(report.reason||'历史评测尚未生成')}</p>`;$('exportPredictionReport').disabled=true;return;}
 $('exportPredictionReport').disabled=false;
 const active=report.activeMethod||'v4_learned',activeLabel=report.referenceOnly?'冻结 V5（历史目录）':report.activeLabel||'V4';
 const labels={popularity:'热门频次',v3_baseline:'旧版基线',v4_learned:'学习型 V4',v5_selected:'V5 分阶段',v5_role_only:'仅分路匹配',v5_stage_only:'仅阶段权重',v5_conditional_only:'仅条件双选',v5_combined:'全部组合',v6_legacy:'V6旧规则兼容',v6_same_team_one:'V6本地同队限一位'},kinds={all:'整体',ban:'Ban',single:'单选',double:'双选整组'};
 const fmt=(n,d)=>d?`${n}/${d} · ${(100*n/d).toFixed(1)}%`:'无样本';
 const row=m=>`<tr class="${m.method===active?'current-model':''}"><th scope="row">${esc(labels[m.method]||m.method)}</th><td>${esc(kinds[m.kind]||m.kind)}</td><td>${fmt(m.hit1_count,m.states)}</td><td>${fmt(m.hit3_count,m.states)}</td><td>${fmt(m.hitk_count,m.states)}</td></tr>`;
 const table=(rows,caption)=>`<div class="review-table"><table><caption>${caption}</caption><thead><tr><th>模型</th><th>类型</th><th>Top1</th><th>Top3</th><th>Top8</th></tr></thead><tbody>${rows.map(row).join('')}</tbody></table></div>`;
 const main=new Set(['v4_learned',active]),overall=report.metrics.find(x=>x.method===active&&x.kind==='all');
 const ablations=report.metrics.filter(x=>!main.has(x.method));
 const stages=(report.stageMetrics||[]).filter(x=>main.has(x.method)).map(m=>`<tr><th>${m.stage+1}</th><td>${esc(labels[m.method]||m.method)}</td><td>${fmt(m.hit1_count,m.states)}</td><td>${fmt(m.hitk_count,m.states)}</td></tr>`).join('');
 const ci=report.paired_top1_delta_cluster_95;
 const workspace=report.workspaceRegression;
 const workspaceHtml=workspace?`<details open><summary>V6目录与本地规则复核（未重新训练）</summary><p>${esc(workspace.notice)}</p>${table(workspace.metrics.filter(m=>m.kind==='all'),'V6同一历史集总体结果')}<details><summary>按Ban / 单选 / 双选查看</summary>${table(workspace.metrics.filter(m=>m.kind!=='all'),'V6分类型结果')}</details></details>`:'';
 $('predictionReportBody').innerHTML=`<p>在真实比赛的历史 BP 前缀上预测下一阶段。训练 ${report.trainGames} 小局，截至 ${esc(report.trainThrough)}；验证 ${report.series} 场 BO、${report.states} 个阶段。</p>${report.referenceOnly?`<p class="notice">${esc(report.referenceNotice)}</p>`:''}${workspaceHtml}${overall?`<p class="prediction-result">${esc(activeLabel)} 首选整组命中 ${fmt(overall.hit1_count,overall.states)}<br><small>首选目标 80% · ${overall.reached80Top1?'本次历史样本达到目标':'本次历史样本尚未达到目标'}</small></p>`:''}${table(report.metrics.filter(x=>main.has(x.method)),'冻结历史模型对照：相同数据划分、相同候选数量')}${ci?`<p class="notice">相对 V4，整体 Top1 差值的 BO 配对重采样95%区间为 ${(100*ci[0]).toFixed(2)} 至 ${(100*ci[1]).toFixed(2)} 个百分点。${ci[0]<=0&&ci[1]>=0?'区间跨零，不能宣称稳定提升。':'仍需新增比赛确认。'}</p>`:''}${stages?`<details><summary>逐阶段核对（包括下降与未改善项）</summary><div class="review-table"><table><thead><tr><th>提交阶段</th><th>模型</th><th>Top1</th><th>Top8</th></tr></thead><tbody>${stages}</tbody></table></div><p>提交阶段16是末轮蓝方双选。策略在训练期内部选定，不根据本表挑选最好版本。</p></details>`:''}${ablations.length?`<details><summary>分路 / 阶段权重 / 条件双选消融对照</summary>${table(ablations,'实验版本；不按本表结果挑选默认模型')}</details>`:''}<p>Top1：第一组预测完全一致。Top3/Top8：真实选择在前三/前八组中。双选须两位都相同，忽略组内顺序。</p><p class="notice">此历史验证集已用于开发，仍需新增比赛确认效果；本页操作回放另行统计。线上模型使用 ${report.onlineGames} 局历史统计，与离线训练快照有别。</p><p>模型给出的相对倾向不是实际命中率；这里也不评价比赛胜率、最终英雄集合相似度或整局连续预测准确率。</p>`;
}
$('openPredictionReport').onclick=async()=>{
 $('predictionReportBody').textContent='正在读取真实历史比赛对照…';$('predictionReport').showModal();$('exportPredictionReport').disabled=true;
 try{const response=await fetch('/api/prediction-report');if(!response.ok)throw new Error('服务未返回评测');predictionReportData=await response.json();renderPredictionReport(predictionReportData);}
 catch(e){$('predictionReportBody').textContent='读取失败：'+e.message;}
};
$('closePredictionReport').onclick=()=>$('predictionReport').close();
$('exportPredictionReport').onclick=()=>{
 if(!predictionReportData?.available)return;
 const url=URL.createObjectURL(new Blob([JSON.stringify(predictionReportData,null,2)],{type:'application/json;charset=utf-8'}));
 const a=document.createElement('a');a.href=url;a.download=predictionReportData.runs?'kpl-bp-v8_1-development.json':predictionReportData.activeMethod==='v5_selected'?'kpl-next-action-v5-evaluation.json':'kpl-next-action-v4-evaluation.json';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
};
function renderReview() {
 const s=review.summary(state,data.stages),meta=latest?.metadata||data.metadata||{};
 const ratio=(n,d)=>d?`${n}/${d}（${(100*n/d).toFixed(1)}%）`:'无有效样本';
 const rows=[['ban','Ban'],['single','单选'],['double','双选整组']].map(([k,label])=>{const g=s.groups[k];return `<tr><th scope="row">${label}</th><td>${g.count}</td><td>${ratio(g.hit1,g.count)}</td><td>${ratio(g.hit3,g.count)}</td><td>${ratio(g.hit8,g.count)}</td></tr>`;}).join('');
 $('reviewBody').innerHTML=`<p>已提交 <b>${s.committed}</b> 个阶段 · 新版可核对 <b>${s.recorded}</b> 个 · 未覆盖 ${s.missing} 个。</p><p>采用建议 ${s.assisted} 个；手动输入（建议已展示）${s.manualExposed} 个；重做 ${s.revised} 个；撤回/替代留档 ${s.inactive} 个；旧版记录 ${s.legacy} 个。</p><div class="review-table"><table><caption>当前有效操作记录；双选必须整组命中</caption><thead><tr><th>类型</th><th>有效阶段</th><th>Top1</th><th>Top3</th><th>Top8</th></tr></thead><tbody>${rows}</tbody></table></div><p>同一输入和模型首次返回的预测会冻结。重新分析不替换该预测；撤回保留痕迹，不会当成一次新的独立比赛验证。旧版缺失的事前预测不会事后补造。</p><p class="data-note">当前模型 ${esc(meta.model||'尚未连接')} · 数据截止 ${esc(meta.cutoff||'未知')}<br>模型指纹：<code>${esc(meta.modelFingerprint||'当前服务未提供，请重启服务')}</code><br>指纹用于识别版本，不是防篡改凭证。JSON 含输入、预测和实际选择；Markdown 是汇总报告，不含原始 CSV。</p>`;
}
$('openReview').onclick=()=>{if(data&&state){renderReview();$('reviewDialog').showModal();}};
$('closeReview').onclick=()=>$('reviewDialog').close();
function exportReview(format) {
 try {
  const report=review.payload(state,data.stages,latest?.metadata||data.metadata);
  const content=format==='json'?JSON.stringify(report,null,2):review.markdown(report);
  const url=URL.createObjectURL(new Blob([content],{type:format==='json'?'application/json;charset=utf-8':'text/markdown;charset=utf-8'}));
  const a=document.createElement('a');a.href=url;a.download=`kpl-bp-review-${new Date().toISOString().replace(/[:.]/g,'-')}.${format}`;
  document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
 }catch(e){$('reviewBody').textContent='导出失败：'+e.message+'。当前记录仍保留在浏览器中。';}
}
$('exportReviewJson').onclick=()=>exportReview('json');$('exportReviewMd').onclick=()=>exportReview('md');
$('closeForecast').onclick=()=>$('forecastDialog').close();
$('showForecast').addEventListener('click',async()=>{
 if(busy)return;
 const version=requestNumber;
 $('forecastBody').innerHTML='<p>正在按公开前缀生成条件路径…</p>';$('forecastDialog').showModal();
 try{
  const result=await post('/api/forecast');if(version!==requestNumber)return;
  const branches=result.branches||[{firstHeroes:result.steps[0]?.assumed.heroes||[],steps:result.steps}];
  const isV7=['v7','v8'].includes(state.predictor);
  const step=row=>`<article class="forecast-step"><b>阶段 ${row.stage} · ${row.assumed.side==='blue'?'蓝方':'红方'} ${row.assumed.type==='ban'?'禁用':'选择'}</b><h3>${row.assumed.heroes.map(h=>`${image(h)}${esc(h)}`).join(' + ')}</h3><p>${isV7?`条件排序评分 ${(row.assumed.score??0).toFixed(3)}，不是选择概率`:`条件相对倾向 ${(row.assumed.share*100).toFixed(1)}%`}；备选：${esc(row.alternatives.map(x=>x.heroes.join(' + ')).join(' / '))}</p></article>`;
  $('forecastBody').innerHTML=`<p class="notice">${esc(result.warning)}</p><p>只改变首步假设，后续按该条件下排序最高的选项延伸；不是最可能的三条完整路径。</p>${!isV7&&result.unshownFirstMass!==undefined?`<p>其他首步选项合计占 ${(result.unshownFirstMass*100).toFixed(1)}% 模型倾向，仍可能出现。</p>`:''}`+branches.map((branch,i)=>`<details class="forecast-branch" ${i===0?'open':''}><summary>路径 ${i+1} · 假设先${esc(branch.firstHeroes.join(' + '))}${!isV7&&branch.firstShare!==undefined?` · 首步倾向 ${(branch.firstShare*100).toFixed(1)}%`:''}</summary>${branch.steps.map(step).join('')}</details>`).join('');
 }catch(err){if(version===requestNumber)$('forecastBody').textContent='推演未完成：'+err.message;}
});
function renderV7Report(report){
 if(!report.available){$('predictionReportBody').innerHTML=`<p>${esc(report.reason||'V7开发实验尚未完成')}</p>`;return;}
 const kinds={all:'整体',ban:'Ban',single:'单选',double:'双选整组'};
 const rows=Object.entries(report.metrics||{}).flatMap(([model,groups])=>Object.entries(groups).map(([kind,m])=>`<tr><th>${esc(model)}</th><td>${esc(kinds[kind])}</td><td>${m.hit1}/${m.states} · ${(100*m.top1).toFixed(1)}%</td><td>${m.hit8}/${m.states} · ${(100*m.top8).toFixed(1)}%</td></tr>`)).join('');
 $('predictionReportBody').innerHTML=`<h3>V7滚动开发对照</h3><p class="notice">${esc(report.notice)}</p><p>${report.series}场BO、${report.states}个阶段；表中百分比按BO等权计算，原始命中数同时列出。参数选择使用了这些开发折，不能把开发结果当作新比赛盲测。</p><div class="review-table"><table><thead><tr><th>模型</th><th>类型</th><th>Top1</th><th>Top8</th></tr></thead><tbody>${rows}</tbody></table></div><p>B1为同时间/候选池的七证据混合重建对照；M1基础排序，M2加近期与选手，M3加组合，M4加BO资源。与旧176例64.8%不能直接比较。</p><p>最终V7固定主随机种子；备用种子、完整结果可导出JSON。尚未完成冻结后连续真实比赛事前验证，默认V5保留。</p>`;
}
$('openV7Report').onclick=async()=>{
 $('predictionReport').showModal();$('predictionReportBody').textContent='读取V7开发结果…';
 try{const response=await fetch('/api/v7-report');const report=await response.json();if(!response.ok)throw new Error(report.error||'报告读取失败');predictionReportData=report;$('exportPredictionReport').disabled=!report.available;renderV7Report(report);}
 catch(e){$('predictionReportBody').textContent=e.message;}
};
async function boot() {
 try {
  if(location.protocol==='file:')throw new Error('此版需要真实推荐服务。请双击毕设目录中的“启动BP系统.cmd”，再访问 http://127.0.0.1:8765/kpl_bp_strategy.html');
  const response=await fetch('/api/bootstrap');if(!response.ok)throw new Error('本地服务未启动');data=await response.json();
  let saved;try{saved=JSON.parse(localStorage.getItem(KEY));}catch{}state=saved?.version===1?saved:initial();
  if(![4,5,6].includes(state.predictionUiVersion))state.ranking='prediction';
  state.predictionUiVersion=6;state.yuanliuPolicy=state.yuanliuPolicy||(saved?'legacy':data.metadata?.catalog?.defaultNewSeriesPolicy||'same_team_one');
  state.ranking=state.ranking||'prediction';state.predictor=state.predictor||'learned';$('ranking').value=state.ranking;$('predictor').value=state.predictor;
  state.ruleProfile=state.ruleProfile||'local';
  const v7Option=$('predictor').querySelector?.('option[value="v7"]');if(v7Option){v7Option.disabled=!data.metadata?.v7?.ready;v7Option.title=data.metadata?.v7?.notice||data.metadata?.v7?.reason||'V7尚未就绪';}
  const v8Option=$('predictor').querySelector?.('option[value="v8"]');if(v8Option){v8Option.disabled=!data.metadata?.v8?.ready;v8Option.title=data.metadata?.v8?.notice||data.metadata?.v8?.reason||'V8.1尚未就绪';}
  const params=new URLSearchParams(location.search);
  if(!saved){for(const side of ['blue','red']){if(data.teams.includes(params.get(side)))state.teams[side]=params.get(side);state.rosters[side]={...data.rosters[state.teams[side]]};}}
  render();await analyse();if(!saved)openSetup();
 }catch(e){$('stageLabel').textContent='需要启动本地服务';$('recommendations').innerHTML=`<div class="error">${esc(e.message)}</div>`;$('hint').textContent='网页未连接推荐引擎，不能提交 BP。';}
}
// Load the optional analysis renderers before the first async response renders.
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot,{once:true});else boot();
