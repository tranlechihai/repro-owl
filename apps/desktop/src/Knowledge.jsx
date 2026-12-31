import { useEffect, useState } from 'react'
import { api, size, useApi, when } from './api.js'
import { BuildGame } from './AddGame.jsx'
import Journey from './Journey.jsx'
import { Act, Empty, Problem, Tabs } from './parts.jsx'

const APPROVAL = { approved: 'người đã duyệt', documented: 'theo tài liệu game', draft: 'nháp, chỉ nhắc xem lại' }

/** What ReproOwl knows of this game: its road, how it is played, what has to be tried, and the builds to play it in. */
export default function Knowledge({ game, rest, reload, page, ai }) {
  const { data: k, error, reload: again } = useApi(`/api/knowledge?project=${game.id}`),
    at =
      page === 'game'
        ? 'builds'
        : rest[0] === 'drafts'
          ? 'cases'
          : ['play', 'cases', 'builds'].includes(rest[0])
            ? rest[0]
            : 'way'
  if (!k) return <Problem>{error}</Problem>
  const refresh = () => {
    again()
    reload()
  }
  return (
    <article>
      <header className="top">
        <div>
          <h1>{game.title}</h1>
          <p>{k.known ? k.known.about : 'AI chưa chơi game này lần nào. Lần test đầu tiên nó sẽ tự làm quen.'}</p>
        </div>
      </header>
      <Tabs
        at={at}
        of={[
          ['way', 'Hành trình', '#/knowledge'],
          ['play', 'AI hiểu gì', '#/knowledge/play'],
          ['cases', 'Cần thử', '#/knowledge/cases', k.drafts.length],
          ['builds', 'Bản build', '#/knowledge/builds'],
        ]}
      />
      {at === 'way' && <Journey game={game} ready={ai?.state === 'ready'} />}
      {at === 'play' && <Known game={game} k={k} again={again} reload={reload} />}
      {at === 'cases' && <Cases game={game} k={k} refresh={refresh} />}
      {at === 'builds' && <Builds game={game} />}
    </article>
  )
}

