<script setup>
import { computed, ref, watch } from 'vue'
import { label } from '../catalog'
import { api, formatValue } from '../api'

const props = defineProps({ tableName: String, catalog: Object })
const emit = defineEmits(['open-sql', 'refresh-catalog'])
const schema = ref(null)
const rows = ref([])
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const query = ref('')
const page = ref(1)
const pageSize = 25
const modal = ref(false)
const editing = ref(false)
const form = ref({})
const foreignOptions = ref({})

const isView = computed(() => schema.value?.kind === 'VIEW')
const columns = computed(() => schema.value?.columns || [])
const filteredRows = computed(() => {
  const term = query.value.trim().toLowerCase()
  if (!term) return rows.value
  return rows.value.filter(row => Object.values(row).some(value => formatValue(value).toLowerCase().includes(term)))
})
const maxPage = computed(() => Math.max(1, Math.ceil(filteredRows.value.length / pageSize)))
const visibleRows = computed(() => filteredRows.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const shownColumns = computed(() => columns.value.length ? columns.value : Object.keys(rows.value[0] || {}).map(name => ({ name, data_type: 'VARCHAR2', nullable: true })))

async function load() {
  if (!props.tableName) { schema.value = null; rows.value = []; return }
  loading.value = true
  error.value = ''
  query.value = ''
  page.value = 1
  try {
    const [nextSchema, nextRows] = await Promise.all([
      api(`/api/tables/${encodeURIComponent(props.tableName)}/schema`),
      api(`/api/tables/${encodeURIComponent(props.tableName)}`),
    ])
    schema.value = nextSchema
    rows.value = nextRows.rows || []
  } catch (reason) {
    error.value = reason.message
  } finally {
    loading.value = false
  }
}
watch(() => props.tableName, load, { immediate: true })

function fieldValue(column, row = {}) {
  const value = row[column.name]
  if (value === null || value === undefined) return ''
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

async function openCreate() {
  editing.value = false
  form.value = Object.fromEntries(columns.value.map(column => [column.name, fieldValue(column)]))
  try { foreignOptions.value = await api(`/api/tables/${encodeURIComponent(props.tableName)}/foreign-options`) } catch { foreignOptions.value = {} }
  modal.value = true
}

async function openEdit(row) {
  editing.value = true
  form.value = Object.fromEntries(columns.value.map(column => [column.name, fieldValue(column, row)]))
  try { foreignOptions.value = await api(`/api/tables/${encodeURIComponent(props.tableName)}/foreign-options`) } catch { foreignOptions.value = {} }
  modal.value = true
}

function parseField(column, value) {
  if (value === '' || value === null || value === undefined) return null
  if (column.data_type === 'NUMBER') {
    const number = Number(value)
    if (!Number.isFinite(number)) throw new Error(`${column.name} 需要填写有效数字`)
    return number
  }
  if (column.data_type === 'SDO_GEOMETRY') {
    try { return JSON.parse(value) } catch { throw new Error(`${column.name} 需要填写有效 JSON 空间对象`) }
  }
  return value
}

async function save() {
  saving.value = true
  error.value = ''
  try {
    const data = {}
    for (const column of columns.value) {
      if (editing.value && schema.value.primary_key.includes(column.name)) continue
      if (!editing.value && props.tableName.startsWith('XIU_') && schema.value.primary_key.length === 1 && schema.value.primary_key.includes(column.name) && form.value[column.name] === '') continue
      if (editing.value || form.value[column.name] !== '' || (!column.nullable && !column.default_expr)) data[column.name] = parseField(column, form.value[column.name])
    }
    if (editing.value) {
      const current = rows.value.find(row => schema.value.primary_key.every(key => String(row[key]) === String(form.value[key])))
      const pk = Object.fromEntries((schema.value.primary_key || []).map(key => [key, current?.[key]]))
      await api(`/api/tables/${encodeURIComponent(props.tableName)}`, { method: 'PUT', body: JSON.stringify({ pk, updates: data }) })
    } else {
      await api(`/api/tables/${encodeURIComponent(props.tableName)}`, {
        method: 'POST', body: JSON.stringify({ data, auto_seq: props.tableName.startsWith('XIU_') }),
      })
    }
    modal.value = false
    await load()
    emit('refresh-catalog')
  } catch (reason) {
    error.value = reason.message
  } finally {
    saving.value = false
  }
}

async function removeRow(row) {
  if (!window.confirm(`确定删除这条 ${props.tableName} 记录吗？`)) return
  const pk = Object.fromEntries((schema.value.primary_key || []).map(key => [key, row[key]]))
  try {
    await api(`/api/tables/${encodeURIComponent(props.tableName)}`, { method: 'DELETE', body: JSON.stringify({ pk }) })
    await load()
    emit('refresh-catalog')
  } catch (reason) { error.value = reason.message }
}

function display(value) {
  const text = formatValue(value)
  return text.length > 90 ? `${text.slice(0, 87)}…` : text
}
</script>

<template>
  <section class="data-view">
    <div v-if="!tableName" class="surface-card select-object-empty"><div class="empty-mark">▦</div><h2>先选一个数据库对象</h2><p>从左侧列表选择表或视图，查看字段、约束、索引和记录。</p></div>
    <template v-else>
      <div v-if="schema" class="data-toolbar surface-card">
        <div class="table-title-wrap"><span class="table-kind" :class="schema.domain === 'S2' ? 'kind-s2' : 'kind-xiu'">{{ schema.kind === 'VIEW' ? 'VIEW' : schema.domain || 'TABLE' }}</span><div><h2>{{ label(tableName) }}</h2><p>{{ tableName }} · {{ schema.kind === 'VIEW' ? '只读视图' : `${schema.columns.length} 个字段 · ${rows.length.toLocaleString()} 条记录` }}</p></div></div>
        <div class="table-actions"><button class="button button-light" @click="emit('open-sql')">在 SQL 中查询</button><button v-if="!isView" class="button button-dark" @click="openCreate">＋ 新建记录</button><button class="icon-button" title="刷新表数据" @click="load">↻</button></div>
      </div>
      <div v-if="schema && schema.kind === 'TABLE'" class="schema-strip"><div class="schema-fact"><span>主键</span><strong>{{ schema.primary_key?.join(', ') || '未定义' }}</strong></div><div class="schema-fact"><span>外键</span><strong>{{ schema.foreign_keys?.length || 0 }} 个约束</strong></div><div class="schema-fact"><span>索引</span><strong>{{ schema.indexes?.map(index => index.name).join(' · ') || '主键索引' }}</strong></div><div class="schema-fact"><span>物理页</span><strong>{{ schema.physical_stats?.page_count || 0 }} × 4 KB</strong></div></div>
      <div v-if="schema?.kind === 'VIEW'" class="view-definition"><span class="section-kicker">VIEW DEFINITION</span><pre>{{ schema.sql_text }}</pre><span class="readonly-note">此对象只读，可在 SQL 工作区进行查询。</span></div>
      <div v-if="error" class="inline-alert"><span>!</span>{{ error }}<button @click="error = ''">关闭</button></div>
      <section v-if="schema" class="surface-card records-card">
        <div class="records-heading"><div><span class="section-kicker">TABLE DATA</span><h3>记录</h3></div><div class="records-tools"><label class="records-search"><span>⌕</span><input v-model="query" placeholder="在当前表中筛选" aria-label="筛选记录" @input="page = 1" /></label><span class="record-total">{{ filteredRows.length.toLocaleString() }} 条</span></div></div>
        <div v-if="loading" class="table-loading"><span class="spinner"></span>正在读取记录…</div>
        <div v-else-if="!visibleRows.length" class="table-empty"><div class="empty-mark">○</div><strong>{{ query ? '没有符合条件的记录' : isView ? '视图暂无结果' : '这张表目前为空' }}</strong><p>{{ query ? '调整筛选内容试试。' : isView ? '视图只读，关联表中尚无匹配记录。' : '点击“新建记录”填写字段。' }}</p></div>
        <div v-else class="records-scroll"><table class="records-table"><thead><tr><th v-for="column in shownColumns" :key="column.name">{{ column.name }}<small>{{ column.data_type }}</small></th><th v-if="!isView" class="action-col">操作</th></tr></thead><tbody><tr v-for="(row, rowIndex) in visibleRows" :key="rowIndex"><td v-for="column in shownColumns" :key="column.name" :title="formatValue(row[column.name])"><span class="cell-value">{{ display(row[column.name]) }}</span></td><td v-if="!isView" class="row-actions"><button class="mini-action" title="编辑记录" @click="openEdit(row)">编辑</button><button class="mini-action danger-action" title="删除记录" @click="removeRow(row)">删除</button></td></tr></tbody></table></div>
        <div v-if="filteredRows.length > pageSize" class="pagination"><span>第 {{ page }} / {{ maxPage }} 页</span><div><button :disabled="page <= 1" @click="page--">上一页</button><button :disabled="page >= maxPage" @click="page++">下一页</button></div></div>
      </section>
    </template>

    <div v-if="modal" class="modal-backdrop" @click.self="modal = false"><section class="edit-modal"><header><div><span class="section-kicker">{{ editing ? 'EDIT RECORD' : 'NEW RECORD' }}</span><h2>{{ editing ? '编辑记录' : '新建记录' }}</h2></div><button class="icon-button" @click="modal = false">×</button></header><p class="modal-table-name">{{ tableName }}</p><div class="edit-fields"><label v-for="column in columns" :key="column.name" class="edit-field"><span>{{ column.name }}<small>{{ column.data_type }}{{ column.nullable ? ' · 可空' : ' · 必填' }}</small></span><select v-if="foreignOptions[column.name]" :disabled="editing && schema.primary_key.includes(column.name)" v-model="form[column.name]"><option value="">请选择 {{ foreignOptions[column.name].ref_table }} 记录</option><option v-for="option in foreignOptions[column.name].options" :key="option.value" :value="String(option.value)">{{ option.label }}</option></select><textarea v-else-if="column.data_type === 'SDO_GEOMETRY'" v-model="form[column.name]" rows="3" :disabled="editing && schema.primary_key.includes(column.name)" placeholder='{"SDO_GTYPE":2001,"SDO_POINT":[114.4,30.5]}'></textarea><input v-else v-model="form[column.name]" :type="column.data_type === 'NUMBER' ? 'number' : 'text'" :step="column.scale ? 'any' : '1'" :disabled="editing && schema.primary_key.includes(column.name)" :placeholder="column.default_expr ? `默认：${column.default_expr}` : column.nullable ? '选填' : '必填'" /></label></div><div v-if="error" class="modal-error">{{ error }}</div><footer><button class="button button-light" @click="modal = false">取消</button><button class="button button-dark" :disabled="saving" @click="save">{{ saving ? '正在保存…' : editing ? '保存修改' : '创建记录' }}</button></footer></section></div>
  </section>
</template>
