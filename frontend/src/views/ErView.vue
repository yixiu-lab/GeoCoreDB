<script setup>
import { computed, ref, watch } from 'vue'
import { catalogRelations, label } from '../catalog'
import Icon from '../components/Icon.vue'

const props = defineProps({ tables: Array })
const emit = defineEmits(['inspect'])
const filter = ref('all')
const selected = ref('')
const hovered = ref('')
const svg = ref()
const scale = ref(1)
const pan = ref([0,0])
const positions = ref({})
const exporting = ref(false)
const error = ref('')
const grid = [
  ['S2_PRODUCT_AREA','S2_AI_PRODUCT','S2_OPC_COMPANY',null,null],
  [null,'S2_AI_ORDER','S2_ORDER_RECEIPT','S2_CUSTOMER','S2_SERVICE_AREA'],
  ['XIU_COMPANY_MEMBER','XIU_COMPANY','XIU_BUSINESS_MODEL','XIU_REQUIREMENT','XIU_EXECUTION_RECORD'],
  ['XIU_COMMUNITY_POST','XIU_USER_ACCOUNT','XIU_DEVELOPER_PROFILE','XIU_PROJECT','XIU_DELIVERABLE'],
  ['XIU_POST_COMMENT','XIU_TEMPLATE_ORDER','XIU_TEMPLATE','XIU_TEMPLATE_VERSION','XIU_VALIDATION_RECORD'],
]
const visible = computed(() => props.tables.filter(t => filter.value === 'all' || t.name.startsWith(filter.value+'_')))
// 节点半宽 / 半高与画布留白
const NODE_W = 99, NODE_H = 41, PAD = 36
function defaultPos(table, i) {
  const row = grid.findIndex(cols => cols.includes(table.name))
  const col = row < 0 ? i%5 : grid[row].indexOf(table.name)
  const baseline = row < 0 ? 5+Math.floor(i/5) : row
  return [132+col*254, 98+baseline*146+(baseline>=2?54:0)]
}
const nodes = computed(() => visible.value.map((table,i) => {
  const [x,y] = positions.value[table.name] || defaultPos(table, i)
  return {...table, x, y, spatial: table.name.startsWith('S2_')}
}))
// 画布范围按默认布局的真实外包框计算，避免末行表被裁切
const layoutBox = computed(() => {
  const pts = visible.value.map((t,i) => defaultPos(t,i))
  if (!pts.length) return [0,0,1280,750]
  const top = filter.value === 'XIU' ? 340 : 0
  const bottom = Math.max(...pts.map(p => p[1])) + NODE_H + PAD
  const right = Math.max(1280, Math.max(...pts.map(p => p[0])) + NODE_W + PAD)
  return [0, top, right, Math.max(300, bottom - top)]
})
const dict = computed(() => Object.fromEntries(nodes.value.map(n => [n.name,n])))
const focus = computed(() => hovered.value || selected.value)
const current = computed(() => dict.value[selected.value])
const links = computed(() => catalogRelations(visible.value).filter(e => dict.value[e.child] && dict.value[e.parent])
  .map((e,i) => ({...e, id:i, active:[e.child,e.parent].includes(focus.value), d:route(dict.value[e.child],dict.value[e.parent],i)})))
