/* 页面细化：只处理上层呈现，不改变数据库契约。 */
function enhancePage(){
 const headings={overview:['球星档案馆','收录人物、赛季表现与球场记录。'],players:['球员档案','按姓名、球队和位置查找球员。'],rankings:['赛季数据','查看球员表现、赛季均值和球队汇总。'],arenas:['球馆分布','查看球馆位置，按距离探索附近场馆。'],manage:['数据管理','维护球员、球队与关联档案。'],engine:['索引工作台','查看记录从磁盘定位到返回的过程。']};
 const p=headings[state.page];$('.pageheading h1').textContent=p[0];$('.pageheading p').textContent=p[1];
 $('.pageheading .eyebrow').textContent='NBA ATLAS / '+String(Object.keys(headings).indexOf(state.page)+1).padStart(2,'0');
 document.querySelectorAll('.portrait').forEach(p=>p.insertAdjacentHTML('beforeend','<span class="team-stripe" aria-hidden="true"></span>'));
 if(state.page==='overview'){
  $('.hero .eyebrow').textContent='球星与赛场 · 教学档案集';
  $('.hero h2').innerHTML='关于篮球，<br>也关于他们。';
  $('.hero p').innerHTML='从一个名字出发，<br>翻阅球员、球队和赛季之间的记录。';
  $('.hero-code').textContent='BASKETBALL / AN ARCHIVE';
  $('.hero-art').insertAdjacentHTML('afterbegin',`<svg class="court-art" viewBox="0 0 340 240" aria-hidden="true"><g fill="none" stroke="#a38c72" stroke-width="1"><rect x="22" y="15" width="296" height="204" rx="1"/><path d="M170 15V219"/><circle cx="170" cy="117" r="34"/><path d="M22 54H65A65 65 0 0 1 65 180H22M318 54H275A65 65 0 0 0 275 180H318"/><path d="M22 86H76V148H22M318 86H264V148H318"/><circle cx="76" cy="117" r="25"/><circle cx="264" cy="117" r="25"/><path d="M32 105V129M308 105V129"/><circle cx="39" cy="117" r="5"/><circle cx="301" cy="117" r="5"/></g><g fill="#c88f5f"><circle cx="235" cy="72" r="5"/><circle cx="135" cy="157" r="4"/><circle cx="277" cy="130" r="4"/></g><path d="M235 72 Q202 97 170 117 Q149 133 135 157" fill="none" stroke="#c88f5f" stroke-dasharray="3 5"/></svg>`);
  $('.sectiontitle h2').innerHTML='本期球员';$('.sectiontitle span').textContent='按当前赛季模拟得分排列';
  $('.sectiontitle').insertAdjacentHTML('beforeend','<a href="#players" id="all-players">全部球员 ↗</a>');$('#all-players').onclick=e=>{e.preventDefault();navigate('players')};
  const cards=document.querySelectorAll('.player');cards.forEach((c,i)=>{const r=state.rows[i];c.querySelector('.player-body').insertAdjacentHTML('beforeend',`<div class="card-foot"><span>${esc(r.team)}</span><span>查看档案 ↗</span></div>`)});
  const panels=document.querySelectorAll('.bottomgrid .panel');panels[0].querySelector('h3').textContent='场均得分 · 前五位';panels[1].innerHTML='<div class="eyebrow">档案说明</div><h3 style="margin-top:12px">一份可以持续补充的篮球记录。</h3><p class="note">已收录 16 位球员与 3 个教学赛季。球员卡片可打开个人档案；赛季数据页支持查询和导出，数据管理页可维护全部记录。</p><p class="note">成绩、效力与荣誉为教学模拟。球员图形为抽象插画，不代表真实人物照片。</p>';
 }
 if(state.page==='players'){
  const bar=$('#search').parentElement;bar.classList.add('filterbar');
  $('#team').setAttribute('aria-label','球队筛选');
  $('#filter').insertAdjacentHTML('beforebegin',`<select id="position-filter" aria-label="位置筛选"><option value="">全部位置</option>${['PG','SG','SF','PF','C'].map(p=>`<option value="${p}">${p} · ${{PG:'控球后卫',SG:'得分后卫',SF:'小前锋',PF:'大前锋',C:'中锋'}[p]}</option>`).join('')}</select><select id="player-sort" aria-label="球员排序"><option value="points">得分优先</option><option value="rebounds">篮板优先</option><option value="assists">助攻优先</option><option value="name">姓名排序</option></select>`);
  $('#position-filter').value=state.position||'';$('#player-sort').value=state.sort||'points';
  bar.insertAdjacentHTML('afterend',`<div class="page-note"><span>点击卡片查看详情与历季表现</span><button class="clear-filter" id="reset-filters">重置筛选</button></div>`);
  const apply=()=>{state.q=$('#search').value;state.team=$('#team').value;state.position=$('#position-filter').value;state.sort=$('#player-sort').value;render()};
  $('#filter').onclick=apply;$('#team').onchange=apply;$('#position-filter').onchange=apply;$('#player-sort').onchange=apply;
  $('#reset-filters').onclick=()=>{state.q='';state.team='';state.position='';state.sort='points';render()};
  document.querySelectorAll('.player').forEach((c,i)=>{const r=state.rows[i];c.querySelector('.player-body').insertAdjacentHTML('beforeend',`<div class="card-foot"><span>${esc(r.team)}</span><span>查看档案 ↗</span></div>`)});
 }
 if(['rankings','manage'].includes(state.page)){
  $('.pageheading + .controls')?.classList.add('filterbar');
  $('#query-kind')?.setAttribute('aria-label','查询方式');$('#table')?.setAttribute('aria-label','数据表');
 }
 if(state.page==='arenas'){
  $('.map').insertAdjacentHTML('beforeend','<div class="map-legend">球馆位置 · 示意图，不用于精确定位</div>');
  const controls=$('#lon').parentElement;controls.classList.add('spatial-fields');
  for(const [id,label] of [['lon','经度'],['lat','纬度'],['radius','半径 / 公里']]){const input=$('#'+id),wrap=document.createElement('label');wrap.textContent=label;input.before(wrap);wrap.append(input);input.type='number';input.step='any';if(id==='radius')input.min='0'}
 }
 if(state.page==='engine'){
  const mode=$('#mode'),hi=$('#high');mode.setAttribute('aria-label','索引类型');
  mode.onchange=()=>{hi.disabled=mode.value==='hash';hi.setAttribute('aria-disabled',String(hi.disabled));hi.title=hi.disabled?'散列模式只使用主键输入':'范围查询的闭区间上界'};
 }
 if(state.page==='players'&&!state.rows.length){$('.grid').innerHTML='<div class="empty" style="grid-column:1/-1"><strong>没有找到匹配球员</strong><p>可以缩短关键词，或重新选择球队、位置。</p><button class="btn secondary" id="empty-reset">清除筛选</button></div>';$('#empty-reset').onclick=()=>$('#reset-filters').click()}
 composeWorkspace();
}

