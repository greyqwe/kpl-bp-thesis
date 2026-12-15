"""Dashboard presentation changes over the frozen workspace assets."""

def apply(source, replacements):
    text = source.decode("utf-8")
    for original, replacement in replacements:
        if text.count(original) != 1:
            raise ValueError("Dashboard template anchor changed: " + original[:80])
        text = text.replace(original, replacement, 1)
    return text.encode("utf-8")


PAGE = (
    ('<button id="openDetails">分析与评测</button>',
     '<button id="useThesisConfig" type="button" disabled>启用论文演示</button><button id="openDetails">分析与评测</button>'),
    (r'''  <link rel="stylesheet" href="bp_workspace.css"><link rel="stylesheet" href="bp_workspace_v6.css">
''', r'''  <link rel="stylesheet" href="bp_workspace.css"><link rel="stylesheet" href="bp_workspace_v6.css">
  <link rel="stylesheet" href="bp_dashboard.css">
'''),
    (r''' <small>名单与赛果</small>''', r''''''),
    ('<div id="recommendations" class="rec-grid" aria-live="polite"></div>',
     r'''<section class="dashboard-config" aria-label="预测模型与评测">
      <p id="dashboardActiveModel">正在读取模型设置</p>
      <p id="dashboardReplayScore"></p>
      <p id="dashboardConfigMessage" role="status" hidden></p>
    </section>
    <div id="recommendations" class="rec-grid" aria-live="polite"></div>'''),
    (r'''p class="advice-footnote">历史选择倾向，不是胜率。详细依据和版本限制见“分析与评测”。</p''', r'''details class="dashboard-data"><summary id="dashboardDataTitle">预测所用数据</summary><p id="dashboardDataBody">等待生成本阶段结果。</p></details'''),
    (r'''  <div class="analysis-controls"><label>用途 <select id="ranking"><option value="prediction">预测真实选择</option><option value="evidence">阵容决策建议</option><option value="search">回应推演（实验）</option></select></label><label>模型 <select id="predictor"><option value="learned">V5 分阶段预测</option><option value="reference">年总回放参考模型</option><option value="ban_residual">年总实验 Ban 重排</option><option value="double_residual">年总实验双选重排</option><option value="ban_residual_recent">年总实验 Ban 重排（更新历史）</option><option value="v89">V8.9 S45三率·时段·克制（实验）</option><option value="v84">V8.4 本场名单与赛果</option><option value="v86">V8.6 选手历史实验（非默认）</option><option value="v83">V8.3 滚动历史候选</option><option value="v8">V8.1 新版开发候选</option><option value="v7">V7 联合排序（实验）</option><option value="v4">学习型 V4 对照</option><option value="baseline">旧版基线</option></select></label><label>方案数量 <select id="recCount"><option>8</option></select></label><button id="refresh">重新分析</button><button id="showForecast">条件流程推演</button><button id="openPredictionReport">真实比赛历史对照</button><button id="openV7Report">V7开发对照</button><button id="openV8Report">本轮升级实验</button></div>
''', r'''  <div class="analysis-controls"><label>用途 <select id="ranking"><option value="prediction">预测真实选择</option><option value="evidence">阵容决策建议</option><option value="search">回应推演（实验）</option></select></label><label>模型 <select id="predictor"><option value="learned">V5 分阶段预测</option><option value="reference">年总回放参考模型</option><option value="ban_residual">年总实验 Ban 重排</option><option value="double_residual">年总实验双选重排</option><option value="ban_residual_recent">年总实验 Ban 重排（更新历史）</option><option value="v89">V8.9 S45三率·时段·克制（实验）</option><option value="v84">V8.4 本场名单与赛果</option><option value="v86">V8.6 选手历史实验（非默认）</option><option value="v83">V8.3 滚动历史候选</option><option value="v8">V8.1 新版开发候选</option><option value="v7">V7 联合排序（实验）</option><option value="v4">学习型 V4 对照</option><option value="baseline">旧版基线</option></select></label><label>方案数量 <select id="recCount"><option>8</option></select></label><button id="refresh">重新分析</button><button id="showForecast">条件流程推演</button><button id="openPredictionReport">真实比赛历史对照</button><button id="openV7Report">V7开发对照</button><button id="openV8Report">本轮升级实验</button></div>
  <details id="dashboardHistory" class="dashboard-history"><summary>历史模型与实验</summary><div id="dashboardHistoryTools"><button id="openLegacyPredictionReport">V5 / V6 历史对照</button></div></details>
'''),
    (r'''<script src="hero_assets.js"></script><script src="hero_assets_extra.js"></script><script src="bp_review.js"></script><script src="bp_workspace_v89.js"></script><script src="bp_ai_v89.js"></script><script src="bp_v81.js"></script>
''', r'''<script src="hero_assets.js"></script><script src="hero_assets_extra.js"></script><script src="bp_review.js"></script><script src="bp_dashboard.js"></script><script src="bp_workspace_v89.js"></script><script src="bp_ai_v89.js"></script><script src="bp_v81.js"></script>
'''),
)

