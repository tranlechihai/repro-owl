import { useEffect, useRef, useState } from 'react'
import { api, useApi, when } from './api.js'

const VERDICT = {
  PASS: ['good', 'Đạt', 'M4 8.5 7 11.5 12.5 5'],
  FAIL: ['bad', 'Lỗi', 'M4.5 4.5l7 7M11.5 4.5l-7 7'],
  REVIEW: ['look', 'Cần xem', 'M8 4v5M8 11.6v.4'],
  BLOCKED: ['stuck', 'Bị chặn', 'M4 8h8'],
  SKIP: ['none', 'Không áp dụng', 'M5 4.5 9 8l-4 3.5M11 4.5v7'],
}

export function Verdict({ of, small }) {
  const [tone, word, path] = VERDICT[of] || ['none', 'Chưa chạy', 'M8 5v3l2 1.5']
  return (
    <span className={`verdict ${tone}`} title={word}>
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <circle cx="8" cy="8" r="7.5" />
        <path d={path} />
      </svg>
      {small ? <span className="sr">{word}</span> : word}
    </span>
  )
}

export const Problem = ({ children }) =>
  children ? (
    <p className="problem" role="alert">
      {children}
    </p>
  ) : null
export const Empty = ({ children }) => <p className="empty">{children}</p>

/** Parts of one page. Each has an address of its own, so back and links work. */
export const Tabs = ({ at, of }) => (
  <div className="subtabs" role="navigation">
    {of.filter(Boolean).map(([key, name, href, n]) => (
      <a key={key} href={href} aria-current={at === key ? 'page' : undefined}>
        {name}
        {n > 0 && <small>{n}</small>}
      </a>
    ))}
  </div>
)

/** What is wanted now and then, folded behind one button. */
export function More({ children }) {
  const box = useRef(null)
  useEffect(() => {
    const away = (e) => {
      if ((box.current?.open && !box.current.contains(e.target)) || e.key === 'Escape')
        box.current?.removeAttribute('open')
    }
    addEventListener('pointerdown', away)
    addEventListener('keydown', away)
    return () => {
      removeEventListener('pointerdown', away)
      removeEventListener('keydown', away)
    }
  }, [])
  return (
    <details className="extra" ref={box}>
      <summary>Khác</summary>
      <div>{children}</div>
    </details>
  )
}

/** A button that says what happened: it waits for its work and shows the reason when refused. */
export function Act({ children, run, kind = '', disabled }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])
  const click = async () => {
    setBusy(true)
    setError('')
    try {
      await run()
    } catch (e) {
      if (alive.current) setError(e.message)
    }
    if (alive.current) setBusy(false)
  }
  return (
    <span className="act">
      <button type="button" className={kind} disabled={busy || disabled} onClick={click}>
        {children}
      </button>
      {error && (
        <span className="why" role="alert">
          {error}
        </span>
      )}
    </span>
  )
}

/** A picture with the place marked. `rect` is x, y, width, height as shares of the picture. */
export function Pic({ src, rect, rects, alt }) {
  if (!src) return null
  return (
    <a className="pic" href={src} target="_blank" rel="noreferrer">
      <img src={src} alt={alt || ''} loading="lazy" />
      {(rects || (rect ? [rect] : [])).map(([x, y, w, h], n) => {
        const l = Math.max(0, x),
          t = Math.max(0, y)
        return (
          <i
            key={n}
            style={{
              left: `${l * 100}%`,
              top: `${t * 100}%`,
              width: `${Math.max(0.01, Math.min(1, x + w) - l) * 100}%`,
              height: `${Math.max(0.008, Math.min(1, y + h) - t) * 100}%`,
            }}
          />
        )
      })}
    </a>
  )
}

/** The place of a problem, cut out of its picture. */
export function Crop({ src, rect, none = 'Không có ảnh' }) {
  const near = rect ? Math.min(3, Math.max(1, 0.45 / Math.max(rect[2], rect[3], 0.05))) : 1,
    [x, y] = rect ? [0, 1].map((k) => Math.min(100, Math.max(0, (rect[k] + rect[k + 2] / 2) * 100))) : [50, 40]
  const to = (p) => Math.min(p * (near - 1), Math.max((p - 100) * (near - 1), 50 - p)),
    at = `${x}% ${y}%` // to the middle, as far as the picture reaches
  return (
    <span className="crop">
      {src ? (
        <img
          src={src}
          alt=""
          loading="lazy"
          style={{
            objectPosition: at,
            transformOrigin: at,
            transform: `translate(${to(x)}%, ${to(y)}%) scale(${near})`,
          }}
        />
      ) : (
        none
      )}
    </span>
  )
}

