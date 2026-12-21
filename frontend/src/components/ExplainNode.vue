<script setup>
import { computed } from 'vue'

const props = defineProps({
  node: Object,
  depth: { type: Number, default: 0 },
  path: { type: String, default: 'root' },
  stepMap: { type: Object, default: () => ({}) },
  activeStep: { type: Number, default: -1 },
})

const emit = defineEmits(['select-step'])

const stepIndex = computed(() => props.stepMap[props.path] ?? -1)
const stateClass = computed(() => {
  if (props.activeStep < 0 || stepIndex.value < 0) return ''
  if (stepIndex.value === props.activeStep) return 'explain-active'
  if (stepIndex.value < props.activeStep) return 'explain-done'
  return 'explain-pending'
})
</script>

<template>
  <div class="explain-branch" :style="{ '--depth': depth }">
    <article
      class="explain-node-card"
      :class="[
        {
          'explain-scan': node?.operator?.includes('Scan') || node?.operator?.includes('Lookup'),
          'explain-space': node?.operator?.includes('RTree'),
          'explain-clickable': stepIndex >= 0,
        },
        stateClass,
      ]"
      :tabindex="stepIndex >= 0 ? 0 : undefined"
      @click="stepIndex >= 0 && emit('select-step', stepIndex)"
      @keydown.enter="stepIndex >= 0 && emit('select-step', stepIndex)"
    >
      <div class="explain-node-top">
        <strong>
          <span v-if="stepIndex >= 0" class="explain-step-badge">
            {{ stateClass === 'explain-done' ? '✓' : '' }}#{{ stepIndex + 1 }}
          </span>
          {{ node?.operator || '算子' }}
        </strong>
        <span>成本 {{ node?.cost_estimate ?? '—' }}</span>
      </div>
      <p>{{ node?.details || '' }}</p>
    </article>
    <div v-if="node?.children?.length" class="explain-children">
      <ExplainNode
        v-for="(child, index) in node.children"
        :key="`${child.operator}-${index}`"
        :node="child"
        :depth="depth + 1"
        :path="`${path}-${index}`"
        :step-map="stepMap"
        :active-step="activeStep"
        @select-step="emit('select-step', $event)"
      />
    </div>
  </div>
</template>