WORKSPACE = (
    (" renderPool(); renderPlayers(); renderMatchWorkflow();\n", """ renderPool(); renderPlayers(); renderMatchWorkflow();
 $('useThesisConfig').disabled=busy;
 dashboard.showConfig(state,latest?.stage===state.actions.length?latest:null);
"""),
    ("async function analyse() {\n if(busy)return;\n", """$('useThesisConfig').onclick=()=>{
 if(!state||busy)return;
 const profile='kpl_2026_jan';
 const message=$('dashboardConfigMessage');
 if(state.ruleProfile!==profile&&(state.actions.length||state.history.length)){
  message.hidden=false;
  message.textContent='本系列赛的规则已锁定。请在新系列赛启用论文配置。';
  return;
 }
 const selection=state.ruleProfile===profile?pending:[];
 Object.assign(state,{ruleProfile:profile,yuanliuPolicy:'legacy',ranking:'prediction',predictor:'ban_residual_recent'});
 invalidateMatchPrediction();
 pending=selection;
 $('ranking').value=state.ranking;
 $('predictor').value=state.predictor;
 save();render();analyse();
};
async function analyse() {
 if(busy)return;
 $('dashboardConfigMessage').hidden=true;
 dashboard.showConfig(state,null);
 $('dashboardDataTitle').textContent='预测所用数据';
 $('dashboardDataBody').textContent='等待生成本阶段结果。';
"""),
    (r''' $('adviceSummary').textContent=latest?.completed?'本局已结束':`${stageName()} · ${recs.length} 组候选${expandedRecs?'':'，先看前3组'}`;
''', r''' const stage=current();
 const offset=stage?data.stages.slice(0,state.actions.length).filter(s=>s[0]===stage[0]&&s[1]===stage[1]).reduce((n,s)=>n+s[2],0):0;
 const hand=stage?`${state.teams[stage[0]]} · ${stage[1]==='ban'?'Ban':'选人'}第 ${offset+1}${stage[2]===2?'–'+(offset+2):''} 手`:'本局已结束';
 $('adviceSummary').textContent=latest?.completed?'本局已结束':`${hand} · ${recs.length} 组候选`;
'''),
    (r'''(latest?.recommendations||[]).map((r,i)=>recCard(r,i,true''', r'''recs.map((r,i)=>compactRecCard(r,i'''),
    (r''' const score=r.rankingScore!==undefined?`排序 ${r.rankingScore.toFixed(3)}`:r.predictionShare!==undefined?`相对倾向 ${(100*r.predictionShare).toFixed(1)}%`:`决策评分 ${(r.decisionScore??r.evidenceScore).toFixed(3)}`;
 const roles=Object.entries(r.assignment||{}).filter(([h])=>r.heroes.includes(h)).map(([h,role])=>`${h} → ${role}`).join('；');
 const reason=r.banRoleReason||(r.predictionShare!==undefined?(r.reasons?.[2]||r.reasons?.[0]):r.reasons?.[0]);
 return `<article class="rec-compact"><div class="compact-head"><span>方案 ${String(i+1).padStart(2,'0')}${i===0?' · 首选':''}</span><b>${esc(score)}</b></div><div class="compact-heroes">${r.heroes.map(h=>`<span>${image(h)}${esc(h)}</span>`).join('')}</div><p class="compact-role">${esc(roles||'禁用目标')}</p><p class="compact-reason">${esc(reason||'请查看完整依据')}</p><div class="compact-actions"><button class="primary" data-adopt="${i}">带入${r.heroes.length===2?'这组双选':'该英雄'}</button><button data-inspect="${i}">依据</button></div></article>`;
''', r''' const banning=current()?.[1]==='ban';
 const roles=r.heroes.map(h=>r.assignment?.[h]?`${h} · ${r.assignment[h]}`:'').filter(Boolean).join(' / ');
 const reasons=r.reasons||[];
 const player=reasons.find(x=>x.startsWith('公开选手记录'));
 const usage=player?.split('：').slice(1).join('：').replace(/。未观测.*$/,'').replaceAll('：累计','累计 ');
 const team=reasons.find(x=>x.includes('原始记录')&&x.includes('队伍'));
 const fallback=reasons.find(x=>!x.includes('完整动作排序')&&!x.includes('合法完整动作')&&!x.startsWith('BO'));
 const summary=[...new Set([r.banRoleReason||usage||team||fallback,team].filter(Boolean))];
 const caveat=usage?.includes('近90日0次')?'近 90 日无收录记录，详见数据范围。':'';
 return `<article class="rec-compact"><div class="compact-head"><span>第 ${i+1} 组</span></div><div class="compact-heroes">${r.heroes.map(h=>`<span>${image(h)}${esc(h)}</span>`).join('')}</div><p class="compact-role">${esc(banning?'禁用目标':roles||'分路待定')}</p>${summary.map(text=>`<p class="compact-reason">${esc(text)}</p>`).join('')}${caveat?`<p class="dashboard-caveat">${esc(caveat)}</p>`:''}<div class="compact-actions"><button class="primary" data-adopt="${i}">带入${r.heroes.length===2?'这组双选':'该英雄'}</button><button data-inspect="${i}">查看依据</button></div></article>`;
'''),
    (r''' $('adviceTitle').textContent=state.ranking==='prediction'?(current()?.[2]===2?'下一阶段双选预测':'下一阶段真实选择预测'):(current()?.[2]===2?'双英雄组合 · 全量分路检查':'决策建议 · 公开证据');
''', r''' $('adviceTitle').textContent=state.ranking==='prediction'?(current()?.[2]===2?'本阶段双选预测':'本阶段预测'):'本阶段阵容建议';
'''),
    (r'''  if(body.fallback)$('dataNote').textContent=`V7未执行，已明确回退到V5：${body.fallback.reason}。`+$('dataNote').textContent;
''', r'''  if(body.fallback)$('dataNote').textContent=`V7未执行，已明确回退到V5：${body.fallback.reason}。`+$('dataNote').textContent;
  $('dashboardDataTitle').textContent=`历史统计截至 ${m.cutoff||'日期未提供'}`;
  const seasonDate=body.recommendations?.find(r=>r.contextEvidence?.knownAt)?.contextEvidence.knownAt;
  $('dashboardDataBody').textContent=$('dataNote').textContent+(seasonDate?` S45 资料收录于 ${seasonDate}。`:'');
  dashboard.showConfig(state,body);
'''),
    (r'''for(const id of ['recommendations','analysisBody']) $(id).addEventListener('click',e=>{const b=e.target.closest('[data-adopt]');if(b){adopt(Number(b.dataset.adopt));return;}const inspect=e.target.closest('[data-inspect]');if(!inspect)return;const i=Number(inspect.dataset.inspect),r=latest?.recommendations[i];if(r){$('analysisBody').innerHTML=recCard(r,i,true);$('analysis').showModal();}});
''', r'''for(const id of ['recommendations','analysisBody']) $(id).addEventListener('click',e=>{
 const adoptButton=e.target.closest('[data-adopt]');
 if(adoptButton){adopt(Number(adoptButton.dataset.adopt));return;}
 if(e.target.closest('[data-back-to-options]')){renderAdvice();return;}
 const inspect=e.target.closest('[data-inspect]');
 if(!inspect)return;
 const i=Number(inspect.dataset.inspect),r=latest?.recommendations[i];
 if(r){
  $('analysisBody').innerHTML='<div class="dashboard-focus"><button data-back-to-options>返回候选列表</button>'+recCard(r,i,true)+'</div>';
  dashboard.configureModels();
  if(!$('analysis').open)$('analysis').showModal();
  $('analysisBody').querySelector('[data-back-to-options]').focus();
 }
});
'''),
    (r'''$('refresh').onclick=analyse;$('quickRefresh').onclick=analyse;$('recCount').onchange=analyse;$('openDetails').onclick=()=>{renderAdvice();$('analysis').showModal();};$('closeDetails').onclick=()=>$('analysis').close();
''', r'''$('refresh').onclick=analyse;$('quickRefresh').onclick=analyse;$('recCount').onchange=analyse;$('openDetails').onclick=()=>{renderAdvice();dashboard.configureModels();$('analysis').showModal();};$('closeDetails').onclick=()=>$('analysis').close();
'''),
    (r'''首选整组命中 ${fmt(overall.hit1_count,overall.states)}<br><small>首选目标 80% · ${overall.reached80Top1?'本次历史样本达到目标':'本次历史样本尚未达到目标'}''', r'''整体 Top8 ${fmt(overall.hitk_count,overall.states)}<br><small>整体 Top1 ${fmt(overall.hit1_count,overall.states)} · Top8 研究目标 80%'''),
    (r'''$('openPredictionReport').onclick=async()=>{
''', r'''$('openLegacyPredictionReport').onclick=async()=>{
'''),
    (r''' catch(e){$('predictionReportBody').textContent='读取失败：'+e.message;}
''', r''' catch(e){$('predictionReportBody').textContent='读取失败：'+e.message;}
};
$('openPredictionReport').onclick=async()=>{
 if(!state)return;
 const model=latest?.predictor||state.predictor;
 $('predictionReportBody').textContent='正在读取当前模型的评测…';
 $('exportPredictionReport').disabled=true;
 predictionReportData=null;
 $('predictionReport').showModal();
 try{
  predictionReportData=await dashboard.report(model,state.ruleProfile,state.ranking,predictorLabel(model));
  $('exportPredictionReport').disabled=!predictionReportData;
 }catch(e){$('predictionReportBody').textContent='读取失败：'+e.message;}
'''),
    (r''' const a=document.createElement('a');a.href=url;a.download=predictionReportData.version==='kpl-player-history-v8.6'?'kpl-player-history-v8_6.json':predictionReportData.version==='kpl-rolling-history-v8.3'?'kpl-bp-v8_3-development.json':predictionReportData.runs?'kpl-bp-v8_1-development.json':predictionReportData.activeMethod==='v5_selected'?'kpl-next-action-v5-evaluation.json':'kpl-next-action-v4-evaluation.json';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
''', r''' const a=document.createElement('a');a.href=url;a.download=predictionReportData.cohort?`kpl-annual-finals-${predictionReportData.model}.json`:predictionReportData.version==='kpl-player-history-v8.6'?'kpl-player-history-v8_6.json':predictionReportData.version==='kpl-rolling-history-v8.3'?'kpl-bp-v8_3-development.json':predictionReportData.runs?'kpl-bp-v8_1-development.json':predictionReportData.activeMethod==='v5_selected'?'kpl-next-action-v5-evaluation.json':'kpl-next-action-v4-evaluation.json';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
'''),
)
