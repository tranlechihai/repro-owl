import { useState } from 'react'
import { MODE, api, useApi } from './api.js'
import { Act, Empty, Problem } from './parts.jsx'

const ABOUT = {
  regression: 'Bộ ca mặc định của hồ sơ.',
  recent: 'Chỉ các ca đụng tới file vừa đổi trong project game, cộng nhóm luôn chạy.',
  full: 'Mọi ca, kể cả khám phá.',
  chaos: 'Bấm mọi thứ bấm được, tìm chỗ game tự thoát, báo lỗi hoặc kẹt.',
}

export default function NewRun({ game: p, reload }) {
  const [build, setBuild] = useState(''),
    [mode, setMode] = useState('regression'),
    [picked, setPicked] = useState(null)
  const [minutes, setMinutes] = useState(20),
    [repeats, setRepeats] = useState(3),
    [ai, setAi] = useState('auto')
  const chosen = p?.builds.some((b) => b.id === build) ? build : p?.builds[0]?.id
  const query =
    p && chosen
      ? `/api/plan?${new URLSearchParams({ project: p.id, build: chosen, mode, suite: picked ? [...picked].join(',') : '' })}`
      : null
  const plan = useApi(picked && !picked.size ? null : query)
  const go = async () => {
    const r = await api('/api/runs', {
      project_id: p.id,
      build_id: chosen,
      mode,
      suite: picked ? [...picked] : null,
      limits: { wall_minutes: minutes, reproduce_attempts: repeats },
      ai_mode: ai,
      request_id: `ui-${crypto.randomUUID()}`,
    })
    reload()
    location.hash = '#/test'
  }
  const toggle = (id) => {
    const next = new Set(picked || plan.data?.cases.map((c) => c.id))
    next.has(id) ? next.delete(id) : next.add(id)
    setPicked(next)
  }
  const inPlan = (id) => plan.data?.cases.find((c) => c.id === id)
  return (
    <article>
      <header className="top">
        <div>
          <h1>Chạy ca có sẵn</h1>
          <p>Các ca đã duyệt, chạy lại đúng như cũ.</p>
        </div>
      </header>
      <div className="form">
        <label>
          Build
          <select value={chosen || ''} onChange={(e) => setBuild(e.target.value)}>
            {p.builds.map((b) => (
              <option key={b.id} value={b.id}>
                {b.id}
                {b.fault ? ' (lỗi cài sẵn)' : ''}
              </option>
            ))}
          </select>
        </label>
        <fieldset className="modes">
          <legend>Chế độ</legend>
          {Object.entries(MODE)
            .filter(([k]) => ABOUT[k])
            .map(([k, name]) => (
              <label key={k} className={mode === k && !picked ? 'on' : ''}>
                <input
                  type="radio"
                  name="mode"
                  checked={mode === k && !picked}
                  onChange={() => {
                    setMode(k)
                    setPicked(null)
                  }}
                />
                <b>{name}</b>
                <small>{ABOUT[k]}</small>
              </label>
            ))}
        </fieldset>
        <fieldset>
          <legend>
            Ca sẽ chạy{' '}
            {picked && (
              <button type="button" className="link" onClick={() => setPicked(null)}>
                Theo chế độ
              </button>
            )}
          </legend>
          <Problem>{plan.error}</Problem>
          {!p.cases.length && (
            <Empty>
              Game này chưa có ca nào. Cho AI <a href="#/knowledge">làm quen</a> để nó đề xuất.
            </Empty>
          )}
          <ul className="pick">
            {p.cases.map((c) => {
              const on = picked ? picked.has(c.id) || !!inPlan(c.id) : !!inPlan(c.id),
                row = inPlan(c.id)
              return (
                <li key={c.id}>
                  <label>
                    <input type="checkbox" checked={on} onChange={() => toggle(c.id)} />
                    <span className="id">{c.id}</span>
                    <span>
                      {c.title}
                      {c.skip && <small>Không áp dụng: {c.skip}</small>}
                      {on && row && !c.skip && (
                        <small>
                          {row.missing.length
                            ? `Build này thiếu khả năng: ${row.missing.join(', ')}. Ca sẽ bị chặn.`
                            : `Chọn vì ${row.why}.`}
                        </small>
                      )}
                    </span>
                  </label>
                </li>
              )
            })}
          </ul>
          {plan.data && !plan.data.known && (
            <p className="hint">Build này chưa chạy lần nào nên chưa biết nó có những khả năng gì.</p>
          )}
        </fieldset>
        <div className="row">
          <label>
            Tối đa, phút
            <input type="number" min="1" max="480" value={minutes} onChange={(e) => setMinutes(+e.target.value)} />
          </label>
          <label>
            Chạy lại khi có lỗi, lượt
            <input type="number" min="0" max="20" value={repeats} onChange={(e) => setRepeats(+e.target.value)} />
          </label>
          <label>
            AI
            <select value={ai} onChange={(e) => setAi(e.target.value)}>
              <option value="auto">Dùng khi cần</option>
              <option value="off">Tắt</option>
            </select>
          </label>
        </div>
        <Act kind="main" run={go} disabled={!chosen || (picked && !picked.size)}>
          Bắt đầu
        </Act>
      </div>
    </article>
  )
}
