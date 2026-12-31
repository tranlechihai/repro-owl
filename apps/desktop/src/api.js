import { useCallback, useEffect, useRef, useState } from 'react'

export async function api(path, body) {
  let answer
  try {
    answer = await fetch(
      path,
      body === undefined
        ? undefined
        : { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) },
    )
  } catch {
    throw new Error('Không gọi được dịch vụ. Trong thư mục Repro-Owl, chạy ./owl up')
  }
  if (!answer.ok) {
    const problem = await answer.json().catch(() => ({}))
    throw new Error(typeof problem.detail === 'string' ? problem.detail : `Yêu cầu bị từ chối (${answer.status})`)
  }
  return answer.json()
}

/** Loads a path, and again every `every` ms while the page is visible. Old data stays on screen while new data loads. */
export function useApi(path, every = 0) {
  const [state, set] = useState({ data: null, error: null })
  const latest = useRef(path)
  latest.current = path
  const load = useCallback(async () => {
    if (!path) return
    try {
      const data = await api(path)
      if (latest.current === path) set({ data, error: null })
    } catch (e) {
      if (latest.current === path) set((s) => ({ ...s, error: e.message }))
    }
  }, [path])
  useEffect(() => {
    set({ data: null, error: null })
    load()
    if (!every) return
    const timer = setInterval(() => document.hidden || load(), every)
    return () => clearInterval(timer)
  }, [load, every])
  return { ...state, reload: load }
}

export const LIVE = ['QUEUED', 'STARTING', 'RUNNING', 'RECOVERING']
export const STATUS = {
  QUEUED: 'Đang chờ',
  STARTING: 'Đang mở',
  RUNNING: 'Đang chạy',
  RECOVERING: 'Đang mở lại game',
  COMPLETED: 'Xong',
  PARTIAL: 'Dở dang',
  CANCELLED: 'Đã dừng',
  ERROR: 'Hỏng',
}
export const MODE = {
  regression: 'Hồi quy',
  full: 'Toàn bộ',
  recent: 'Theo file vừa sửa',
  chaos: 'Bấm ngẫu nhiên',
  learn: 'AI làm quen',
  goal: 'AI chơi',
  test: 'AI test',
  recheck: 'Test lại lỗi',
  models: 'Soi model 3D',
  watch: 'Bạn chơi',
}
export const ISSUE = {
  open: 'Đang mở',
  sent: 'Đã giao Claude',
  fixed: 'Chờ test lại',
  not_seen: 'Đã hết',
  closed: 'Không phải lỗi',
}
export const KIND = {
  ui: 'Giao diện',
  perf: 'Hiệu năng',
  model: 'Model 3D',
  logic: 'Logic',
  look: 'Hình ảnh',
  error: 'Console',
}
export const OUTCOME = {
  not_seen: 'không còn thấy lỗi, ca đối chứng vẫn đạt',
  still_there: 'lỗi vẫn còn',
  control_broken: 'ca đối chứng hỏng',
  not_tested: 'chưa kiểm được',
}

const clock = new Intl.DateTimeFormat('vi-VN', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' })
export const when = (iso) => (iso ? clock.format(new Date(iso)) : '')
export const size = (n) =>
  n > 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n > 1e6 ? `${(n / 1e6).toFixed(0)} MB` : `${Math.ceil(n / 1e3)} KB`
export const took = (a, b) => {
  if (!a) return ''
  const s = Math.max(0, Math.round(((b ? new Date(b) : new Date()) - new Date(a)) / 1000))
  return s < 60 ? `${s} giây` : `${Math.floor(s / 60)} phút ${s % 60} giây`
}
export const named = (r) =>
  r.goal?.wish ||
  r.goal?.because ||
  r.goal?.goal ||
  (r.mode === 'recheck'
    ? r.goal?.times
      ? r.goal.title
      : `Test lại: ${r.goal?.title || 'một lỗi'}`
    : MODE[r.mode] && ['test', 'models', 'watch'].includes(r.mode)
      ? MODE[r.mode]
      : '') ||
  (r.mode === 'learn'
    ? 'AI làm quen với game'
    : r.cases.length === 1
      ? caseName(r.cases[0].id)
      : `${r.cases.length} ca, ${MODE[r.mode].toLowerCase()}`)
export const caseName = (id) =>
  ({
    'AI-GOAL': 'AI chơi',
    'AI-LEARN': 'AI làm quen',
    'AI-TEST': 'AI test',
    'AI-RECHECK': 'Test lại',
    'AI-WATCH': 'Bạn chơi',
    'MODEL-SCAN': 'Soi model 3D',
  })[id] || id
export const overall = (r) =>
  ['FAIL', 'BLOCKED', 'REVIEW', 'PASS', 'SKIP'].find((v) => r.cases.some((c) => c.verdict === v))
export const SURE = { low: 'ít chắc', medium: 'có thể', high: 'khá chắc' }
export const seconds = (ms) =>
  ms == null ? '' : `${(ms / 1000).toLocaleString('vi-VN', { maximumFractionDigits: 1 })} giây`
export const show = (v) =>
  typeof v === 'string'
    ? v || '(trống)'
    : v === true
      ? 'có'
      : v === false
        ? 'không'
        : v === null || v === undefined
          ? 'không đọc được'
          : typeof v === 'object'
            ? JSON.stringify(v)
            : String(v)
