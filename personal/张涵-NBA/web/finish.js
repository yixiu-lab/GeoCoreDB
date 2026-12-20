/* 体验层：个人收藏、对比、趋势与离线矢量球馆地图。 */
let arenaGeometry;
function readLocalList(key){try{const value=JSON.parse(localStorage.getItem(key)||'[]');return Array.isArray(value)?value.filter(v=>typeof v==='string'):[]}catch{return []}}
let savedPlayers=new Set(readLocalList('atlas.saved'));
let comparePlayers=[];
function sourceNotes(){openModal('数据说明',`<div class="source-intro">张涵-NBA / 数据与来源</div><p>这是一份可编辑的篮球样本档案。球员姓名用于主题展示；赛季成绩、效力关系、球衣号码、个人档案与荣誉为模拟记录，不作为真实 NBA 统计引用。</p><p>球馆位置和容量为近似样本。地图使用美国州界矢量数据，点位按档案经纬度绘制。</p><p><a href="https://github.com/PublicaMundi/MappingAPI/blob/master/data/geojson/us-states.json" target="_blank" rel="noopener">地图边界来源：PublicaMundi / MappingAPI ↗</a></p><p class="note">收藏仅保存在当前浏览器，不会改动数据库。</p>`)}
function allSeasonPlayers(){const result=[];for(const stint of state.snapshot.stints.filter(s=>s.season_id===state.season)){const p=state.snapshot.players.find(p=>p.id===stint.player_id),t=state.snapshot.teams.find(t=>t.id===stint.team_id),s=state.snapshot.stats.find(s=>s.stint_id===stint.id);if(p&&t&&s)result.push({...p,...s,id:p.id,team:t.name,abbr:t.abbr,color:t.color})}return result}
function sparkline(values,width=160,height=50){const max=Math.max(...values,1),min=Math.min(...values,0),points=values.map((v,i)=>`${8+i*(width-16)/Math.max(values.length-1,1)},${height-8-(v-min)/(max-min||1)*(height-18)}`).join(' ');return `<svg viewBox="0 0 ${width} ${height}" class="sparkline" aria-label="赛季趋势"><path d="M8 ${height-8}H${width-8}" stroke="currentColor" opacity=".15"/><polyline points="${points}" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>${points.split(' ').map(p=>`<circle cx="${p.split(',')[0]}" cy="${p.split(',')[1]}" r="3" fill="currentColor"/>`).join('')}</svg>`}
function playerValues(id,key){return state.snapshot.stints.filter(s=>s.player_id===id).sort((a,b)=>a.season_id.localeCompare(b.season_id)).map(s=>state.snapshot.stats.find(x=>x.stint_id===s.id)?.[key]||0)}
function showCompare(){return premiumCompare();}

