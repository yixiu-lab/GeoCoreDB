/* 传输隔离：小组中层接入时只需替换 NBA_TRANSPORT 的 query/schema/snapshot/mutate。 */
const API=window.NBA_TRANSPORT||{
 async get(path){const r=await fetch(path);const j=await r.json();if(!j.ok)throw Error(j.error);return j.data},
 query(kind,args={}){return this.get('/api/query?'+new URLSearchParams({kind,...args}))},
 schema(){return this.get('/api/schema')},snapshot(){return this.get('/api/snapshot')},
 async mutate(body){const r=await fetch('/api/mutate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const j=await r.json();if(!j.ok)throw Error(j.error);return j.data}
};
const $=s=>document.querySelector(s),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let renderVersion=0;
let state={position:'',sort:'points',page:'overview',season:'S2024',team:'',q:'',schema:{},snapshot:{},rows:[],table:'players',kind:'join'};
const labels={overview:'球星总览',players:'球员档案',rankings:'数据实验室',arenas:'球馆地图',manage:'数据管理',engine:'索引工作台'};
const names={id:'编号',name:'名称',english:'英文名',position:'位置',height_cm:'身高 cm',country:'国籍',team:'球队',abbr:'缩写',season:'赛季',games:'出场',points:'场均得分',rebounds:'场均篮板',assists:'场均助攻',players:'球员数',avg_points:'平均得分',distance_km:'距离 km',city:'城市',longitude:'经度',latitude:'纬度',capacity:'容量',bio:'简介',birth_date:'出生日期',draft_year:'选秀年份',conference:'分区',color:'主题色',arena_id:'球馆编号',start_year:'起始年份',player_id:'球员编号',team_id:'球队编号',season_id:'赛季编号',jersey:'球衣号码',stint_id:'效力经历编号',award_id:'荣誉编号',description:'描述'};
function toast(text){$('#toast').textContent=text;$('#toast').style.display='block';setTimeout(()=>$('#toast').style.display='none',3500)}
function fail(e){toast(e.message||String(e))}
function heading(title,subtitle,controls=''){return `<div class="pageheading"><div><div class="eyebrow">THE GAME. THE PEOPLE. THE NUMBERS.</div><h1>${title}</h1><p>${subtitle}</p></div><div class="controls">${controls}</div></div>`}
function seasons(){return `<select id="season" aria-label="赛季">${state.snapshot.seasons.map(s=>`<option value="${esc(s.id)}" ${s.id===state.season?'selected':''}>${esc(s.name)}</option>`).join('')}</select>`}
function portrait(r,i){return `<div class="portrait" style="--team:${/^#[0-9a-f]{6}$/i.test(r.color)?r.color:'#eebd70'}"><span class="teamtag">${esc(r.abbr)} · ${esc(r.position)}</span><span class="rank">${String(i+1).padStart(2,'0')}</span><div class="head"></div><span class="initials">${esc(r.english.split(' ').map(n=>n[0]).slice(0,2).join(''))}</span></div>`}
function card(r,i){return `<article class="player" data-player="${esc(r.id)}" role="button" tabindex="0" aria-label="查看${esc(r.name)}">${portrait(r,i)}<div class="player-body"><h3>${esc(r.name)}</h3><div class="english">${esc(r.english)} · ${esc(r.abbr)}</div><div class="stats">${['points','rebounds','assists'].map((k,i)=>`<div><b>${Number(r[k]).toFixed(1)}</b><small>${['PTS','REB','AST'][i]}</small></div>`).join('')}</div></div></article>`}
function table(rows,columns,edit=false){if(!rows.length)return '<div class="empty">没有符合条件的记录。试试其他查询条件。</div>';columns=columns||Object.keys(rows[0]);return `<div class="tablewrap"><table><thead><tr>${columns.map(k=>`<th>${esc(names[k]||k)}</th>`).join('')}${edit?'<th>操作</th>':''}</tr></thead><tbody>${rows.map((r,i)=>`<tr>${columns.map(k=>`<td>${esc(r[k])}</td>`).join('')}${edit?`<td><button data-edit="${i}">编辑</button><button data-delete="${i}">删除</button></td>`:''}</tr>`).join('')}</tbody></table></div>`}
async function refresh(){state.snapshot=await API.snapshot();state.schema=await API.schema()}
async function render(){
 let managementRows=[];
 syncDesk();
 const version=++renderVersion;const content=$('#content');content.style.minHeight=Math.min(content.offsetHeight,1600)+'px';content.innerHTML='<div class="loading-state" role="status" aria-label="正在加载"><div class="loading-line"></div><div class="loading-line"></div><div class="loading-line"></div></div>';$('#breadcrumb').textContent=labels[state.page];
 document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('active',b.dataset.page===state.page));
 try{
 const result=await API.query('view',{season:state.season,q:state.q,team:state.team});if(version!==renderVersion)return;state.rows=result.rows;
 if(state.page==='players'){if(state.position)state.rows=state.rows.filter(r=>r.position===state.position);state.rows.sort((a,b)=>state.sort==='name'?a.name.localeCompare(b.name,'zh'):b[state.sort||'points']-a[state.sort||'points']);}
 if(state.page==='overview'){
  const rows=state.rows,avg=rows.length?(rows.reduce((a,r)=>a+r.points,0)/rows.length).toFixed(1):'—';
  content.innerHTML=heading('每一位巨星，都有自己的轨迹。','从球员档案到赛季表现，在数据里重新认识篮球。',seasons())+`<section class="hero"><div><div class="eyebrow">COURTSIDE COLLECTION / VOL. 01</div><h2>伟大，<br>不止一个维度。</h2><p>探索球星、球队与赛场之间的联系。<br>独立文件数据库驱动的篮球档案馆。</p><button class="btn secondary" id="explore">探索球员档案 ↗</button></div><div class="hero-art"><div class="ball"></div><div class="hero-code">EST. 2026 / NBA ATLAS</div></div><span class="num">23</span></section><div class="metrics">${[[state.snapshot.players.length,'收录球星','跨越位置与风格'],[state.snapshot.teams.length,'关联球队','东西部教学样本'],[state.snapshot.stats.length,'赛季表现','三个教学赛季'],[avg,'平均得分','当前筛选 · 模拟成绩']].map(m=>`<div class="metric"><label>${m[1]}</label><strong>${m[0]}</strong><small>${m[2]}</small></div>`).join('')}</div><div class="sectiontitle"><h2>焦点球星 <span class="tag">FEATURED</span></h2><span>以模拟场均得分排序</span></div><div class="grid">${rows.slice(0,4).map(card).join('')}</div><div class="bottomgrid"><section class="panel"><h3>进攻表现 / SCORING LEADERS</h3>${rows.slice(0,5).map(r=>`<div class="barrow"><span>${esc(r.name)}</span><div class="bar"><i style="width:${Math.min(r.points/40*100,100)}%"></i></div><b>${r.points.toFixed(1)}</b></div>`).join('')}</section><section class="panel"><div class="eyebrow">BEHIND THE DATA</div><h3 style="margin-top:14px">数据，也有自己的主场。</h3><p class="note">9 张关联表 / 自主变长记录存储<br>二分与散列索引 / 原子快照提交<br>多表连接、嵌套查询与逻辑视图</p><p class="note">球员形象为抽象插画。成绩、效力经历、荣誉与档案细节均为教学模拟，不代表真实赛季。</p></section></div>`;
  $('#explore').onclick=()=>navigate('players');
 }else if(state.page==='players'){
  content.innerHTML=heading('球员档案','找到你的主场，也找到你关注的球员。',seasons())+`<div class="controls"><input id="search" aria-label="搜索球员" placeholder="搜索姓名 / 英文名 / 球队…" value="${esc(state.q)}"><select id="team"><option value="">全部球队</option>${state.snapshot.teams.map(t=>`<option value="${esc(t.abbr)}" ${t.abbr===state.team?'selected':''}>${esc(t.name)}</option>`).join('')}</select><button class="btn" id="filter">筛选</button><span class="record-count">${state.rows.length} 条赛季表现</span></div><div class="grid" style="margin-top:24px">${state.rows.map(card).join('')||'<div class="empty">没有匹配球员</div>'}</div>`;
  $('#filter').onclick=()=>{state.q=$('#search').value;state.team=$('#team').value;render()};$('#search').onkeydown=e=>{if(e.key==='Enter')$('#filter').click()};
 }else if(state.page==='rankings'){
  const r=await API.query(state.kind,{season:state.season});if(version!==renderVersion)return;
  content.innerHTML=heading('数据实验室','从关联、比较到汇总，读懂数据的另一面。',seasons())+`<div class="controls"><select id="query-kind"><option value="join">多表连接 · 球星赛季榜</option><option value="nested">嵌套查询 · 得分高于赛季平均</option><option value="aggregate">分组聚合 · 球队得分均值</option><option value="view">逻辑视图 · 球员表现</option></select><button class="btn" id="run">执行查询</button><button class="btn secondary" id="export">导出 CSV</button></div><div id="results">${table(r.rows,state.kind==='aggregate'?null:['name','team','season','games','points','rebounds','assists'])}</div><div class="trace">${esc(r.trace)}<br>返回 ${r.rows.length} 行</div>`;
  $('#query-kind').value=state.kind;$('#run').onclick=()=>{state.kind=$('#query-kind').value;render()};$('#export').onclick=()=>download(r.rows);
 }else if(state.page==='arenas'){
  const arenas=state.snapshot.arenas;
  content.innerHTML=heading('比赛发生的地方。','球馆位置可视化 · WGS84 经纬度 · 演示坐标')+`<div class="map"><span class="maplabel">NORTH AMERICA / ARENA LOCATIONS<br>示意投影 · 点选查看球馆信息</span><svg viewBox="0 0 1000 400" role="img" aria-label="美国球馆位置示意图"><defs><pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse"><path d="M 40 0 L 0 0 0 40" fill="none" stroke="#aabbcc10"/></pattern></defs><rect width="1000" height="400" fill="url(#grid)"/><path d="M110 95L170 70 230 75 300 80 370 70 450 88 520 77 570 92 610 70 660 100 720 115 810 83 880 100 840 140 805 180 740 230 700 290 750 340 680 310 640 270 570 260 520 310 465 280 410 280 355 245 280 240 210 210 170 170Z" fill="#293a4622" stroke="#71889d55" stroke-width="1.5"/>${arenas.map(a=>{const x=130+(a.longitude+125)/60*740,y=310-(a.latitude-25)/25*250;return `<g data-arena="${esc(a.id)}"><circle cx="${x}" cy="${y}" r="15" fill="#eebd7015"/><circle cx="${x}" cy="${y}" r="4" fill="#eebd70"/><text x="${x+10}" y="${y-8}" fill="#aab9c7" font-size="10">${esc(a.city)}</text></g>`}).join('')}</svg></div><section class="panel" style="margin-top:20px"><h3>附近球馆查询</h3><div class="controls"><input id="lon" value="-118.27" aria-label="经度"><input id="lat" value="34.04" aria-label="纬度"><input id="radius" value="1500" aria-label="半径公里"><button class="btn" id="nearby">查找球馆</button></div><p class="note">依次输入经度、纬度、半径（公里）。使用球面距离近似。</p><div id="nearby-result"></div></section>`;
  $('[data-arena]')?.focus;document.querySelectorAll('[data-arena]').forEach(g=>g.onclick=()=>{const a=arenas.find(x=>x.id===g.dataset.arena);openModal(a.name,`<p>${esc(a.city)} / ${a.capacity.toLocaleString()} 席</p><p class="note">经纬度 ${a.longitude}, ${a.latitude}<br>教学坐标，非场馆官方测量。</p>`)});
  $('#nearby').onclick=async()=>{try{const r=await API.query('spatial',{lon:$('#lon').value,lat:$('#lat').value,radius:$('#radius').value});$('#nearby-result').innerHTML=table(r.rows,['name','city','distance_km'])+`<div class="trace">${esc(r.trace)}</div>`}catch(e){fail(e)}};
 }else if(state.page==='manage'){
  const r=await API.query('table',{table:state.table});if(version!==renderVersion)return;
  managementRows=r.rows;
  content.innerHTML=heading('让档案持续生长。','维护所有实体与关联关系；主键、外键与唯一性由文件引擎检查。')+`<div class="controls"><select id="table">${Object.entries(state.schema).map(([k,v])=>`<option value="${k}">${esc(v.label)} / ${k}</option>`).join('')}</select><button class="btn" id="new">＋ 新建记录</button><span class="record-count">${r.rows.length} 条记录</span></div>${managementTable(r.rows)}<p class="note">删除前请先检查关联记录。</p>`;
  $('#table').value=state.table;$('#table').onchange=()=>{selectTable($('#table').value)};$('#new').onclick=()=>editRecord();
  document.querySelectorAll('[data-edit]').forEach(b=>b.onclick=()=>editRecord(r.rows[Number(b.dataset.edit)]));
  document.querySelectorAll('[data-delete]').forEach(b=>b.onclick=async()=>{const row=r.rows[Number(b.dataset.delete)];if(confirm(`确定删除 ${row.id}？此操作会检查关联引用。`)){try{await API.mutate({table:state.table,operation:'delete',id:row.id});await refresh();render();toast('记录已删除')}catch(e){fail(e)}}});
 }else if(state.page==='engine'){
  content.innerHTML=heading('看见查询发生的过程。','磁盘索引 → 字节偏移 → seek → 变长记录')+`<section class="panel"><div class="eyebrow">INDEX INSPECTOR</div><h3 style="margin-top:12px">真正从文件定位一条记录</h3><div class="controls"><select id="mode"><option value="binary">有序索引 / 二分范围查找</option><option value="hash">散列索引 / 单点查找</option></select><input id="low" value="P001" aria-label="主键或下界"><input id="high" value="P005" aria-label="上界"><button class="btn" id="lookup">定位记录</button></div><p class="note">有序索引支持闭区间；散列模式忽略上界。索引保存 UTF-8 字节偏移，不使用字符下标。</p><div id="index-result"></div></section><div class="bottomgrid"><section class="panel"><h3>写入一致性</h3><p class="note">完整数据与两类索引写入新目录，完成后原子切换 CURRENT 指针。读取固定数据代，失败写入不会替换已提交快照。旧代保留供人工恢复。</p></section><section class="panel"><h3>对接边界</h3><p class="note">底层：engine.FileDatabase<br>上层：独立 HTML / CSS / JavaScript<br>当前 HTTP 服务仅作本地演示适配器，小组中层可按协议替换。</p></section></div>`;
  $('#lookup').onclick=async()=>{try{const r=await API.query('index',{table:'players',mode:$('#mode').value,low:$('#low').value,high:$('#high').value});$('#index-result').innerHTML=table(r.rows)+`<div class="trace">${esc(r.trace)}<br>命中字节偏移：${esc(r.offsets.join(', ')||'无')}</div>`}catch(e){fail(e)}};
 }
 $('#season')?.addEventListener('change',()=>{state.season=$('#season').value;render()});
 document.querySelectorAll('[data-player]').forEach(el=>{el.onclick=()=>showPlayer(el.dataset.player);el.onkeydown=e=>{if(e.key==='Enter')el.click()}});
 enhancePage();arrangeDesk(managementRows);
 }catch(e){if(version!==renderVersion)return;content.innerHTML=`<div class="empty error">加载失败：${esc(e.message)}<br><button class="btn" id="retry">重试</button></div>`;$('#retry').onclick=async()=>{await refresh();render()}}
}
function openModal(title,html){$('#modal-title').textContent=title;$('#modal-content').innerHTML=html;$('#modal').showModal()}
function showPlayer(id){return detailedPlayer(id);}
function editRecord(row){return refinedEditor(row);}
function download(rows){if(!rows.length)return toast('没有可导出的数据');const keys=Object.keys(rows[0]);const cell=v=>'"'+String(v??'').replace(/^[=+@-]/,"' $&").replace(/"/g,'""')+'"';const csv='\ufeff'+[keys,...rows.map(r=>keys.map(k=>r[k]))].map(r=>r.map(cell).join(',')).join('\r\n');const url=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download='nba-atlas-demo.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
function navigate(page){state.page=page;state.q='';state.team='';state.position='';render();window.scrollTo({top:0,behavior:'instant'})}
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>navigate(b.dataset.page));$('#close-modal').onclick=()=>$('#modal').close();
(async()=>{try{await refresh();readDesk();window.addEventListener('hashchange',()=>{readDesk();render();window.scrollTo(0,0)});await render()}catch(e){$('#content').innerHTML=`<div class="empty error">无法连接服务：${esc(e.message)}。请运行 server.py。</div>`}})();
function readDesk(){
 const [page,key]=location.hash.slice(1).split('/');
 state.page=Object.hasOwn(labels,page)?page:'overview';
 if(page==='manage'&&Object.hasOwn(state.schema,key))state.table=key;
 state.q=state.team=state.position='';
 if($('#modal').open)$('#modal').close();
}
function selectTable(key){
 state.table=key;
 render();
 window.scrollTo(0,0);
}
let lastClient='overview';
function syncDesk(){
 const admin=['manage','engine'].includes(state.page);
 if(!admin)lastClient=state.page;
 document.body.dataset.desk=admin?'admin':'client';
 $('aside .table-directory')?.remove();
 $('.navlabel').textContent=admin?'管理工具':'档案目录';
 $('#desk-name').textContent=admin?'管理端':'球迷客户端';
 const link=$('#switch-desk');
 link.href='#'+(admin?lastClient:'manage/'+state.table);
 link.textContent=admin?'返回客户端 ↗':'数据管理 ↗';
 const route='#'+state.page+(state.page==='manage'?'/'+state.table:'');
 if(location.hash!==route)history.replaceState(null,'',route);
}

// 展示关联信息，保留原数组顺序和编辑按钮使用的行号。
const tableFilters=new Map();
function managementTable(rows){

 const columns=Object.keys(state.schema[state.table].fields);
 if(state.table!=='stats')return table(rows,columns,true);
 const index=key=>new Map(state.snapshot[key].map(item=>[item.id,item]));
 const stints=index('stints'),players=index('players'),teams=index('teams'),seasons=index('seasons');
 const display=rows.map(row=>{
  const s=stints.get(row.stint_id);
  return {...row,球员:players.get(s?.player_id)?.name||row.stint_id,
   球队:teams.get(s?.team_id)?.abbr||'—',赛季:seasons.get(s?.season_id)?.name.replace(' 教学赛季','')||'—'};
 });
 return table(display,['球员','球队','赛季',...columns.filter(k=>k!=='stint_id'&&k!=='id'),'id'],true);
}
function arrangeDesk(managementRows){
 document.title='张涵-NBA · '+labels[state.page];
 if(state.page==='overview'){
  const focus=$('.spotlight [data-dossier]');
  if(focus){
   const history=playerHistory(focus.dataset.dossier);
   const peak=Math.max(1,...history.map(item=>item.points));
   $('.spotlight-stats').insertAdjacentHTML('beforebegin',`<div class="score-history"><strong>历季场均得分</strong>${history.map(item=>`<button data-year="${esc(item.season_id)}" aria-pressed="${item.season_id===state.season}" title="切换至${esc(item.season)}"><span>${esc(item.year)}</span><b>${Number(item.points).toFixed(1)}</b><i style="width:${100*item.points/peak}%"></i></button>`).join('')}</div>`);
   document.querySelectorAll('[data-year]').forEach(btn=>btn.onclick=()=>{state.season=btn.dataset.year;render()});
  }
 }
 if(state.page!=='manage')return;
 const dir=$('.table-directory'),body=$('.management-body');
 $('aside nav').after(dir);
 const head=body.querySelector('.management-heading');
 const count=state.snapshot[state.table].length;
 $('.pageheading h1').textContent=state.schema[state.table].label;
 $('.pageheading p').textContent=state.table.toUpperCase()+'   /   '+count+' 条记录';
 $('#breadcrumb').textContent='数据管理 / '+state.schema[state.table].label;
 const controls=$('.pageheading .controls');
 controls.lastElementChild.classList.add('secondary');
 controls.append($('#new'));
 const details=document.createElement('details');
 details.className='fields-info';
 details.innerHTML='<summary>字段说明 · '+Object.keys(state.schema[state.table].fields).length+'</summary>';
 details.append(body.querySelector('.schema-tags'));
 head.replaceWith(details);
 const tools=body.querySelector('.table-tools');
 if(tools){
  const input=$('#table-find'),key=state.table;
  input.addEventListener('input',()=>tableFilters.set(key,input.value));
  if(tableFilters.get(key)){
   input.value=tableFilters.get(key);
   input.dispatchEvent(new Event('input'));
  }
  $('#table-find').placeholder=state.table==='stats'?'搜索球员、球队或赛季':'搜索当前表格';
  if(state.table==='stats'){
   const grid=body.querySelector('table');
   grid.classList.add('scores-grid');
   const captions=Array.from(grid.tHead.rows[0].cells,cell=>cell.textContent.replace(' ↕',''));
   const byId=new Map(state.snapshot.stints.map(s=>[s.id,s]));
   for(const btn of body.querySelectorAll('[data-edit]')){
    Array.from(btn.closest('tr').cells).forEach((cell,i)=>cell.dataset.caption=captions[i]);
    const stint=byId.get(managementRows[btn.dataset.edit]?.stint_id);
    if(!stint)continue;
    const quick=document.createElement('button');
    quick.textContent='改分';
    quick.dataset.score=stint.id;
    quick.onclick=()=>openPerformance(stint.player_id,stint.id);
    btn.before(quick);
   }
  }
 }
}
