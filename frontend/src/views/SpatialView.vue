<script setup>
import { computed, onMounted, onUnmounted, ref, reactive, watch, nextTick } from 'vue'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { basemap, latLng, overlay, safeText } from '../mapLayers'
import Icon from '../components/Icon.vue'
import { api } from '../api'

const emit = defineEmits(['open-table', 'refresh-catalog'])
const overview = ref(null)
const busy = ref(false)
const error = ref('')
const activeTool = ref('buffer')
const analysis = ref(null)
const selected = ref([114.35, 30.52])
const radius = ref(0.03)
const clusters = ref(4)
const eps = ref(0.012)
const minPts = ref(3)
const drawing = ref(false)
const draft = ref([])
const areaId = ref('')
const areaName = ref('')
const areaLevel = ref('城区')

const companies = computed(() => (overview.value?.companies || []).map(row => ({ ...row, point: pointFrom(row.GEOM) })).filter(row => row.point))
const customers = computed(() => (overview.value?.customers || []).map(row => ({ ...row, point: pointFrom(row.GEOM) })).filter(row => row.point))
const areas = computed(() => (overview.value?.areas || []).filter(row => row.rings?.length >= 3))
const featureCount = computed(() => companies.value.length + customers.value.length + areas.value.length)
const analysisSummary = computed(() => {
  const value = analysis.value?.data
  if (!value) return []
  if (activeTool.value === 'dbscan') return [['空间簇', value.cluster_count], ['噪声点', value.noise_count], ['邻域检索', value.neighbor_search || 'linear_scan'], ['精确距离计算', value.distance_checks ?? '—']]
  if (activeTool.value === 'kmeans') return [['选址中心', value.k], ['迭代次数', value.iterations], ['SSE', value.sse], ['距离指标', '平面欧氏']]
  if (activeTool.value === 'knn') return [['最近对象', value.results?.length || 0], ['目标坐标', value.target?.map(n => Number(n).toFixed(4)).join(', ') || '—']]
  if (activeTool.value === 'delaunay') return [['三角形', value.triangle_count], ['边', value.edge_count], ['站点', value.nodes?.length]]
  if (activeTool.value === 'voronoi') return [['泰森单元', value.site_count], ['算法', '半平面裁剪']]
  if (activeTool.value === 'buffer') return [['半径', `${value.radius ?? radius.value}°`], ['命中企业', value.companies?.length ?? 0], ['命中客户', value.customers?.length ?? 0]]
  if (activeTool.value === 'hull') return [['服务区域', value.areas?.length ?? 0], ['算法', 'Andrew 单调链']]
  if (activeTool.value === 'audit') return [['越界订单', value.violations?.length ?? 0], ['总订单', value.total_orders ?? '—']]
  if (activeTool.value === 'heatmap') return [['热力点', value.points?.length ?? value.length ?? 0], ['权重', '订单金额']]
  if (activeTool.value === 'path') return [['Dijkstra 距离（米）', value.dijkstra?.distance ?? '—'], ['A* 距离（米）', value.astar?.distance ?? '—'], ['扩展节点', `${value.dijkstra?.nodes_expanded ?? '—'} / ${value.astar?.nodes_expanded ?? '—'}`]]
  return [['状态', '完成']]
})

function pointFrom(geom) {
  if (!geom) return null
  if (geom.type === 'Point' && Array.isArray(geom.coordinates)) return geom.coordinates.slice(0, 2).map(Number)
  const point = geom.sdo_point ?? geom.SDO_POINT
  if (Array.isArray(point) && point.length >= 2) return point.slice(0, 2).map(Number)
  if (point && typeof point === 'object') return [Number(point.x ?? point.X), Number(point.y ?? point.Y)]
  const ord = geom.sdo_ordinates ?? geom.SDO_ORDINATES
  if (Array.isArray(ord) && ord.length >= 2) return [Number(ord[0]), Number(ord[1])]
  return null
}

