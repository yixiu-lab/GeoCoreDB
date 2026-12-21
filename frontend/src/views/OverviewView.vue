<script setup>
import { computed, ref, watch } from 'vue'
import { glyph, label, catalogRelations } from '../catalog'
import Icon from '../components/Icon.vue'

const props = defineProps({ item: Object, objects: Array })
const emit = defineEmits(['select', 'navigate'])
const name = computed(() => props.item.name)
const mode = ref('columns')
const edges = computed(() => catalogRelations(props.objects).filter(fk =>
  (fk.child === name.value || fk.parent === name.value) &&
  props.objects.some(obj => obj.name === fk.child) &&
  props.objects.some(obj => obj.name === fk.parent)
))
const references = computed(() => edges.value.filter(fk => fk.child === name.value))
const dependents = computed(() => edges.value.filter(fk => fk.parent === name.value && fk.child !== name.value))
const height = computed(() => Math.max(340, 108 * Math.max(references.value.length, dependents.value.length) + 80))
const sides = computed(() => [
  { title: '当前表引用', items: references.value, key: 'parent' },
  { title: '引用当前表', items: dependents.value, key: 'child' },
])
const details = computed(() => props.item.columns.map(col => {
  const fk = references.value.find(edge => edge.columns.includes(col.name))
  const type = col.data_type
  const suffix = col.length ? col.length : col.precision ? [col.precision, col.scale].filter(v => v != null).join(',') : ''
  return { ...col, type: suffix ? type + '(' + suffix + ')' : type, fk, primary: props.item.primary_key.includes(col.name) }
}))
watch(name, () => { mode.value = 'columns' })
function path(index, count) {
  const start = height.value / 2 + (index - (count - 1) / 2) * 82
  const end = height.value / 2 + (index - (count - 1) / 2) * 8
  return 'M0 ' + start + ' C52 ' + start + ' 48 ' + end + ' 100 ' + end
}
</script>
<template>
  <section class="structure" :class="{ business: name.startsWith('XIU_') }">
    <header class="focus-title">
      <div>
        <div class="trail">{{ item.columns ? (name.startsWith('XIU_') ? '业务数据库' : '空间数据库') : '只读视图' }} <Icon name="right" :size="13"/> <code>{{ name }}</code></div>
        <h1>{{ label(name) }}<span>{{ item.columns ? item.row_count.toLocaleString() + ' 条记录' : '只读' }}</span></h1>
      </div>
      <div class="focus-actions">
        <button class="button button-light" @click="emit('navigate','sql')"><Icon name="sql" :size="16"/>查询</button>
        <button class="button button-dark" @click="emit('navigate','table')"><Icon name="table" :size="16"/>查看数据</button>
      </div>
    </header>
    <template v-if="item.columns">
      <section class="relation-card">
        <header><h2><Icon name="model"/>表关系</h2><small>{{ item.foreign_keys ? '当前库 · 直接外键' : '建表脚本 · 直接外键' }}</small></header>
        <div class="graph" :key="name" :style="{ '--graph-height': height + 'px' }">
          <div v-for="side in sides" :key="side.key" class="branch" :class="side.key">
            <span class="branch-title">{{ side.title }}</span>
            <div class="node-stack">
              <button v-for="edge in side.items" :key="edge.child + edge.columns" class="neighbor"
                :title="edge.child + '.' + edge.columns.join(', ') + ' → ' + edge.parent + '.' + edge.target.join(', ')"
                @click="emit('select', edge[side.key])">
                <b><Icon :name="glyph(edge[side.key])" :size="16"/>{{ label(edge[side.key]) }}</b>
                <code>{{ edge.columns.join(', ') }}</code>
              </button>
              <span v-if="!side.items.length" class="no-edge">{{ side.key === 'child' ? '暂无表引用' : '未引用其他表' }}</span>
            </div>
            <svg v-if="side.items.length" class="wires" :viewBox="'0 0 100 ' + height" preserveAspectRatio="none" aria-hidden="true">
              <path v-for="(edge,n) in side.items" :key="n" :d="path(n,side.items.length)" vector-effect="non-scaling-stroke" />
            </svg>
          </div>
          <div class="root-node">
            <div class="root-icon"><Icon :name="glyph(name)" :size="22"/></div>
            <strong>{{ label(name) }}</strong>
            <code>{{ item.primary_key.join(' + ') }}</code>
          </div>
        </div>
      </section>
      <section class="field-card">
        <header><button v-for="(title,id) in { columns: '字段', links: '外键关系' }" :key="id" :aria-pressed="mode === id" @click="mode = id">
          {{ title }} <span>{{ id === 'columns' ? details.length : edges.length }}</span>
        </button></header>
        <div class="field-scroll">
          <table v-if="mode === 'columns'">
            <thead><tr><th>字段名</th><th>类型</th><th>约束</th><th>关联表</th></tr></thead>
            <tbody><tr v-for="col in details" :key="col.name">
              <td><code>{{ col.name }}</code></td><td><code>{{ col.type }}</code></td>
              <td><span v-if="col.primary" class="pk"><Icon name="key" :size="13"/>主键</span><span v-else>{{ col.nullable ? '可空' : '非空' }}</span></td>
              <td><button v-if="col.fk" class="relation-link" @click="emit('select', col.fk.parent)"><Icon name="link" :size="14"/>{{ label(col.fk.parent) }}</button><span v-else class="dash">—</span></td>
            </tr></tbody>
          </table>
          <table v-else-if="edges.length">
            <thead><tr><th>引用方</th><th>外键字段</th><th>被引用表</th><th>目标字段</th></tr></thead>
            <tbody><tr v-for="edge in edges" :key="edge.child + edge.columns">
              <td><button class="relation-link" @click="emit('select', edge.child)">{{ label(edge.child) }}</button></td>
              <td><code>{{ edge.columns.join(', ') }}</code></td>
              <td><button class="relation-link" @click="emit('select', edge.parent)">{{ label(edge.parent) }}</button></td>
              <td><code>{{ edge.target.join(', ') }}</code></td>
            </tr></tbody>
          </table>
          <p v-else class="list-hint">未定义相关外键</p>
        </div>
      </section>
    </template>
    <section v-else class="relation-card"><header><h2><Icon name="view"/>视图定义</h2></header><pre class="view-sql">{{ item.sql_text }}</pre></section>
  </section>
</template>
