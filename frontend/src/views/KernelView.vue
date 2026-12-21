<script setup>
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { api } from '../api'
import Icon from '../components/Icon.vue'

const types = {
  tree: ['B+ 树','阶数 4 · 每个节点最多 3 个键','bSplits','节点分裂'],
  rtree: ['R* 树','节点容量 4 · 包围盒随点集更新','rSplits','节点分裂'],
  quad: ['四叉树','容量 3 · 超出后拆分四个象限','qSplits','区域划分'],
  buckets: ['散列索引','FNV-1a · 负载超过 75% 时桶数翻倍','rehashes','桶扩容'],
}
const type=ref('tree')
const steps=ref([])
const bounds=ref([])
const frame=ref(0)
const playing=ref(false)
const speed=ref(1)
const stats=ref(null)
const error=ref('')
const loaded=ref(false)
const config=computed(()=>types[type.value])
const state=computed(()=>steps.value[frame.value])
const change=computed(()=>state.value[config.value[2]]-(steps.value[frame.value-1]?.[config.value[2]] || 0))
const colors=['#20765d','#e17b42','#8568b6','#a58a29','#bf5c75']
let timer
function pause(){playing.value=false; clearTimeout(timer)}
function play(){
  if(playing.value) return pause()
  if(frame.value===steps.value.length-1) frame.value=0
  playing.value=true
  advance()
}
function advance(){
  clearTimeout(timer)
  if(!playing.value) return
  if(frame.value>=steps.value.length-1) return pause()
  timer=setTimeout(()=>{frame.value++;advance()}, (change.value?1750:1000)/speed.value)
}
function seek(i){
  pause()
  frame.value=Math.min(steps.value.length-1,Math.max(0,i))
}
watch(speed,advance)
onUnmounted(pause)
async function refresh(){
  pause()
  error.value=''
  loaded.value=false
  try {
    stats.value=await api('/api/indexes')
    const r=await api('/api/indexes/replay')
    bounds.value=r.bounds
    steps.value=r.steps
    frame.value=Math.min(7,Math.max(0,r.steps.length-1))
  } catch(e){error.value=e.message==='Not Found'?'此服务尚未加载回放接口，请打开武汉演示库。':e.message}
  finally{loaded.value=true}
}
onMounted(refresh)
const tree=computed(()=>{
  const nodes=[], lines=[]
  function count(n){return n.children.length?n.children.reduce((a,c)=>a+count(c),0):1}
  function visit(n,depth,x,w,id){
    const p={id,x:x+w/2,y:65+depth*128,keys:n.keys,leaf:!n.children.length}
    nodes.push(p)
    let start=x
    for(const [i,c] of n.children.entries()){
      const size=w*count(c)/count(n)
      const target=visit(c,depth+1,start,size,id+'-'+i)
      lines.push({from:p,to:target})
      start+=size
    }
    return p
  }
  visit(state.value.tree,0,0,960,'root')
  return {nodes,lines}
})
function x(lon){return 66+(lon-bounds.value[0])/(bounds.value[2]-bounds.value[0])*828}
function y(lat){return 356-(lat-bounds.value[1])/(bounds.value[3]-bounds.value[1])*316}
</script>

