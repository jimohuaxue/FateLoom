import { reactive } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../api/index'

// textarea offsets count UTF-16 units after CRLF normalization. Keep the source
// slice verbatim and send a Unicode code-point offset for the Python check.
function selection(text, input) {
  if (!input || text.replace(/\r\n?/g, '\n') !== input.value) return null
  const { selectionStart: a, selectionEnd: b } = input
  if (!(a < b)) return null
  let start = 0, end = 0
  for (let i = 0; i < b; i++) {
    if (i === a) start = end
    end += text.startsWith('\r\n', end) ? 2 : 1
  }
  const source = text.slice(start, end)
  if (!source.trim() || Array.from(source).length > 3500 || /[\uD800-\uDFFF]/u.test(source)) return null
  const lines = []
  for (const match of source.matchAll(/[^\r\n]+/g)) {
    const original = match[0].trim()
    if (!original) continue
    const from = start + match.index + match[0].indexOf(original)
    lines.push({original, from, to:from + original.length, use:false})
  }
  return lines.length && lines.length <= 12 ? {text, start, source, lines} : null
}

export function useSelectionRewrite({input, text, locked, snapshot, prepare, change, metered}) {
  const {t} = useI18n()
  let ticket = 0, origin = null, last = null
  const tool = reactive({show:false, busy:false, composing:false, lines:[], error:'',
    instruction:'', canUndo:false, open, request, cancel, invalidate, apply, undo})
  function cancel() {
    ticket++
    origin = null
    Object.assign(tool, {show:false, busy:false, lines:[], error:'', instruction:''})
  }
  function invalidate() {
    cancel()
    last = null
    tool.canUndo = false
  }
  function open() {
    if (locked.value || tool.composing || tool.busy) return
    cancel()
    const picked = selection(text.value, input.value)
    if (!picked) { tool.error = t('rewrite.range'); return }
    origin = {...picked, ...snapshot()}
    tool.show = true
  }
  function current() {
    const now = snapshot()
    return origin && origin.cid === now.cid && origin.revision === now.revision && origin.text === text.value
  }
  async function request() {
    if (tool.busy || locked.value || tool.composing || !current() || tool.lines.length) return
    const id = ++ticket
    tool.error = ''
    tool.busy = true
    let sent = false
    try {
      const stamp = await prepare()
      if (id !== ticket) return
      if (!stamp || !current() || locked.value) { tool.error = t('novel.recovery.draftConflict'); return }
      const {cid, revision, pid, source, start, lines} = origin
      sent = true
      const result = await api.post(`/api/novel/chapter/${cid}/rewrite`, {
        project_id:pid, base_updated_at:revision, draft_saved_at:stamp.savedAt,
        start:Array.from(text.value.slice(0, start)).length, selection:source,
        instruction:tool.instruction.trim(),
      })
      if (id !== ticket || !current()) return
      const proposals = result.data?.paragraphs
      if (!Array.isArray(proposals) || proposals.length !== lines.length ||
          proposals.some(p => typeof p !== 'string' || !p.trim() || /[\r\n]/.test(p))) {
        tool.error = t('rewrite.shape')
        return
      }
      tool.lines = lines.map((line,i) => ({...line, candidate:proposals[i]}))
    } catch (err) {
      if (id === ticket) tool.error = err.status === 409 ? t('novel.recovery.draftConflict') : err.data?.error || t('rewrite.failed')
    } finally {
      if (id === ticket) tool.busy = false
      if (sent) metered()
    }
  }
  function apply() {
    if (!current() || locked.value || tool.composing || tool.busy) return
    const before = text.value
    let after = before
    for (const line of [...tool.lines].reverse()) {
      if (line.use) after = after.slice(0,line.from) + line.candidate + after.slice(line.to)
    }
    if (after === before) return
    change(after)
    last = {...snapshot(), before, after}
    tool.canUndo = true
  }
  function undo() {
    if (!last || locked.value || tool.composing || last.after !== text.value ||
        last.cid !== snapshot().cid || last.revision !== snapshot().revision) return
    change(last.before)
  }
  return tool
}