const host=ref()
const layers=reactive({companies:true,customers:true,areas:true})
const names={companies:'企业',customers:'客户',areas:'服务区'}
const tables={companies:'S2_OPC_COMPANY',customers:'S2_CUSTOMER',areas:'S2_SERVICE_AREA'}
const dataSets=computed(()=>({companies:companies.value,customers:customers.value,areas:areas.value}))
const tools={buffer:'缓冲查询',knn:'最近邻',hull:'覆盖凸包',audit:'越界审计',voronoi:'泰森多边形',delaunay:'三角网',dbscan:'密度聚类',kmeans:'选址聚类',path:'最短路径',heatmap:'订单热力'}
const kind=ref('companies'), activeRow=ref(null), term=ref(''), rowsBox=ref()
const bg=ref('local'), tileWarning=ref(false), nearest=ref(3),start=ref(0),goal=ref(-1)
const rowName=r=>r.COMPANY_NAME||r.CUSTOMER_NAME||r.AREA_NAME
const filtered=computed(()=>dataSets.value[kind.value].filter(row=>rowName(row).toLowerCase().includes(term.value.toLowerCase())))
let map,base,points,highlight,results,draw,resizeObserver
function fit(){
  const coords=Object.values(dataSets.value).flat().flatMap(r=>r.rings||[r.point]).map(latLng)
  if(coords.length) map.fitBounds(coords,{padding:[34,34],maxZoom:14,animate:false})
  else map.setView([30.56,114.33],11)
}
function selectFeature(key,row,fly){
  if(drawing.value || busy.value) return
  kind.value=key
  if(!fly) term.value=''
  activeRow.value=row
  layers[key]=true
  selected.value=row.point||row.centroid
  if(fly) map.flyTo(latLng(selected.value),Math.max(map.getZoom(),13),{duration:.55,animate:!matchMedia('(prefers-reduced-motion: reduce)').matches})
  else nextTick(()=>rowsBox.value?.querySelector('.picked')?.scrollIntoView({block:'nearest'}))
}
function render(){
  points.clearLayers()
  for(const key of ['areas','customers','companies']){
    if(!layers[key]) continue
    for(const row of dataSets.value[key]){
      const company=key==='companies'
      const shape=key==='areas'? L.polygon(row.rings.map(latLng),{color:'#508b51',weight:1.35,fillOpacity:.14})
        : L.circleMarker(latLng(row.point),{radius:company?5:3.2,weight:company?1.6:.8,color:'#fff',fillColor:company?'#dd6035':'#10775e',fillOpacity:company?1:.79})
      shape.options.bubblingMouseEvents=false
      shape.bindTooltip(safeText(rowName(row))).on('click',e=>{
        if(drawing.value) place(e)
        else selectFeature(key,row,false)
      }).addTo(points)
    }
  }
}
function place(e){
  if(busy.value) return
  selected.value=[e.latlng.lng,e.latlng.lat]
  activeRow.value=null
  if(drawing.value) draft.value.push(selected.value)
}
function cursor(){
  highlight.clearLayers()
  const target=latLng(selected.value)
  L.circleMarker(target,{radius:11,color:'#172e27',fillColor:'#ecff96',fillOpacity:.72,weight:2,interactive:false}).addTo(highlight)
  L.circleMarker(target,{radius:3,color:'#172e27',interactive:false}).addTo(highlight)
}
async function loadMap(){
  try {
    error.value=''
    const data=await api('/api/gis/overview')
    if(!map) return
    overview.value=data
    analysis.value=null;activeRow.value=null
    render();fit();cursor()
  } catch(reason){error.value=reason.message}
}
onMounted(()=>{
  map=L.map(host.value,{preferCanvas:true,zoomSnap:.25,zoomDelta:.5,minZoom:5,maxZoom:19}).setView([30.56,114.33],11)
  base=basemap(map)
  base.streets.on('tileerror',()=>{
    if(bg.value==='street'){tileWarning.value=true;bg.value='local'}
  })
  points=L.layerGroup().addTo(map);results=L.layerGroup().addTo(map)
  draw=L.layerGroup().addTo(map);highlight=L.layerGroup().addTo(map)
  L.control.scale({imperial:false,position:'bottomleft'}).addTo(map)
  map.on('click',place)
  resizeObserver=new ResizeObserver(()=>map?.invalidateSize())
  resizeObserver.observe(host.value)
  loadMap()
})
onUnmounted(()=>{resizeObserver?.disconnect();map?.remove();map=null})
watch(bg,val=>{
  if(val==='street') tileWarning.value=false
  map.removeLayer(val==='local'?base.streets:base.landscape)
  map.addLayer(val==='local'?base.landscape:base.streets)
})
watch(layers,()=>{render();cursor()})
watch(selected,()=>{cursor();if(['knn','buffer'].includes(activeTool.value))analysis.value=null})
watch([activeTool,radius,clusters,eps,minPts,nearest,start,goal],()=>{analysis.value=null;error.value=''})
watch(analysis,val=>{overlay(results,activeTool.value,val?.data);cursor()})
watch(draft,pts=>{
  draw.clearLayers()
  if(pts.length>1) L.polygon(pts.map(latLng),{color:'#d95422',dashArray:'5 5',interactive:false}).addTo(draw)
  pts.forEach(p=>L.circleMarker(latLng(p),{radius:4,color:'#c0461f',interactive:false}).addTo(draw))
},{deep:true})
async function runTool(tool) {
  const titles = { buffer: '缓冲区查询', knn: 'R-Tree 最近邻', hull: '服务区凸包', audit: '订单越界审计', voronoi: 'Voronoi 泰森单元', delaunay: 'Delaunay 三角网', dbscan: 'DBSCAN 密度聚类', kmeans: 'K-Means++ 选址', path: '最短路径对比', heatmap: '订单金额热力图' }
  activeTool.value = tool
  busy.value = true
  error.value = ''
  analysis.value = null
  try {
    let data
    if (tool === 'buffer') data = await api('/api/gis/buffer', { method: 'POST', body: JSON.stringify({ lon: selected.value[0], lat: selected.value[1], radius: Number(radius.value) }) })
    else if (tool === 'knn') data = await api('/api/gis/knn', { method: 'POST', body: JSON.stringify({ lon: selected.value[0], lat: selected.value[1], k: nearest.value }) })
    else if (tool === 'hull') data = await api('/api/gis/convex-hull')
    else if (tool === 'audit') data = await api('/api/gis/audit-orders')
    else if (tool === 'voronoi') data = await api('/api/gis/voronoi')
    else if (tool === 'delaunay') data = await api('/api/gis/delaunay')
    else if (tool === 'dbscan') data = await api('/api/gis/dbscan', { method: 'POST', body: JSON.stringify({ eps: Number(eps.value), min_pts: Number(minPts.value), metric: 'euclidean' }) })
    else if (tool === 'kmeans') data = await api('/api/gis/kmeans', { method: 'POST', body: JSON.stringify({ k: Number(clusters.value) }) })
    else if (tool === 'path') data = await api('/api/gis/shortest-path', { method: 'POST', body: JSON.stringify({ start_idx: start.value, goal_idx: goal.value, metric: 'haversine' }) })
    else data = await api('/api/gis/order-heatmap')
    if (map && tool === activeTool.value) analysis.value = { title: titles[tool], data }
  } catch (reason) { error.value = reason.message }
  finally { busy.value = false }
}

