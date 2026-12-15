/* Pure local review/export logic. No network, DOM, model training or raw CSV. */
(function(root){
 'use strict';
 const copy=x=>JSON.parse(JSON.stringify(x));
 const canonical=x=>Array.isArray(x)?x.map(canonical):x&&typeof x==='object'?Object.fromEntries(Object.keys(x).sort().map(k=>[k,canonical(x[k])])):x;
 const context=request=>JSON.stringify(canonical(Object.fromEntries(['bo','teams','rosters','actions','history','predictor','yuanliuPolicy','ruleProfile','draftDate'].map(k=>[k,request[k]??(k==='bo'?5:k==='predictor'?'learned':k==='yuanliuPolicy'?'legacy':k==='ruleProfile'?'local':k==='draftDate'?null:k==='actions'||k==='history'?[]:{})]))));
 const same=(a,b)=>Array.isArray(a)&&Array.isArray(b)&&JSON.stringify([...a].sort())===JSON.stringify([...b].sort());
 const milliseconds=t=>typeof t==='string'?Date.parse(t):NaN;
 function capture(state,response,request,receivedAt=new Date().toISOString()){
  if(response?.stage!==state.actions.length||!response.currentPrediction?.length||!response.metadata?.modelFingerprint)return null;
  const key=context(request),existing=state.frozenPrediction;
  if(existing?.contextKey===key&&existing.modelFingerprint===response.metadata.modelFingerprint)return existing;
  const snapshot={schema:3,game:state.history.length+1,stage:response.stage,contextKey:key,input:copy(request),
   generatedAt:response.generatedAt,receivedAt,model:response.metadata.model,predictor:response.predictor||request.predictor||'baseline',modelFingerprint:response.metadata.modelFingerprint,
   sourceFingerprint:response.metadata.sourceFingerprint,cutoff:response.metadata.cutoff,
   predictionSummary:copy(response.predictionSummary||{}),choices:response.currentPrediction.slice(0,8).map(x=>[...x.heroes].sort()),
   shares:response.currentPrediction.slice(0,8).map(x=>x.share),recommendationsVisible:true};
  state.frozenPrediction=snapshot;
  return snapshot;
 }
 function record(state,snapshot,heroes,stage,request,{assisted=false,confirmedAt=new Date().toISOString()}={}){
  if(!snapshot||snapshot.schema!==3||snapshot.stage!==stage||snapshot.game!==state.history.length+1||snapshot.contextKey!==context(request))return false;
  if(!Number.isFinite(milliseconds(snapshot.receivedAt))||!Number.isFinite(milliseconds(confirmedAt))||milliseconds(snapshot.receivedAt)>milliseconds(confirmedAt))return false;
  const log=state.predictionLog||(state.predictionLog=[]);
  const revised=log.some(x=>x.game===snapshot.game&&x.stage===stage);
  for(const previous of log)if(previous.game===snapshot.game&&previous.stage===stage&&previous.active!==false){previous.active=false;previous.supersededAt=confirmedAt;}
  const actual=[...heroes].sort(),rank=snapshot.choices.findIndex(hs=>same(hs,actual));
  log.push({...copy(snapshot),teams:copy(request.teams),confirmedAt,actual,rank:rank<0?null:rank+1,
   hit1:rank===0,hit3:rank>=0&&rank<3,hit8:rank>=0&&rank<8,active:true,revised,
   assistance:assisted?'adopted_recommendation':'manual_after_recommendations_visible',
   independentKplTest:false});
  return true;
 }
 function undo(state,game,stage,time=new Date().toISOString()){
  for(const entry of state.predictionLog||[])if(entry.game===game&&entry.stage>=stage&&entry.active!==false){entry.active=false;entry.undoneAt=time;}
  state.frozenPrediction=null;
 }
 function usable(entry,state){
  const actions=entry.game<=state.history.length?state.history[entry.game-1]?.actions:entry.game===state.history.length+1?state.actions:null;
  return entry.schema===3&&entry.active!==false&&Array.isArray(entry.choices)&&entry.choices.length>0&&
   entry.choices.every(x=>Array.isArray(x))&&typeof entry.modelFingerprint==='string'&&entry.modelFingerprint.length===64&&
   Number.isFinite(milliseconds(entry.receivedAt))&&Number.isFinite(milliseconds(entry.confirmedAt))&&
   milliseconds(entry.receivedAt)<=milliseconds(entry.confirmedAt)&&same(actions?.[entry.stage],entry.actual);
 }
 function summary(state,stages){
  const log=state.predictionLog||[],candidates=log.filter(x=>usable(x,state)&&stages[x.stage]);
  // At most one active comparison per committed stage, even for edited files.
  const unique=new Map(candidates.map(x=>[`${x.game}:${x.stage}`,x]));
  const valid=[...unique.values()];
  const groups={};
  for(const kind of ['ban','single','double']){
   const entries=valid.filter(x=>{const spec=stages[x.stage];return spec&&(spec[1]==='ban'?'ban':spec[2]===2?'double':'single')===kind;});
   groups[kind]={count:entries.length,hit1:0,hit3:0,hit8:0};
   for(const e of entries){const rank=e.choices.findIndex(x=>same(x,e.actual));groups[kind].hit1+=Number(rank===0);groups[kind].hit3+=Number(rank>=0&&rank<3);groups[kind].hit8+=Number(rank>=0&&rank<8);}
  }
  const committed=state.history.reduce((n,g)=>n+g.actions.length,0)+state.actions.length;
  return {committed,recorded:valid.length,missing:Math.max(0,committed-valid.length),groups,
   assisted:valid.filter(x=>x.assistance==='adopted_recommendation').length,
   manualExposed:valid.filter(x=>x.assistance!=='adopted_recommendation').length,
   revised:valid.filter(x=>x.revised).length,inactive:log.filter(x=>x.active===false).length,
   legacy:log.filter(x=>x.schema!==3).length,excluded:log.length-valid.length,independentKplTests:0};
 }
 function payload(state,stages,metadata){
  return {format:'kpl-bp-local-review-v3',exportedAt:new Date().toISOString(),
   warning:'本地操作回放，不是独立KPL验证；建议已展示可能影响选择。时间与指纹不是防篡改凭证。',
   stageSpec:copy(stages),currentMetadata:copy(metadata||{}),summary:summary(state,stages),
   series:copy(state)};
 }
 function markdown(report){
  const s=report.summary;
  const lines=['# BP 本地操作回放报告','',report.warning,'',`导出时间：${report.exportedAt}`,
   `已提交 ${s.committed} 个阶段；有效记录 ${s.recorded} 个；缺失/旧版不可核验 ${s.missing} 个。`,
   `采用建议 ${s.assisted} 个；手动输入（建议已展示）${s.manualExposed} 个；重做 ${s.revised} 个；撤回/替代留档 ${s.inactive} 个。`,
   '', '|类型|有效阶段|Top1命中|Top3命中|Top8命中|','|---|---:|---:|---:|---:|'];
  for(const [kind,label] of [['ban','Ban'],['single','单选'],['double','双选整组']]){
   const g=s.groups[kind]; const fmt=n=>g.count?`${n}/${g.count} (${(100*n/g.count).toFixed(1)}%)`:'无有效样本';
   lines.push(`|${label}|${g.count}|${fmt(g.hit1)}|${fmt(g.hit3)}|${fmt(g.hit8)}|`);
  }
  lines.push('','以上结果只描述本页操作。不能据此声称提高胜率、通过独立比赛测试或概率已经校准。',
   '源记录、首个冻结预测、输入前缀、模型/数据指纹、撤回痕迹请同时导出 JSON 备查。','');
  return lines.join('\n');
 }
 root.BPReview={context,capture,record,undo,summary,payload,markdown,usable};
})(typeof window==='undefined'?globalThis:window);
