<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api } from './api'
import { label } from './catalog'
import ObjectPanel from './components/ObjectPanel.vue'
import Icon from './components/Icon.vue'
import OverviewView from './views/OverviewView.vue'
import DataView from './views/DataView.vue'
import SqlView from './views/SqlView.vue'
import ErView from './views/ErView.vue'
import KernelView from './views/KernelView.vue'
import SpatialView from './views/SpatialView.vue'

const page = ref('model')
const catalog = ref(null)
const health = ref(null)
const selected = ref('S2_AI_ORDER')
const loading = ref(true)
const connectionError = ref('')
const drawer = ref('')
const content = ref(null)
const narrow = window.matchMedia('(max-width: 959px)')
const small = ref(narrow.matches)
const panels = computed(() => !small.value && ['model', 'table'].includes(page.value))
const navigation = { model: '表结构', link: '全局 ER', table: '数据浏览', sql: 'SQL 查询', map: '空间分析', stack: '内核实验室' }
const s2 = computed(() => [...(catalog.value?.s2_domain.tables || []), ...(catalog.value?.s2_domain.views || [])])
const xiu = computed(() => catalog.value?.xiu_domain.tables || [])
const objects = computed(() => [...s2.value, ...xiu.value])
const current = computed(() => objects.value.find(item => item.name === selected.value))
const total = computed(() => objects.value.reduce((n, item) => n + (item.row_count || 0), 0))
const resize = () => { small.value = narrow.matches; drawer.value = '' }
const escape = e => { if (e.key === 'Escape') drawer.value = '' }

async function refreshCatalog() {
  loading.value = true
  connectionError.value = ''
  try {
    const [data, state] = await Promise.all([api('/api/catalog'), api('/api/health')])
    catalog.value = data
    health.value = state
    if (!current.value) selected.value = objects.value[0]?.name || ''
  } catch (error) {
    connectionError.value = error.message
  } finally {
    loading.value = false
  }
}

function openObject(name) {
  content.value?.scrollTo(0, 0)
  selected.value = name
  drawer.value = ''
  if (page.value !== 'model') page.value = 'table'
}

onMounted(() => {
  refreshCatalog()
  narrow.addEventListener('change', resize)
  window.addEventListener('keydown', escape)
})
onUnmounted(() => {
  narrow.removeEventListener('change', resize)
  window.removeEventListener('keydown', escape)
})
</script>

<template>
  <div class="studio">
    <header class="mast">
      <div class="brand">
        <svg viewBox="0 0 36 36" width="34" height="34" aria-hidden="true">
          <path d="M1 23 18 14 35 23 18 33Z" fill="#175843"/>
          <path d="M1 17 18 8 35 17 18 27Z" fill="#49ad87" stroke="white" stroke-width="1.6"/>
          <path d="M1 11 18 2 35 11 18 21Z" fill="#bef16b" stroke="white" stroke-width="1.6"/>
          <ellipse cx="18" cy="11" rx="4.6" ry="2.6" fill="#174c3d"/>
        </svg>
        GeoCore<span>DB</span>
      </div>
      <nav aria-label="工作区">
        <button v-for="(title,id) in navigation" :key="id" :aria-current="page === id ? 'page' : undefined" @click="page = id; drawer = ''">
          <Icon :name="id"/>{{ title }}
        </button>
      </nav>
      <div class="status" :class="{ offline: connectionError }">
        <i/>{{ connectionError ? '连接异常' : loading ? '连接中' : health?.demo ? '武汉演示库' : '已连接' }}
        <button :disabled="loading" title="刷新数据库目录" aria-label="刷新数据库目录" @click="refreshCatalog"><Icon name="refresh" :size="16"/></button>
      </div>
    </header>
    <div v-if="!panels && !['link','stack','map'].includes(page)" class="panel-switch">
      <button @click="drawer = 's2'"><Icon name="map" :size="16"/>空间数据库</button>
      <span>{{ label(selected) }}</span>
      <button @click="drawer = 'xiu'">业务数据库<Icon name="box" :size="16"/></button>
    </div>
    <div class="workspace" :class="{ wide: !panels }">
      <button v-if="drawer" class="shade" aria-label="关闭目录" @click="drawer = ''"/>
      <ObjectPanel v-for="id in ['s2','xiu']" v-show="panels || drawer === id" :key="id" :domain="id"
        :objects="id === 's2' ? s2 : xiu" :loading="loading" :selected="selected" @close="drawer = ''" @select="openObject" />
      <main :class="'page-' + page" ref="content" :key="page" :inert="!!drawer">
        <div v-if="connectionError" role="alert" class="connection-alert">无法连接数据库 · {{ connectionError }} <button @click="refreshCatalog">重试</button></div>
        <OverviewView v-if="page === 'model' && current" :item="current" :objects="objects" @select="openObject" @navigate="page = $event"/>
        <ErView v-else-if="page === 'link' && catalog" :tables="objects.filter(o => o.columns)" @inspect="page = 'model'; openObject($event)"/>
        <KernelView v-else-if="page === 'stack'" :health="health" @open-sql="page = 'sql'"/>
        <DataView v-else-if="page === 'table' && current" :key="selected" :table-name="selected" :catalog="catalog" @open-sql="page = 'sql'" @refresh-catalog="refreshCatalog"/>
        <SqlView v-else-if="page === 'sql'" :table-name="selected" :catalog="catalog" @refresh-catalog="refreshCatalog"/>
        <SpatialView v-else-if="page === 'map'" @open-table="openObject" @refresh-catalog="refreshCatalog"/>
        <p v-else-if="!connectionError" class="list-hint">{{ loading ? '读取数据库结构…' : '当前没有表或视图' }}</p>
      </main>
    </div>
    <footer class="studio-foot" v-if="health">
      <span><Icon name="stack" :size="14"/>{{ health.demo ? '武汉 · 模拟数据' : '本地实例' }}</span>
      <span>{{ health.tables }} 张表</span><span>{{ health.views.length }} 个视图</span>
      <span>{{ health.sequences.length }} 个序列</span><span>{{ total.toLocaleString() }} 条记录</span>
      <span v-if="health.buffer_pool?.policy">{{ health.buffer_pool.policy }} 缓冲池</span>
    </footer>
  </div>
</template>