function updateCompare(){let tray=$('#compare-tray');if(!tray){document.body.insertAdjacentHTML('beforeend','<div id="compare-tray"></div>');tray=$('#compare-tray')}tray.hidden=!comparePlayers.length;tray.innerHTML=`<span>球员对比 <b>${comparePlayers.length}/2</b></span><div>${comparePlayers.map(id=>`<span>${esc(state.snapshot.players.find(p=>p.id===id)?.name||id)}</span>`).join('')}</div><button id="compare-open" ${comparePlayers.length<2?'disabled':''}>查看对比 ↗</button><button id="compare-clear" aria-label="清除对比">×</button>`;$('#compare-open').onclick=showCompare;$('#compare-clear').onclick=()=>{comparePlayers=[];updateCompare();document.querySelectorAll('.compare-choice').forEach(b=>{b.classList.remove('chosen');b.textContent='＋ 对比'})}}
function toggleSave(id,button){if(savedPlayers.has(id))savedPlayers.delete(id);else savedPlayers.add(id);localStorage.setItem('atlas.saved',JSON.stringify([...savedPlayers]));button.classList.toggle('saved',savedPlayers.has(id));button.textContent=savedPlayers.has(id)?'★':'☆';button.setAttribute('aria-pressed',String(savedPlayers.has(id)));updateSavedCount()}
function updateSavedCount(){$('#saved-count').textContent=String(savedPlayers.size)}
function cleanVisibleCopy(root){const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);const nodes=[];while(walker.nextNode())nodes.push(walker.currentNode);for(const n of nodes){n.textContent=n.textContent.replace(/ 教学赛季/g,' 赛季').replace(/教学球衣示意/g,'球衣档案').replace(/当前赛季 · 模拟/g,'当前赛季').replace(/当前教学赛季/g,'当前赛季').replace(/本教学赛季/g,'当前赛季').replace(/条球员记录/g,'位球员').replace(/ · 模拟/g,'');}}
function finishExperience(){
 if(!$('#source-note')){
  $('.sidebarfoot').innerHTML='<div class="club-footer"><span class="club-mark">A</span><div><b>我的档案馆</b><small>我的关注球员</small></div></div><button id="open-saved">☆ 球员收藏 <span id="saved-count">0</span></button><button id="source-note">数据说明 <span>↗</span></button>';
  $('#source-note').onclick=sourceNotes;$('#open-saved').onclick=()=>{const selected=state.snapshot.players.filter(p=>savedPlayers.has(p.id));openModal('我的球员收藏',selected.length?`<div class="saved-list">${selected.map(p=>`<button data-saved-player="${p.id}"><span>${esc(p.name)}<small>${esc(p.english)}</small></span><b>${esc(p.position)} ↗</b></button>`).join('')}</div>`:'<div class="empty"><strong>收藏你关注的球员</strong><p>在球员卡片上点击星标，方便下次找到。</p></div>');document.querySelectorAll('[data-saved-player]').forEach(b=>b.onclick=async()=>{const id=b.dataset.savedPlayer;$('#modal').close();state.page='players';state.q=state.snapshot.players.find(p=>p.id===id).name;state.team='';state.position='';await render();detailedPlayer(id)})};
  $('footer small').innerHTML='<button id="footer-source">数据说明</button><span> · 张涵-NBA</span>';$('#footer-source').onclick=sourceNotes;
  $('.header-right').insertAdjacentHTML('afterbegin','<form id="global-search"><span>⌕</span><input aria-label="全站搜索球员" placeholder="查找球员、球队…"><kbd>↵</kbd></form>');
  $('#global-search').onsubmit=e=>{e.preventDefault();state.page='players';state.q=$('#global-search input').value;state.position='';state.team='';render()};
  $('.online').textContent='● 档案已连接';
  const original=openModal;openModal=function(title,html){original(title,html);if(title!=='数据说明'){cleanVisibleCopy($('#modal'));$('#modal-content').querySelectorAll('p.note').forEach(p=>{if(/模拟|教学|不代表/.test(p.textContent))p.remove()})}};
 }
 updateSavedCount();
 $('.archive-notice')?.remove();$('.source-footnote')?.remove();
 document.querySelectorAll('.roster-aside-note').forEach(p=>{if(p.textContent.includes('教学'))p.remove()});
 const rows=allSeasonPlayers();
 if(state.page==='overview'){
  const positionCounts=['PG','SG','SF','PF','C'].map(p=>[p,rows.filter(r=>r.position===p).length]);
  $('.overview-lower').insertAdjacentHTML('afterend',`<div class="extra-grid"><section class="season-story">${miniTitle('赛季纵览','SEASON ARCHIVE')}<div class="season-switches">${state.snapshot.seasons.map((s,i)=>`<button data-season-jump="${s.id}" class="${state.season===s.id?'selected':''}"><small>VOL. ${String(i+1).padStart(2,'0')}</small><b>${s.start_year} / ${String(s.start_year+1).slice(-2)}</b><span>${state.snapshot.stints.filter(t=>t.season_id===s.id).length} 份记录 <i>↗</i></span></button>`).join('')}</div><p>一季一份记录，将不同年份的球员表现放在一起阅读。</p></section><section class="position-story">${miniTitle('球场上的五个位置','ROSTER')}<div class="position-court"><svg viewBox="0 0 260 105" aria-hidden="true"><path d="M8 8H252V98H8ZM130 8V98M8 32H48V74H8M252 32H212V74H252"/><circle cx="130" cy="53" r="23"/>${[[40,53],[90,25],[90,80],[180,25],[205,76]].map(([x,y],i)=>`<circle class="court-dot" cx="${x}" cy="${y}" r="4"/><text x="${x+8}" y="${y+3}">${positionCounts[i][0]}</text>`).join('')}</svg></div><div class="position-counts">${positionCounts.map(([p,c])=>`<span>${p}<b>${c}</b></span>`).join('')}</div></section></div>`);
  document.querySelectorAll('[data-season-jump]').forEach(b=>b.onclick=()=>{state.season=b.dataset.seasonJump;render()});
  $('.focus-description').textContent='翻阅个人资料，查看历季表现与球队经历，发现记录中的变化。';
 }
 if(state.page==='players'){
  document.querySelectorAll('.player').forEach((c,i)=>{const r=state.rows[i];c.insertAdjacentHTML('afterbegin',`<button class="save-star ${savedPlayers.has(r.id)?'saved':''}" aria-label="收藏${esc(r.name)}" aria-pressed="${savedPlayers.has(r.id)}">${savedPlayers.has(r.id)?'★':'☆'}</button>`);c.querySelector('.save-star').onclick=e=>{e.stopPropagation();toggleSave(r.id,e.currentTarget)};c.querySelector('.player-body').insertAdjacentHTML('beforeend',`<div class="player-extra"><span>${esc(r.country)}<i> / </i>${r.height_cm} cm</span><button class="compare-choice ${comparePlayers.includes(r.id)?'chosen':''}">${comparePlayers.includes(r.id)?'✓ 已选':'＋ 对比'}</button></div>`);c.querySelector('.compare-choice').onclick=e=>{e.stopPropagation();if(comparePlayers.includes(r.id))comparePlayers=comparePlayers.filter(id=>id!==r.id);else{if(comparePlayers.length===2)return toast('最多选择两位球员，先取消一个再试');comparePlayers.push(r.id)}e.currentTarget.classList.toggle('chosen',comparePlayers.includes(r.id));e.currentTarget.textContent=comparePlayers.includes(r.id)?'✓ 已选':'＋ 对比';updateCompare()}});
  $('.roster-aside').insertAdjacentHTML('beforeend',`<section class="sidebar-trend"><span>赛季平均得分</span>${sparkline(state.snapshot.seasons.map(s=>{const stints=state.snapshot.stints.filter(t=>t.season_id===s.id);const values=stints.map(t=>state.snapshot.stats.find(x=>x.stint_id===t.id)?.points).filter(v=>v!=null);return values.reduce((a,b)=>a+b,0)/Math.max(values.length,1)}))}<small>按全库赛季记录计算</small></section>`);
 }
 if(state.page==='rankings'){
  const panel=document.createElement('section');panel.className='rank-visual';panel.innerHTML=miniTitle('前六位 · 得分表现','POINTS PER GAME')+`<div class="column-chart">${rows.sort((a,b)=>b.points-a.points).slice(0,6).map(r=>`<button data-chart-player="${r.id}"><strong>${r.points.toFixed(1)}</strong><span><i style="height:${r.points/Math.max(...rows.map(x=>x.points),1)*100}%"></i></span><small>${esc(r.english.split(' ').slice(-1)[0])}</small></button>`).join('')}</div>`;$('.analysis-overview').after(panel);document.querySelectorAll('[data-chart-player]').forEach(b=>b.onclick=()=>{const r=rows.find(r=>r.id===b.dataset.chartPlayer);const original=state.rows;state.rows=rows;detailedPlayer(r.id);state.rows=original});
 }
 if(state.page==='manage'){
  $('.management-heading').insertAdjacentHTML('afterend',`<div class="schema-tags">${Object.entries(state.schema[state.table].fields).map(([f,t])=>`<span>${esc(names[f]||f)}<small>${f==='id'?'主键':state.schema[state.table].fk[f]?'关联':t}</small></span>`).join('')}</div>`);
 }
 if(state.page==='engine'){
  $('.query-pipeline').insertAdjacentHTML('afterend',`<div class="engine-overview"><span><i></i> 文件索引</span><span>有序索引 <b>Binary</b></span><span>散列索引 <b>Hash</b></span><span>数据表 <b>${Object.keys(state.schema).length}</b></span></div>`);
 }
 if(state.page==='arenas')buildArenaMap();
 cleanVisibleCopy($('#content'));updateCompare();
 deepenExperience();
 geocoreExperience();
 if(typeof performanceExperience==='function')performanceExperience();
 $('#content').classList.remove('content-enter');void $('#content').offsetWidth;$('#content').classList.add('content-enter');
}

