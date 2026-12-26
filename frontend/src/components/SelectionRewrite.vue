<template>
  <div class="rewrite" aria-live="polite">
    <div class="bar">
      <button v-if="!tool.show" type="button" class="pick" :disabled="locked || tool.composing" @mousedown.prevent @click="tool.open">{{ t('rewrite.open') }}</button>
      <span v-if="!tool.show">{{ t('rewrite.hint') }}</span>
      <button v-if="tool.canUndo" type="button" :disabled="locked" @click="tool.undo">{{ t('rewrite.undo') }}</button>
    </div>
    <section v-if="tool.show">
      <div class="bar">
        <strong>{{ t('rewrite.title') }}</strong>
        <button type="button" @click="tool.cancel">{{ t('common.cancel') }}</button>
      </div>
      <template v-if="!tool.lines.length">
        <input v-model="tool.instruction" :aria-label="t('rewrite.prompt')" :disabled="tool.busy" maxlength="350" :placeholder="t('rewrite.prompt')" />
        <div class="bar"><span>{{ t('rewrite.notice') }}</span>
          <button type="button" class="primary" :disabled="tool.busy || locked || tool.composing" @click="tool.request">{{ t(tool.busy ? 'rewrite.busy' : 'rewrite.send') }}</button>
        </div>
      </template>
      <template v-else>
        <label v-for="(line, i) in tool.lines" :key="line.from" class="pair" :class="{chosen:line.use}">
          <span><small>{{ t('rewrite.old') }} · {{ i+1 }}</small>{{ line.original }}</span>
          <span><small><input v-model="line.use" type="checkbox" :disabled="locked || line.original === line.candidate"> {{ t(line.original === line.candidate ? 'rewrite.identical' : 'rewrite.new') }}</small>{{ line.candidate }}</span>
        </label>
        <div class="bar"><span>{{ t('rewrite.preview') }}</span>
          <button type="button" class="primary" @click="tool.apply" :disabled="locked || !tool.lines.some(line=>line.use)">{{ t('rewrite.apply') }}</button>
        </div>
      </template>
    </section>
    <p v-if="tool.error" role="alert">{{ tool.error }}</p>
  </div>
</template>

<script setup>
import {useI18n} from 'vue-i18n'
defineProps({tool:{type:Object,required:true},locked:Boolean})
const {t} = useI18n()
</script>

<style scoped>
.rewrite{margin:9px 0;font-size:13px;line-height:1.7;color:#364642}.bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.bar span,.bar strong{flex:1;min-width:130px}.bar span,small{font-size:12px;color:#586761}button{border:1px solid #c9d5ce;background:#fff;color:#294e43;border-radius:6px;padding:6px 12px;font:inherit;cursor:pointer}button:disabled{opacity:.5;cursor:default}.primary{background:#22584c;color:white;border-color:transparent}section{border:1px solid #d6e1dc;border-radius:10px;background:#f7f9f7;padding:14px}section>input{display:block;width:100%;box-sizing:border-box;padding:10px 12px;margin:12px 0;border:1px solid #c9d5ce;border-radius:6px;font:inherit}.pair{display:grid;grid-template-columns:1fr 1fr;margin:12px 0;background:#fff;border:1px solid #d6e1dc;border-radius:7px;cursor:pointer;overflow:hidden}.pair span{padding:10px 14px;overflow-wrap:anywhere;white-space:pre-wrap;min-width:0}.pair span+span{border-left:1px solid #d6e1dc}.chosen span+span{background:#e2f3e9}small{display:block;margin-bottom:5px}input[type=checkbox]{accent-color:#22584c}p{color:#9e4516;margin:4px 0}
@media(max-width:630px){.pair{grid-template-columns:1fr}.pair span+span{border-top:1px solid #d6e1dc;border-left:0}}
</style>
