import { useState } from 'react'
import { api, useApi } from './api.js'
import { Act, Problem } from './parts.jsx'

export function BuildGame({ game, onDone }) {
  const b = useApi('/api/building', 1500),
    mine = b.data?.project === game && b.data
  const going = b.data && !b.data.done
  return (
    <div className="building">
      {mine && going ? (
        <p role="status">
          <b>{b.data.step}</b>
          <small className="block">Lần đầu có thể mất hơn 10 phút. Bạn cứ rời trang này.</small>
        </p>
      ) : mine && mine.build ? (
        <p>
          <b>Đã có bản {mine.build}.</b>
        </p>
      ) : null}
      <Problem>{mine && mine.error}</Problem>
      {!going &&
        (mine && mine.build && onDone ? (
          <Act kind="main" run={onDone}>
            Tiếp tục
          </Act>
        ) : (
          <Act
            kind="main"
            run={async () => {
              await api(`/api/games/${game}/build`, {})
              b.reload()
            }}
          >
            Tạo bản build QA
          </Act>
        ))}
    </div>
  )
}

const MB = (n) => `${Math.round(n / 1048576).toLocaleString('vi-VN')} MB`
const isBuild = (path) => /\.(apk|aab|ipa|app|xcarchive)\/?['"]?$/i.test(path.trim())

export default function AddGame({ first, pick, reload }) {
  const [path, setPath] = useState(''),
    [g, setG] = useState(null),
    [b, setB] = useState(null),
    [added, setAdded] = useState('')
  const set = (k) => (e) => setG({ ...g, [k]: e.target.value }),
    build = isBuild(path)
  const look = async () => {
    const q = new URLSearchParams({ path: path.trim() })
    if (build) return setB(await api(`/api/bundles/inspect?${q}`))
    const x = await api(`/api/games/inspect?${q}`)
    setG({ ...x, drop: [] })
  }
  const near = useApi('/api/bundles/nearby'),
    day = (at) => new Date(at * 1000).toLocaleDateString('vi-VN', { day: 'numeric', month: 'numeric' })
  const see = async (p) => {
    setPath(p)
    setG(null)
    setB(await api(`/api/bundles/inspect?${new URLSearchParams({ path: p })}`))
  }
  const choose = async () => {
    const x = await api('/api/bundles/choose', {})
    if (x.path) await see(x.path)
  }
  return (
    <article className="add">
      <header className="top">
        <div>
          <h1>{first ? 'Thêm game đầu tiên' : 'Thêm game'}</h1>
          <p>
            Đưa vào bản build đã xuất (.apk, .ipa, .xcarchive) hoặc thư mục project Unity. Bản gốc không bị đụng tới.
          </p>
        </div>
      </header>
      {!added ? (
        <section>
          <div className="row grow">
            <label>
              File build hoặc thư mục project Unity
              <input
                type="text"
                value={path}
                placeholder="/Users/ten/Builds/MyGame.apk"
                onChange={(e) => {
                  setPath(e.target.value)
                  setG(null)
                  setB(null)
                }}
              />
            </label>
            <Act kind={g || b || !path.trim() ? '' : 'main'} disabled={!path.trim()} run={look}>
              Kiểm tra
            </Act>
            <Act kind={path.trim() ? '' : 'main'} run={choose}>
              Chọn file build
            </Act>
          </div>
          {!g &&
            !b &&
            (near.data?.length > 0 ? (
              <div style={{ marginTop: 32 }}>
                <h2>Bản build có sẵn trên máy này</h2>
                <div className="lines">
                  {near.data.map((n) => (
                    <div className="todo" key={n.path}>
                      <span className="what">
                        <b>{n.name}</b>
                        <small>
                          iPhone, bản {n.version}, xuất ngày {day(n.at)}
                        </small>
                      </span>
                      <Act run={() => see(n.path)}>Xem</Act>
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <p className="hint">Bấm Chọn file build, hoặc dán đường dẫn vào ô.</p>
            ))}
          {b && (
            <>
              <h2>
                {b.name} {b.version}
              </h2>
              <ul className="found">
                <li>
                  {b.platform === 'ios' ? 'Bản iPhone và iPad' : 'Bản Android'}, {MB(b.size)}
                </li>
                <li>{b.engine || 'Chưa rõ engine'}</li>
                <li>{b.landscape ? 'Màn hình ngang' : 'Màn hình dọc hoặc xoay được'}</li>
              </ul>
              {b.problems.length > 0 && (
                <>
                  <h3>Thấy ngay trong file</h3>
                  <ul className="caught">
                    {b.problems.map((p) => (
                      <li key={p.check}>
                        <span className={`sev ${p.severity}`}>{p.severity}</span>
                        <span>
                          {p.title}
                          <small> {p.what}</small>
                        </span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {b.missing && <p className="note">{b.missing}</p>}
              <Act
                kind="main"
                run={async () => {
                  const x = await api('/api/bundles', { path: b.path })
                  await reload()
                  pick(x.project)
                  location.hash = '#/test'
                }}
              >
                Thêm {b.name}
              </Act>
            </>
          )}
          {g && (
            <>
              <ul className="found">
                <li>
                  Unity {g.unity}
                  {g.editor ? '' : ', máy này chưa cài bản đó'}
                </li>
                <li>{g.portrait ? 'Màn hình dọc' : 'Màn hình ngang'}</li>
                <li>
                  {g.new_input
                    ? 'Dùng Input System, ReproOwl điều khiển được'
                    : 'Dùng Input Manager cũ. Bật Input System hoặc Both trong Player Settings trước.'}
                </li>
              </ul>
              <div className="row">
                <label>
                  Tên game
                  <input type="text" value={g.title} maxLength="60" onChange={set('title')} />
                </label>
                <label>
                  Mã ngắn
                  <input type="text" value={g.id} maxLength="40" onChange={set('id')} />
                </label>
              </div>
              {g.local_packages.length > 0 && (
                <fieldset>
                  <legend>Gói nào không đưa vào bản QA?</legend>
                  <p className="hint">
                    Nên bỏ các gói gửi số liệu hoặc báo lỗi, để lượt test không lẫn vào dữ liệu thật.
                  </p>
                  {g.local_packages.map((k) => (
                    <label className="tick" key={k}>
                      <input
                        type="checkbox"
                        checked={g.drop.includes(k)}
                        onChange={(e) =>
                          setG({ ...g, drop: e.target.checked ? [...g.drop, k] : g.drop.filter((x) => x !== k) })
                        }
                      />
                      {k}
                    </label>
                  ))}
                </fieldset>
              )}
              <Act
                kind="main"
                disabled={!g.editor || !g.new_input || !g.title.trim()}
                run={async () => {
                  await api('/api/games', { path: g.path, id: g.id, title: g.title, drop: g.drop })
                  reload()
                  setAdded(g.id)
                }}
              >
                Thêm {g.title}
              </Act>
            </>
          )}
        </section>
      ) : (
        <section>
          <h2>Đã thêm {g.title}</h2>
          <p>Giờ cần một bản build để AI chơi.</p>
          <BuildGame
            game={added}
            onDone={async () => {
              reload()
              pick(added)
              location.hash = '#/test'
            }}
          />
        </section>
      )}
    </article>
  )
}