function playerHistory(id){return state.snapshot.stints.filter(s=>s.player_id===id).map(s=>{const stats=state.snapshot.stats.find(x=>x.stint_id===s.id),team=state.snapshot.teams.find(t=>t.id===s.team_id),season=state.snapshot.seasons.find(t=>t.id===s.season_id);return stats&&team&&season?{...stats,season_id:season.id,season:season.name.replace(' 教学赛季',''),team:team.name,abbr:team.abbr,year:season.start_year}:null}).filter(Boolean).sort((a,b)=>a.year-b.year)}
function trendChart(history,key){
 if(!history.length)return '<div class="empty">尚未收录赛季表现</div>';
 const values=history.map(h=>h[key]),max=Math.max(...values,1)*1.18,W=550,H=170,left=35,right=25,top=18,bottom=35;
 const x=i=>left+i*(W-left-right)/Math.max(history.length-1,1),y=v=>H-bottom-v/max*(H-top-bottom),points=values.map((v,i)=>`${x(i)},${y(v)}`).join(' ');
 return `<svg class="detail-trend-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(names[key])}历季趋势">${[0,1,2,3].map(i=>{const value=max*i/3;return `<path d="M${left} ${y(value)}H${W-right}" class="trend-grid"/><text x="${left-9}" y="${y(value)+3}" text-anchor="end" class="axis-text">${value.toFixed(0)}</text>`}).join('')}<path d="M${left},${H-bottom} L${points.split(' ').join(' L')} L${x(values.length-1)},${H-bottom}Z" class="trend-area"/><polyline points="${points}" class="trend-line"/>${history.map((h,i)=>`<g><circle cx="${x(i)}" cy="${y(h[key])}" r="5" class="trend-point"/><text x="${x(i)}" y="${y(h[key])-12}" text-anchor="middle" class="point-label">${h[key].toFixed(1)}</text><text x="${x(i)}" y="${H-10}" text-anchor="middle" class="axis-text">${h.year} / ${String(h.year+1).slice(-2)}</text><title>${esc(h.team)} · ${h.year}：${h[key]}</title></g>`).join('')}</svg>`;
}
function premiumPlayer(id){
 const base=state.snapshot.players.find(p=>p.id===id);if(!base)return;
 const history=playerHistory(id),r=allSeasonPlayers().find(p=>p.id===id)||{...base,...history.at(-1),color:'#b48b59'},peers=allSeasonPlayers();
 const recent=readLocalList('atlas.recent').filter(p=>p!==id);recent.unshift(id);try{localStorage.setItem('atlas.recent',JSON.stringify(recent.slice(0,6)))}catch{}
 const percentile=k=>Math.round(peers.filter(p=>p[k]<r[k]).length/Math.max(peers.length-1,1)*100);
 const honors=state.snapshot.honors.filter(h=>h.player_id===id).map(h=>({award:state.snapshot.awards.find(a=>a.id===h.award_id)?.name,season:state.snapshot.seasons.find(s=>s.id===h.season_id)?.start_year})).filter(h=>h.award);
 openModal(base.name,`<div class="dossier-top"><span>球员档案 / ${esc(id)}</span><button id="dossier-save" class="dossier-save ${savedPlayers.has(id)?'saved':''}">${savedPlayers.has(id)?'★ 已收藏':'☆ 收藏球员'}</button></div><div class="dossier-hero"><div class="dossier-shirt">${jersey(r)}</div><section><span class="dossier-position">${esc(base.position)} · ${esc(r.abbr||'ATLAS')}</span><h2>${esc(base.english)}</h2><p>${esc(r.team||'暂无球队记录')}</p><div class="dossier-facts"><span><small>国籍</small>${esc(base.country)}</span><span><small>身高</small>${base.height_cm} cm</span><span><small>收录赛季</small>${new Set(history.map(h=>h.season_id)).size}</span></div></section></div><div class="dossier-tabs" role="tablist" aria-label="球员档案分区"><button role="tab" aria-selected="true" data-dossier-tab="overview">表现概览</button><button role="tab" aria-selected="false" data-dossier-tab="history">赛季记录 <small>${history.length}</small></button><button role="tab" aria-selected="false" data-dossier-tab="honors">荣誉与球队</button></div><section class="dossier-panel" data-dossier-panel="overview"><div class="dossier-metrics">${['points','rebounds','assists'].map(k=>`<div><small>${esc(names[k])}</small><strong>${Number(r[k]||0).toFixed(1)}</strong><span>当前赛季记录</span></div>`).join('')}</div><div class="trend-heading"><h3>历季表现趋势</h3><select id="detail-metric" aria-label="趋势指标"><option value="points">场均得分</option><option value="rebounds">场均篮板</option><option value="assists">场均助攻</option></select></div><div id="detail-chart">${trendChart(history,'points')}</div><div class="peer-heading">当前赛季 · 在收录记录中的相对位置</div><div class="peer-bars">${['points','rebounds','assists'].map(k=>`<div><span>${esc(names[k])}</span><i><b style="width:${percentile(k)}%"></b></i><small>超过 ${percentile(k)}% 的其他记录</small></div>`).join('')}</div></section><section class="dossier-panel" data-dossier-panel="history" hidden><div class="tab-intro"><h3>完整赛季记录</h3><p>按年份顺序排列，记录每一季的球队与表现。</p></div>${table(history,['season','team','games','points','rebounds','assists'])}</section><section class="dossier-panel" data-dossier-panel="honors" hidden><div class="tab-intro"><h3>球队经历</h3></div><div class="career-timeline">${history.map(h=>`<div><i></i><span>${h.year} / ${String(h.year+1).slice(-2)}</span><b>${esc(h.team)}</b><small>${h.games} 场 · ${h.points.toFixed(1)} 分 / 场</small></div>`).join('')}</div><div class="tab-intro"><h3>收录荣誉</h3></div><div class="honor-grid">${honors.length?honors.map(h=>`<div><span>♜</span><section><b>${esc(h.award)}</b><small>${h.season} / ${String(h.season+1).slice(-2)}</small></section></div>`).join(''):'<p class="note">暂未收录荣誉记录。</p>'}</div></section>`);
 const dialog=$('#modal');dialog.classList.add('dossier-dialog');
 $('#dossier-save').insertAdjacentHTML('beforebegin','<button class="dossier-save" id="edit-dossier-performance">编辑本季表现</button>');$('#edit-dossier-performance').onclick=()=>openPerformance(id,r.stint_id);
 $('#detail-metric').onchange=e=>$('#detail-chart').innerHTML=trendChart(history,e.target.value);
 $('#dossier-save').onclick=e=>{const button=e.currentTarget;if(savedPlayers.has(id))savedPlayers.delete(id);else savedPlayers.add(id);try{localStorage.setItem('atlas.saved',JSON.stringify([...savedPlayers]))}catch{}button.classList.toggle('saved',savedPlayers.has(id));button.textContent=savedPlayers.has(id)?'★ 已收藏':'☆ 收藏球员';updateSavedCount();document.querySelectorAll(`[data-player="${id}"] .save-star`).forEach(b=>{b.textContent=savedPlayers.has(id)?'★':'☆';b.classList.toggle('saved',savedPlayers.has(id));b.setAttribute('aria-pressed',String(savedPlayers.has(id)))})};
 document.querySelectorAll('[data-dossier-tab]').forEach(button=>button.onclick=()=>{document.querySelectorAll('[data-dossier-tab]').forEach(b=>b.setAttribute('aria-selected',String(b===button)));document.querySelectorAll('[data-dossier-panel]').forEach(p=>p.hidden=p.dataset.dossierPanel!==button.dataset.dossierTab)});
}

