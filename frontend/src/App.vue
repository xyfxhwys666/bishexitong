<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'

const files = ref([])
const auth = ref(null)
const loginForm = ref({ username: 'student', password: 'student123' })
const loginLoading = ref(false)
const loginError = ref('')
const strategy = ref('auto')
const privacyLevel = ref('standard')
const priority = ref('normal')
const loading = ref(false)
const error = ref('')
const result = ref(null)
const history = ref([])
const historyLoading = ref(false)
const auditLogs = ref([])
const auditLoading = ref(false)
const comparisonResults = ref([])
const batchResults = ref([])
const previews = ref([])
const originalImage = ref('')
const detailMode = ref(false)
const lightbox = ref(null)
const zoom = ref(1)
const processingSeconds = ref(0)
let activityTimer = null
function enlarge(event) {
  const target = event.target
  if (target.tagName === 'IMG' && target.closest('.image-frame, .comparison-image, .upload-previews')) {
    lightbox.value = { src: target.src, title: target.alt || '图片预览' }
    zoom.value = 1
  }
}
function closePreview(event) {
  if (!event || event.key === 'Escape') lightbox.value = null
}
const completedOriginals = new Map()

function releasePreviews() {
  previews.value.forEach(item => URL.revokeObjectURL(item.url))
  previews.value = []
}

function closeDetail() {
  detailMode.value = false
  window.location.hash = ''
}

async function routeTask() {
  const match = window.location.hash.match(/^#task\/(\d+)$/)
  if (match && auth.value) await openHistory({ id: Number(match[1]) }, false)
  else detailMode.value = false
}
const batchProgress = computed(() => {
  const done = batchResults.value.filter(task => ['COMPLETED', 'FAILED'].includes(task.status)).length
  return { done, total: batchResults.value.length }
})
const statistics = ref({
  total: 0,
  completed: 0,
  processing: 0,
  failed: 0,
  agentTasks: 0,
  averageSsim: 0,
  averagePsnr: 0,
  strategyCounts: {},
})
const pollingIds = ref([])
const pollingMode = ref('single')
let pollingTimer = null

const strategyLabels = {
  auto: 'Agent 自动选择',
  blur: '高斯模糊',
  mosaic: '像素马赛克',
  cover: '纯色遮挡',
}

const privacyLabels = {
  light: '轻度',
  standard: '标准',
  strict: '严格',
}

const priorityLabels = {
  low: '低',
  normal: '普通',
  high: '高',
}

const statusLabels = {
  QUEUED: '排队中',
  PROCESSING: '处理中',
  COMPLETED: '已完成',
  FAILED: '处理失败',
}

const roleLabels = {
  ADMIN: '管理员',
  USER: '普通用户',
}

const auditActionLabels = {
  LOGIN: '登录系统',
  LOGOUT: '退出系统',
  CREATE_TASK: '提交任务',
  CREATE_BATCH: '提交批量任务',
  RETRY_TASK: '重试任务',
}

const resultImage = computed(() => {
  if (!result.value?.imageBase64) return ''
  return `data:image/jpeg;base64,${result.value.imageBase64}`
})

const agentTrace = computed(() => {
  const raw = result.value?.agentTrace
  if (!raw) return []
  if (Array.isArray(raw)) return raw
  try {
    return JSON.parse(raw)
  } catch {
    return []
  }
})

const progressEvents = computed(() => {
  const raw = result.value?.progressEvents
  if (!raw) return []
  try { return Array.isArray(raw) ? raw : JSON.parse(raw) } catch { return [] }
})

const agentRuntime = computed(() => {
  const runtime = agentTrace.value.find(step => step.action === 'agent_runtime')?.observation
  if (!runtime) return null
  if (runtime.fallback) return { label: '模型调用失败 · 已用规则兜底', detail: `失败类型：${runtime.errorType || '未知'}。当前结果由本地规则生成。` }
  if (runtime.mode === 'langchain') return { label: '大模型工具调用完成', detail: '模型读取场景统计、调用候选评价工具后作出选择，原始图片留在本地。' }
  return { label: '本地规则处理', detail: '按隐私等级和图像统计选择策略，本次未使用大模型决策。' }
})

const strategyUsage = computed(() => Object.entries(statistics.value.strategyCounts || {}).map(([key, value]) => ({
  key,
  label: labelForStrategy(key),
  value,
})))

const strategyTotal = computed(() => strategyUsage.value.reduce((total, item) => total + item.value, 0))

const completedComparisons = computed(() => comparisonResults.value.filter((task) => task.status === 'COMPLETED' && task.metrics))

const comparisonSummary = computed(() => {
  const tasks = completedComparisons.value
  if (!tasks.length) return null
  const highestFidelity = tasks.reduce((best, task) => task.metrics.ssim > best.metrics.ssim ? task : best)
  const strongestVisualChange = tasks.reduce((best, task) => task.metrics.ssim < best.metrics.ssim ? task : best)
  const fastest = tasks.reduce((best, task) => task.metrics.elapsedMs < best.metrics.elapsedMs ? task : best)
  const highestSuppression = tasks.reduce((best, task) => {
    const currentRate = task.privacyEvaluation?.detectionSuppressionRate ?? -1
    const bestRate = best.privacyEvaluation?.detectionSuppressionRate ?? -1
    return currentRate > bestRate ? task : best
  })
  return { highestFidelity, strongestVisualChange, fastest, highestSuppression }
})

function onFileChange(event) {
  stopPolling()
  releasePreviews()
  files.value = Array.from(event.target.files || []).slice(0, 20)
  previews.value = files.value.map(file => ({ name: file.name, url: URL.createObjectURL(file) }))
  originalImage.value = previews.value[0]?.url || ''
  error.value = ''
  result.value = null
  comparisonResults.value = []
  batchResults.value = []
}

function labelForStrategy(value) {
  return strategyLabels[value] || value
}

function labelForPrivacy(value) {
  return privacyLabels[value] || value
}

function labelForPriority(value) {
  return priorityLabels[value] || value
}

function labelForStatus(value) {
  return statusLabels[value] || value
}

function formatDate(value) {
  return value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '-'
}

function formatObservation(value) {
  return typeof value === 'string' ? value : JSON.stringify(value)
}

function strategyPercent(value) {
  return strategyTotal.value ? Math.round((value / strategyTotal.value) * 100) : 0
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (character) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[character]))
}