function Known({ game, k, again, reload }) {
  const known = k.known,
    routes = useApi(`/api/routes?project=${game.id}`),
    trips = routes.data?.find((b) => b.current && b.places > 1)
  const learn = async () => {
    const r = await api('/api/runs', {
      project_id: game.id,
      build_id: (game.builds.find((b) => !b.fault) || game.builds[0]).id,
      mode: 'learn',
    })
    reload()
    location.hash = '#/test'
  }
  return (
    <>
      <section>
        <div className="heading">
          <h2>Cách chơi</h2>
          <Act run={learn} disabled={!game.builds.length}>
            {known ? 'Cho AI làm quen lại' : 'Cho AI làm quen'}
          </Act>
        </div>
        {known ? (
          <>
            <p className="read">{known.loop}</p>
            <small className="hint">AI tự ghi lúc {when(known.at)}. Sai chỗ nào thì cho nó làm quen lại.</small>
          </>
        ) : (
          <Empty>Chưa có gì. Cho AI làm quen, hoặc cứ chạy một lượt test.</Empty>
        )}
      </section>
      {known?.screens.length > 0 && (
        <section>
          <h2>Các màn đã gặp</h2>
          <dl className="screens">
            {known.screens.map((s) => (
              <div key={s.name}>
                <dt>{s.name}</dt>
                <dd>{s.purpose}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}
      {known?.risks?.length > 0 && (
        <section>
          <h2>Chỗ đáng lo nhất</h2>
          <ul className="risks">
            {known.risks.map((x) => (
              <li key={x.what}>
                <b>{x.what}</b>
                <p>{x.why}</p>
              </li>
            ))}
          </ul>
        </section>
      )}
      {k.lessons.length > 0 && (
        <section>
          <div>
            <h2>Kinh nghiệm chơi</h2>
            <p className="hint">AI đọc lại những dòng này trước mỗi lần chơi. Dòng nào sai thì bỏ đi.</p>
          </div>
          <details>
            <summary>{k.lessons.length} điều đã rút ra</summary>
            <ul className="lessons">
              {k.lessons.map((l) => (
                <li key={l.id}>
                  <span>{l.text}</span>
                  <Act
                    kind="quiet"
                    run={async () => {
                      await api(`/api/lessons/${l.id}/drop`, {})
                      again()
                    }}
                  >
                    Bỏ
                  </Act>
                </li>
              ))}
            </ul>
          </details>
        </section>
      )}
      {trips && (
        <section>
          <h2>Bản đồ đã đi</h2>
          <Atlas trips={trips} />
          <details>
            <summary>
              {trips.places} nơi, {trips.moves} lần thử trên {trips.build}
            </summary>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>Đang ở</th>
                    <th>Làm</th>
                    <th>Tới</th>
                    <th className="n">Lần</th>
                  </tr>
                </thead>
                <tbody>
                  {trips.rows.slice(0, 60).map((r, i) => (
                    <tr key={i}>
                      <td>{r.source}</td>
                      <td>{r.action}</td>
                      <td className={r.moved ? '' : 'dim'}>{r.moved ? r.target : 'không đổi'}</td>
                      <td className="n">{r.count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Act
              run={async () => {
                await api('/api/routes/forget', { project_id: game.id, build_id: trips.build })
                routes.reload()
              }}
            >
              Quên đường của bản này
            </Act>
          </details>
        </section>
      )}
    </>
  )
}

function Cases({ game, k, refresh }) {
  const skills = useApi('/api/skills')
  return (
    <>
      {(k.drafts.length > 0 || k.known) && (
        <section id="drafts">
          <div>
            <h2>{k.drafts.length ? `${k.drafts.length} ca chờ bạn duyệt` : 'Không còn ca nào chờ duyệt'}</h2>
            <p className="hint">Duyệt rồi thì luật đi kèm mới được dùng để kết luận đạt hay lỗi.</p>
          </div>
          {k.drafts.map((d) => (
            <Draft key={d.id} d={d} done={refresh} />
          ))}
          {k.known && <Write game={game} done={refresh} />}
        </section>
      )}
      <Cards game={game} />
      <section>
        <div className="heading">
          <div>
            <h2>Ca đã duyệt</h2>
            <p className="hint">
              {game.cases.length
                ? `${game.cases.length} ca chạy lại đúng như cũ, để biết sửa chỗ này có hỏng chỗ khác không.`
                : 'Chưa có ca nào.'}
            </p>
          </div>
          {game.cases.length > 0 && (
            <a className="button" href="#/new">
              Chạy lại các ca
            </a>
          )}
        </div>
        {game.rules.length > 0 && (
          <details>
            <summary>{game.rules.length} luật dùng để kết luận</summary>
            <ul className="rules">
              {game.rules.map((r) => (
                <li key={r.id}>
                  <p>{r.text}</p>
                  <small>
                    {r.id}, {r.severity}, {APPROVAL[r.approval] || r.approval}. {r.source}
                  </small>
                </li>
              ))}
            </ul>
          </details>
        )}
        <details>
          <summary>ReproOwl biết làm những phép thử nào</summary>
          <dl className="skills">
            {skills.data?.map((s) => (
              <div key={s.skill_id} className={s.status === 'ready' ? '' : 'later'}>
                <dt>
                  {s.title}
                  {s.status !== 'ready' && <small> chưa làm</small>}
                </dt>
                <dd>{s.does}</dd>
              </div>
            ))}
          </dl>
        </details>
      </section>
    </>
  )
}

function Builds({ game: p }) {
  return (
    <>
      <section>
        <div>
          <h2>Bản build QA</h2>
          <p className="hint">
            Dùng để đo tốc độ sát máy thật và để test khi bạn đang bận trong Unity. Project gốc không bị sửa.
          </p>
        </div>
        {p.source && <BuildGame game={p.id} />}
        {p.builds.length ? (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Mã</th>
                  <th>Commit</th>
                  <th>Ghi chú</th>
                  <th>Tạo lúc</th>
                </tr>
              </thead>
              <tbody>
                {p.builds.map((b) => (
                  <tr key={b.id}>
                    <td>
                      <b>{b.id}</b>
                    </td>
                    <td>
                      <code>{b.commit_id.slice(0, 8) || 'không rõ'}</code>
                      {b.dirty ? `, ${b.dirty} file chưa commit` : ''}
                    </td>
                    <td>
                      {b.fault && <span className="planted">Lỗi cài sẵn</span>} {b.note}
                    </td>
                    <td>{when(b.created)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>Chưa có bản nào.</Empty>
        )}
      </section>
      <section>
        <h2>Trên máy này</h2>
        <p>
          Bằng chứng đang chiếm {size(p.evidence_bytes)}, ổ đĩa còn {size(p.free_bytes)}. Claude Code đọc được{' '}
          {{ off: 'không gì cả', summary: 'bản tóm tắt', full: 'báo cáo đầy đủ' }[p.sharing.report]}
          {p.sharing.media ? ', kèm ảnh' : ', không kèm ảnh'}.
        </p>
      </section>
    </>
  )
}

const CAME = { held: 'đúng', broken: 'có vấn đề', unclear: 'chưa kết luận được', missed: 'chưa tới được' }

/** What an experienced tester tries in this kind of game, and how far this game has got with it. */
function Cards({ game }) {
  const { data: c, reload } = useApi(`/api/coverage?project=${game.id}`)
  if (!c) return null
  const done = c.cards.filter((x) => x.last && x.last.outcome !== 'missed').length
  const pick = async (e) => {
    await api('/api/prefs', { project_id: game.id, genre: e.target.value ? [e.target.value, ...c.kinds.slice(1)] : [] })
    reload()
  }
  return (
    <section>
      <div className="heading">
        <div>
          <h2>Tình huống cần thử</h2>
          <p className="hint">
            Những chỗ game loại này hay hỏng. AI lấy từ đây để chọn việc, cái nào chưa thử thì thử trước.
          </p>
        </div>
        <label className="into">
          Thể loại
          <select value={c.kinds[0] || ''} onChange={pick}>
            <option value="">Để AI tự nhận ra</option>
            {c.genres.map((g) => (
              <option key={g.id} value={g.id}>
                {g.title}
              </option>
            ))}
          </select>
        </label>
      </div>
      <details>
        <summary>
          Đã thử {done} trên {c.cards.length} tình huống
        </summary>
        <div className="lines">
          {c.cards.map((x) => (
            <div className="todo" key={x.id}>
              <span className={`sev ${x.severity}`}>{x.severity}</span>
              <span className="what">
                <b>{x.title}</b>
                <small>
                  {x.last?.note || `Đúng là: ${x.right}`}
                  {x.source && (
                    <>
                      {' '}
                      <a href={x.source} target="_blank" rel="noreferrer">
                        nguồn
                      </a>
                    </>
                  )}
                </small>
              </span>
              {x.last ? (
                <a className="state" href={x.last.run ? `#/review/${x.last.run}` : undefined}>
                  {CAME[x.last.outcome]}
                </a>
              ) : (
                <span className="state">chưa thử</span>
              )}
            </div>
          ))}
        </div>
      </details>
    </section>
  )
}

function Write({ game, done }) {
  const [wish, setWish] = useState(''),
    [material, setMaterial] = useState('')
  return (
    <details className="write">
      <summary>Nhờ AI viết thêm ca</summary>
      <label>
        Muốn thử điều gì
        <textarea
          rows="2"
          maxLength="1000"
          value={wish}
          onChange={(e) => setWish(e.target.value)}
          placeholder="Ví dụ: thua rồi chơi lại thì số lượt phải về ban đầu"
        />
      </label>
      <label>
        Tài liệu thiết kế, nếu có
        <textarea
          rows="4"
          maxLength="60000"
          value={material}
          onChange={(e) => setMaterial(e.target.value)}
          placeholder="Dán đoạn GDD hoặc mô tả tính năng"
        />
      </label>
      <Act
        kind="main"
        disabled={!wish.trim() && !material.trim()}
        run={async () => {
          await api('/api/write', { project_id: game.id, wish, material })
          setWish('')
          setMaterial('')
          done()
        }}
      >
        Viết ca
      </Act>
    </details>
  )
}

function Draft({ d, done }) {
  const [edit, setEdit] = useState(null),
    v = { ...d.data, ...edit }
  const field = (k) => ({ value: v[k], onChange: (e) => setEdit({ ...edit, [k]: e.target.value }) }),
    lines = (k) => ({ value: v[k].join('\n'), onChange: (e) => setEdit({ ...edit, [k]: e.target.value.split('\n') }) })
  const send = async () => {
    const clean = Object.fromEntries(
      Object.entries(edit || {}).map(([k, x]) => [k, Array.isArray(x) ? x.map((l) => l.trim()).filter(Boolean) : x]),
    )
    await api(`/api/drafts/${d.id}/approve`, clean)
    done()
  }
  return (
    <div className="draft">
      <h3>
        {v.title} <span className={`sev ${v.severity}`}>{v.severity}</span>
      </h3>
      <p>{v.why}</p>
      {edit ? (
        <div className="form">
          <label>
            Tên ca
            <input type="text" maxLength="120" {...field('title')} />
          </label>
          <label>
            Luật phải đúng
            <textarea rows="2" maxLength="400" {...field('rule')} />
          </label>
          <label>
            Đúng khi game báo, mỗi dòng một điều
            <textarea rows="2" className="mono" {...lines('expect')} />
          </label>
          {!d.data.path && (
            <label>
              AI cần chơi tới đâu
              <textarea rows="2" maxLength="400" {...field('goal')} />
            </label>
          )}
          <label>
            Mức độ
            <select {...field('severity')}>
              {['P0', 'P1', 'P2', 'P3'].map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
        </div>
      ) : (
        <dl>
          <div>
            <dt>{d.data.path ? 'Cách chơi' : 'AI sẽ chơi tới'}</dt>
            <dd>
              {d.data.path
                ? `Đi lại ${d.data.steps.filter((s) => !s.pause && !s.shot && !s.wait).length} thao tác đã tìm được, không cần AI`
                : v.goal}
            </dd>
          </div>
          <div>
            <dt>Luật</dt>
            <dd>{v.rule}</dd>
          </div>
          <div>
            <dt>Đúng khi</dt>
            <dd>
              <code>{v.expect.join(', ')}</code>
            </dd>
          </div>
          {d.data.dropped_lines?.length > 0 && (
            <div>
              <dt>Đã bỏ</dt>
              <dd>
                {d.data.dropped_lines.length} điều kiện game không báo được:{' '}
                <code>{d.data.dropped_lines.join(', ')}</code>
              </dd>
            </div>
          )}
        </dl>
      )}
      <div className="row">
        <Act run={send}>Duyệt</Act>
        <button type="button" onClick={() => setEdit(edit ? null : {})} className="quiet">
          {edit ? 'Bỏ sửa' : 'Sửa'}
        </button>
        <Act
          kind="quiet"
          run={async () => {
            await api(`/api/drafts/${d.id}/reject`, {})
            done()
          }}
        >
          Không dùng
        </Act>
      </div>
    </div>
  )
}

/** Where the owl has been, laid out by how many steps from the start. Only the busiest places, so it stays readable. */
function Atlas({ trips }) {
  const moves = trips.rows.filter((r) => r.moved),
    weight = {}
  moves.forEach((r) => {
    weight[r.source] = (weight[r.source] || 0) + r.count
    weight[r.target] = (weight[r.target] || 0) + r.count
  })
  if (!moves.length) return null
  const names = Object.keys(weight)
    .sort((a, b) => weight[b] - weight[a])
    .slice(0, 14)
  const into = new Set(moves.map((r) => r.target)),
    first = names.find((n) => !into.has(n)) || names[0],
    depth = { [first]: 0 }
  for (let queue = [first]; queue.length;) {
    const at = queue.shift()
    for (const r of moves)
      if (r.source === at && names.includes(r.target) && depth[r.target] === undefined) {
        depth[r.target] = depth[at] + 1
        queue.push(r.target)
      }
  }
  names.forEach((n) => {
    depth[n] ??= 0
  })
  const columns = []
  names.forEach((n) => {
    ;(columns[Math.min(depth[n], 5)] ??= []).push(n)
  })
  const cols = columns.filter(Boolean),
    W = 190,
    H = 62,
    tallest = Math.max(...cols.map((c) => c.length)),
    at = {}
  cols.forEach((c, x) =>
    c.forEach((n, y) => {
      at[n] = [x * (W + 56), ((tallest - c.length) * (H + 22)) / 2 + y * (H + 22)]
    }),
  )
  const edges = {}
  moves.forEach((r) => {
    if (at[r.source] && at[r.target] && r.source !== r.target) {
      const k = `${r.source}|${r.target}`
      edges[k] = (edges[k] || 0) + r.count
    }
  })
  const width = cols.length * (W + 56) - 56,
    height = tallest * (H + 22) - 22,
    most = Math.max(...Object.values(edges), 1)
  return (
    <div className="map scroll" tabIndex="0" role="img" aria-label={`${names.length} nơi AI đã tới`}>
      <svg width={width + 4} height={height + 24} viewBox={`-2 -12 ${width + 4} ${height + 24}`}>
        {Object.entries(edges).map(([k, n]) => {
          const [a, b] = k.split('|'),
            [ax, ay] = at[a],
            [bx, by] = at[b],
            on = bx > ax,
            x1 = on ? ax + W : ax,
            x2 = on ? bx : bx + W,
            y1 = ay + H / 2,
            y2 = by + H / 2,
            same = ax === bx
          return (
            <path
              key={k}
              className={on ? '' : 'back'}
              strokeWidth={1.2 + 3 * (n / most)}
              d={
                same
                  ? `M${ax + W} ${y1}C${ax + W + 40} ${y1} ${ax + W + 40} ${y2} ${ax + W} ${y2}`
                  : `M${x1} ${y1}C${(x1 + x2) / 2} ${y1} ${(x1 + x2) / 2} ${y2} ${x2} ${y2}`
              }
            />
          )
        })}
        {names.map((n) => (
          <foreignObject key={n} x={at[n][0]} y={at[n][1]} width={W} height={H}>
            <div className={`place${n === first ? ' start' : ''}`} title={n}>
              {n}
            </div>
          </foreignObject>
        ))}
      </svg>
    </div>
  )
}