/** One eye for each thing that goes on: open while it looks, shut when it is done. */
export function Eye({ on }) {
  return (
    <svg className={`eye${on ? ' on' : ''}`} viewBox="0 0 34 24" aria-hidden="true">
      {on ? (
        <>
          <circle className="ball" cx="17" cy="12" r="10" />
          <circle className="pupil" cx="17" cy="12" r="4.6" />
        </>
      ) : (
        <path className="lid" d="M7 11c3 5 7 6.500 10 6.500s7-1.500 10-6.500" />
      )}
    </svg>
  )
}

/** The level from above, a square for each metre one can get to. */
export function LevelMap({ level }) {
  const { map, stops = [], me, dots = [] } = level
  if (!map?.length) return null
  const xs = map.map((c) => c[0]),
    zs = map.map((c) => c[1]),
    pad = 1,
    left = Math.min(...xs) - pad,
    top = -Math.max(...zs) - 1 - pad
  const w = Math.max(...xs) - Math.min(...xs) + 1 + 2 * pad,
    h = Math.max(...zs) - Math.min(...zs) + 1 + 2 * pad,
    unit = Math.max(w, h) / 90
  return (
    <figure>
      <svg className="level" viewBox={`${left} ${top} ${w} ${h}`} role="img" aria-label="Khu vực nhìn từ trên xuống">
        {map.map(([x, z, s]) => (
          <rect key={`${x},${z}`} className={`c${s}`} x={x} y={-z - 1} width="1.02" height="1.02" />
        ))}
        {stops.map(([x, z], n) => (
          <circle key={n} className="stop" cx={x} cy={-z} r={unit * 1.1} strokeWidth={unit * 0.5} />
        ))}
        {dots.map((d, n) => (
          <circle key={n} className="hit" cx={d.at[0]} cy={-d.at[1]} r={unit * 2} strokeWidth={unit * 0.6}>
            <title>{d.title}</title>
          </circle>
        ))}
        {me && <circle className="me" cx={me[0]} cy={-me[1]} r={unit * 2.2} strokeWidth={unit * 0.7} />}
      </svg>
      <figcaption className="key">
        <span>
          <i className="c1" />
          đã đi qua
        </span>
        <span>
          <i />
          tới được, chưa đi
        </span>
        {map.some((c) => c[2] === 2) && (
          <span>
            <i className="c2" />
            sau cửa
          </span>
        )}
        {me && (
          <span>
            <i className="me" />
            nhân vật
          </span>
        )}
        {dots.length > 0 && (
          <span>
            <i className="hit" />
            chỗ có vấn đề
          </span>
        )}
      </figcaption>
    </figure>
  )
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    // no clipboard without a click, or in a plain web view
    const t = Object.assign(document.createElement('textarea'), { value: text })
    document.body.append(t)
    t.select()
    document.execCommand('copy')
    t.remove()
  }
}

export function Copy({ text }) {
  const [done, setDone] = useState(false)
  return (
    <div className="copy">
      <pre>{text}</pre>
      <button
        type="button"
        onClick={async () => {
          await copy(text)
          setDone(true)
          setTimeout(() => setDone(false), 1500)
        }}
      >
        {done ? 'Đã chép' : 'Chép'}
      </button>
    </div>
  )
}

/** Turns problems over to Claude Code, in the conversation the person picked. The game's VS Code window comes forward with it. */
export function useSend(project, after) {
  const list = useApi(`/api/sessions?project=${project}`, 15000),
    [pick, setPick] = useState(null),
    [done, setDone] = useState(null)
  const all = list.data || [],
    to = pick !== null && (pick === '' || all.some((s) => s.id === pick)) ? pick : all[0]?.id || ''
  const send = async (ids) => {
    const r = await api('/api/send', { ids, session: to })
    setDone({ ...r, old: !!to })
    after?.()
  }
  const chooser = (
    <label className="into">
      Giao vào
      <select value={to} onChange={(e) => setPick(e.target.value)}>
        {all.map((s) => (
          <option key={s.id} value={s.id}>
            {s.title.slice(0, 48)}, {when(s.at)}
          </option>
        ))}
        <option value="">Phiên Claude mới</option>
      </select>
    </label>
  )
  const note = done && (
    <div className="note">
      <p>
        {!done.opened
          ? 'Không mở được VS Code. Chép nội dung này rồi dán cho Claude.'
          : done.old
            ? 'Đã mở đúng phiên trong VS Code. Nếu ô chat còn trống thì bấm ⌘V, nội dung đã được chép sẵn. Xem lại rồi gửi.'
            : 'Đã mở phiên mới trong VS Code với nội dung dưới đây. Xem lại rồi gửi.'}
      </p>
      <Copy text={done.prompt} />
    </div>
  )
  return [send, note, chooser]
}