function deepenExperience(){
 $('#content').style.minHeight='';
 document.querySelectorAll('nav button').forEach(b=>{if(b.classList.contains('active'))b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')});
 document.querySelectorAll('.player').forEach(c=>c.onkeydown=e=>{if(e.target!==c)return;if(e.key==='Enter'||e.key===' '){e.preventDefault();c.click()}});
 if(!$('#back-top')){
  document.body.insertAdjacentHTML('beforeend','<button id="back-top" aria-label="返回顶部" hidden>↑</button>');$('#back-top').onclick=()=>window.scrollTo({top:0,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
  window.addEventListener('scroll',()=>$('#back-top').hidden=window.scrollY<450,{passive:true});
  document.addEventListener('keydown',e=>{if(e.key==='/'&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement?.tagName)&&!$('#modal').open){e.preventDefault();$('#global-search input')?.focus()}});
  $('#global-search kbd').textContent='/';$('#global-search').title='按 / 快速搜索球员';
  $('#modal').addEventListener('click',e=>{if(e.target!==$('#modal'))return;const rect=$('#modal').getBoundingClientRect();if(e.clientX<rect.left||e.clientX>rect.right||e.clientY<rect.top||e.clientY>rect.bottom)$('#modal').close()});
  $('#modal').addEventListener('close',()=>$('#modal').classList.remove('dossier-dialog'));
 }
 const recent=readLocalList('atlas.recent').map(id=>state.snapshot.players.find(p=>p.id===id)).filter(Boolean).slice(0,4);
 if(state.page==='overview'){
  const rows=allSeasonPlayers();
  $('.extra-grid').insertAdjacentHTML('afterend',`<div class="discovery-row"><section>${miniTitle('分区一览','CONFERENCES')}<div class="conference-grid">${[['West','西部'],['East','东部']].map(([c,n])=>{const teams=state.snapshot.teams.filter(t=>t.conference===c),players=rows.filter(p=>teams.some(t=>t.abbr===p.abbr));return `<div><span class="conference-icon">${c==='West'?'W':'E'}</span><section><h3>${n}档案</h3><p>${teams.length} 支球队 · ${players.length} 条表现</p><div>${teams.map(t=>`<button data-conference-team="${t.abbr}" title="查看${esc(t.name)}">${t.abbr}</button>`).join('')}</div></section></div>`}).join('')}</div></section><section>${miniTitle('最近浏览','RECENT')}<div class="recent-players">${recent.length?recent.map(p=>`<button data-recent="${p.id}"><span>${esc(p.english.split(' ').map(x=>x[0]).slice(0,2).join(''))}</span><section><b>${esc(p.name)}</b><small>${esc(p.position)} · ${p.height_cm} cm</small></section><i>↗</i></button>`).join(''):'<div class="recent-empty"><span>⌕</span><p>从任意球员卡片打开档案，<br>这里会留下你的浏览记录。</p></div>'}</div></section></div>`);
  document.querySelectorAll('[data-conference-team]').forEach(b=>b.onclick=()=>{state.page='players';state.team=b.dataset.conferenceTeam;state.q='';state.position='';render()});document.querySelectorAll('[data-recent]').forEach(b=>b.onclick=()=>premiumPlayer(b.dataset.recent));
 }
 if(state.page==='players'){
  const filter=$('.filterbar');filter.insertAdjacentHTML('afterend',`<div class="active-filters">${[[state.q,'关键词'],[state.team,'球队'],[state.position,'位置']].filter(([v])=>v).map(([v,n])=>`<span>${n} <b>${esc(v)}</b></span>`).join('')}<small>${state.rows.length?`已找到 ${state.rows.length} 条表现，点击星标关注球员`:'尝试调整筛选条件'}</small></div>`);
 }
 if(['manage','rankings'].includes(state.page))enhanceDataTable();
 if(state.page==='engine'){
  $('#mode').addEventListener('change',()=>{const info=$('.engine-overview');info.dataset.indexMode=$('#mode').value;info.querySelectorAll('span').forEach(s=>s.classList.toggle('engine-mode-active',s.textContent.includes($('#mode').value==='hash'?'Hash':'Binary')))});
 }
}
function enhanceDataTable(){
 const wrap=state.page==='manage'?$('.management-body .tablewrap'):$('#results .tablewrap');if(!wrap)return;
 const tableNode=wrap.querySelector('table'),trs=[...tableNode.tBodies[0].rows];
 const toolbar=document.createElement('div');toolbar.className='table-tools';toolbar.innerHTML='<label><span>⌕</span><input id="table-find" placeholder="在当前结果中查找…" aria-label="筛选当前表格"></label><span id="table-match-count">'+trs.length+' 条记录</span><button id="table-density" aria-pressed="false">紧凑显示</button>';
 wrap.before(toolbar);toolbar.querySelector('input').oninput=e=>{const q=e.target.value.trim().toLocaleLowerCase();let n=0;for(const row of trs){row.hidden=!row.textContent.toLocaleLowerCase().includes(q);if(!row.hidden)n++}$('#table-match-count').textContent=n+' / '+trs.length+' 条记录';let empty=wrap.querySelector('.table-filter-empty');if(!empty){empty=document.createElement('div');empty.className='table-filter-empty';empty.textContent='当前结果中没有匹配记录';wrap.append(empty)}empty.hidden=n>0};
 $('#table-density').onclick=e=>{const on=wrap.classList.toggle('compact-table');e.currentTarget.setAttribute('aria-pressed',String(on));e.currentTarget.textContent=on?'舒适显示':'紧凑显示'};
 [...tableNode.tHead.rows[0].cells].forEach((th,index)=>{if(th.textContent==='操作')return;const label=th.textContent;th.innerHTML='';const button=document.createElement('button');button.className='sort-heading';button.textContent=label+' ↕';button.setAttribute('aria-label','按'+label+'排序');th.append(button);let asc=true;button.onclick=()=>{for(const cell of tableNode.tHead.rows[0].cells)cell.removeAttribute('aria-sort');th.setAttribute('aria-sort',asc?'ascending':'descending');button.textContent=label+(asc?' ↑':' ↓');trs.sort((a,b)=>{const x=a.cells[index].textContent.trim(),y=b.cells[index].textContent.trim();return ((x!==''&&y!==''&&Number.isFinite(Number(x))&&Number.isFinite(Number(y)))?Number(x)-Number(y):x.localeCompare(y,'zh'))*(asc?1:-1)}).forEach(row=>tableNode.tBodies[0].append(row));asc=!asc}});
}

function premiumCompare(){
 const seasonRows=allSeasonPlayers(),players=comparePlayers.map(id=>seasonRows.find(r=>r.id===id)).filter(Boolean);
 if(players.length<2)return toast('当前赛季缺少选中球员的表现记录');
 openModal('球员对比',`<div class="compare-season-note"><span>${esc(state.snapshot.seasons.find(s=>s.id===state.season)?.name.replace(' 教学赛季',' 赛季')||'')}</span><small>同一赛季 · 并排阅读</small></div><div class="compare-profiles">${players.map(r=>`<section>${jersey(r)}<h3>${esc(r.name)}</h3><p>${esc(r.team)} / ${esc(r.position)}</p></section>`).join('')}</div><div class="comparison-matrix">${['points','rebounds','assists','games','height_cm'].map(k=>{const total=players[0][k]+players[1][k]||1;return `<section><div><strong>${Number(players[0][k]).toFixed(['games','height_cm'].includes(k)?0:1)}</strong><span>${esc(names[k])}</span><strong>${Number(players[1][k]).toFixed(['games','height_cm'].includes(k)?0:1)}</strong></div><div class="comparison-bars"><i style="width:${players[0][k]/total*100}%"></i><i style="width:${players[1][k]/total*100}%"></i></div></section>`}).join('')}</div><div class="compare-trend-title"><h3>历季得分</h3><span>各自收录的赛季记录</span></div><div class="compare-trends">${players.map(r=>`<section><small>${esc(r.name)}</small>${sparkline(playerValues(r.id,'points'))}<p>${playerHistory(r.id).map(h=>h.year).join(' / ')}</p></section>`).join('')}</div>`);
}

async function buildArenaMap(){
 const container=$('.map');container.innerHTML='<div class="map-loading">正在展开球馆地图…</div>';
 try{
  if(!arenaGeometry){const response=await fetch('/us-states.geojson');if(!response.ok)throw Error('地图数据加载失败');arenaGeometry=await response.json()}
  if(!container.isConnected)return;
  const arenas=state.snapshot.arenas;let zoom=1,panX=0,panY=0,selected=arenas[0],drag=null,moved=false;
  const project=(lon,lat)=>[(lon+125)/59*900+45,(50-lat)/26*450+25];
  const ringPath=ring=>ring.map(([lon,lat],i)=>{const [x,y]=project(lon,lat);return `${i?'L':'M'}${x.toFixed(2)},${y.toFixed(2)}`}).join(' ')+'Z';
  const states=arenaGeometry.features.filter(f=>!['Alaska','Hawaii','Puerto Rico'].includes(f.properties.name));
  const paths=states.map(f=>{const polygons=f.geometry.type==='Polygon'?[f.geometry.coordinates]:f.geometry.coordinates;return `<path class="state-boundary" d="${polygons.map(p=>p.map(ringPath).join(' ')).join(' ')}"><title>${esc(f.properties.name)}</title></path>`}).join('');
  container.innerHTML=`<div class="map-topline"><span>球馆分布 <b>NORTH AMERICA</b></span><span id="map-scale">100%</span></div><svg class="real-arena-map" viewBox="0 0 1000 500" aria-label="北美球馆位置与美国州界参考，可缩放和平移" role="img"><defs><pattern id="map-water" width="35" height="35" patternUnits="userSpaceOnUse"><path d="M35 0H0V35" fill="none" stroke="#bdcdd1" stroke-width=".3"/></pattern></defs><rect width="1000" height="500" fill="url(#map-water)"/><g id="map-world">${paths}<text x="195" y="390" class="ocean-label">PACIFIC OCEAN</text><text x="788" y="380" class="ocean-label">ATLANTIC OCEAN</text>${arenas.map(a=>{const [x,y]=project(a.longitude,a.latitude);return `<g class="arena-pin" data-pin="${a.id}" tabindex="0" role="button" aria-label="${esc(a.name)}" transform="translate(${x},${y})"><circle class="pin-halo" r="13"/><circle class="pin-dot" r="5"/><text x="10" y="-9">${esc(a.city)}</text></g>`}).join('')}<g id="map-selection"></g></g></svg><div class="map-controls"><button id="map-plus" aria-label="放大地图">＋</button><button id="map-minus" aria-label="缩小地图">−</button><button id="map-reset" aria-label="重置地图">⌂</button></div><div class="map-legend-new"><i></i> 收录球馆 <span>拖动平移 / 滚轮缩放</span></div><div class="arena-map-popup" id="arena-map-popup"></div><a class="map-credit" href="https://github.com/PublicaMundi/MappingAPI" target="_blank" rel="noopener">州界 PublicaMundi</a>`;
  const svg=container.querySelector('svg'),world=container.querySelector('#map-world');
  const transform=()=>{panX=Math.max(-500*(zoom-1)-50,Math.min(500*(zoom-1)+50,panX));panY=Math.max(-250*(zoom-1)-40,Math.min(250*(zoom-1)+40,panY));world.setAttribute('transform',`translate(${panX},${panY}) translate(500,250) scale(${zoom}) translate(-500,-250)`);container.querySelector('#map-scale').textContent=Math.round(zoom*100)+'%'};
  const setZoom=delta=>{zoom=Math.max(1,Math.min(4,zoom+delta));if(zoom===1){panX=0;panY=0}transform()};
  container.querySelector('#map-plus').onclick=()=>setZoom(.4);container.querySelector('#map-minus').onclick=()=>setZoom(-.4);container.querySelector('#map-reset').onclick=()=>{zoom=1;panX=0;panY=0;transform()};
  svg.onwheel=e=>{e.preventDefault();setZoom(e.deltaY<0?.15:-.15)};svg.addEventListener('wheel',svg.onwheel,{passive:false});svg.onwheel=null;
  svg.onpointerdown=e=>{svg.classList.add('map-dragging');drag={x:e.clientX,y:e.clientY,px:panX,py:panY,pin:e.target.closest('[data-pin]')?.dataset.pin};moved=false;svg.setPointerCapture(e.pointerId)};
  svg.onpointermove=e=>{if(!drag)return;const k=1000/svg.getBoundingClientRect().width;panX=drag.px+(e.clientX-drag.x)*k;panY=drag.py+(e.clientY-drag.y)*k;if(Math.abs(e.clientX-drag.x)+Math.abs(e.clientY-drag.y)>5)moved=true;transform()};
  const selectArena=a=>{selected=a;container.querySelectorAll('[data-pin]').forEach(p=>p.classList.toggle('active',p.dataset.pin===a.id));document.querySelectorAll('[data-arena-info]').forEach(p=>p.classList.toggle('selected',p.dataset.arenaInfo===a.id));const teams=state.snapshot.teams.filter(t=>t.arena_id===a.id);const [x,y]=project(a.longitude,a.latitude);container.querySelector('#map-selection').innerHTML=`<circle cx="${x}" cy="${y}" r="20" fill="none" stroke="#aa7048" stroke-width="1" opacity=".65"/>`;container.querySelector('#arena-map-popup').innerHTML=`<div><span>球馆档案</span><h3>${esc(a.name)}</h3><p>${esc(a.city)} <b>${a.capacity.toLocaleString()} 席</b></p></div><small>${teams.map(t=>esc(t.name)).join(' / ')} · ${a.longitude.toFixed(3)}, ${a.latitude.toFixed(3)}</small><button id="view-arena-details">查看球馆详情 ↗</button>`;container.querySelector('#view-arena-details').onclick=()=>openModal(a.name,`<div class="arena-detail-banner"><span>ARENA ARCHIVE</span><h2>${esc(a.city)}</h2><p>${teams.map(t=>esc(t.name)).join(' / ')}</p></div><div class="arena-detail-grid"><section><small>场馆容量</small><b>${a.capacity.toLocaleString()}<em>席</em></b></section><section><small>经度 / 纬度</small><b>${a.longitude}<em>/ ${a.latitude}</em></b></section></div><p class="note">球馆资料与坐标的范围说明见左下角“数据说明”。</p>`)};
  svg.onpointerup=e=>{if(!moved){const pin=drag?.pin;if(pin)selectArena(arenas.find(a=>a.id===pin))}drag=null;svg.classList.remove('map-dragging')};svg.onpointercancel=()=>{drag=null;svg.classList.remove('map-dragging')};
  container.querySelectorAll('[data-pin]').forEach(p=>p.onkeydown=e=>{if(e.key==='Enter')selectArena(arenas.find(a=>a.id===p.dataset.pin))});
  document.querySelectorAll('[data-arena-info]').forEach(b=>b.onclick=()=>{selectArena(arenas.find(a=>a.id===b.dataset.arenaInfo));container.scrollIntoView({behavior:'smooth',block:'nearest'})});selectArena(selected);
  const directory=document.querySelector('.arena-directory');directory.querySelector('.block-title').insertAdjacentHTML('afterend','<label class="arena-find"><span>⌕</span><input aria-label="查找球馆" placeholder="球馆 / 城市…"></label>');directory.querySelector('input').oninput=e=>{const q=e.target.value.trim().toLowerCase();let count=0;directory.querySelectorAll('[data-arena-info]').forEach(b=>{b.hidden=!b.textContent.toLowerCase().includes(q);if(!b.hidden)count++});directory.querySelector('.block-title>span').textContent=count+' / '+arenas.length+' 座'};
  container.querySelector('.map-controls').insertAdjacentHTML('beforeend','<button id="map-focus" aria-label="定位选中球馆" title="定位选中球馆">◎</button>');container.querySelector('#map-focus').onclick=()=>{const [x,y]=project(selected.longitude,selected.latitude);zoom=2;panX=(500-x)*zoom;panY=(250-y)*zoom;transform()};
 }catch(e){container.innerHTML='<div class="map-loading">地图暂时无法加载，请刷新重试。</div>'}
}


function geocorePlan(node){
 if(!node)return '<p class="note">数据库没有返回执行计划。</p>';
 return `<ul class="gc-plan"><li><span>${esc(node.operator||'PLAN')}</span><small>${esc(node.details||'')}</small>${(node.children||[]).map(geocorePlan).join('')}</li></ul>`;
}
function geocoreExperience(){
 if(state.page!=='engine')return;
 $('.pageheading p').textContent='查看 GeoCoreDB 的索引访问路径与实际执行计划。';
 const overview=$('.engine-overview');if(overview){overview.innerHTML='<span><i></i> GeoCoreDB</span><span>B+ 树 <b>BPlusTree</b></span><span>散列索引 <b>Hash</b></span><span>NBA 数据表 <b>9</b></span>'; }
 const heading=$('.panel h3');if(heading)heading.textContent='在共用数据库中定位球员记录';
 $('.query-pipeline').innerHTML=[['01','构造查询','NBA_PLAYERS / SQL'],['02','选择路径','B+ 树 / 动态散列'],['03','读取数据','GeoCoreDB 槽页'],['04','返回结果','记录与执行计划']].map(([n,t,d])=>`<div><span>${n}</span><section><b>${t}</b><small>${d}</small></section></div>`).join('');
 const mode=$('#mode');mode.options[0].textContent='B+ 树索引 / 范围查询';mode.options[1].textContent='动态散列 / 单点查询';
 const first=$('#mode').closest('.panel');first.querySelector('.eyebrow').textContent='GEOCOREDB / INDEX INSPECTOR';
 first.querySelector('.note').textContent='范围查询返回闭区间；散列模式只使用主键。下方展示数据库实际返回的 SQL 与访问计划。';
 const panels=document.querySelectorAll('.bottomgrid .panel');
 if(panels[0])panels[0].innerHTML='<h3>实际存储</h3><p class="note">NBA 数据由独立 GeoCoreDB 服务保存，使用其槽页、缓冲池和索引。此页面不再读取旧 .data/.idx 文件，也不将旧字节偏移当作当前查询结果。</p>';
 if(panels[1])panels[1].innerHTML='<h3>服务连接</h3><p class="note">NBA 页面 → NBA 业务接口（8765） → GeoCoreDB（8000）。共用数据库更新后，通过适配层保持页面接口稳定。</p>';
 $('#lookup').onclick=async()=>{const button=$('#lookup');button.disabled=true;button.textContent='查询中…';try{const result=await API.query('index',{table:'players',mode:mode.value,low:$('#low').value,high:$('#high').value});$('#index-result').innerHTML=table(result.rows)+`<div class="trace">${esc(result.trace)}</div><details class="gc-query" open><summary>SQL 与实际执行计划</summary><pre>${esc(result.sql||'')}</pre>${geocorePlan(result.plan)}</details>`}catch(error){fail(error)}finally{if(button.isConnected){button.disabled=false;button.textContent='定位记录'}}};$('#lookup').click();
}
