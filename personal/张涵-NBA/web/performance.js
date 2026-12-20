/* 张涵-NBA：人名、球队、赛季驱动的表现编辑器。 */
function performanceExperience(){
 document.title='张涵-NBA · 球员与赛季档案';
 const brand=$('.brand b');if(brand&&!brand.dataset.named){brand.innerHTML='张涵-NBA<span>BASKETBALL ARCHIVE</span>';brand.dataset.named='true'}
 $('.pageheading .eyebrow').textContent='张涵-NBA / '+String(Object.keys(labels).indexOf(state.page)+1).padStart(2,'0');
 const controls=$('.pageheading .controls');if(['players','rankings','manage'].includes(state.page)){
  const button=document.createElement('button');button.className='btn';button.textContent='＋ 录入 / 修改表现';button.onclick=()=>openPerformance();controls.append(button);
 }
 document.querySelectorAll('.player').forEach((card,i)=>{const r=state.rows[i];if(!r)return;card.querySelector('.player-body').insertAdjacentHTML('beforeend','<button class="score-edit">编辑本季表现 <span>↗</span></button>');card.querySelector('.score-edit').onclick=e=>{e.stopPropagation();openPerformance(r.id,r.stint_id)}});
 $('.team-directory .block-title>span')?.replaceChildren(document.createTextNode(state.snapshot.teams.length+' TEAMS'));
 const intro=$('.archive-guide');if(intro)intro.querySelector('[data-open-page="manage"] small').textContent='按球员和赛季直接维护表现';
 const edit=$('#new');if(edit){const original=edit.onclick;edit.onclick=()=>{original();const id=$('#edit-form [name="id"]');if(id&&!id.value){const prefixes={players:'P',teams:'T',arenas:'A',seasons:'S',profiles:'',stints:'ST',stats:'X',awards:'AW',honors:'H'};if(state.table!=='profiles')id.value=(prefixes[state.table]||'R')+'_CUSTOM_'+crypto.randomUUID().slice(0,8)} }}
}
function openPerformance(playerId='',stintId=''){
 if($('#modal').open)$('#modal').close();
 const selectedStint=state.snapshot.stints.find(r=>r.id===stintId);
 const player=selectedStint?.player_id||playerId;
 const options=(rows,value,caption)=>'<option value="">请选择'+caption+'</option>'+rows.map(r=>`<option value="${esc(r.id)}" ${r.id===value?'selected':''}>${esc(r.name.replace(' 教学赛季',' 赛季'))}</option>`).join('');
 openModal('录入 / 修改球员表现',`<form id="performance-form"><p class="performance-intro">按球员、球队和赛季定位记录。已有记录直接修改，新组合会自动建立关联。</p><div class="performance-fields"><label>球员<select name="player_id" required>${options(state.snapshot.players,player,'球员')}</select></label><label>赛季<select name="season_id" required>${options(state.snapshot.seasons,selectedStint?.season_id||state.season,'赛季')}</select></label><label>球队<select name="team_id" required>${options(state.snapshot.teams,selectedStint?.team_id||'','球队')}</select></label><label>球衣号码<input name="jersey" type="number" min="0" max="99" step="1" value="0" required></label></div><div class="performance-state" id="performance-state">请选择球员与赛季</div><div class="performance-values">${[['games','出场数','场','1'],['points','场均得分','分','0.1'],['rebounds','场均篮板','个','0.1'],['assists','场均助攻','次','0.1']].map(([key,label,unit,step])=>`<label>${label}<div><input name="${key}" aria-label="${label}" type="number" min="0" max="200" step="${step}" value="0" required><span>${unit}</span></div></label>`).join('')}</div><p class="form-error" id="performance-error" role="alert"></p><div class="formactions"><button type="button" class="btn secondary" id="performance-cancel">取消</button><button class="btn" type="submit" id="performance-save">保存表现</button></div></form>`);
 const form=$('#performance-form');let existing=null;
 const resolve=()=>{
  const pid=form.elements.player_id.value,sid=form.elements.season_id.value,tid=form.elements.team_id.value;
  const stint=state.snapshot.stints.find(s=>s.player_id===pid&&s.season_id===sid&&s.team_id===tid);
  existing=state.snapshot.stats.find(s=>stint&&s.stint_id===stint.id)||null;
  for(const k of ['games','points','rebounds','assists'])form.elements[k].value=existing?.[k]??0;
  form.elements.jersey.value=stint?.jersey??0;form.elements.jersey.disabled=Boolean(stint);
  $('#performance-state').classList.toggle('existing',Boolean(existing));
  $('#performance-state').textContent=existing?'已定位已有记录 · 保存将更新这一条表现':pid&&sid&&tid?'新记录 · 保存时自动创建缺少的关联':'请选择完整的球员、赛季和球队';
  $('#performance-save').textContent=existing?'保存修改':'新增表现';$('#performance-error').textContent='';
 };
 const pickTeam=()=>{const matches=state.snapshot.stints.filter(s=>s.player_id===form.elements.player_id.value&&s.season_id===form.elements.season_id.value);form.elements.team_id.value=matches[0]?.team_id||'';resolve()};
 form.elements.player_id.onchange=pickTeam;form.elements.season_id.onchange=pickTeam;form.elements.team_id.onchange=resolve;
 if(selectedStint)resolve();else if(player)pickTeam();else resolve();
 $('#performance-cancel').onclick=()=>$('#modal').close();
 form.onsubmit=async e=>{e.preventDefault();const button=$('#performance-save');button.disabled=true;button.textContent='保存中…';const body={};for(const k of ['player_id','team_id','season_id'])body[k]=form.elements[k].value;for(const k of ['games','points','rebounds','assists','jersey'])body[k]=Number(form.elements[k].value);if(existing)body.expected={id:existing.id,games:existing.games,points:existing.points,rebounds:existing.rebounds,assists:existing.assists};
  try{const response=await fetch('/api/performance',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const result=await response.json();if(!result.ok)throw Error(result.error);$('#modal').close();await refresh();await render();toast(result.data.operation==='updated'?'表现已更新，榜单和图表已刷新':'新表现已保存，关联记录已建立')}
  catch(error){$('#performance-error').textContent=error.message;button.disabled=false;button.textContent=existing?'保存修改':'新增表现'}
 };
}