const nice = (max) => [10, 20, 40, 60, 100, 200, 400, 1000, 2000, 5000].find((n) => n >= max) || max

/** Frame time through one attempt. Two lines on one axis; the pointer reads both. */
export function FrameChart({ perf, marks = [], onPick }) {
  const box = useRef(null)
  const [width, setWidth] = useState(640)
  const [at, setAt] = useState(null)
  useEffect(() => {
    const watch = new ResizeObserver(([e]) => setWidth(e.contentRect.width))
    watch.observe(box.current)
    return () => watch.disconnect()
  }, [])
  const H = 150,
    L = 34,
    R = 40,
    T = 10,
    B = 22
  const end = Math.max(1, ...perf.map((p) => p.t), ...marks.map((m) => m.t)),
    top = nice(Math.max(20, ...perf.map((p) => p.p95)) * 1.05)
  const x = (t) => L + (t / end) * (width - L - R),
    y = (v) => T + (1 - v / top) * (H - T - B)
  const line = (k) => perf.map((p, i) => `${i ? 'L' : 'M'}${x(p.t).toFixed(1)} ${y(p[k]).toFixed(1)}`).join('')
  const move = (e) => {
    const r = box.current.getBoundingClientRect(),
      t = ((e.clientX - r.left - L) / (width - L - R)) * end
    setAt(perf.reduce((a, b) => (Math.abs(b.t - t) < Math.abs(a.t - t) ? b : a), perf[0]))
  }
  const last = perf.at(-1)
  return (
    <figure className="chart" ref={box}>
      <figcaption>
        Thời gian mỗi frame, ms <span>gồm cả chi phí quan sát</span>
      </figcaption>
      {perf.length < 2 ? (
        <div className="nochart">Lượt này quá ngắn để vẽ.</div>
      ) : (
        <svg
          width={width}
          height={H}
          role="img"
          aria-label={`Frame time: p50 cuối lượt ${last.p50.toFixed(0)} ms, p95 ${last.p95.toFixed(0)} ms`}
          onPointerMove={move}
          onPointerLeave={() => setAt(null)}
        >
          {[0, top / 2, top].map((v) => (
            <g key={v}>
              <line className="grid" x1={L} x2={width - R} y1={y(v)} y2={y(v)} />
              <text x={L - 6} y={y(v) + 4} textAnchor="end">
                {v}
              </text>
            </g>
          ))}
          {[0, end / 2, end].map((t, i) => (
            <text key={i} x={x(t)} y={H - 4} textAnchor={['start', 'middle', 'end'][i]}>
              {t.toFixed(0)} s
            </text>
          ))}
          {marks.map((m, i) => (
            <line
              key={i}
              className={`mark ${m.tone}`}
              x1={x(m.t)}
              x2={x(m.t)}
              y1={T}
              y2={H - B}
              onClick={() => onPick?.(m)}
            />
          ))}
          <path className="s1" d={line('p50')} />
          <path className="s2" d={line('p95')} />
          <text className="name" x={width - R + 5} y={y(last.p50) + (y(last.p50) - y(last.p95) < 13 ? 12 : 4)}>
            p50
          </text>
          <text className="name" x={width - R + 5} y={y(last.p95) + 1}>
            p95
          </text>
          {at && (
            <g>
              <line className="cross" x1={x(at.t)} x2={x(at.t)} y1={T} y2={H - B} />
              <circle className="d1" cx={x(at.t)} cy={y(at.p50)} r="4" />
              <circle className="d2" cx={x(at.t)} cy={y(at.p95)} r="4" />
            </g>
          )}
        </svg>
      )}
      {at && (
        <div className="tip" style={{ left: Math.min(Math.max(x(at.t) - 70, 0), width - 150) }}>
          {at.t.toFixed(1)} s
          <b>
            <i className="k1" />
            p50 {at.p50.toFixed(1)}
          </b>
          <b>
            <i className="k2" />
            p95 {at.p95.toFixed(1)}
          </b>
          <span>
            dài nhất {at.max.toFixed(0)} ms, {Math.round(at.memory_mb)} MB
          </span>
        </div>
      )}
      {perf.length > 1 && (
        <div className="legend">
          <span>
            <i className="k1" />
            p50
          </span>
          <span>
            <i className="k2" />
            p95
          </span>
          {marks.length > 0 && (
            <span>
              <i className="km" />
              chỗ kiểm luật
            </span>
          )}
        </div>
      )}
    </figure>
  )
}
