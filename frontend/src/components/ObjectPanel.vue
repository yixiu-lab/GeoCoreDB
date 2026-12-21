<script setup>
import { computed, ref, watch, nextTick } from 'vue'
import { sections, label, glyph } from '../catalog'
import Icon from './Icon.vue'

const props = defineProps({ domain: String, objects: Array, selected: String, loading: Boolean })
const emit = defineEmits(['select', 'close'])
const query = ref('')
const collapsed = ref([])
const area = ref(null)
const spatial = computed(() => props.domain === 's2')
const groups = computed(() => {
  const available = new Map(props.objects.map(obj => [obj.name, obj]))
  const blocks = sections[props.domain].map(([title, suffixes]) => {
    const entries = suffixes.map(key => {
      const name = props.domain.toUpperCase() + '_' + key
      const obj = available.get(name)
      available.delete(name)
      return obj
    }).filter(Boolean)
    return { title, entries }
  })
  if (available.size) blocks.push({ title: '其他', entries: [...available.values()] })
  const term = query.value.trim().toUpperCase()
  return blocks.map(({title, entries}) => ({title, entries: entries.filter(obj =>
    [title, obj.name, label(obj.name)].some(value => value.toUpperCase().includes(term))
  )})).filter(group => group.entries.length)
})

function toggle(title) {
  collapsed.value = collapsed.value.includes(title)
    ? collapsed.value.filter(item => item !== title) : [...collapsed.value, title]
}
watch(() => props.selected, async name => {
  if (!props.objects.some(item => item.name === name)) return
  const active = groups.value.find(group => group.entries.some(item => item.name === name))
  if (!active) query.value = ''
  collapsed.value = collapsed.value.filter(title => !groups.value.some(group =>
    group.title === title && group.entries.some(item => item.name === name)))
  await nextTick()
  area.value?.querySelector('[aria-current="true"]')?.scrollIntoView({ block: 'nearest' })
})
</script>

<template>
  <aside class="objects" :class="domain" :aria-label="spatial ? '空间数据库' : '业务数据库'">
    <header>
      <Icon :name="spatial ? 'map' : 'box'" :size="20"/>
      <h2>{{ spatial ? '空间数据库' : '业务数据库' }}</h2>
      <span>{{ loading ? '…' : objects.length }}</span>
      <button class="hide-drawer" aria-label="收起目录" @click="emit('close')"><Icon name="close"/></button>
    </header>
    <label class="filter-box"><Icon name="search" :size="16" />
      <input v-model="query" type="search" :aria-label="spatial ? '搜索空间对象' : '搜索业务表'" placeholder="搜索中文名或表名" @keydown.esc.stop="query = ''"/>
    </label>
    <div class="object-list" ref="area">
      <section v-for="{title, entries} in groups" :key="title">
        <button class="category" :aria-expanded="!!query || !collapsed.includes(title)" :disabled="!!query" @click="toggle(title)">
          <Icon name="down" :size="14"/>{{ title }} <span>{{ entries.length }}</span>
        </button>
        <div class="fold" :class="{ folded: !query && collapsed.includes(title) }" :inert="!query && collapsed.includes(title)">
          <div>
            <button v-for="obj in entries" :key="obj.name" class="object" :aria-current="obj.name === selected"
              :title="obj.name + (obj.columns ? ' · ' + obj.row_count + ' 条记录' : ' · 只读视图')" @click="emit('select', obj.name)">
              <Icon :name="glyph(obj.name)" :size="16"/>
              <span>{{ label(obj.name) }}<small>{{ obj.name }}</small></span>
              <Icon v-if="selected === obj.name" name="right" :size="15"/>
            </button>
          </div>
        </div>
      </section>
      <p v-if="!groups.length" class="list-hint">{{ loading ? '读取目录中…' : query ? '未找到匹配的对象' : '暂无对象' }}</p>
    </div>
  </aside>
</template>
