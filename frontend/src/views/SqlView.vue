<script setup>
import { computed, onUnmounted, ref, watch } from 'vue'
import { api, formatValue } from '../api'
import { catalogRelations, label } from '../catalog'
import ExplainNode from '../components/ExplainNode.vue'

const props = defineProps({ catalog: Object, tableName: String })
const emit = defineEmits(['refresh-catalog'])
const currentTable = computed(() => props.tableName || props.catalog?.s2_domain?.tables?.[0]?.name || props.catalog?.xiu_domain?.tables?.[0]?.name || 'S2_SERVICE_AREA')
const activeObject = computed(() => [...(props.catalog?.s2_domain?.tables || []), ...(props.catalog?.xiu_domain?.tables || [])].find(item => item.name === currentTable.value))
const schemaColumns = computed(() => activeObject.value?.columns || [])
const connectedTables = computed(() => catalogRelations([...(props.catalog?.s2_domain?.tables || []), ...(props.catalog?.xiu_domain?.tables || [])]).filter(edge => edge.child === activeObject.value?.name || edge.parent === activeObject.value?.name))
const sql = ref(`SELECT *\nFROM ${currentTable.value}\nLIMIT 25;`)
const joinStrategy = ref('AUTO')
const viewMode = ref('RESOLUTION')
const optimizerMode = ref('CBO')
const busy = ref(false)
const error = ref('')
const result = ref(null)
const comparison = ref(null)
const showPlan = ref(false)
const showPresets = ref(false)

// 执行计划逐步回放状态
const planFrame = ref(0)
const planPlaying = ref(false)
const planSpeed = ref(1)
let planTimer = null

// 算子名称到中文语义与阶段说明的映射
function describeOperator(op = '') {
  if (op.includes('FullTableScan')) return ['全表扫描', '顺序读取数据页中的所有活跃槽位并评估下推谓词']
  if (op.includes('RTreeSpatialScan')) return ['R* 树空间扫描', '利用空间最小包围矩形剪枝候选几何对象']
  if (op.includes('BPlusTreeScan')) return ['B+ 树索引扫描', '沿 B+ 树叶节点链表定位满足范围条件的记录']
  if (op.includes('HashIndexLookup')) return ['散列索引查找', '通过散列桶 O(1) 定位等值匹配记录']
  if (op.includes('Dual')) return ['常量求值', '无需读取数据表，直接计算常量表达式']
  if (op.includes('HASHJoin') || op.includes('HashJoin')) return ['散列连接', '构建内表哈希表并流式探测匹配元组']
  if (op.includes('MERGEJoin') || op.includes('SortMergeJoin')) return ['归并连接', '对两侧输入排序后双指针归并匹配']
  if (op.includes('NLJoin') || op.includes('NestedLoopJoin')) return ['嵌套循环连接', '逐条扫描左表并探测右表匹配记录']
  if (op.includes('Filter')) return ['谓词过滤', '对上游输出的元组执行剩余 WHERE 条件过滤']
  if (op.includes('HashAggregate')) return ['散列分组聚合', '按分组键哈希分桶并计算聚合指标']
  if (op.includes('Sort')) return ['排序算子', '按 ORDER BY 键对结果集进行排序']
  if (op.includes('Project')) return ['投影输出', '裁剪并计算最终 SELECT 输出列']
  if (op.includes('VolcanoPipeline')) return ['火山模型流水线', '按迭代拉取模型串联扫描、连接、过滤与 LIMIT']
  return ['执行算子', '处理上游输入元组并向下游传递']
}

// 按后序遍历（自底向上）生成执行步骤序列与路径映射
const planTrace = computed(() => {
  const root = result.value?.explain_plan
  if (!root) return { steps: [], stepMap: {} }
  const steps = []
  const stepMap = {}
  function visit(node, path, depth) {
    const childSteps = []
    for (const [i, child] of (node.children || []).entries()) {
      childSteps.push(visit(child, `${path}-${i}`, depth + 1))
    }
    const index = steps.length
    const [title, summary] = describeOperator(node.operator)
    stepMap[path] = index
    steps.push({
      index,
      path,
      depth,
      operator: node.operator || '算子',
      title,
      summary,
      details: node.details || '',
      cost: node.cost_estimate ?? 0,
      childSteps,
    })
    return index
  }
  visit(root, 'root', 0)
  return { steps, stepMap }
})