function detailedPlayer(id){return premiumPlayer(id);}

function refinedEditor(row){
 const schema=state.schema[state.table];
 const fk=schema.fk||{};
 const fields=Object.entries(schema.fields).map(([field,type])=>{
  let control='';const value=row?.[field]??'';
  if(fk[field]&&!(row&&field==='id')){
   const source=state.snapshot[fk[field]]||[];
   control=`<select name="${field}" required><option value="">请选择关联记录</option>${source.map(s=>`<option value="${esc(s.id)}" ${s.id===value?'selected':''}>${esc(s.id)} · ${esc(s.name||s.player_id||s.stint_id||s.id)}</option>`).join('')}</select>`;
  }else if(['bio','description'].includes(field))control=`<textarea name="${field}" required>${esc(value)}</textarea>`;
  else control=`<input name="${field}" ${row&&field==='id'?'readonly':''} required value="${esc(value)}" type="${type==='str'?'text':'number'}" ${type==='float'?'step="any"':''}>`;
  return `<label class="${['bio','description'].includes(field)?'wide':''}">${esc(names[field]||field)} <small>${esc(field)}${fk[field]?' · 关联'+esc(state.schema[fk[field]].label):''}</small>${control}</label>`;
 }).join('');
 openModal((row?'编辑':'新建')+' · '+schema.label,`<form id="edit-form"><p class="modal-subtitle">${row?'编号已锁定，修改其他字段后保存。':'填写基础信息，关联字段从已有记录中选择。'}</p><div class="formgrid">${fields}</div><p class="form-error" role="alert" id="form-error"></p><div class="formactions"><button type="button" class="btn secondary" id="cancel-edit">取消</button><button class="btn" type="submit" id="save-record">保存记录</button></div></form>`);
 $('#cancel-edit').onclick=()=>$('#modal').close();
 $('#edit-form').onsubmit=async e=>{e.preventDefault();const btn=$('#save-record');btn.disabled=true;btn.textContent='正在保存…';$('#form-error').textContent='';try{const values=Object.fromEntries(new FormData(e.target));for(const [k,t]of Object.entries(schema.fields))if(t!=='str')values[k]=Number(values[k]);await API.mutate({table:state.table,operation:row?'update':'insert',id:row?.id,row:values});$('#modal').close();await refresh();await render();toast('记录已保存')}catch(e){$('#form-error').textContent=e.message;btn.disabled=false;btn.textContent='重新保存'}};
}
