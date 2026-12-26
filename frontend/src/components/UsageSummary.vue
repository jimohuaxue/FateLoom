<template>
  <section class="usage-summary">
    <p v-if="!data.calls">{{ t('usage.noCalls') }}</p>
    <template v-else>
      <div class="usage-grid">
        <span>{{ t('usage.estimate') }}<b>{{ totals || unknown }}</b></span>
        <span>{{ t('usage.input') }} · token<b>{{ amount(data.input) }}</b></span>
        <span>{{ t('usage.output') }} · token<b>{{ amount(data.output) }}</b></span>
      </div>
      <p v-if="data.budget != null">{{ t('usage.budget') }} · {{ data.currency }} {{ data.budget }}</p>
      <p v-if="data.over_budget" class="warning" role="alert">{{ t('usage.over') }}</p>
      <p v-if="data.unknown" class="warning">{{ t('usage.partial', {count:data.unknown}) }}</p>
      <details>
        <summary>{{ t('usage.details') }} · {{ t('usage.calls', {count:data.calls}) }}</summary>
        <div class="ledger">
          <table>
            <thead><tr><th>{{ t('usage.phase') }}</th><th>{{ t('usage.model') }}</th><th>{{ t('usage.input') }} / {{ t('usage.output') }}</th><th>{{ t('usage.cost') }}</th></tr></thead>
            <tbody>
              <tr v-for="row in latest" :key="row.id">
                <td>{{ t(`usage.stage.${row.stage}`) }} <small>{{ t(`usage.operation.${row.operation}`) }} {{ row.retry ? ' · '+t('usage.retry') : '' }}</small></td>
                <td>{{ row.model }}<small>{{ new Date(row.at).toLocaleString(locale) }}</small></td>
                <td>{{ amount(row.input) }} / {{ amount(row.output) }}<small>{{ t(`usage.status.${row.status}`) }}</small></td>
                <td>{{ row.cost == null ? unknown : row.currency+' '+row.cost }}<small :title="t('usage.prices')">{{ row.input_price ?? unknown }} / {{ row.output_price ?? unknown }}</small></td>
              </tr>
            </tbody>
          </table>
        </div>
      </details>
      <p>{{ t('usage.scope') }} {{ t('usage.prices') }} · {{ t('usage.input') }} / {{ t('usage.output') }}</p>
    </template>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
const props = defineProps({data:{type:Object,required:true}})
const {t,locale} = useI18n()
const unknown = computed(() => t('usage.unknown'))
const amount = n => Number.isInteger(n) ? n.toLocaleString(locale.value) : unknown.value
const totals = computed(() => Object.entries(props.data.totals || {}).map(([symbol,n]) => `${symbol} ${n}`).join(' · '))
const latest = computed(() => [...props.data.rows].reverse())
</script>

<style scoped>
.usage-summary {font-size:13px;color:inherit;font-variant-numeric:tabular-nums}
.usage-grid {display:grid;grid-template-columns:repeat(auto-fit,minmax(105px,1fr));gap:12px;margin:14px 0}
.usage-grid span {font-size:12px;line-height:1.7}
.usage-grid b {display:block;font-size:16px;overflow-wrap:anywhere}
p,small {line-height:1.6;opacity:.82;font-size:12px} .warning{color:#974118;background:#fff4e4;padding:7px 10px;border-radius:6px;opacity:1}
summary {cursor:pointer;font-weight:600;margin:12px 0} .ledger{max-height:320px;overflow:auto}
table{border-collapse:collapse;width:100%;min-width:455px;text-align:left;font-size:12px} th,td{border-bottom:1px solid #8883;padding:8px 4px;max-width:185px;overflow-wrap:anywhere}small{display:block;font-size:11px}
</style>