const planSteps = computed(() => planTrace.value.steps)
const activePlanStep = computed(() => planSteps.value[planFrame.value] || null)

function pausePlan() {
  planPlaying.value = false
  clearTimeout(planTimer)
}
function playPlan() {
  if (planPlaying.value) return pausePlan()
  if (!planSteps.value.length) return
  if (planFrame.value >= planSteps.value.length - 1) planFrame.value = 0
  planPlaying.value = true
  advancePlan()
}
function advancePlan() {
  clearTimeout(planTimer)
  if (!planPlaying.value) return
  if (planFrame.value >= planSteps.value.length - 1) return pausePlan()
  planTimer = setTimeout(() => {
    planFrame.value++
    advancePlan()
  }, 1100 / planSpeed.value)
}
function seekPlan(i) {
  pausePlan()
  if (!planSteps.value.length) return
  planFrame.value = Math.min(planSteps.value.length - 1, Math.max(0, i))
}
function togglePlan() {
  showPlan.value = !showPlan.value
  if (!showPlan.value) pausePlan()
}

watch(planSpeed, () => { if (planPlaying.value) advancePlan() })
onUnmounted(pausePlan)

const presets = computed(() => [
  { label: '浏览表记录', group: '起步', sql: `SELECT * FROM ${currentTable.value} LIMIT 25;` },
  { label: '空间字段查询', group: '空间', sql: 'SELECT area_id, area_name, area_level\nFROM S2_SERVICE_AREA\nORDER BY area_id;' },
  { label: '三表连接', group: '连接', sql: 'SELECT c.company_name, p.product_name, o.amount\nFROM S2_OPC_COMPANY c\nJOIN S2_AI_PRODUCT p ON p.company_id = c.company_id\nJOIN S2_AI_ORDER o ON o.product_id = p.product_id;' },
  { label: '嵌套查询', group: '查询', sql: 'SELECT c.company_id, c.company_name\nFROM S2_OPC_COMPANY c\nWHERE EXISTS (SELECT 1 FROM S2_AI_PRODUCT p WHERE p.company_id = c.company_id);' },
  { label: 'CASE 与窗口函数', group: '分析', sql: 'SELECT order_id, CASE WHEN amount >= 2000 THEN \'高额\' ELSE \'普通\' END AS amount_class,\n       ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY amount DESC) AS rn\nFROM S2_AI_ORDER;' },
  { label: '只读视图', group: '视图', sql: 'SELECT area_name, COUNT(*) AS order_count, SUM(amount) AS total_amount\nFROM S2_ORDER_DETAIL_V\nGROUP BY area_name;' },
])

function selectPreset(item) { sql.value = item.sql; showPresets.value = false; comparison.value = null; error.value = '' }
function displayType(column) {
  const size = column.length || (column.precision != null ? [column.precision, column.scale].filter(value => value != null).join(',') : '')
  return size ? `${column.data_type}(${size})` : column.data_type
}

async function run() {
  if (busy.value) return
  busy.value = true
  result.value = null
  error.value = ''
  comparison.value = null
  try {
    pausePlan()
    result.value = await api('/api/sql', {
      method: 'POST',
      body: JSON.stringify({ sql: sql.value, join_strategy: joinStrategy.value, view_mode: viewMode.value, optimizer_mode: optimizerMode.value }),
    })
    planFrame.value = 0
    showPlan.value = false
    if (!/^\s*select\b/i.test(sql.value)) emit('refresh-catalog')
  } catch (reason) { error.value = reason.message }
  finally { busy.value = false }
}

async function compare(path) {
  busy.value = true
  error.value = ''
  comparison.value = null
  try {
    const payload = { sql: sql.value, join_strategy: joinStrategy.value, view_mode: viewMode.value, optimizer_mode: optimizerMode.value }
    comparison.value = await api(path, { method: 'POST', body: JSON.stringify(payload) })
  } catch (reason) { error.value = reason.message }
  finally { busy.value = false }
}