<template>
  <section class="kernel">
    <div class="desk-head"><div><h1>内核实验室</h1><span>索引构建回放</span></div>
      <button class="button button-light" :disabled="!loaded" @click="refresh"><Icon name="refresh" :size="15"/>重新取样</button>
    </div>
    <div class="kernel-body">
      <div class="lab-stage surface-card">
        <div class="lab-tabs"><button v-for="(conf,k) in types" :key="k" :aria-pressed="type===k" @click="type=k">{{ conf[0] }}</button></div>
        <div v-if="error" class="list-hint">{{ error }}</div>
        <div v-else-if="!state" class="list-hint">{{ loaded?'服务企业表为空。添加带坐标的企业后再取样。':'正在构建样本索引…' }}</div>
        <template v-else>
          <div class="lab-note"><strong>{{ config[1] }}</strong><span>{{ config[3] }} {{ state[config[2]] }} 次</span></div>
          <div class="paper-grid index-stage">
            <svg v-if="type==='tree'" viewBox="0 0 960 396" aria-label="B+ 树节点" class="tree-diagram">
              <path v-for="l in tree.lines" :key="l.to.id" :d="'M'+l.from.x+' '+(l.from.y+22)+' V'+(l.from.y+62)+' H'+l.to.x+' V'+(l.to.y-22)" fill="none" stroke="#8daf9f" stroke-width="2"/>
              <g v-for="node in tree.nodes" :key="node.id" class="tree-box" :style="{transform:'translate('+node.x+'px,'+node.y+'px)'}">
                <rect :x="-node.keys.length*19" y="-23" :width="node.keys.length*38" height="46" rx="9" :fill="node.leaf?'#fff':'#194d40'" stroke="#759e8b" stroke-width="1.5"/>
                <g v-for="(key,i) in node.keys" :key="key" :transform="'translate('+((i-(node.keys.length-1)/2)*38)+',0)'">
                  <rect v-if="key===state.id" x="-17" y="-20" height="40" width="34" rx="7" fill="#d6f87a"/>
                  <text y="7" text-anchor="middle" font-size="20" font-weight="600" :fill="node.leaf||key===state.id?'#183f32':'white'">{{ key }}</text>
                </g>
              </g>
            </svg>
            <div v-else-if="type==='buckets'" class="buckets">
              <div v-for="(bucket,i) in state.buckets" :key="i" :class="{landing:state.bucket===i}"><small>#{{ i }}</small>
                <span v-for="id in bucket" :key="id" :class="{inserted:id===state.id}">{{ id }}</span>
              </div>
            </div>
            <svg v-else viewBox="0 0 960 396" :aria-label="config[0]+'空间划分'">
              <rect v-for="(b,i) in state[type]" :key="type+i" :x="x(b[0])" :y="y(b[3])" :width="x(b[2])-x(b[0])" :height="y(b[1])-y(b[3])" :stroke="colors[b[4]%5]" :stroke-dasharray="b[5]?'7 4':''" :fill="colors[b[4]%5]" :fill-opacity="b[5]?.02:.095" stroke-width="2"/>
              <g v-for="pt in steps.slice(0,frame+1)" :key="pt.id" :transform="'translate('+x(pt.point[0])+','+y(pt.point[1])+')'">
                <circle v-if="pt.id===state.id" r="19" fill="#e5ff7d" class="impact"/>
                <circle r="7" :fill="pt.id===state.id?'#cf552c':'#164c40'" stroke="white" stroke-width="2"/>
                <text x="9" y="-6" font-size="16" font-weight="600">{{ pt.id }}</text>
              </g>
            </svg>
          </div>
          <div class="transport">
            <button @click="seek(0)" aria-label="回到开头">↺</button><button :disabled="!frame" @click="seek(frame-1)" aria-label="上一步">◀</button>
            <button class="button button-dark" @click="play">{{ playing?'暂停':frame===steps.length-1?'重播':'播放' }}</button>
            <button :disabled="frame===steps.length-1" @click="seek(frame+1)" aria-label="下一步">▶</button>
            <input type="range" min="0" :max="steps.length-1" :value="frame" aria-label="回放进度" @input="seek(Number($event.target.value))"/>
            <code>{{ frame+1 }} / {{ steps.length }}</code>
            <select v-model="speed" aria-label="回放速度"><option v-for="v in [.5,1,2,4]" :key="v" :value="v">{{ v }}×</option></select>
          </div>
        </template>
      </div>
      <aside class="lab-aside">
        <article class="surface-card" v-if="state">
          <h3>第 {{ frame+1 }} 步</h3><div class="step-detail" :key="frame+type">
            <strong>插入键 {{ state.id }}</strong><p>{{ state.name }}</p>
            <b>{{ change ? config[3]+' +'+change : '写入完成' }}</b>
            <p v-if="type==='buckets'">分配到第 {{ state.bucket }} 号桶，共 {{ state.buckets.length }} 个桶。</p>
            <p v-else-if="type==='tree'">深色节点是分隔键，白色叶节点保存键与记录位置。亮色标记本次插入的键。</p>
            <p v-else>{{ type==='quad'?'每次分裂把当前范围等分为四个象限。':'实线是叶节点的最小包围矩形，虚线是上层范围。累计重插 '+state.reinserts+' 个条目。' }}</p>
          </div>
        </article>
        <article class="surface-card" v-if="stats">
          <h3>当前库 · 缓冲池</h3>
          <div class="hit-rate">{{ stats.buffer_pool.hit_rate_pct }}<small>% 命中</small></div>
          <progress max="100" :value="stats.buffer_pool.hit_rate_pct"/>
          <p>{{ stats.buffer_pool.policy }} · {{ stats.buffer_pool.cached_pages }} / {{ stats.buffer_pool.capacity }} 页</p>
          <p>磁盘读取 {{ stats.buffer_pool.disk_reads }} 次</p>
        </article>
      </aside>
    </div>
    <p class="desk-note">从服务企业表按编号取前 {{ steps.length }} 条，使用独立的小容量索引逐步构建。回放不写入数据库，缓冲池数据为取样时的快照。</p>
  </section>
</template>