function roleLabel(value) {
  return roleLabels[value] || value
}

function auditActionLabel(value) {
  return auditActionLabels[value] || value
}

function clearAuth() {
  releasePreviews()
  completedOriginals.clear()
  originalImage.value = ''
  detailMode.value = false
  auth.value = null
  sessionStorage.removeItem('facePrivacySession')
  stopPolling()
  history.value = []
  result.value = null
  comparisonResults.value = []
  batchResults.value = []
  auditLogs.value = []
  files.value = []
}

async function apiFetch(input, options = {}) {
  const headers = new Headers(options.headers || {})
  if (auth.value?.token) {
    headers.set('Authorization', `Bearer ${auth.value.token}`)
  }
  const response = await fetch(input, { ...options, headers })
  if (response.status === 401 && auth.value) {
    clearAuth()
    loginError.value = '登录已过期，请重新登录'
  }
  return response
}

async function readResponse(response) {
  const text = await response.text()
  if (!text) return {}
  try {
    return JSON.parse(text)
  } catch {
    return { message: text || `请求失败（HTTP ${response.status}）` }
  }
}

async function login() {
  loginLoading.value = true
  loginError.value = ''
  try {
    const response = await fetch('/api/v1/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(loginForm.value),
    })
    const payload = await readResponse(response)
    if (!response.ok) throw new Error(payload.message || '登录失败')
    auth.value = { token: payload.token, ...payload.user }
    sessionStorage.setItem('facePrivacySession', JSON.stringify(auth.value))
    await loadHistory()
    await loadAuditLogs()
  } catch (err) {
    loginError.value = err.message || '登录失败，请检查账号和密码'
  } finally {
    loginLoading.value = false
  }
}

async function initializeAuth() {
  const saved = sessionStorage.getItem('facePrivacySession')
  if (!saved) return
  try {
    const session = JSON.parse(saved)
    const response = await fetch('/api/v1/auth/me', {
      headers: { Authorization: `Bearer ${session.token}` },
    })
    if (!response.ok) throw new Error('session expired')
    const user = await readResponse(response)
    auth.value = { token: session.token, ...user }
    await loadHistory()
    await loadAuditLogs()
  } catch {
    sessionStorage.removeItem('facePrivacySession')
  }
}

async function logout() {
  if (auth.value?.token) {
    await fetch('/api/v1/auth/logout', {
      method: 'POST',
      headers: { Authorization: `Bearer ${auth.value.token}` },
    })
  }
  clearAuth()
}

async function loadStatistics() {
  try {
    const response = await apiFetch('/api/v1/tasks/stats')
    if (!response.ok) throw new Error('统计数据加载失败')
    statistics.value = await readResponse(response)
  } catch (err) {
    error.value = err.message || '统计数据加载失败'
  }
}

async function loadHistory() {
  historyLoading.value = true
  try {
    const response = await apiFetch('/api/v1/tasks')
    if (!response.ok) throw new Error('历史任务加载失败')
    history.value = await readResponse(response)
    await loadStatistics()
  } catch (err) {
    error.value = err.message || '历史任务加载失败'
  } finally {
    historyLoading.value = false
  }
}

async function loadAuditLogs() {
  if (auth.value?.role !== 'ADMIN') {
    auditLogs.value = []
    return
  }
  auditLoading.value = true
  try {
    const response = await apiFetch('/api/v1/audit-logs')
    if (!response.ok) throw new Error('操作日志加载失败')
    auditLogs.value = await readResponse(response)
  } catch (err) {
    error.value = err.message || '操作日志加载失败'
  } finally {
    auditLoading.value = false
  }
}

async function openHistory(task, navigate = true) {
  error.value = ''
  comparisonResults.value = []
  try {
    const response = await apiFetch(`/api/v1/tasks/${task.id}`)
    const payload = await readResponse(response)
    if (!response.ok) throw new Error(payload.message || '任务详情加载失败')
    result.value = payload
    const originalResponse = await apiFetch(`/api/v1/tasks/${task.id}/original`)
    const original = originalResponse.ok ? await readResponse(originalResponse) : {}
    originalImage.value = original.imageBase64 ? `data:image/jpeg;base64,${original.imageBase64}` : ''
    detailMode.value = true
    if (navigate) window.location.hash = `task/${task.id}`
    if (!['COMPLETED', 'FAILED'].includes(payload.status)) startPolling([payload.id])
  } catch (err) {
    error.value = err.message || '任务详情加载失败'
  }
}

function stopPolling() {
  if (pollingTimer) {
    window.clearInterval(pollingTimer)
    pollingTimer = null
  }
  pollingIds.value = []
}

