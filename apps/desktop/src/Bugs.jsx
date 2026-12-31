import { useState } from 'react'
import { ISSUE, KIND, OUTCOME, SURE, api, useApi, when } from './api.js'
import { Act, Crop, Empty, More, Pic, Problem, useSend } from './parts.jsx'
import { Loop, standing, useLoop } from './Loop.jsx'
import { Seen } from './Review.jsx'

const VIEWS = {
  open: ['Đang mở', (i) => ['open', 'sent'].includes(i.status) && !i.loop?.working],
  busy: ['Đang sửa', (i) => i.loop?.working || i.status === 'fixed'],
  done: ['Đã xong', (i) => ['not_seen', 'closed'].includes(i.status) && !i.loop?.working],
}
/** Many of one kind, such as ten small buttons, are one line that opens. */
const MANY = 3
function alike(list) {
  const of = (i) => `${i.kind}:${i.title.split(':')[0]}`,
    count = {}
  for (const i of list) (count[of(i)] ||= []).push(i)
  return Object.values(count).flatMap((same) => (same.length < MANY ? same : [same]))
}
const WHO = { owl: 'ReproOwl', you: 'Bạn', claude: 'Claude' }

const wide = matchMedia('(min-width: 1081px)')

export default function Bugs({ game, rest, reload }) {
  const all = useApi(`/api/issues?project=${game.id}`, 4000),
    [view, setView] = useState('open'),
    [kind, setKind] = useState(''),
    [ticked, setTicked] = useState(null) // null: not choosing several
  const [send, note, into] = useSend(game.id, () => {
    setTicked(null)
    all.reload()
  })
  const [give, folder] = useLoop(game, () => {
    setTicked(null)
    all.reload()
  })
  const rows = (all.data || []).filter((i) => VIEWS[view][1](i) && (!kind || i.kind === kind)),
    kinds = [...new Set((all.data || []).filter(VIEWS[view][1]).map((i) => i.kind))]
  const asking = rows.filter((i) => i.loop?.asking),
    sure = rows.filter((i) => i.verdict === 'FAIL' && !i.loop?.asking),
    maybe = rows.filter((i) => i.verdict !== 'FAIL' && !i.loop?.asking),
    chosen = all.data?.find((i) => i.id === rest[0]),
    at = chosen || (wide.matches && [...asking, ...sure, ...maybe][0]) || null
  const again = () => {
      all.reload()
      reload()
    },
    tick = (id) => {
      const next = new Set(ticked)
      next.has(id) ? next.delete(id) : next.add(id)
      setTicked(next)
    }
  const line = (i) => (
    <li className={`bug${at?.id === i.id ? ' on' : ''}`} key={i.id}>
      {ticked && (
        <input type="checkbox" checked={ticked.has(i.id)} onChange={() => tick(i.id)} aria-label={`Chọn ${i.title}`} />
      )}
      <a href={`#/issues/${i.id}`} aria-current={at?.id === i.id ? 'true' : undefined}>
        <Crop src={i.picture} rect={i.spot.rect} none={KIND[i.kind]} />
        <span>
          <b>{i.title}</b>
          <small>
            <span className={`sev ${i.severity}`}>{i.severity}</span>
            {i.loop?.working || i.loop?.asking
              ? standing(i.loop)
              : [
                  KIND[i.kind],
                  i.spot.devices?.length > 0 && `${i.spot.devices.length} máy`,
                  i.status !== 'open' && ISSUE[i.status][0].toLowerCase() + ISSUE[i.status].slice(1),
                  i.repro?.tried > 0 && `bị ${i.repro.hits}/${i.repro.tried} lần`,
                ]
                  .filter(Boolean)
                  .join(', ')}
          </small>
        </span>
      </a>
    </li>
  )
  const pile = (same) => (
    <li key={same[0].id} className="pile">
      <details open={same.some((i) => i.id === rest[0]) || undefined}>
        <summary>
          <b>{same[0].title.split(':')[0]}</b> <small>{same.length} chỗ</small>
        </summary>
        <ul>{same.map(line)}</ul>
      </details>
    </li>
  )
  const group = (title, hint, list) =>
    list.length > 0 && (
      <section>
        <h2>
          {title} <small>{list.length}</small>
        </h2>
        <p className="hint">{hint}</p>
        <ul>{alike(list).map((x) => (Array.isArray(x) ? pile(x) : line(x)))}</ul>
      </section>
    )
  return (
    <article className="bugs">
      <header className="top">
        <h1>Lỗi</h1>
        {ticked ? (
          <div className="row">
            <Act kind="main" disabled={!ticked.size} run={() => give([...ticked])}>
              Giao Claude sửa {ticked.size} lỗi
            </Act>
            <Act disabled={!ticked.size} run={() => send([...ticked])}>
              Làm trong VS Code
            </Act>
            <Act
              disabled={!ticked.size}
              run={async () => {
                for (const id of ticked) await api(`/api/issues/${id}/fixed`, { note: 'Đánh dấu đã sửa' })
                setTicked(null)
                again()
              }}
            >
              Đã sửa, test lại
            </Act>
            <button type="button" className="quiet" onClick={() => setTicked(null)}>
              Thôi
            </button>
          </div>
        ) : (
          rows.length > 1 && (
            <button type="button" onClick={() => setTicked(new Set())}>
              Chọn nhiều
            </button>
          )
        )}
      </header>
      <Problem>{all.error}</Problem>
      {folder}
      {note}
      <div className="tools">
        <div className="segments" role="group" aria-label="Trạng thái">
          {Object.entries(VIEWS).map(([k, [name, is]]) => (
            <button
              type="button"
              key={k}
              aria-pressed={view === k}
              onClick={() => {
                setView(k)
                setKind('')
                location.hash = '#/issues'
              }}
            >
              {name} <small>{(all.data || []).filter(is).length}</small>
            </button>
          ))}
        </div>
        {kinds.length > 1 && (
          <label className="into">
            Loại
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="">Tất cả</option>
              {kinds.map((k) => (
                <option key={k} value={k}>
                  {KIND[k]}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {all.data &&
        (rows.length || chosen ? (
          <div className={`split${chosen ? ' picked' : ''}`}>
            <div className="list">
              {group('Chờ bạn trả lời', 'Claude không đồng ý, hoặc cần bạn quyết.', asking)}
              {group('Đo được', 'Số đo cho thấy sai, sửa được ngay.', sure)}
              {group('AI nghi ngờ', 'Có thể là cố ý. Bạn xem rồi quyết.', maybe)}
            </div>
            {at && <Bug key={at.id} i={at} reload={again} give={give} send={send} into={into} />}
          </div>
        ) : (
          <Empty>
            {
              {
                open: 'Không có lỗi nào đang mở. Chạy một lượt test để tìm thêm.',
                busy: 'Không có lỗi nào đang được sửa.',
                done: 'Chưa có lỗi nào xong.',
              }[view]
            }
          </Empty>
        ))}
    </article>
  )
}

/** Where a problem stands on its way out. */
const WAY = [
  ['open', 'Tìm thấy'],
  ['sent', 'Claude đang sửa'],
  ['fixed', 'Đã sửa, chờ test lại'],
  ['not_seen', 'Đã hết'],
]
function Path({ status }) {
  if (status === 'closed') return <p className="path-off">Bạn đã đánh dấu đây không phải lỗi.</p>
  const now = WAY.findIndex(([k]) => k === status)
  return (
    <ol className="path">
      {WAY.map(([k, name], n) => (
        <li key={k} className={n < now ? 'past' : n === now ? 'now' : ''} aria-current={n === now ? 'step' : undefined}>
          {name}
        </li>
      ))}
    </ol>
  )
}

const EYES = ['flash', 'pink', 'blank', 'world', 'gone', 'stuck', 'motion'] // measured, but only a person knows whether it is meant

/** Every frame around one moment, one at a time: drag, or step with the arrow keys. */
function Frames({ folder, frames }) {
  const zero = frames.reduce((best, f, n) => (Math.abs(f.ms) < Math.abs(frames[best].ms) ? n : best), 0),
    [n, setN] = useState(zero),
    f = frames[n]
  const go = (to) => () => setN(Math.max(0, Math.min(frames.length - 1, to)))
  return (
    <section className="frames">
      <h2>Từng khung hình</h2>
      <div className="dark">
        <div className="screen">
          {frames.map((x, k) => (
            <img
              key={x.file}
              src={`/files/${folder}/${x.file}`}
              alt={k === n ? `Khung ${x.frame}` : ''}
              hidden={k !== n}
            />
          ))}
        </div>
        <div className="scrub">
          <button type="button" onClick={go(n - 1)} disabled={!n} aria-label="Khung trước">
            ‹
          </button>
          <input
            type="range"
            min="0"
            max={frames.length - 1}
            value={n}
            onChange={(e) => setN(+e.target.value)}
            aria-label="Khung hình"
            aria-valuetext={`Khung ${f.frame}, ${f.ms} ms`}
            style={{ '--at': `${(100 * zero) / Math.max(1, frames.length - 1)}%` }}
          />
          <button type="button" onClick={go(n + 1)} disabled={n === frames.length - 1} aria-label="Khung sau">
            ›
          </button>
        </div>
      </div>
      <p className="facing">
        <b>{n === zero ? 'Lúc bị lỗi' : f.ms < 0 ? `Trước đó ${-f.ms} ms` : `Sau đó ${f.ms} ms`}</b>
        <span>
          khung {f.frame}, {n + 1}/{frames.length}
        </span>
        {n !== zero && (
          <button type="button" className="quiet" onClick={go(zero)}>
            Về lúc bị lỗi
          </button>
        )}
      </p>
    </section>
  )
}

const presses = (path) => path.filter((s) => !s.pause && !s.start).length

function Bug({ i, reload, give: hand, send, into }) {
  const [text, setText] = useState(''),
    say = (what, body) => async () => {
      await api(`/api/issues/${i.id}/${what}`, body)
      reload()
    }
  const s = i.spot,
    measured = Object.entries(s.measure || {}),
    g = i.ai,
    seen = Object.values(i.observed || {}).join('. ')
  const steps = i.steps,
    r = i.repro,
    strip = r?.strip || (s.strip?.length ? { folder: s.folder, frames: s.strip } : null)
  const give = (
      <Act key="give" kind="main" run={() => hand([i.id])}>
        Giao Claude sửa
      </Act>
    ),
    mend = (kind) => (
      <Act key="mend" kind={kind} run={say('fixed', { note: text || 'Đánh dấu đã sửa' })}>
        Đã sửa, test lại
      </Act>
    ),
    retest = (kind) => (
      <Act key="retest" kind={kind} run={say('retest', {})}>
        Test lại
      </Act>
    )
  const repeat = i.recipe.check && !i.recipe.asset && (
      <Act key="repeat" run={say('reproduce', { attempts: 3 })}>
        Tái hiện 3 lần
      </Act>
    ),
    not = (
      <Act key="not" run={say('decision', { decision: 'intended', note: text })}>
        Không phải lỗi
      </Act>
    )
  // the next step first, what else makes sense now beside it, the rest folded
  const [first, others] = {
    open: [
      [give, repeat, i.verdict !== 'FAIL' && not],
      [mend(''), retest(''), i.verdict === 'FAIL' && not],
    ],
    sent: [
      [mend('main'), repeat],
      [give, retest(''), not],
    ],
    fixed: [
      [retest('main'), repeat],
      [give, not],
    ],
    not_seen: [[retest('main')], []],
    closed: [
      [
        <Act key="open" kind="main" run={say('decision', { decision: '' })}>
          Mở lại
        </Act>,
      ],
      [retest('')],
    ],
  }[i.status]
  const busy = i.loop?.working || i.loop?.asking
  const folded = [
    ...others,
    i.status === 'open' && (
      <Act key="code" run={() => send([i.id])}>
        Làm trong VS Code
      </Act>
    ),
    (s.asset || s.object) && (
      <Act key="show" run={say('show', {})}>
        Chọn trong Unity
      </Act>
    ),
  ].filter(Boolean)
  const facts = [
    ['screen', 'Màn hình'],
    ['object', 'Đối tượng'],
    ['asset', 'File'],
    ['call', 'Lệnh'],
    ['stack', 'Đường gọi'],
  ].filter(([k]) => s[k])
  return (
    <div className="detail">
      <a className="back wide" href="#/issues">
        ‹ Danh sách lỗi
      </a>
      <header>
        <p className="facing">
          <span className={`sev ${i.severity}`}>{i.severity}</span>
          <span>{KIND[i.kind]}</span>
          <span>
            {i.verdict === 'FAIL'
              ? 'Đo được, chắc chắn'
              : EYES.includes(i.recipe.check)
                ? 'Đo được, bạn xem có phải cố ý không'
                : 'AI nghi ngờ, cần bạn xem'}
          </span>
        </p>
        <h1>{i.title}</h1>
      </header>
      {i.loop && <Loop key={i.loop.stage} id={i.id} loop={i.loop} reload={reload} />}
      {!busy && (
        <>
          {i.loop?.stage !== 'gone' && <Path status={i.status} />}
          <div className="row deeds">
            {first}
            {folded.length > 0 && (
              <More>
                {folded}
                {i.status === 'open' && into}
              </More>
            )}
          </div>
        </>
      )}
      {s.views ? (
        <div className="views dark">
          {s.views.map((v, n) => (
            <a key={v} href={`/files/${s.folder}/${v}`} target="_blank" rel="noreferrer">
              <img
                src={`/files/${s.folder}/${v}`}
                alt={`${['Mặt trước', 'Mặt bên', 'Mặt sau', 'Nhìn từ trên'][n]}: ${i.title}`}
              />
            </a>
          ))}
        </div>
      ) : i.picture ? (
        <div className="proof dark">
          <Pic src={i.picture} rect={s.rect} alt={`Chỗ có lỗi: ${i.title}`} />
        </div>
      ) : null}
      {(i.recipe.check || s.reason) && (
        <dl className="versus">
          {seen && (
            <div>
              <dt>Thấy</dt>
              <dd>{seen}</dd>
            </div>
          )}
          {i.expected?.cần && (
            <div>
              <dt>Phải là</dt>
              <dd>{i.expected.cần}</dd>
            </div>
          )}
          {s.reason && s.reason !== seen && (
            <div>
              <dt>Vì sao nghĩ là lỗi</dt>
              <dd>{s.reason}</dd>
            </div>
          )}
        </dl>
      )}
      {(r || steps?.length > 0) && (
        <section className="again">
          <h2>Cách làm lại lỗi</h2>
          {r && (
            <p className="facing">
              <b>{r.hits ? `Bị ${r.hits}/${r.tried} lần` : `Chạy lại ${r.tried} lần không thấy`}</b>
              {r.path && r.was > presses(r.path) && (
                <span>
                  Đã rút từ {r.was} còn {presses(r.path)} bước
                </span>
              )}
              <a href={`#/review/${r.run}`}>{r.run}</a>
            </p>
          )}
          <div className={r?.clip ? 'film' : ''}>
            {r?.clip && <img src={`/files/${r.clip}`} alt="Clip làm lại lỗi từng bước" />}
            {steps?.length > 0 ? (
              <ol>
                {steps.map((x, n) => (
                  <li key={n}>{x}</li>
                ))}
              </ol>
            ) : (
              <p>Mở game là thấy, không cần bấm gì.</p>
            )}
          </div>
        </section>
      )}
      {strip && <Frames key={strip.folder} {...strip} />}
      {!strip && s.frames?.length === 3 && (
        <section>
          <h2>Từng khung hình</h2>
          <div className="strip">
            {s.frames.map((f, n) => (
              <figure key={f}>
                <Pic src={`/files/${s.folder}/${f}`} alt={['Trước', 'Lúc chớp', 'Sau'][n]} />
                <figcaption>{['Trước', 'Lúc chớp', 'Sau'][n]}</figcaption>
              </figure>
            ))}
          </div>
        </section>
      )}
      {!i.recipe.check && <Seen expected={i.expected} observed={i.observed} />}
      {(facts.length > 0 || measured.length > 0 || s.places?.length > 1 || s.log) && (
        <section>
          <h2>Ở đâu</h2>
          <dl className="where-at">
            {facts.map(([k, name]) => (
              <div key={k}>
                <dt>{name}</dt>
                <dd className={k === 'screen' ? '' : 'mono'}>{s[k]}</dd>
              </div>
            ))}
            {measured.length > 0 && (
              <div>
                <dt>Trên từng máy</dt>
                <dd>
                  {measured.map(([d, v]) => (
                    <span className="block" key={d}>
                      {d}: {v}
                    </span>
                  ))}
                </dd>
              </div>
            )}
            {s.places?.length > 1 && (
              <div>
                <dt>{s.places.length} chỗ</dt>
                <dd>
                  {s.places.slice(0, 8).map((p, n) => (
                    <span className="block" key={n}>
                      {p.object}: {p.what}
                    </span>
                  ))}
                </dd>
              </div>
            )}
            <div>
              <dt>Thấy lần cuối</dt>
              <dd>
                <a href={`#/review/${i.last_run}`}>lượt {i.last_run}</a>
              </dd>
            </div>
          </dl>
          {s.log && <pre className="log">{s.log}</pre>}
        </section>
      )}
      {(g || ['logic', 'error', 'perf'].includes(i.kind)) && (
        <section className="guess">
          <h2>AI đoán nguyên nhân</h2>
          {g?.causes ? (
            <>
              <p>{g.summary}</p>
              <ol>
                {g.causes.map((c, n) => (
                  <li key={n}>
                    <b>{c.what}</b> <span className={`sure ${c.confidence}`}>{SURE[c.confidence]}</span>
                    <p>{c.because}</p>
                    {c.file && <code>{c.file}</code>}
                  </li>
                ))}
              </ol>
            </>
          ) : (
            <p>
              {g?.error ? `Lần trước chưa xong: ${g.error}` : 'Chưa đoán. AI sẽ đọc log, ảnh và phần code liên quan.'}
            </p>
          )}
          <Act run={say('explain', {})}>{g?.causes ? 'Đoán lại' : 'Đoán thử'}</Act>
        </section>
      )}
      <section>
        <h2>Diễn biến</h2>
        <ol className="trail">
          {i.log.map((l, n) => (
            <li key={n}>
              <time>{when(l.at)}</time>
              <span>
                <b>{WHO[l.who] || l.who}</b>: {l.what}
                {l.data.run && (
                  <>
                    {' '}
                    (<a href={`#/review/${l.data.run}`}>{l.data.run}</a>)
                  </>
                )}
                {l.data.files?.length > 0 && <small className="block mono">{l.data.files.join(', ')}</small>}
              </span>
            </li>
          ))}
          {i.log.length === 0 &&
            i.retests.map((r, n) => (
              <li key={n}>
                <time>{when(r.at)}</time>
                <span>
                  <a href={`#/review/${r.run}`}>{r.run}</a>: {OUTCOME[r.outcome]}
                </span>
              </li>
            ))}
        </ol>
        <label>
          Ghi chú
          <textarea
            rows="2"
            maxLength="1000"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Claude cũng đọc được ghi chú này"
          />
        </label>
        <Act
          disabled={!text.trim()}
          run={async () => {
            await say('note', { text })()
            setText('')
          }}
        >
          Thêm ghi chú
        </Act>
      </section>
    </div>
  )
}
