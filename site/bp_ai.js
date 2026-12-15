/* Secrets stay out of BP state, localStorage, exports and page markup. */
(() => {
 'use strict';
 let active=false, status=null, generation=0, aborter=null;
 const nodes=['saveAI','probeAI','explainAI'];
 const setBusy=value=>{active=value;for(const id of nodes)$(id).disabled=value||(id!=='saveAI'&&status?.paidCallsAllowed===false);};
 const request=async(path,body,signal)=>{
  const response=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal});
  let result;try{result=await response.json();}catch{throw new Error('AI服务未返回有效结果，请确认本地服务已更新。');}
  if(!response.ok)throw new Error(result.error||'AI请求未完成');
  return result;
 };
 const showStatus=()=>{
  if(status?.paidCallsAllowed===false){$('aiStatus').textContent='按你的选择，付费AI调用已关闭。本地预测可正常使用；DeepSeek效果尚未验证。';setBusy(active);return;}
  $('aiStatus').textContent=status?.configured?`已配置DeepSeek · ${status.model}。真实连接需点击测试验证。`:'尚未配置密钥，请填写新密钥后保存。';
 };
 const load=async()=>{status=await request('/api/ai/status');$('aiModel').value=status.model;showStatus();};
 $('openAI').addEventListener('click',async()=>{
  $('aiKey').value='';$('aiDialog').showModal();
  try{await load();}catch(e){$('aiStatus').textContent=e.message;}
 });
 const clearSecret=()=>{$('aiKey').value='';};
 $('closeAI').addEventListener('click',()=>{clearSecret();$('aiDialog').close();});
 $('aiDialog').addEventListener('close',clearSecret);
 $('aiSettingsForm').addEventListener('submit',async e=>{
  e.preventDefault();if(active)return;
  const apiKey=$('aiKey').value.trim();clearSecret();setBusy(true);
  try{status=await request('/api/ai/settings',{model:$('aiModel').value,apiKey});showStatus();$('aiBody').textContent='设置已保存，尚未进行付费API调用。';}
  catch(e){$('aiStatus').textContent=e.message;}finally{setBusy(false);}
 });
 $('probeAI').addEventListener('click',async()=>{
  if(active||status?.paidCallsAllowed===false)return;setBusy(true);$('aiStatus').textContent='正在测试DeepSeek连接…';
  try{const r=await request('/api/ai/probe',{});$('aiStatus').textContent=`连接成功 · ${r.model} · 本次用量 ${r.usage.total_tokens} tokens。`;}
  catch(e){$('aiStatus').textContent=e.message;}finally{setBusy(false);}
 });
 const render=result=>{
  $('aiBody').innerHTML=`<p class="notice">${esc(result.notice)}</p><p class="data-note">${esc(result.model)} · ${result.cached?'使用已生成结果，本次未新调用API':`本次用量 ${result.usage.total_tokens} tokens`}</p>`+
   result.explanations.map((x,i)=>`<article class="ai-evidence"><h3>${i+1} ${x.heroes.map(esc).join(' + ')}</h3><ul>${x.reasons.map(r=>`<li>${esc(r)}</li>`).join('')}</ul><p class="data-note">提示：${esc(x.risk)}</p></article>`).join('');
 };
 $('explainAI').addEventListener('click',async()=>{
  if(active||busy||status?.paidCallsAllowed===false)return;
  if(!latest?.recommendations?.length){$('aiStatus').textContent='请先等待本阶段BP建议生成。';return;}
  const sequence=++generation, stateKey=review.context(apiState()), fingerprint=latest.metadata.modelFingerprint;
  aborter=new AbortController();setBusy(true);$('aiStatus').textContent='正在整理当前Top8依据…';
  try{
   const result=await request('/api/ai/explain',{...apiState(),limit:Number($('recCount').value),recommendationFingerprint:fingerprint,candidateHeroes:latest.recommendations.slice(0,8).map(x=>x.heroes)},aborter.signal);
   if(sequence!==generation||stateKey!==review.context(apiState())||fingerprint!==latest?.metadata?.modelFingerprint)return;
   render(result);$('aiStatus').textContent='已整理当前Top8依据；英雄及顺序沿用主模型。';
  }catch(e){if(e.name!=='AbortError'&&sequence===generation)$('aiStatus').textContent=e.message;}
  finally{if(sequence===generation)setBusy(false);}
 });
 window.BPAI={
  invalidate(){generation++;aborter?.abort();aborter=null;setBusy(false);$('aiBody').textContent='BP状态已更新，请为新阶段重新生成AI依据。';},
  ready(){$('explainAI').disabled=active||status?.paidCallsAllowed===false||!latest?.recommendations?.length;}
 };
})();