async function pollTasks() {
  if (!pollingIds.value.length) return
  try {
    const tasks = await Promise.all(pollingIds.value.map(async (id) => {
      const response = await apiFetch(`/api/v1/tasks/${id}`)
      if (!response.ok) throw new Error('任务状态查询失败')
      return readResponse(response)
    }))
    if (pollingMode.value === 'comparison') {
      comparisonResults.value = tasks
    }
    if (pollingMode.value === 'batch') batchResults.value = tasks
    if (tasks[0]) {
      result.value = tasks[0]
      originalImage.value = completedOriginals.get(tasks[0].id) || originalImage.value
    }
    await loadHistory()
    if (tasks.every((task) => ['COMPLETED', 'FAILED'].includes(task.status))) stopPolling()
  } catch (err) {
    error.value = err.message || '任务状态查询失败'
    stopPolling()
  }
}

function startPolling(ids, mode = 'single') {
  stopPolling()
  pollingIds.value = ids
  pollingMode.value = mode
  processingSeconds.value = 0
  pollTasks()
  pollingTimer = window.setInterval(pollTasks, 900)
}

async function retryTask() {
  if (!result.value?.id) return
  loading.value = true
  error.value = ''
  try {
    const response = await apiFetch(`/api/v1/tasks/${result.value.id}/retry`, { method: 'POST' })
    const payload = await readResponse(response)
    if (!response.ok) throw new Error(payload.message || '重试提交失败')
    result.value = payload
    startPolling([payload.id])
    await loadAuditLogs()
  } catch (err) {
    error.value = err.message || '重试提交失败'
  } finally {
    loading.value = false
  }
}

async function compareStrategies() {
  if (files.value.length !== 1) {
    error.value = '策略对比实验需要只选择一张图片'
    return
  }
  stopPolling()
  loading.value = true
  error.value = ''
  result.value = null
  comparisonResults.value = []
  const strategies = ['blur', 'mosaic', 'cover']
  try {
    const submissions = await Promise.all(strategies.map(async (selectedStrategy) => {
      const form = new FormData()
      form.append('file', files.value[0])
      form.append('strategy', selectedStrategy)
      form.append('privacyLevel', privacyLevel.value)
      form.append('priority', 'high')
      const response = await apiFetch('/api/v1/tasks', { method: 'POST', body: form })
      const payload = await readResponse(response)
      if (!response.ok) throw new Error(payload.message || `${labelForStrategy(selectedStrategy)}提交失败`)
      return payload
    }))
    comparisonResults.value = submissions
    result.value = submissions[0]
    await loadHistory()
    await loadAuditLogs()
    startPolling(submissions.map((task) => task.id), 'comparison')
  } catch (err) {
    error.value = err.message || '对比实验提交失败'
  } finally {
    loading.value = false
  }
}

function downloadComparisonCsv() {
  if (!comparisonResults.value.length) return
  const rows = [
    ['任务编号', '策略', '隐私等级', '人脸数', '全图PSNR(dB)', '全图SSIM', '人脸区PSNR(dB)', '人脸区SSIM', '人脸区占比', '耗时(ms)', '检测抑制率', '状态'],
    ...comparisonResults.value.map((task) => [
      task.id,
      labelForStrategy(task.appliedStrategy || task.strategy),
      labelForPrivacy(task.privacyLevel),
      task.faceCount ?? '',
      task.metrics?.psnr?.toFixed(4) ?? '',
      task.metrics?.ssim?.toFixed(6) ?? '',
      task.metrics?.faceRoiPsnr?.toFixed(4) ?? '',
      task.metrics?.faceRoiSsim?.toFixed(6) ?? '',
      task.metrics?.faceAreaRatio == null ? '' : `${(task.metrics.faceAreaRatio * 100).toFixed(2)}%`,
      task.metrics?.elapsedMs ?? '',
      task.privacyEvaluation ? `${(task.privacyEvaluation.detectionSuppressionRate * 100).toFixed(2)}%` : '',
      labelForStatus(task.status),
    ]),
  ]
  const csv = `\ufeff${rows.map((row) => row.map((cell) => `"${String(cell).replaceAll('"', '""')}"`).join(',')).join('\n')}`
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = 'face-privacy-strategy-comparison.csv'
  link.click()
  URL.revokeObjectURL(url)
}

