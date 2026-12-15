/* Opt-in, budgeted AI. No secrets in BP storage, exports, markup or URLs. */
(() => {
 'use strict';
 let active=false,status=null,generation=0,aborter=null,resultContext=null,aiResult=null;
 const nodes=['saveAI','probeAI','explainAI','rerankAI'];
 const callBlocked=()=>status?.paidCallsAllowed!==true||!status?.configured;
 const setBusy=value=>{active=value;for(const id of nodes)$(id).disabled=value||(id!=='saveAI'&&callBlocked());};
 const request=async(path,body,signal)=>{
  const response=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal});
  let result;try{result=await response.json();}catch{throw new Error('AI服务没有返回有效结果，请确认已启动新版服务。');}
  if(!response.ok)throw new Error(result.error||'AI请求未完成');return result;
 };
 // Upgrade the dialog at runtime; frozen V8.1 HTML remains byte-identical.
 $('aiModel').innerHTML='<option value="deepseek-flash">DeepSeek Flash · 10元试验</option>';
 $('aiTitle').parentElement.querySelector('.data-note').textContent='按需整理依据或联合重排；不自动调用，不接GPT。';
 const actions=$('probeAI').parentElement;
 const rerankButton=document.createElement('button');rerankButton.id='rerankAI';rerankButton.textContent='DeepSeek重排Top8（实验）';actions.appendChild(rerankButton);
 const budgetNode=document.createElement('p');budgetNode.id='aiBudget';budgetNode.className='notice';budgetNode.setAttribute('role','status');actions.before(budgetNode);
 $('aiDialog').querySelector('.notice:not(#aiBudget)').textContent='累计上限10元，只在手动点击时发送公开BP与历史依据。费用按高峰未缓存价加10%保守记账，不是厂商账单。超时预留不释放，重启不清零。DeepSeek是否提升命中率尚未验证。请撤销所有在聊天中发过的密钥，只在本地密码框填新密钥。';
 const showBudget=()=>{
  const b=status?.budget;
  $('aiBudget').textContent=b?`总上限 ¥${b.limitCny.toFixed(2)} ｜ 已计入（保守估计）¥${b.chargedUpperCny.toFixed(4)} ｜ 预留 ¥${b.reservedCny.toFixed(4)} ｜ 剩余 ¥${b.remainingCny.toFixed(4)}${b.unknownAttempts?` ｜ ${b.unknownAttempts}次扣费待核对`:''}。安全预留不足时会提前停止。`:'预算信息未能读取，禁止付费调用。';
 };
 const showStatus=()=>{
  showBudget();
  $('aiStatus').textContent=status?.blockedReason||(!status?.configured?'请在此处填写未在聊天中发过的新密钥；保存不会收费。':status.paidCallsAllowed?'已配置本地密钥。可手动测试连接、整理依据或联合重排。':'预算不足以安全预留下一次调用，已停止付费请求。');
  setBusy(active);
 };
 const load=async()=>{status=await request('/api/ai/status');$('aiModel').value=status.model;showStatus();};
 $('openAI').addEventListener('click',async()=>{
  $('aiKey').value='';$('aiDialog').showModal();
  try{await load();}catch(e){status=null;showBudget();setBusy(active);$('aiStatus').textContent=e.message;}
 });
 const clearSecret=()=>{$('aiKey').value='';};
 $('closeAI').addEventListener('click',()=>{clearSecret();$('aiDialog').close();});
 $('aiDialog').addEventListener('close',clearSecret);
 $('aiSettingsForm').addEventListener('submit',async e=>{
  e.preventDefault();if(active)return;const apiKey=$('aiKey').value.trim();clearSecret();setBusy(true);
  try{status=await request('/api/ai/settings',{model:'deepseek-flash',apiKey});showStatus();$('aiBody').textContent='设置已保存，尚未调用API。预算不会因更换密钥清零。';}
  catch(e){$('aiStatus').textContent=e.message;}finally{setBusy(false);}
 });
 const refreshBudget=async()=>{
  try{status=await request('/api/ai/status');showBudget();}
  catch{status=null;showBudget();}
 };
 $('probeAI').addEventListener('click',async()=>{
  if(active||callBlocked())return;setBusy(true);$('aiStatus').textContent='正在测试连接（不自动重试）…';
  try{const r=await request('/api/ai/probe',{});$('aiStatus').textContent=`连接成功 · ${r.model} · ${r.cached?'复用连接测试结果，本次没有新调用':`用量 ${r.usage.total_tokens} tokens`}`;}
  catch(e){$('aiStatus').textContent=e.message;}finally{await refreshBudget();setBusy(false);}
 });
 const renderExplanation=result=>{
  $('aiBody').innerHTML=`<p class="notice">${esc(result.notice)}</p>`+result.explanations.map((x,i)=>`<article class="ai-evidence"><h3>${i+1} ${x.heroes.map(esc).join(' + ')}</h3><ul>${x.reasons.map(r=>`<li>${esc(r)}</li>`).join('')}</ul><p class="data-note">${esc(x.risk)}</p></article>`).join('');
 };
 const renderRanking=result=>{
  $('aiBody').innerHTML=`<p class="notice">${esc(result.notice)}</p><p>原Top8：${result.baseline.map(x=>esc(x.join(' + '))).join('；')}</p>`+result.recommendations.map((x,i)=>`<article class="ai-evidence"><h3>${i+1} ${x.heroes.map(h=>`${image(h)}${esc(h)}`).join(' + ')}</h3><p class="data-note">原排名 ${x.baseRank} · AI排序 ${x.aiRank} · 融合权重25%，不是概率</p><button data-ai-adopt="${i}">带入${x.heroes.length===2?'这组双选':'该英雄'}</button><ul>${x.reasons.map(r=>`<li>${esc(r)}</li>`).join('')}</ul></article>`).join('');
 };
 const generate=async kind=>{
  if(active||busy||callBlocked())return;
  if(!latest?.recommendations?.length){$('aiStatus').textContent='请先等待当前阶段预测生成。';return;}
  if(kind==='rerank'&&!['v8','v83'].includes(latest.predictor)){$('aiStatus').textContent='联合重排需使用V8.1或V8.3：请在“分析与评测”中切换模型，再打开AI助手。';return;}
  const sequence=++generation,stateKey=review.context(apiState()),fingerprint=latest.metadata.modelFingerprint;
  aborter=new AbortController();setBusy(true);$('aiStatus').textContent=kind==='rerank'?'正在联合重排，双选保持整组…':'正在整理已有公开依据…';
  try{
   const result=await request(`/api/ai/${kind}`,{...apiState(),recommendationFingerprint:fingerprint,candidateHeroes:latest.recommendations.slice(0,8).map(x=>x.heroes)},aborter.signal);
   if(sequence!==generation||stateKey!==review.context(apiState())||fingerprint!==latest?.metadata?.modelFingerprint)return;
   if(kind==='rerank'){
    aiResult=result;resultContext=stateKey;
    // Merely viewing an AI result already exposes the operator to assistance.
    state.assistContext=stateKey;save();renderRanking(result);
   }else renderExplanation(result);
   $('aiStatus').textContent=result.cached?'显示已生成结果，本次未新调用API。':'生成完成；这不是80%命中率或已验证提升的证明。';
  }catch(e){if(e.name!=='AbortError'&&sequence===generation)$('aiStatus').textContent=e.message;}
  finally{await refreshBudget();if(sequence===generation)setBusy(false);}
 };
 $('explainAI').addEventListener('click',()=>generate('explain'));
 $('rerankAI').addEventListener('click',()=>generate('rerank'));
 $('aiBody').addEventListener('click',e=>{
  const button=e.target.closest('[data-ai-adopt]');if(!button||busy)return;
  if(resultContext!==review.context(apiState())){$('aiStatus').textContent='BP已变化，请为新阶段重新生成。';return;}
  const rec=aiResult?.recommendations[Number(button.dataset.aiAdopt)];
  if(!rec||rec.heroes.length!==current()?.[2]||rec.heroes.some(blockedReason))return;
  if(current()?.[1]==='pick'&&familyOverflow([...picks(current()[0]),...rec.heroes]))return;
  pending=[...rec.heroes];previewAssignment=rec.assignment;state.assistContext=resultContext;save();render();$('aiDialog').close();
  $('hint').textContent=`已带入 ${pending.join(' + ')}，点击“确认”一次提交；未自动锁定。`;
 });
 window.BPAI={
  invalidate(){generation++;aborter?.abort();aborter=null;aiResult=null;resultContext=null;setBusy(false);$('aiBody').textContent='BP状态已更新，请为新阶段重新生成。中断页面请求不代表厂商未扣费。';},
  ready(){for(const id of ['explainAI','rerankAI'])$(id).disabled=active||callBlocked()||!latest?.recommendations?.length;}
 };
 setBusy(false);
})();