const related = computed(() => new Set([focus.value, ...links.value.filter(l=>l.active).flatMap(l=>[l.child,l.parent])]))
const base = computed(() => layoutBox.value)
const box = computed(() => {
  const [x,y,w,h] = base.value
  return [x+pan.value[0]+w/2-w/2/scale.value,y+pan.value[1]+h/2-h/2/scale.value,w/scale.value,h/scale.value]
})
function route(a,b,i) {
  const dx = b.x-a.x, dy = b.y-a.y, sx = Math.sign(dx), sy = Math.sign(dy)
  if (a===b) return 'M'+(a.x-64)+' '+(a.y+41)+'v20h70v-20'
  if (Math.abs(dy)<95 && Math.abs(dx)<325) return 'M'+(a.x+sx*99)+' '+a.y+' L'+(b.x-sx*99)+' '+b.y
  if (Math.abs(dx)<160 && Math.abs(dy)<190) return 'M'+a.x+' '+(a.y+sy*41)+' L'+b.x+' '+(b.y-sy*41)
  const lane = (i%6-2.5)*5
  const x = a.x + (sx || 1)*(119+lane*.55)
  const y = b.y - (sy || (i%2 ? -1 : 1))*(71+lane)
  return 'M'+(a.x+(sx||1)*99)+' '+(a.y+lane)+' H'+x+' V'+y+' H'+(b.x-lane*2)+' V'+(b.y+Math.sign(y-b.y)*41)
}
function fit() { scale.value=1; pan.value=[0,0] }
watch(filter,()=>{ selected.value=''; hovered.value=''; fit() })
function zoom(factor) { scale.value=Math.max(.6,Math.min(3.5,scale.value*factor)) }
let drag
function point(e) { return new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.value.getScreenCTM().inverse()) }
function start(e,name) {
  if(e.button!==0) return
  const n=dict.value[name]
  drag={name,start:point(e),origin:n?[n.x,n.y]:pan.value, matrix:svg.value.getScreenCTM().inverse(), moved:false}
  svg.value.setPointerCapture(e.pointerId)
}
function move(e) {
  if(!drag) return
  const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(drag.matrix)
  const dx=p.x-drag.start.x,dy=p.y-drag.start.y
  if(!drag.moved && Math.hypot(dx,dy)<4) return
  drag.moved=true
  const [x,y]=drag.origin
  if(drag.name) {
    // 拖动范围限制在所属数据库分区内，且不超出画布
    const [bx,by,bw,bh]=base.value
    const spatial=drag.name.startsWith('S2_')
    const top=spatial ? 85 : 425
    const bottom=spatial ? 300 : by+bh-NODE_H-PAD/2
    positions.value[drag.name]=[Math.min(bx+bw-NODE_W-16,Math.max(bx+NODE_W+16,x+dx)),Math.max(top,Math.min(bottom,y+dy))]
  } else pan.value=[x-dx,y-dy]
}
function end() {
  if(drag && !drag.moved) selected.value=drag.name || ''
  drag=null
  hovered.value=''
}
async function download() {
  exporting.value=true
  error.value=''
  try {
    const copy=svg.value.cloneNode(true)
    const [,,w,h]=base.value
    copy.setAttribute('xmlns','http://www.w3.org/2000/svg')
    copy.setAttribute('viewBox',base.value.join(' '))
    copy.setAttribute('width',w*3)
    copy.setAttribute('height',h*3)
    copy.querySelectorAll('[opacity]').forEach(el=>el.setAttribute('opacity',1))
    const url=URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(copy)],{type:'image/svg+xml'}))
    const img=new Image()
    try { img.src=url; await img.decode() } finally { URL.revokeObjectURL(url) }
    const canvas=document.createElement('canvas')
    canvas.width=w*3; canvas.height=h*3
    const ctx=canvas.getContext('2d')
    ctx.fillStyle='white'; ctx.fillRect(0,0,canvas.width,canvas.height)
    ctx.drawImage(img,0,0)
    const a=document.createElement('a')
    a.download='GeoCoreDB-'+filter.value+'.png'
    a.href=canvas.toDataURL(); a.click()
  } catch { error.value='关系图导出失败，请重试' }
  finally { exporting.value=false }
}
</script>
<template>
  <section class="er-page">
    <header class="desk-head">
      <div><h1>全局关系图</h1><span>{{ nodes.length }} 张表 · {{ links.length }} 条外键</span></div>
      <div class="segmented"><button v-for="(title,key) in {all:'全部',S2:'空间库',XIU:'业务库'}" :key="key" :aria-pressed="filter===key" @click="filter=key">{{ title }}</button></div>
      <button class="button button-dark" @click="download" :disabled="exporting">导出 PNG ↓</button>
    </header>
    <div v-if="error" role="alert">{{ error }}</div>
    <div class="er-stage paper-grid">
      <svg ref="svg" :viewBox="box.join(' ')" aria-label="表关系画布" font-family="Microsoft YaHei, sans-serif"
        @pointerdown="start($event,'')" @pointermove="move" @pointerup="end" @pointercancel="drag=null" @wheel.prevent="zoom($event.deltaY<0?1.12:1/1.12)">
        <defs>
          <marker v-for="c in ['base','on']" :key="c" :id="'arrow-'+c" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto"><path d="M0 0L6 3 0 6Z" :fill="c==='on'?'#117251':'#849b92'"/></marker>
        </defs>
        <g v-for="(d,i) in ['S2','XIU']" :key="d" v-show="filter==='all'||filter===d">
          <text x="34" :y="i?375:32" :fill="i?'#a44824':'#157354'" font-size="17" font-weight="bold">{{ i?'业务数据库   /   XIU':'空间数据库   /   S2' }}</text>
        </g>
        <g fill="none" stroke-linejoin="round">
          <path v-for="e in links" :key="e.id" :d="e.d" :stroke="e.active?'#167451':'#92a9a0'" :stroke-width="e.active?3:1.6"
            :opacity="focus&&!e.active?.17:1" :marker-end="e.active?'url(#arrow-on)':'url(#arrow-base)'"><title>{{ e.child }}.{{ e.columns.join() }} → {{ e.parent }}.{{ e.target.join() }}</title></path>
        </g>
        <g v-for="n in nodes" :key="n.name" :transform="'translate('+n.x+','+n.y+')'" class="er-node" role="button" tabindex="0"
          :aria-label="label(n.name)" :opacity="focus&&!related.has(n.name)?.38:1" @pointerdown.stop="start($event,n.name)"
          @pointerenter="hovered=n.name" @pointerleave="hovered=''" @keydown.enter="selected=n.name" @dblclick="emit('inspect',n.name)">
          <rect x="-99" y="-41" width="198" height="82" rx="10" :fill="focus===n.name?'#143e33':'#fff'" :stroke="focus===n.name?'#164c3b':n.spatial?'#9dcebb':'#e7c0a8'" stroke-width="1.5"/>
          <circle cx="-81" cy="-21" r="5" :fill="n.spatial?'#28ac7e':'#ee8755'"/>
          <text x="-68" y="-15" font-size="17" font-weight="bold" :fill="focus===n.name?'white':'#17302a'">{{ label(n.name) }}</text>
          <text x="84" y="-16" text-anchor="end" font-size="13" :fill="focus===n.name?'#ccf293':'#63766f'">{{ n.columns.length }} 字段</text>
          <text x="-85" y="6" font-family="Consolas, monospace" font-size="13" :fill="focus===n.name?'#cae7dd':'#576963'">{{ n.name }}</text>
          <text x="-85" y="27" font-family="Consolas, monospace" :font-size="n.primary_key.length>1?11:13" :fill="focus===n.name?'#eaf6b6':'#886224'">PK · {{ n.primary_key.join(' + ') }}</text>
          <text v-if="n.columns.some(c=>c.name==='GEOM')" x="83" y="27" font-size="12" text-anchor="end" :fill="focus===n.name?'white':'#167d62'">GEOM</text>
        </g>
      </svg>
      <div class="zoom-tools"><button aria-label="缩小" @click="zoom(.8)">−</button><button @click="fit">{{ Math.round(scale*100) }}%</button><button aria-label="放大" @click="zoom(1.25)">＋</button><button @click="positions={}; fit()">重置布局</button></div>
    </div>
    <div class="er-info" v-if="current">
      <button class="button button-dark" @click="emit('inspect',current.name)">{{ label(current.name) }} · 查看字段 <Icon name="arrow" :size="15"/></button>
      <button v-for="edge in links.filter(e=>[e.child,e.parent].includes(selected))" :key="edge.id" class="relation-link" @click="selected=edge.child===selected?edge.parent:edge.child">
        {{ label(edge.child) }}.{{ edge.columns.join() }} → {{ label(edge.parent) }}.{{ edge.target.join() }} {{ edge.one?'1∶1':edge.one===false?'N∶1':'' }}
      </button>
      <button aria-label="取消选择" @click="selected=''">✕</button>
    </div>
    <div class="er-info" v-else>箭头由外键指向被引用表　·　拖动调整布局，滚轮缩放，点选表查看关联字段</div>
  </section>
</template>