function downloadCsv() {
  if (!result.value?.rows?.length) return
  const cols = result.value.columns || Object.keys(result.value.rows[0])
  const cell = value => `"${formatValue(value).replaceAll('"', '""')}"`
  const text = [cols.map(cell).join(','), ...result.value.rows.map(row => cols.map(column => cell(row[column])).join(','))].join('\r\n')
  const url = URL.createObjectURL(new Blob(['\uFEFF', text], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = 'query-result.csv'
  link.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <section class="sql-view">
    <div class="sql-layout">
      <section class="surface-card sql-editor-card">
        <div class="editor-heading"><div><span class="section-kicker">QUERY EDITOR</span><h2>编写查询</h2></div><div class="editor-actions"><button class="button button-light" @click="showPresets = !showPresets">{{ showPresets ? '收起示例' : '查询示例' }} <span>⌄</span></button><button class="button button-dark" :disabled="busy" @click="run"><span>{{ busy ? '执行中…' : '▶ 执行' }}</span><kbd>Ctrl ↵</kbd></button></div></div>
        <div v-if="showPresets" class="preset-grid"><button v-for="preset in presets" :key="preset.label" class="preset-card" @click="selectPreset(preset)"><small>{{ preset.group }}</small><strong>{{ preset.label }}</strong><span>载入示例 ↗</span></button></div>
        <div class="editor-surface"><div class="editor-gutter"><span v-for="line in sql.split('\n').length" :key="line">{{ String(line).padStart(2, '0') }}</span></div><textarea v-model="sql" spellcheck="false" aria-label="SQL 编辑器" @keydown.ctrl.enter.prevent="run" @keydown.meta.enter.prevent="run"></textarea></div>
        <div class="query-options"><label>连接算法<select v-model="joinStrategy"><option value="AUTO">自动选择</option><option value="HASH">Hash Join</option><option value="MERGE">Sort-Merge Join</option><option value="NL">Nested Loop</option></select></label><label>优化器<select v-model="optimizerMode"><option value="CBO">基于成本 (CBO)</option><option value="RBO">基于规则 (RBO)</option></select></label><label>视图处理<select v-model="viewMode"><option value="RESOLUTION">视图消解</option><option value="MATERIALIZATION">临时物化</option></select></label><span class="query-shortcut">Ctrl / ⌘ + Enter 执行</span></div>
        <div v-if="error" class="inline-alert"><span>!</span>{{ error }}</div>
        <section v-if="activeObject?.columns" class="query-reference">
          <header><div><span class="section-kicker">SCHEMA QUICK LOOK</span><h3>当前表结构</h3></div><div class="query-reference-meta"><strong>{{ label(activeObject.name) }}</strong><code>{{ activeObject.name }}</code><span>{{ activeObject.row_count.toLocaleString() }} 行 · {{ schemaColumns.length }} 字段</span></div></header>
          <div class="query-schema-scroll"><table class="records-table"><thead><tr><th>字段名</th><th>数据类型</th><th>约束</th></tr></thead><tbody><tr v-for="column in schemaColumns" :key="column.name"><td><code>{{ column.name }}</code></td><td><code>{{ displayType(column) }}</code></td><td>{{ activeObject.primary_key.includes(column.name) ? '主键' : column.nullable ? '可空' : '非空' }}</td></tr></tbody></table></div>
          <div v-if="connectedTables.length" class="query-relations"><div class="query-relations-title">关联路径 <span>{{ connectedTables.length }} 条外键</span></div><div class="query-relation-list"><div v-for="edge in connectedTables" :key="edge.child + edge.columns.join(',')" class="query-relation"><span class="query-relation-mark">↔</span><div><strong>{{ edge.child === activeObject.name ? edge.columns.join(', ') : edge.target.join(', ') }}</strong><span>{{ edge.child === activeObject.name ? `${label(edge.parent)} · ${edge.target.join(', ')}` : `${label(edge.child)} · ${edge.columns.join(', ')}` }}</span></div><small>{{ edge.child === activeObject.name ? '引用' : '被引用' }}</small></div></div></div>
        </section>
      </section>

      <section class="surface-card result-card">
        <div class="result-heading"><div><span class="section-kicker">RESULTS</span><h3>查询结果</h3></div><div class="result-tools"><button v-if="result?.rows?.length" class="subtle-link" @click="downloadCsv">导出 CSV ↓</button><button class="icon-button" title="清除结果" @click="pausePlan(); result = null; comparison = null">×</button></div></div>
        <div v-if="result" class="query-metrics"><div><span>返回记录</span><strong>{{ result.row_count }}</strong></div><div><span>扫描记录</span><strong>{{ result.rows_scanned }}</strong></div><div><span>执行时间</span><strong>{{ result.elapsed_ms }}<small> ms</small></strong></div><div><span>执行模式</span><strong>{{ result.optimizer_mode }}</strong></div></div>
        <div v-if="comparison" class="comparison-strip"><template v-for="(item, key) in comparison" :key="key"><span><strong>{{ key }}</strong>{{ item.elapsed_ms }} ms · {{ item.row_count }} 行</span></template></div>
        <div v-if="result?.rows?.length" class="query-result-scroll"><table class="records-table result-table"><thead><tr><th v-for="column in result.columns" :key="column">{{ column }}</th></tr></thead><tbody><tr v-for="(row, index) in result.rows" :key="index"><td v-for="column in result.columns" :key="column" :title="formatValue(row[column])">{{ formatValue(row[column]) }}</td></tr></tbody></table></div>
        <div v-else-if="result" class="table-empty compact-empty"><div class="empty-mark">0</div><strong>查询完成，没有返回记录</strong><p>可检查筛选条件，或在数据浏览中查看当前表。</p></div>
        <div v-else-if="!comparison" class="table-empty compact-empty"><div class="empty-mark">⌘</div><strong>执行一条查询开始</strong><p>支持 SELECT、空间函数和分析函数。Ctrl / ⌘ + Enter 快速执行。</p></div>
        <div v-if="result?.explain_plan" class="plan-section">
          <button class="plan-toggle" @click="togglePlan">
            <span class="plan-chevron" :class="{ open: showPlan }">›</span>
            <strong>执行计划</strong>
            <span class="plan-hint">{{ result.cbo_meta?.recommended_join_order?.join(' → ') || `共 ${planSteps.length} 步算子` }}</span>
          </button>
          <div v-if="showPlan" class="plan-player">
            <div v-if="planSteps.length" class="plan-transport">
              <button @click="seekPlan(0)" aria-label="回到第一步" title="回到第一步">↺</button>
              <button :disabled="planFrame <= 0" @click="seekPlan(planFrame - 1)" aria-label="上一步">◀</button>
              <button class="button button-dark" @click="playPlan">{{ planPlaying ? '暂停' : planFrame === planSteps.length - 1 ? '重播' : '逐步播放' }}</button>
              <button :disabled="planFrame >= planSteps.length - 1" @click="seekPlan(planFrame + 1)" aria-label="下一步">▶</button>
              <input type="range" min="0" :max="planSteps.length - 1" :value="planFrame" aria-label="执行计划进度" @input="seekPlan(Number($event.target.value))" />
              <code>{{ planFrame + 1 }} / {{ planSteps.length }}</code>
              <select v-model="planSpeed" aria-label="播放倍速">
                <option v-for="v in [0.5, 1, 2]" :key="v" :value="v">{{ v }}×</option>
              </select>
            </div>
            <div v-if="activePlanStep" class="plan-step-card">
              <div class="plan-step-head">
                <span class="plan-step-tag">第 {{ activePlanStep.index + 1 }} 步 · {{ activePlanStep.title }}</span>
                <span class="plan-step-cost">累计/节点成本 {{ activePlanStep.cost }}</span>
              </div>
              <p class="plan-step-desc">
                {{ activePlanStep.summary }}
                <template v-if="activePlanStep.childSteps.length">
                  （接收自 {{ activePlanStep.childSteps.map(i => '#' + (i + 1)).join('、') }}）
                </template>
              </p>
              <code v-if="activePlanStep.details" class="plan-step-details">{{ activePlanStep.details }}</code>
            </div>
            <div class="plan-tree">
              <ExplainNode
                :node="result.explain_plan"
                :step-map="planTrace.stepMap"
                :active-step="planFrame"
                @select-step="seekPlan"
              />
            </div>
          </div>
        </div>
        <div class="comparison-actions"><button class="text-button" :disabled="busy" @click="compare('/api/sql/compare-optimizers')">比较 CBO / RBO</button><button class="text-button" :disabled="busy" @click="compare('/api/sql/compare-joins')">比较连接算法</button><button class="text-button" :disabled="busy" @click="compare('/api/sql/compare-views')">比较视图执行</button></div>
      </section>
    </div>
  </section>
</template>