function startDrawing() { analysis.value=null; drawing.value = true; draft.value = []; areaId.value = ''; areaName.value = '' }
function undoPoint() { draft.value.pop() }
function cancelDrawing() { drawing.value = false; draft.value = [] }
async function saveArea() {
  if (draft.value.length < 3) { error.value = '至少需要三个顶点才能建立空间区域'; return }
  busy.value = true
  error.value = ''
  try {
    const points = [...draft.value]
    if (points.length > 2 && (points[0][0] !== points.at(-1)[0] || points[0][1] !== points.at(-1)[1])) points.push(points[0])
    await api('/api/gis/service-areas', { method: 'POST', body: JSON.stringify({ area_id: Number(areaId.value), area_name: areaName.value, area_level: areaLevel.value, points }) })
    drawing.value = false
    draft.value = []
    await loadMap()
    emit('refresh-catalog')
  } catch (reason) { error.value = reason.message }
  finally { busy.value = false }
}

</script>
<template>
  <section class="geo-page">
    <div class="desk-head">
      <div><h1>空间分析</h1><span>WGS 84 · {{ featureCount }} 个要素</span></div>
      <div class="segmented"><button :aria-pressed="bg==='local'" @click="bg='local'">武汉矢量</button><button :aria-pressed="bg==='street'" @click="bg='street'">在线街道</button></div>
      <button class="button button-light" @click="fit">全图</button>
      <button class="icon-button" aria-label="刷新地图" :disabled="busy" @click="loadMap"><Icon name="refresh" :size="16"/></button>
    </div>
    <div v-if="tileWarning" class="inline-alert">街道图加载失败，已切回本地武汉矢量底图。</div>
    <div class="geo-layout">
      <div class="geo-left">
        <div ref="host" class="leaf-map" aria-label="武汉地图"></div>
        <div class="geo-strip">
          <code>{{ selected.map(n=>n.toFixed(5)).join('°, ') }}°</code>
          <span>{{ drawing ? draft.length+' 个顶点 · 单击继续绘制' : activeRow ? rowName(activeRow) : '点击地图选取分析中心' }}</span>
        </div>
        <div class="draw-panel" v-if="drawing">
          <input v-model="areaId" type="number" placeholder="区域 ID" aria-label="区域 ID"/>
          <input v-model="areaName" placeholder="区域名称" aria-label="区域名称"/>
          <select v-model="areaLevel" aria-label="区域级别"><option>城区</option><option>郊区</option><option>全域</option></select>
          <button class="button button-dark" :disabled="busy||draft.length<3||areaId===''||!areaName.trim()" @click="saveArea">保存区域</button>
          <button class="text-button" @click="undoPoint">撤销点</button><button class="text-button" @click="cancelDrawing">取消</button>
        </div>
        <section class="attribute-table">
          <div class="mini-head">
            <strong>属性表</strong>
            <select v-model="kind" aria-label="选择属性表" @change="term='';activeRow=null"><option v-for="(n,k) in names" :key="k" :value="k">{{ n }}</option></select>
            <input type="search" v-model="term" placeholder="按名称筛选" aria-label="按要素名称筛选"/>
            <button class="relation-link" @click="emit('open-table',tables[kind])">管理记录 ↗</button>
          </div>
          <div class="geo-rows" ref="rowsBox">
            <table><thead><tr><th>名称</th><th>{{ kind==='areas'?'级别':'服务区 ID' }}</th><th>经度</th><th>纬度</th></tr></thead>
              <tbody><tr v-for="r in filtered" :key="kind+(r.COMPANY_ID??r.CUSTOMER_ID??r.AREA_ID)" :class="{picked:r===activeRow}" tabindex="0" @click="selectFeature(kind,r,true)" @keydown.enter="selectFeature(kind,r,true)">
                <td>{{ rowName(r) }}</td><td>{{ r.AREA_LEVEL || r.AREA_ID }}</td>
                <td v-for="(n,i) in r.point||r.centroid" :key="i"><code>{{ n.toFixed(5) }}</code></td>
              </tr></tbody>
            </table><p v-if="!filtered.length" class="list-hint">当前图层没有匹配的记录</p>
          </div>
        </section>
      </div>
      <aside class="geo-tools">
        <section>
          <div class="mini-head"><h3>图层</h3><button class="relation-link" :disabled="busy" @click="drawing?cancelDrawing():startDrawing()">{{drawing?'退出绘制':'＋ 绘制服务区'}}</button></div>
          <label class="layer-line" v-for="(title,key) in names" :key="key"><i :class="key"/>{{ title }}<small>{{ dataSets[key].length }}</small><input v-model="layers[key]" type="checkbox"/></label>
        </section>
        <section>
          <h3>分析工具</h3>
          <div class="tool-choices">
            <button v-for="(title,key) in tools" :disabled="busy||drawing" :key="key" :aria-pressed="key===activeTool" @click="activeTool=key">{{title}}</button>
          </div>
          <form class="analysis-form" @submit.prevent="runTool(activeTool)">
            <label v-if="activeTool==='buffer'">半径（度）<input v-model="radius" type="number" min=".001" step=".001" required/></label>
            <label v-if="activeTool==='knn'">企业数量<input v-model="nearest" type="number" min="1" max="100" required/></label>
            <template v-if="activeTool==='dbscan'"><label>邻域半径（度）<input v-model="eps" type="number" min=".001" step=".001" required/></label><label>最少点数<input v-model="minPts" type="number" min="1" required/></label></template>
            <label v-if="activeTool==='kmeans'">选址数量<input v-model="clusters" type="number" min="1" :max="customers.length" required/></label>
            <template v-if="activeTool==='path'">
              <label>起点<select v-model="start"><option v-for="(c,i) in companies" :key="i" :value="i">{{ c.COMPANY_NAME }}</option></select></label>
              <label>终点<select v-model="goal"><option :value="-1">末家企业</option><option v-for="(c,i) in companies" :key="i" :value="i">{{ c.COMPANY_NAME }}</option></select></label>
              <small>沿企业三角网计算，不表示道路导航。</small>
            </template>
            <button type="submit" class="button button-dark" :disabled="busy||drawing||!featureCount">{{busy?'计算中…':'运行'+tools[activeTool]}} <Icon name="arrow" :size="15"/></button>
          </form>
          <div v-if="error" role="alert" class="inline-alert">{{ error }}</div>
          <p v-if="!featureCount" class="desk-note">请先添加带坐标的企业、客户或服务区。</p>
        </section>
        <section v-if="analysis" class="geo-output">
          <div class="mini-head"><h3>{{ analysis.title }}</h3><button class="relation-link" @click="analysis=null">清除</button></div>
          <div class="value-pair" v-for="[key,value] in analysisSummary" :key="key"><span>{{ key }}</span><b>{{value}}</b></div>
          <details class="raw-output"><summary>完整结果</summary><pre>{{JSON.stringify(analysis.data,null,2)}}</pre></details>
        </section>
      </aside>
    </div>
  </section>
</template>
