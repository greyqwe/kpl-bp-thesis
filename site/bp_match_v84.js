/* Match workflow helpers, inserted into the versioned workspace by the server. */
function matchReady() {
 return state?.lineupConfirmed===true && ['blue','red'].every(s=>data.roles.every(r=>state.rosters[s]?.[r]));
}
function invalidateMatchPrediction() {
 ++requestNumber;controller?.abort();window.BPAI?.invalidate();latest=null;
 state.frozenPrediction=null;state.assistContext=null;pending=[];previewAssignment=null;
}
function fillMatchRosters(side,team,saved) {
 const locked=!!state.actions.length&&state.lineupConfirmed===true;
 const selected=saved||data.rosters[team]||{};
 $(side+'Roster').innerHTML=data.roles.map(role=>{
  const records=data.rosterOptions?.[team]?.[role]||[];
  const players=[...records];const value=selected[role]||'';
  if(value&&!players.some(p=>p.player===value))players.unshift({player:value,lastSeen:null});
  const local=(state.extraPlayers?.[team]?.[role]||[]).filter(p=>!players.some(x=>x.player===p));
  players.push(...local.map(player=>({player,lastSeen:null})));
  return `<label class="lineup-field"><span>${esc(role)}</span><select data-role="${esc(role)}" aria-label="${side==='blue'?'蓝方':'红方'}${esc(role)}选手" required ${locked?'disabled':''}><option value="">请选择选手</option>${players.map(p=>`<option value="${esc(p.player)}" ${p.player===value?'selected':''}>${esc(p.player)}${p.lastSeen?' · 最近出场 '+esc(p.lastSeen):' · 手动名单'}</option>`).join('')}</select><button type="button" data-add-player="${side}" data-role="${esc(role)}" ${locked?'disabled':''}>补充选手</button></label>`;
 }).join('');
}
function openMatchSetup() {
 if(busy)return;
 const started=!!state.actions.length||!!state.history.length;
 $('bo').value=state.bo;$('bo').disabled=started;
 for(const side of ['blue','red']) {
  const teams=[...new Set([...data.teams,state.teams[side]])];
  $(side+'Team').innerHTML=teams.map(t=>`<option value="${esc(t)}" ${t===state.teams[side]?'selected':''}>${esc(t)}</option>`).join('');
  $(side+'Team').disabled=started;fillMatchRosters(side,state.teams[side],state.rosters[side]);
 }
 $('yuanliuPolicy').value=state.yuanliuPolicy||'legacy';$('yuanliuPolicy').disabled=started;
 $('bpRuleProfile').value=state.ruleProfile||'local';$('bpRuleProfile').disabled=started;
 $('setupMessage').textContent=state.actions.length&&state.lineupConfirmed?'本局BP已开始，名单已锁定；下一局开始前可以调整上场选手。':`确认双方五个位置。候选来自截至 ${data.rosterSource?.cutoff||'未知'} 的公开记录，并非官方实时首发。`;
 $('saveMatch').textContent=over()?'保存查看设置':state.actions.length?'确认本局名单':`确认名单，开始第${state.history.length+1}局`;
 $('setupError').textContent='';$('setup').showModal();
}
function renderMatchWorkflow() {
 const ready=matchReady();
 $('matchSummary').textContent=`${state.teams.blue} ${wins(state.teams.blue)} : ${wins(state.teams.red)} ${state.teams.red}`;
 $('matchProgress').textContent=over()?'系列赛结束':!ready?'① 确认战队和名单':current()?`② 第${state.history.length+1}局 BP`:'③ 等待录入实际赛果';
 $('matchLineupNote').textContent=ready?'名单已确认 · 每局开始前可换人':'请先点击“战队与首发”确认十名上场选手';
 $('matchHistory').innerHTML=state.history.map((g,i)=>`<span>第${i+1}局 · ${esc(g.winner)}胜</span>`).join('')||'<span>尚无已登记赛果</span>';
 if(!ready){$('confirm').disabled=true;$('heroPool').querySelectorAll('button').forEach(b=>b.disabled=true);}
 $('finish').hidden=!!current()||over()||!ready;
 const identity=JSON.stringify([state.history.length,state.teams,state.actions.length]);
 if($('winner').dataset.identity!==identity){
  $('winner').innerHTML='<option value="">请选择实际胜方</option>'+Object.values(state.teams).map(t=>`<option value="${esc(t)}">${esc(t)} 获胜</option>`).join('');
  $('winner').value='';$('winner').dataset.identity=identity;
 }
 $('next').disabled=busy||!$('winner').value;
 $('next').textContent='登记赛果';
}
async function submitMatchSetup(event) {
 event.preventDefault();if(busy)return;
 $('setupError').textContent='';
 const teams=Object.fromEntries(['blue','red'].map(s=>[s,$(s+'Team').value]));
 const rosters=Object.fromEntries(['blue','red'].map(s=>[s,Object.fromEntries([...$(s+'Roster').querySelectorAll('select[data-role]')].map(x=>[x.dataset.role,x.value]))]));
 const locked=state.actions.length>0&&state.lineupConfirmed;
 const candidate={...apiState(),teams,rosters,bo:Number($('bo').value),lineupConfirmed:true,matchUiVersion:84,
  yuanliuPolicy:$('yuanliuPolicy').value,ruleProfile:$('bpRuleProfile').value,
  predictor:state.ranking==='prediction'?'v84':state.predictor};
 if(locked&&JSON.stringify(rosters)!==JSON.stringify(state.rosters)){$('setupError').textContent='本局已开始，请在下一局更换选手';return;}
 busy=true;$('saveMatch').disabled=true;
 try {
  const response=await fetch('/api/match/setup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(candidate)});
  const result=await response.json();if(!response.ok)throw new Error(result.error||'名单未保存');
  invalidateMatchPrediction();Object.assign(state,{teams,rosters,bo:candidate.bo,lineupConfirmed:true,matchUiVersion:84,predictor:candidate.predictor,yuanliuPolicy:candidate.yuanliuPolicy,ruleProfile:candidate.ruleProfile});
  state.assignments=null;$('predictor').value=state.predictor;save();$('setup').close();busy=false;render();await analyse();
 }catch(error){$('setupError').textContent=error.message;}
 finally{busy=false;$('saveMatch').disabled=false;}
}
async function recordMatchResult() {
 if(busy||current()||over()||!matchReady())return;
 const winner=$('winner').value;
 if(!Object.values(state.teams).includes(winner)){$('hint').textContent='请先选择实际胜方';return;}
 const swapSides=$('swap').checked;
 invalidateMatchPrediction();busy=true;render();
 try {
  const result=await post('/api/match/result',{winner,swapSides});
  Object.assign(state,{history:result.history,teams:result.teams,rosters:result.rosters,actions:[],assignments:null,lineupConfirmed:result.seriesOver});
  $('swap').checked=false;save();busy=false;render();
  if(result.seriesOver){$('recommendations').innerHTML='<p>系列赛已结束，可以在“回放与导出”保存记录。</p>';$('adviceSummary').textContent='系列赛结束';}
  else {await analyse();openMatchSetup();}
 }catch(error){busy=false;render();$('hint').textContent='赛果未保存：'+error.message;}
 finally{busy=false;}
}
function matchRecommendationContext(result) {
 const c=result?.matchContext;
 if(!c)return '';
 return `<section class="match-evidence"><b>本次推荐读取的比赛信息</b><p>BO${c.bo} · 第${c.game}局 · ${esc(c.teams.blue)} ${c.score[c.teams.blue]} : ${c.score[c.teams.red]} ${esc(c.teams.red)}</p>${['blue','red'].map(s=>`<p>${esc(c.teams[s])}：${data.roles.map(r=>`${esc(r)} ${esc(c.rosters[s]?.[r]||'未确认')}`).join('；')}<br>已用 ${c.usedHeroes[c.teams[s]].length} 名英雄</p>`).join('')}<small>比分、选手、已用英雄作为输入；不因上一局获胜而给英雄机械加分，也不是赛果预测。</small></section>`;
}
function wireMatchUI() {
 $('winner').addEventListener('change',()=>{$('next').disabled=busy||!$('winner').value;});
 $('setup').addEventListener('click',event=>{
  const button=event.target.closest('[data-add-player]');if(!button)return;
  const side=button.dataset.addPlayer,role=button.dataset.role;
  if(state.actions.length&&state.lineupConfirmed)return;
  const name=window.prompt('输入完整选手名（例如 战队.选手）。这只新增本地候选，不会编造历史战绩。');
  if(!name?.trim())return;
  if(name.trim().length>80){$('setupError').textContent='选手姓名不能超过80个字符';return;}
  const team=$(side+'Team').value;
  const draft=Object.fromEntries([...$(side+'Roster').querySelectorAll('select[data-role]')].map(x=>[x.dataset.role,x.value]));
  draft[role]=name.trim();state.extraPlayers||={};state.extraPlayers[team]||={};state.extraPlayers[team][role]||=[];
  if(!state.extraPlayers[team][role].includes(name.trim()))state.extraPlayers[team][role].push(name.trim());
  save();fillMatchRosters(side,team,draft);
 });
 const parentCard=window.BPV81.card,parentPanel=window.BPV81.panel;
 window.BPV81.card=(r,i,expanded)=>r.modelVersion==='v8.4'?parentCard({...r,modelVersion:'v8.1'},i,expanded).replace('V8.1 ·','V8.4 ·'):parentCard(r,i,expanded);
 window.BPV81.panel=r=>r.predictor==='v84'?`${matchRecommendationContext(r)}<p>V8.4使用已确认的名单、比分及已用英雄，排序参数沿用V8.3。统计截至 ${esc(r.metadata.cutoff)}，本次流程更新尚无独立命中率结论。</p>`:parentPanel(r);
}
