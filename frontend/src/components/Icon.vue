<script setup>
defineProps({ name: String, size: { type: Number, default: 18 } })
const paths = {
  model: 'M8 3h8v6H8z M2 16h8v5H2z M14 16h8v5h-8z M12 9v4M6 16v-3h12v3',
  table: 'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2zM3 9h18M3 15h18M10 9v12',
  sql: 'M4 6l6 6-6 6M13 18h7',
  map: 'M3 5l6-2 6 3 6-2v15l-6 2-6-3-6 2zM9 3v15m6-12v15',
  box: 'M3 7l9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10',
  refresh: 'M20 10a8 8 0 1 0-1 7M20 4v6h-6',
  search: 'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5',
  down: 'M6 9l6 6 6-6',
  right: 'M9 6l6 6-6 6',
  view: 'M2 12Q12-3 22 12 12 27 2 12zM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  key: 'M11 13a5 5 0 1 1-1-1L19 3h3v4h-3v3h-3zM6 17h.1',
  link: 'M9 15l6-6M10 7l2-2a5 5 0 0 1 7 7l-2 2M14 17l-2 2a5 5 0 0 1-7-7l2-2',
  close: 'M6 6l12 12M18 6 6 18',
  pin: 'M19 10q0 5-7 12-7-7-7-12a7 7 0 1 1 14 0M14 10a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  file: 'M5 3h14v18l-3-2-4 2-4-2-3 2zM9 8h6M9 12h4',
  person: 'M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21v-2q0-5 8-5t8 5v2',
  building: 'M2 21h20M5 21V4l10-2v19M15 9h5v12M9 7h2M9 11h2M9 15h2',
  stack: 'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  arrow: 'M4 12h16M14 6l6 6-6 6',
}
</script>
<template>
  <svg :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path :d="paths[name] || paths.table" />
  </svg>
</template>
