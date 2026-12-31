import { useState } from 'react'
import { api, useApi } from './api.js'
import Brain from './Brain.jsx'
import { Act, Copy, Problem, Tabs } from './parts.jsx'

export default function Setup({ game, editor, ai, reload, page }) {
  const at = page === 'ai' ? 'ai' : 'unity'
  return (
    <article>
      <header className="top">
        <h1>Cài đặt</h1>
      </header>
      <Tabs
        at={at}
        of={[
          ['unity', 'Unity và Claude Code', '#/setup'],
          ['ai', 'AI', '#/ai'],
        ]}
      />
      {at === 'ai' ? <Brain ai={ai} reload={reload} /> : <Links game={game} editor={editor} ai={ai} reload={reload} />}
    </article>
  )
}

function Links({ game, editor, ai, reload }) {
  const s = useApi('/api/setup', 4000),
    [path, setPath] = useState(null)
  if (!s.data) return <Problem>{s.error}</Problem>
  const seen = s.data.unity_projects,
    chosen = path ?? editor?.path ?? seen.find((p) => p.path === game?.source)?.path ?? seen[0]?.path ?? '',
    state = seen.find((p) => p.path === chosen)
  const put = (what) => async () => {
    await api('/api/setup', { path: chosen.trim(), what })
    s.reload()
    reload()
  }
  return (
    <>
      <section>
        <label>
          Project Unity
          <input
            id="setup-path"
            type="text"
            list="unity"
            value={chosen}
            onChange={(e) => setPath(e.target.value)}
            placeholder="/Users/ten/MyGame"
          />
          <datalist id="unity">
            {seen.map((p) => (
              <option key={p.path} value={p.path} />
            ))}
          </datalist>
        </label>
        <ol className="steps">
          <li className={ai?.state === 'ready' ? 'done' : ''}>
            <div>
              <b>Nối AI của bạn</b>
              <p>Nhập địa chỉ máy chủ, khóa và tên model. ReproOwl hỏi thử vài câu rồi báo dùng được hay không.</p>
            </div>
            <a className="button" href="#/ai">
              Mở trang AI
            </a>
          </li>
          <li className={editor ? 'done' : ''}>
            <div>
              <b>Gắn plugin vào Unity</b>
              <p>
                Thêm một dòng vào Packages/manifest.json. Unity đang mở thì bấm sang cửa sổ Unity là nó tự nạp. Sau đó
                mở menu ReproOwl, chọn Mở cửa sổ test.
              </p>
              <details>
                <summary>Tự làm bằng tay</summary>
                <p>Trong Unity: Window, Package Manager, dấu +, Install package from disk, rồi chọn file:</p>
                <Copy text={s.data.package_json} />
              </details>
              <p className="hint">
                Dòng này trỏ tới thư mục trên máy bạn, nên đừng commit nó nếu đồng đội không có ReproOwl. Plugin không
                đi vào bản build thường.
              </p>
            </div>
            {state?.plugin ? (
              <Act run={put('unplug')}>Gỡ plugin</Act>
            ) : (
              <Act kind="main" run={put('plugin')} disabled={!chosen.trim()}>
                Gắn plugin
              </Act>
            )}
          </li>
          <li className={state?.claude ? 'done' : ''}>
            <div>
              <b>Nối Claude Code</b>
              <p>
                Thêm ReproOwl vào .mcp.json của project. Mở project đó trong VS Code, Claude Code sẽ hỏi có tin máy chủ
                reproowl không, chọn có. Từ đó Claude đọc được lỗi, sửa xong báo lại và ReproOwl tự test lại.
              </p>
              <details>
                <summary>Tự làm bằng tay</summary>
                <p>Chạy trong thư mục project:</p>
                <Copy text={s.data.claude_command} />
              </details>
            </div>
            {state?.claude ? (
              <span className="state">Đã nối</span>
            ) : (
              <Act run={put('claude')} disabled={!chosen.trim()}>
                Nối Claude
              </Act>
            )}
          </li>
        </ol>
      </section>
      <section>
        <h2>Test bản build</h2>
        <p>
          Bản build dùng để đo tốc độ sát máy thật và để chạy nhiều game cùng lúc. Vào{' '}
          <a href="#/knowledge/builds">Game, mục Bản build</a>, bấm Tạo bản build QA. Project gốc không bị sửa.
        </p>
      </section>
    </>
  )
}
