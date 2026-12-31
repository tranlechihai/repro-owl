import { useState } from 'react'
import { api, seconds } from './api.js'
import { Act, Problem } from './parts.jsx'

const STATE = {
  ready: ['good', 'Đã nối'],
  checking: ['warn', 'Đang thử kết nối'],
  failed: ['bad', 'Chưa dùng được'],
  missing: ['', 'Chưa nối'],
}

export default function Brain({ ai, reload }) {
  const [form, setForm] = useState({}),
    [outside, setOutside] = useState(false)
  if (!ai) return null
  const v = { url: ai.url || '', model: ai.model || '', slots: ai.slots || 2, ...form },
    field = (k) => ({ value: v[k] ?? '', onChange: (e) => setForm({ ...form, [k]: e.target.value }) })
  const [tone, word] = STATE[ai.state] || STATE.missing,
    slowest = Math.max(1, ...(ai.tasks || []).map((t) => t.ms || 0))
  const connect = async () => {
    const s = await api('/api/ai/connect', {
      url: v.url,
      key: form.key ?? null,
      model: v.model,
      slots: +v.slots,
      outside: outside || !!ai.outside,
    })
    setForm({})
    reload()
    if (s.error) throw new Error(s.error)
  }
  return (
    <>
      <p className="where">
        <i className={`dot ${tone}`} />
        {word}
        {ai.state === 'ready' &&
          `: ${ai.model}, ${ai.images ? 'xem được ảnh' : 'không xem được ảnh'}, trả lời thử mất ${ai.speed} giây`}
      </p>
      <section>
        <h2>Máy chủ của bạn</h2>
        <p className="hint">
          Nhận mọi máy chủ nói theo kiểu OpenAI: vLLM, LM Studio, Ollama, llama.cpp, SGLang. ReproOwl không tải model
          nào về máy này.
        </p>
        <Problem>{ai.error}</Problem>
        <div className="form">
          <label>
            Địa chỉ
            <input id="ai-url" type="url" placeholder="http://192.168.1.20:8000" {...field('url')} />
          </label>
          <label>
            Khóa
            <input
              id="ai-key"
              type="password"
              autoComplete="off"
              placeholder={ai.has_key ? 'Đã lưu. Bỏ trống để giữ nguyên' : 'Bỏ trống nếu máy chủ không cần'}
              value={form.key ?? ''}
              onChange={(e) => setForm({ ...form, key: e.target.value || undefined })}
            />
          </label>
          <div className="row">
            <label>
              Model
              <input id="ai-model" type="text" list="models" placeholder="Bỏ trống để tự dò" {...field('model')} />
              <datalist id="models">
                {(ai.models || []).map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </label>
            <label>
              Số câu hỏi cùng lúc
              <input id="ai-slots" type="number" min="1" max="16" {...field('slots')} />
            </label>
          </div>
          <label className="tick">
            <input type="checkbox" checked={outside || !!ai.outside} onChange={(e) => setOutside(e.target.checked)} />
            Máy chủ này ở ngoài mạng của tôi, đồng ý gửi ảnh và trạng thái game tới đó
          </label>
          <Act kind="main" run={connect} disabled={!v.url.trim()}>
            Nối và thử
          </Act>
        </div>
        <p className="hint">
          Khóa chỉ nằm trên máy này, trong file chỉ tài khoản của bạn đọc được. Số câu hỏi cùng lúc càng cao thì chạy
          song song càng nhanh, nhưng tùy sức máy chủ.
        </p>
      </section>
      {ai.tasks?.length > 0 && (
        <section>
          <h2>AI đang dùng vào việc gì</h2>
          <div className="scroll">
            <table className="speed">
              <thead>
                <tr>
                  <th>Việc</th>
                  <th>Thường mất</th>
                  <th className="n">Số lần</th>
                  <th className="n">Đúng dạng</th>
                </tr>
              </thead>
              <tbody>
                {ai.tasks.map((t) => (
                  <tr key={t.task}>
                    <td>{t.title}</td>
                    <td>
                      <span className="bar" style={{ '--w': `${((t.ms || 0) / slowest) * 100}%` }} />
                      <span>{seconds(t.ms)}</span>
                    </td>
                    <td className="n">{t.calls}</td>
                    <td className="n">{Math.round((t.ok / t.calls) * 100)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  )
}