function downloadResult() {
  if (!result.value?.imageBase64) return
  const bytes = atob(result.value.imageBase64)
  const buffer = new Uint8Array(bytes.length)
  for (let index = 0; index < bytes.length; index += 1) buffer[index] = bytes.charCodeAt(index)
  const url = URL.createObjectURL(new Blob([buffer], { type: 'image/jpeg' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `face-privacy-task-${result.value.id}.jpg`
  link.click()
  URL.revokeObjectURL(url)
}

function downloadOriginal() {
  if (!originalImage.value) return
  const link = document.createElement('a')
  link.href = originalImage.value
  link.download = result.value?.originalFilename || 'original-image'
  link.click()
}

function openReport() {
  if (result.value?.status !== 'COMPLETED' || !resultImage.value) return
  const task = result.value
  const metrics = task.metrics || {}
  const evaluation = task.privacyEvaluation || {}
  const traceRows = agentTrace.value.map((step) => `
    <tr><td>${escapeHtml(step.step)}</td><td>${escapeHtml(step.action)}</td><td>${escapeHtml(step.thought)}</td><td>${escapeHtml(formatObservation(step.observation))}</td></tr>
  `).join('')
  const reportWindow = window.open('', '_blank')
  if (!reportWindow) {
    error.value = '浏览器阻止了报告窗口，请允许当前页面打开新窗口'
    return
  }
  reportWindow.document.write(`<!doctype html>
    <html lang="zh-CN"><head><meta charset="UTF-8"><title>人脸图像隐私脱敏处理报告</title>
    <style>
      *{box-sizing:border-box}body{margin:0;color:#1c2730;background:#f3f5f7;font:14px/1.6 Arial,"Microsoft YaHei",sans-serif}
      .page{max-width:900px;margin:0 auto;padding:38px;background:#fff;min-height:100vh}.head{display:flex;justify-content:space-between;gap:20px;border-bottom:2px solid #206e74;padding-bottom:22px}
      h1{margin:0 0 5px;font-size:26px}.muted{color:#6e7a84;font-size:12px}.tag{color:#206e74;background:#edf8f5;border:1px solid #ccebe3;border-radius:20px;padding:5px 10px;height:max-content;white-space:nowrap}
      h2{font-size:17px;margin:26px 0 10px;color:#206e74}.preview{display:flex;justify-content:center;background:#20272d;border-radius:6px;padding:18px;margin-top:16px}.preview img{max-width:100%;max-height:410px;object-fit:contain}
      table{width:100%;border-collapse:collapse}th,td{text-align:left;border:1px solid #e0e6e9;padding:9px;vertical-align:top}th{width:18%;background:#f6f8f9;color:#56636d;font-weight:600}.trace th{width:auto}.trace td{font-size:12px}.note{padding:12px 14px;background:#f7fbfa;border-left:3px solid #2d7c83;color:#586771;font-size:12px}
      .footer{margin-top:32px;padding-top:14px;border-top:1px solid #e5eaed;color:#89949e;font-size:11px}@media print{body{background:#fff}.page{padding:0;max-width:none}.preview{break-inside:avoid}.trace{font-size:11px}}
    </style></head><body><main class="page">
      <header class="head"><div><div class="muted">FACE PRIVACY WORKBENCH · 处理报告</div><h1>人脸图像隐私脱敏处理报告</h1><div class="muted">生成时间：${escapeHtml(new Date().toLocaleString('zh-CN', { hour12: false }))}</div></div><span class="tag">${escapeHtml(labelForStatus(task.status))}</span></header>
      <h2>一、处理结果</h2><div class="preview"><img src="${resultImage.value}" alt="脱敏结果"></div>
      <table><tbody><tr><th>任务编号</th><td>${escapeHtml(task.id)}</td><th>原文件名</th><td>${escapeHtml(task.originalFilename)}</td></tr>
      <tr><th>实际策略</th><td>${escapeHtml(labelForStrategy(task.appliedStrategy || task.strategy))}</td><th>隐私等级</th><td>${escapeHtml(labelForPrivacy(task.privacyLevel))}</td></tr>
      <tr><th>检测人脸数</th><td>${escapeHtml(task.faceCount)}</td><th>处理耗时</th><td>${escapeHtml(metrics.elapsedMs)} ms</td></tr>
      <tr><th>PSNR</th><td>${escapeHtml(Number(metrics.psnr).toFixed(4))} dB</td><th>SSIM</th><td>${escapeHtml(Number(metrics.ssim).toFixed(6))}</td></tr>
      <tr><th>人脸区域 PSNR</th><td>${metrics.faceRoiPsnr == null ? '—' : `${escapeHtml(Number(metrics.faceRoiPsnr).toFixed(4))} dB`}</td><th>人脸区域 SSIM</th><td>${metrics.faceRoiSsim == null ? '—' : escapeHtml(Number(metrics.faceRoiSsim).toFixed(6))}</td></tr>
      <tr><th>人脸区域占比</th><td>${metrics.faceAreaRatio == null ? '—' : `${(metrics.faceAreaRatio * 100).toFixed(2)}%`}</td><th>处理后检测数</th><td>${escapeHtml(evaluation.detectedFacesAfter ?? '—')}</td></tr>
      <tr><th>检测抑制率</th><td>${evaluation.detectionSuppressionRate == null ? '—' : `${(evaluation.detectionSuppressionRate * 100).toFixed(2)}%`}</td><th>文件留存</th><td>原图与脱敏结果供授权用户复核</td></tr></tbody></table>
      <h2>二、指标口径</h2><p class="note">PSNR 与 SSIM 衡量图像保真度；检测抑制率是辅助指标，不等同于身份识别准确率或隐私安全证明。新任务留存原图与结果，供任务所有者和管理员复核。</p>
      ${traceRows ? `<h2>三、Agent 工具轨迹</h2><table class="trace"><thead><tr><th>步骤</th><th>工具</th><th>决策说明</th><th>观测结果</th></tr></thead><tbody>${traceRows}</tbody></table>` : ''}
      <div class="footer">本报告由人脸图像隐私脱敏与效果评估系统生成，适用于课程设计与实验记录。</div>
    </main></body></html>`)
  reportWindow.document.close()
  reportWindow.onload = () => window.setTimeout(() => reportWindow.print(), 280)
}

async function processImage() {
  if (!files.value.length) {
    error.value = '请先选择一张包含人脸的图片'
    return
  }
  stopPolling()
  loading.value = true
  error.value = ''
  result.value = null
  comparisonResults.value = []
  const form = new FormData()
  const isBatch = files.value.length > 1
  const endpoint = isBatch ? '/api/v1/tasks/batch' : '/api/v1/tasks'
  const field = isBatch ? 'files' : 'file'
  files.value.forEach((selectedFile) => form.append(field, selectedFile))
  form.append('strategy', strategy.value)
  form.append('privacyLevel', privacyLevel.value)
  form.append('priority', priority.value)
  try {
    const response = await apiFetch(endpoint, { method: 'POST', body: form })
    const payload = await readResponse(response)
    if (!response.ok) throw new Error(payload.detail || payload.message || '处理失败')
    const tasks = isBatch ? payload.tasks : [payload]
    tasks.forEach((task, index) => completedOriginals.set(task.id, previews.value[index]?.url || ''))
    result.value = tasks[0]
    await loadHistory()
    await loadAuditLogs()
    batchResults.value = isBatch ? tasks : []
    startPolling(tasks.map((task) => task.id), isBatch ? 'batch' : 'single')
  } catch (err) {
    error.value = err.message || '处理失败，请检查后端和 Python 服务是否启动'
  } finally {
    loading.value = false
  }
}

onMounted(async () => { await initializeAuth(); await routeTask(); window.addEventListener('hashchange', routeTask); window.addEventListener('keydown', closePreview); activityTimer = window.setInterval(() => { if (pollingIds.value.length) processingSeconds.value++ }, 1000) })
onUnmounted(() => { stopPolling(); releasePreviews(); window.clearInterval(activityTimer); window.removeEventListener('hashchange', routeTask); window.removeEventListener('keydown', closePreview) })
</script>

<template>
  <div class="app-root" @click="enlarge">
    <div v-if="lightbox" class="lightbox" role="dialog" aria-modal="true" aria-label="图片放大预览" @click.self="lightbox = null">
      <div class="lightbox-toolbar"><strong>{{ lightbox.title }}</strong><button @click="zoom = Math.max(.5, zoom - .25)">缩小</button><button @click="zoom = Math.min(4, zoom + .25)">放大</button><button @click="zoom = 1">重置</button><button @click="lightbox = null">关闭 Esc</button></div>
      <div class="lightbox-content"><img :src="lightbox.src" :alt="lightbox.title" :style="{ width: `${zoom * 90}%`, maxWidth: 'none' }"></div>
    </div>
    <section v-if="!auth" class="login-screen">
      <div class="login-panel">
        <div class="brand-line">
          <span class="brand-mark">FP</span>
          <p class="eyebrow">FACE PRIVACY WORKBENCH</p>
        </div>
        <h1>进入隐私脱敏工作台</h1>
        <p class="login-subtitle">登录后管理人脸图片处理任务与实验记录。</p>
        <form class="login-form" @submit.prevent="login">
          <label>
            <span>用户名</span>
            <input v-model="loginForm.username" autocomplete="username" placeholder="输入用户名" />
          </label>
          <label>
            <span>密码</span>
            <input v-model="loginForm.password" type="password" autocomplete="current-password" placeholder="输入密码" />
          </label>
          <p v-if="loginError" class="login-error">{{ loginError }}</p>
          <button class="primary-button login-button" type="submit" :disabled="loginLoading">
            {{ loginLoading ? '登录中…' : '进入系统' }}
            <span aria-hidden="true">→</span>
          </button>
        </form>
        <div class="demo-account">
          <span>演示账号</span>
          <code>student / student123</code>
          <code>admin / admin123</code>
        </div>
      </div>
    </section>

  <main v-else class="page-shell">
    <header class="topbar">
      <div>
        <div class="brand-line">
          <span class="brand-mark">FP</span>
          <p class="eyebrow">FACE PRIVACY WORKBENCH</p>
        </div>
        <h1>人脸图像隐私脱敏</h1>
        <p class="subtitle">从人脸检测到策略决策，再到效果评估的智能处理工作台。</p>
      </div>
      <div class="topbar-actions">
        <span class="status-chip"><i></i> 人脸隐私工作台</span>
        <span class="user-chip">{{ auth.username }} · {{ roleLabel(auth.role) }}</span>
        <button class="logout-button" type="button" @click="logout">退出登录</button>
      </div>
    </header>

    <button v-if="detailMode" class="secondary-button" @click="closeDetail">← 返回工作台</button>
    <section v-if="!detailMode" class="overview-grid" aria-label="系统概览">
      <div class="overview-card accent">
        <span class="overview-label">累计任务</span>
        <strong>{{ statistics.total }}</strong>
        <small>已接收的处理任务</small>
      </div>
      <div class="overview-card">
        <span class="overview-label">Agent 调度</span>
        <strong>{{ statistics.agentTasks }}</strong>
        <small>自动决策任务</small>
      </div>
      <div class="overview-card">
        <span class="overview-label">平均 SSIM</span>
        <strong>{{ statistics.averageSsim ? statistics.averageSsim.toFixed(4) : '—' }}</strong>
        <small>图像结构保真度</small>
      </div>
      <div class="overview-card">
        <span class="overview-label">平均 PSNR</span>
        <strong>{{ statistics.averagePsnr ? statistics.averagePsnr.toFixed(2) : '—' }}</strong>
        <small>像素误差指标 dB</small>
      </div>
      <div class="overview-card">
        <span class="overview-label">任务状态</span>
        <strong>{{ statistics.processing }}</strong>
        <small>{{ statistics.failed ? `${statistics.failed} 个待复核失败任务` : '当前无失败任务' }}</small>
      </div>
    </section>

    <section class="workspace">
      <div v-if="!detailMode" class="control-panel">
        <div class="panel-heading">
          <div>
            <div class="section-label">处理配置</div>
            <h2>提交隐私任务</h2>
          </div>
          <span class="panel-index">01</span>
        </div>
        <label class="upload-box" :class="{ selected: files.length }">
          <input type="file" accept="image/png,image/jpeg,image/webp" multiple @change="onFileChange" />
          <span class="upload-icon">↑</span>
          <strong>{{ files.length ? `${files.length} 张图片已选择` : '选择人脸图片' }}</strong>
          <small>{{ files.length ? files.map((selectedFile) => selectedFile.name).join('、') : 'PNG、JPG 或 WebP，最多 20 张' }}</small>
        </label>

        <div v-if="previews.length" class="upload-previews"><figure v-for="item in previews" :key="item.url"><img :src="item.url" :alt="item.name"><figcaption>{{ item.name }}</figcaption></figure></div>

        <div class="field-grid">
          <label>
            <span>脱敏策略</span>
            <select v-model="strategy">
              <option value="auto">Agent 自动选择</option>
              <option value="blur">高斯模糊</option>
              <option value="mosaic">像素马赛克</option>
              <option value="cover">纯色遮挡</option>
            </select>
          </label>
          <label>
            <span>隐私等级</span>
            <select v-model="privacyLevel">
              <option value="light">轻度</option>
              <option value="standard">标准</option>
              <option value="strict">严格</option>
            </select>
          </label>
          <label>
            <span>任务优先级</span>
            <select v-model="priority">
              <option value="low">低</option>
              <option value="normal">普通</option>
              <option value="high">高</option>
            </select>
          </label>
        </div>

        <button class="primary-button" :disabled="loading" @click="processImage">
          {{ loading ? '任务提交中…' : files.length > 1 ? '提交批量任务' : '提交脱敏任务' }}
          <span aria-hidden="true">→</span>
        </button>
        <button v-if="files.length === 1" class="compare-button" type="button" :disabled="loading" @click="compareStrategies">
          <span>对比三种脱敏策略</span>
          <span aria-hidden="true">↗</span>
        </button>
        <p v-if="error" class="error-message">{{ error }}</p>
        <p class="helper">原图和脱敏图将保存在任务记录中，供本人及管理员复核对比。</p>
      </div>

      <div class="result-panel">
        <div class="result-heading">
          <div>
          <div class="section-label">处理结果</div>
            <h2>{{ result ? labelForStatus(result.status) : '等待提交图片' }}</h2>
          </div>
          <div v-if="result" class="result-meta">
            <span class="result-badge">{{ result.status === 'COMPLETED' ? `${result.faceCount} 张人脸` : labelForPriority(result.priority) + '优先级' }}</span>
            <span v-if="result.strategy === 'auto'" class="agent-badge">Agent</span>
          </div>
        </div>

        <div v-if="result?.status === 'COMPLETED'" class="result-content">
          <div class="before-after"><figure><figcaption>原图</figcaption><div class="image-frame"><img v-if="originalImage" :src="originalImage" alt="原图"><p v-else>旧任务未留存原图</p></div></figure><figure><figcaption>处理结果</figcaption><div class="image-frame"><img :src="resultImage" alt="脱敏结果" /></div></figure></div>
          <div class="result-actions">
            <span class="file-name">{{ result.originalFilename }}</span>
            <div class="result-action-buttons">
              <button v-if="originalImage" class="secondary-button" @click="downloadOriginal">下载原图</button>
              <button class="secondary-button" type="button" @click="openReport">打印/保存报告</button>
              <button class="secondary-button" type="button" @click="downloadResult">下载脱敏图</button>
            </div>
          </div>
          <div class="metric-grid">
            <div><span>策略</span><strong>{{ labelForStrategy(result.appliedStrategy || result.strategy) }}</strong></div>
            <div><span>隐私等级</span><strong>{{ labelForPrivacy(result.privacyLevel) }}</strong></div>
            <div><span>PSNR</span><strong>{{ result.metrics.psnr.toFixed(2) }} dB</strong></div>
            <div><span>SSIM</span><strong>{{ result.metrics.ssim.toFixed(4) }}</strong></div>
            <div><span>耗时</span><strong>{{ result.metrics.elapsedMs }} ms</strong></div>
            <div><span>检测抑制率</span><strong>{{ result.privacyEvaluation ? `${(result.privacyEvaluation.detectionSuppressionRate * 100).toFixed(1)}%` : '—' }}</strong></div>
          </div>
          <div v-if="result.metrics.faceRoiPsnr != null" class="roi-metrics">
            <div><span>人脸区域 PSNR</span><strong>{{ result.metrics.faceRoiPsnr.toFixed(2) }} dB</strong></div>
            <div><span>人脸区域 SSIM</span><strong>{{ result.metrics.faceRoiSsim.toFixed(4) }}</strong></div>
            <div><span>保护区域占比</span><strong>{{ (result.metrics.faceAreaRatio * 100).toFixed(2) }}%</strong></div>
          </div>
          <p v-if="result.privacyEvaluation" class="privacy-note">检测器辅助指标：处理前 {{ result.faceCount }} 张，处理后 {{ result.privacyEvaluation.detectedFacesAfter }} 张。该指标用于对比实验，不等同于人脸识别准确率。</p>
          <div v-if="agentTrace.length" class="agent-trace">
            <div v-if="agentRuntime" class="runtime-summary"><strong>{{ agentRuntime.label }}</strong><p>{{ agentRuntime.detail }}</p></div>
            <div class="agent-trace-heading">
              <span class="section-label">Agent 工具轨迹</span>
              <span>{{ agentTrace.length }} 步</span>
            </div>
            <div v-for="step in agentTrace" :key="step.step" class="agent-step">
              <span class="agent-step-number">{{ step.step }}</span>
              <div>
                <strong>{{ step.action }}</strong>
                <p>{{ step.thought }}</p>
                <small>{{ formatObservation(step.observation) }}</small>
              </div>
            </div>
          </div>
        </div>
        <div v-else-if="result" class="progress-state">
          <div class="progress-mark" :class="result.status.toLowerCase()">{{ result.status === 'FAILED' ? '!' : '…' }}</div>
          <strong>{{ labelForStatus(result.status) }}</strong>
          <p>第 {{ result.attempt || 0 }} 次尝试 · {{ labelForPriority(result.priority) }}优先级</p>
          <div v-if="result.strategy === 'auto' && result.status !== 'FAILED'" class="agent-live" aria-live="polite">
            <div class="agent-live-title"><i></i><strong>{{ result.status === 'QUEUED' ? '等待处理资源' : 'Agent 正在处理任务' }}</strong><span>{{ processingSeconds }} 秒</span></div>
            <p>{{ result.status === 'QUEUED' ? '任务已加入队列，等待后台执行。' : '正在进行本地图像分析与受限工具调用，完成后将返回实际执行记录。' }}</p>
            <div class="activity-shimmer"></div>
            <ol v-if="progressEvents.length" class="live-event-list">
              <li v-for="(event, index) in progressEvents" :key="`${event.time}-${index}`"><span>{{ new Date(event.time).toLocaleTimeString('zh-CN', { hour12: false }) }}</span>{{ event.message }}</li>
            </ol>
            <small>步骤来自实际执行事件；模型响应期间显示等待状态，不展示或伪造内部思维。</small>
          </div>
          <p v-if="result.errorMessage" class="progress-error">{{ result.errorMessage }}</p>
          <p v-if="result.status === 'FAILED'">请重新选择图片提交任务。</p>
        </div>
        <div v-else class="empty-state">
          <div class="empty-mark">◎</div>
          <p>处理完成后，结果图和评价指标会显示在这里</p>
        </div>
      </div>
    </section>

    <section v-if="batchResults.length && !detailMode" class="comparison-section">
      <div class="comparison-heading">
        <button class="secondary-button" @click="batchResults = []; stopPolling()">关闭批次面板</button>
        <div><div class="section-label">批量处理</div><h2>批次进度 {{ batchProgress.done }} / {{ batchProgress.total }}</h2>
          <p>每张图片独立处理；完成后点击查看结果或下载，部分失败不会隐藏其他结果。</p></div>
      </div>
      <progress :value="batchProgress.done" :max="batchProgress.total" style="width:100%;margin-top:16px"></progress>
      <div class="comparison-grid">
        <article v-for="task in batchResults" :key="task.id" class="comparison-card">
          <div class="comparison-card-heading"><strong>{{ task.originalFilename }}</strong><span class="mini-status">{{ labelForStatus(task.status) }}</span></div>
          <div v-if="task.imageBase64" class="comparison-image"><img :src="`data:image/jpeg;base64,${task.imageBase64}`" alt="批量脱敏结果" /></div>
          <p>{{ task.faceCount == null ? '等待检测' : `已处理 ${task.faceCount} 张人脸` }}</p>
          <p v-if="task.errorMessage" class="error-message">{{ task.errorMessage }}</p>
          <button class="secondary-button" @click="openHistory(task)">查看此任务</button>
        </article>
      </div>
    </section>

    <section v-if="comparisonResults.length" class="comparison-section">
      <div class="comparison-heading">
        <div>
          <div class="section-label">对比实验</div>
          <h2>同一图片的策略效果对比</h2>
          <p>固定输入图片和隐私等级，比较三种局部脱敏策略的图像质量指标与处理结果。</p>
        </div>
        <button class="secondary-button" type="button" @click="downloadComparisonCsv">导出实验数据</button>
      </div>
      <div class="comparison-grid">
        <article v-for="task in comparisonResults" :key="task.id" class="comparison-card">
          <div class="comparison-card-heading">
            <strong>{{ labelForStrategy(task.appliedStrategy || task.strategy) }}</strong>
            <span :class="['mini-status', task.status.toLowerCase()]">{{ labelForStatus(task.status) }}</span>
          </div>
          <div v-if="task.imageBase64" class="comparison-image">
            <img :src="`data:image/jpeg;base64,${task.imageBase64}`" :alt="`${labelForStrategy(task.strategy)}结果`" />
          </div>
          <div v-else class="comparison-loading">等待处理结果</div>
          <div v-if="task.metrics" class="comparison-metrics">
            <span><small>PSNR</small><strong>{{ task.metrics.psnr.toFixed(2) }}</strong></span>
            <span><small>SSIM</small><strong>{{ task.metrics.ssim.toFixed(4) }}</strong></span>
            <span><small>耗时</small><strong>{{ task.metrics.elapsedMs }} ms</strong></span>
            <span><small>检测抑制</small><strong>{{ task.privacyEvaluation ? `${(task.privacyEvaluation.detectionSuppressionRate * 100).toFixed(1)}%` : '—' }}</strong></span>
          </div>
          <div v-if="task.metrics?.faceRoiPsnr != null" class="comparison-roi">
            人脸区 SSIM <strong>{{ task.metrics.faceRoiSsim.toFixed(4) }}</strong> · 区域占比 <strong>{{ (task.metrics.faceAreaRatio * 100).toFixed(2) }}%</strong>
          </div>
        </article>
      </div>
      <div v-if="comparisonSummary" class="comparison-insight">
        <div>
          <div class="section-label">实验观察</div>
          <h3>同一输入下的可解释结论</h3>
        </div>
        <div class="insight-grid">
          <div><span>保真度最高</span><strong>{{ labelForStrategy(comparisonSummary.highestFidelity.appliedStrategy) }}</strong><small>SSIM {{ comparisonSummary.highestFidelity.metrics.ssim.toFixed(4) }}</small></div>
          <div><span>视觉改动最大</span><strong>{{ labelForStrategy(comparisonSummary.strongestVisualChange.appliedStrategy) }}</strong><small>SSIM {{ comparisonSummary.strongestVisualChange.metrics.ssim.toFixed(4) }}</small></div>
          <div><span>处理最快</span><strong>{{ labelForStrategy(comparisonSummary.fastest.appliedStrategy) }}</strong><small>{{ comparisonSummary.fastest.metrics.elapsedMs }} ms</small></div>
          <div><span>检测抑制最高</span><strong>{{ labelForStrategy(comparisonSummary.highestSuppression.appliedStrategy) }}</strong><small>{{ comparisonSummary.highestSuppression.privacyEvaluation ? `${(comparisonSummary.highestSuppression.privacyEvaluation.detectionSuppressionRate * 100).toFixed(1)}%` : '—' }}（辅助指标）</small></div>
        </div>
      </div>
      <p class="comparison-note">实验结论只描述本次固定输入和固定检测器下的观测结果，不将 PSNR、SSIM 或检测抑制率直接解释为人脸识别安全证明。</p>
    </section>

    <section v-if="!detailMode" class="history-section">
      <div class="history-heading">
        <div>
          <div class="section-label">任务记录</div>
          <h2>最近处理</h2>
        </div>
        <span class="history-count">{{ historyLoading ? '加载中…' : `${history.length} 条记录` }}</span>
      </div>
      <div v-if="history.length" class="history-list">
        <button
          v-for="task in history"
          :key="task.id"
          class="history-row"
          type="button"
          @click="openHistory(task)"
        >
          <span class="history-status" :class="task.status.toLowerCase()"></span>
          <span class="history-main">
            <strong>{{ task.originalFilename }}</strong>
            <small>{{ formatDate(task.createdAt) }} · {{ labelForStrategy(task.appliedStrategy || task.strategy) }}</small>
          </span>
          <span class="history-metric">{{ task.metrics ? `${task.metrics.ssim.toFixed(4)} SSIM` : task.status }}</span>
          <span class="history-arrow" aria-hidden="true">→</span>
        </button>
      </div>
      <div v-if="strategyUsage.length" class="strategy-summary">
        <span class="section-label">已完成策略分布</span>
        <div class="strategy-pills">
          <span v-for="item in strategyUsage" :key="item.key" class="strategy-pill">
            <i :class="`strategy-dot ${item.key}`"></i>{{ item.label }} <strong>{{ item.value }}</strong>
          </span>
        </div>
        <div class="distribution-list">
          <div v-for="item in strategyUsage" :key="`${item.key}-bar`" class="distribution-row">
            <div class="distribution-meta"><span>{{ item.label }}</span><strong>{{ strategyPercent(item.value) }}%</strong></div>
            <div class="distribution-track"><i :class="`strategy-fill ${item.key}`" :style="{ width: `${Math.max(strategyPercent(item.value), 4)}%` }"></i></div>
          </div>
        </div>
      </div>
      <p v-if="!history.length" class="history-empty">完成第一张图片后，任务记录会保存在这里。</p>
    </section>

    <section v-if="auth?.role === 'ADMIN'" class="audit-section">
      <div class="audit-heading">
        <div>
          <div class="section-label">操作审计</div>
          <h2>最近操作记录</h2>
        </div>
        <span class="history-count">{{ auditLoading ? '加载中…' : `${auditLogs.length} 条记录` }}</span>
      </div>
      <div v-if="auditLogs.length" class="audit-list">
        <div v-for="log in auditLogs" :key="log.id" class="audit-row">
          <span class="audit-dot"></span>
          <div class="audit-main">
            <strong>{{ auditActionLabel(log.action) }}</strong>
            <small>{{ log.username }} · {{ formatDate(log.createdAt) }}</small>
          </div>
          <span class="audit-target">{{ log.targetId ? `${log.targetType} #${log.targetId}` : log.targetType || '系统' }}</span>
          <span class="audit-detail">{{ log.detail || '—' }}</span>
        </div>
      </div>
      <p v-else class="history-empty">暂无操作记录。</p>
      <p class="audit-note">审计日志只保存账号、操作类型和任务元数据，不保存原始人脸图片。</p>
    </section>

    <section class="method-section">
      <div class="section-label">处理与指标说明</div>
      <div class="method-grid">
        <div><strong>受限 ReAct 编排</strong><span>工具链和策略范围由系统控制，保证本地复现与失败兜底。</span></div>
        <div><strong>图像保真度评价</strong><span>PSNR、SSIM 反映处理前后视觉变化，不代表隐私安全强度。</span></div>
        <div><strong>辅助隐私指标</strong><span>检测抑制率用于固定检测器下的策略对比，不能替代人脸识别攻击实验。</span></div>
        <div><strong>数据留存边界</strong><span>新任务保存原图及结果，详情仅供任务本人和管理员访问。</span></div>
      </div>
    </section>
  </main>
  </div>
</template>
