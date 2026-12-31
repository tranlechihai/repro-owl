import { useState } from 'react'
import { ISSUE, KIND, LIVE, STATUS, api, caseName, named, show, took, useApi, when } from './api.js'
import { Act, Crop, Empty, FrameChart, LevelMap, Pic, Problem, Tabs, Verdict } from './parts.jsx'
import { RunLine, outcome, said } from './Test.jsx'

export default function Review({ game, projects, runs, rest, reload }) {
  const [first, second, third] = rest
  if (first) return <Run name={first} attempt={second} against={third} projects={projects} />
  return <Overview game={game} runs={runs.filter((r) => r.project === game.id)} />
}

const Back = () => (
  <a className="back" href="#/test">
    ‹ Test
  </a>
)

function Overview({ runs }) {
  return (
    <article>
      <Back />
      <header className="top">
        <h1>Các lần test</h1>
      </header>
      {runs.length ? (
        <div className="lines">
          {runs.map((r) => (
            <RunLine key={r.run_id} r={r} thumb />
          ))}
        </div>
      ) : (
        <Empty>Chưa có lượt nào.</Empty>
      )}
    </article>
  )
}

const raw = (v) => (typeof v === 'boolean' ? String(v) : show(v)) // beside `== false`, a yes or no would only confuse

export function Seen({ expected, observed }) {
  if (Array.isArray(expected?.all))
    return (
      <table className="seen">
        <thead>
          <tr>
            <th>Phải thấy</th>
            <th>Đã thấy</th>
          </tr>
        </thead>
        <tbody>
          {expected.all.map((line) => {
            const fact = line.split(/\s/)[0]
            return (
              <tr key={line}>
                <td className="mono">{line}</td>
                <td className="mono">{raw(observed?.[fact])}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    )
  const keys = [...new Set([...Object.keys(expected || {}), ...Object.keys(observed || {})])]
  return (
    <table className="seen">
      <thead>
        <tr>
          <th></th>
          <th>Phải là</th>
          <th>Đã thấy</th>
        </tr>
      </thead>
      <tbody>
        {keys.map((k) => (
          <tr key={k}>
            <td>{k}</td>
            <td className="mono">{raw(expected?.[k] ?? '')}</td>
            <td className="mono">{raw(observed?.[k] ?? '')}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const VERDICT = { held: 'đúng', broken: 'có vấn đề', unclear: 'chưa kết luận được', missed: 'chưa tới được' }

/** The same screens in the test before this one: what a fix pushed out of place. */
function Changes({ c, folder }) {
  return (
    <section>
      <h2>
        Giao diện so với <a href={`#/review/${c.run}`}>lần trước</a>
      </h2>
      {c.screens.length ? (
        c.screens.map((s, n) => (
          <div className="change" key={n}>
            <h3>
              {s.screen}
              {s.device && `, ${s.device}`}
            </h3>
            <div className="pair">
              <figure>
                <Pic
                  src={s.old && `/files/${c.folder}/${s.old}`}
                  rects={s.changes.filter((x) => x.old).map((x) => x.old)}
                  alt="Lần trước"
                />
                <figcaption>Lần trước</figcaption>
              </figure>
              <figure>
                <Pic
                  src={s.new && `/files/${folder}/${s.new}`}
                  rects={s.changes.filter((x) => x.new).map((x) => x.new)}
                  alt="Lần này"
                />
                <figcaption>Lần này</figcaption>
              </figure>
            </div>
            <ul className="found">
              {s.changes.slice(0, 12).map((x) => (
                <li key={x.object}>
                  <b>{x.name}</b> {x.what}
                </li>
              ))}
            </ul>
          </div>
        ))
      ) : (
        <Empty>Những màn gặp lại đều không xê dịch.</Empty>
      )}
    </section>
  )
}

const session = (r) =>
  Object.values(r.attempts)
    .flat()
    .findLast((a) => a.data.summary || a.data.missions?.length || a.data.screens?.length || a.data.models)

/** What was found, the measured before the suspected. */
function Found({ all }) {
  const sure = all.filter((i) => i.verdict === 'FAIL'),
    maybe = all.filter((i) => i.verdict !== 'FAIL')
  const rows = (list) => (
    <div className="lines">
      {list.map((i) => (
        <a className="issueline" key={i.id} href={`#/issues/${i.id}`}>
          <Crop src={i.picture} rect={i.spot.rect} none={KIND[i.kind]} />
          <span className="what">
            <b>{i.title}</b>
            <small>{Object.values(i.observed)[0]}</small>
          </span>
          <span className={`sev ${i.severity}`}>{i.severity}</span>
          <span className="state">{ISSUE[i.status]}</span>
        </a>
      ))}
    </div>
  )
  return (
    <>
      {sure.length > 0 && (
        <section>
          <h2>{sure.length} lỗi đo được</h2>
          {rows(sure)}
        </section>
      )}
      {maybe.length > 0 && (
        <section>
          <div>
            <h2>{maybe.length} chỗ nghi ngờ</h2>
            <p className="hint">ReproOwl không chắc đây là lỗi hay cố ý. Bạn xem ảnh rồi quyết.</p>
          </div>
          {rows(maybe)}
        </section>
      )}
    </>
  )
}

/** A test session as its reader wants it: the verdict in words over the game's own picture, and how much was covered. */
function Lead({ r }) {
  const a = session(r),
    d = a?.data || {},
    s = d.summary,
    perf = d.perf,
    places = new Set((d.screens || []).map((x) => x.screen)).size,
    phones = new Set((d.screens || []).map((x) => x.device).filter(Boolean)).size,
    lv = d.levels?.[0]
  const covered = [
    [d.actions, 'thao tác'],
    [places, `màn hình${phones > 1 ? ` trên ${phones} máy` : ''}`],
    [d.shots, 'ảnh chụp quanh'],
    [!d.phone && d.eyes?.done, 'tấm ảnh AI đã soi'],
    [d.phone?.frames, 'khung hình đã xem'],
    [lv?.cells > lv?.behind && Math.round((100 * lv.walked) / (lv.cells - lv.behind)), '% khu vực đã đi'],
    [d.models?.models, 'model'],
    [perf?.capture?.received, 'khung hình được xem'],
  ].filter(([n]) => n > 0)
  const shot =
    r.found.find((f) => f.picture)?.picture ||
    (d.screens?.findLast((x) => x.shot) && `/files/${a.folder}/${d.screens.findLast((x) => x.shot).shot}`)
  const list = (title, rows) =>
    rows?.length > 0 && (
      <div>
        <h2>{title}</h2>
        <ul>
          {rows.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      </div>
    )
  return (
    <>
      <header className="lead dark">
        <div>
          <p>
            {r.build.endsWith('-editor') ? 'Unity Editor' : `Bản build ${r.build}`}, {when(r.started)}
            {r.ended && `, ${took(r.started, r.ended)}`}
            {r.status !== 'COMPLETED' && `. ${STATUS[r.status]}${r.reason ? `: ${r.reason}` : ''}`}
          </p>
          <h1>{s?.headline || named(r)}</h1>
          {s && named(r) !== s.headline && <p>{named(r)}</p>}
          <dl className="covered">
            {covered.map(([n, t]) => (
              <div key={t}>
                <dd>
                  {n.toLocaleString('vi-VN')}
                  {t.startsWith('%') && '%'}
                </dd>
                <dt>{t.replace(/^% /, '')}</dt>
              </div>
            ))}
          </dl>
        </div>
        {shot && <img src={shot} alt="" />}
      </header>
      {s && (
        <div className="cols">
          {list('Ổn', s.fine)}
          {list('Cần để ý', s.worry)}
          {list('Chưa thử tới', s.untested)}
        </div>
      )}
      {(d.unlooked > 0 || d.mishaps?.length > 0) && (
        <div className="note">
          {d.unlooked > 0 && <p>Hết giờ nên còn {d.unlooked} chỗ đã chụp mà AI chưa kịp soi.</p>}
          {d.mishaps?.length > 0 && (
            <p>
              ReproOwl tự gặp {d.mishaps.length} sự cố trong lúc test, không tính là lỗi của game: {d.mishaps[0]}
            </p>
          )}
        </div>
      )}
    </>
  )
}

function Told({ r, part }) {
  const a = session(r),
    d = a?.data
  if (!d) return null
  const file = (f) => `/files/${a.folder}/${f}`,
    screens = Object.entries(Object.groupBy(d.screens || [], (x) => x.screen)),
    p = d.perf,
    m = d.models
  if (part === 'tried')
    return (
      <div className="lines">
        {d.missions.map((x, n) => (
          <div className="todo" key={n}>
            <span className="what">
              <b>{x.title || x.goal}</b>
              <small>{x.because || x.why}</small>
            </span>
            <span className={`state ${x.verdict || ''}`}>{VERDICT[x.verdict] || x.result}</span>
          </div>
        ))}
      </div>
    )
  if (part === 'screens')
    return (
      <>
        {screens.length > 0 && (
          <section>
            <h2>Từng màn trên từng máy</h2>
            {screens.map(([name, all]) => (
              <div key={name}>
                <h3>{name}</h3>
                <div className={`devices${all[0].size?.[0] < all[0].size?.[1] ? ' upright' : ''}`}>
                  {all
                    .filter((x) => x.shot)
                    .map((x, n) => (
                      <figure key={n}>
                        <Pic
                          src={file(x.shot)}
                          rects={x.faults.map((f) => f.rect)}
                          alt={`${name} trên ${x.device || 'màn hiện tại'}`}
                        />
                        <figcaption>
                          {x.device || 'Màn hiện tại'}
                          <small className="block">
                            {x.faults.length
                              ? `${x.faults.length} chỗ có vấn đề`
                              : x.measured === false
                                ? 'plugin cũ, chỉ xem được nút có ra ngoài màn hình không'
                                : 'Ổn'}
                          </small>
                        </figcaption>
                      </figure>
                    ))}
                </div>
              </div>
            ))}
          </section>
        )}
        {d.changes && <Changes c={d.changes} folder={a.folder} />}
        {d.levels
          ?.filter((l) => l.map?.length)
          .map((l) => (
            <section key={l.scene}>
              <h2>Khu vực đã khám phá, {l.label || l.scene}</h2>
              <div className="spread">
                <LevelMap level={{ map: l.map, stops: l.stops?.map((s) => [s[0], s[2]]) }} />
                <p className="hint">
                  Camera trinh sát chụp quanh {l.seen} trên {l.spots} chỗ.{' '}
                  {l.walk ? '' : 'Chưa điều khiển được nhân vật đi bộ ở đây, nên chỉ có camera đi. '}Vòng tròn là chỗ
                  camera đã dừng.
                </p>
              </div>
            </section>
          ))}
        {m && (
          <section>
            <h2>Đã xem {m.models} model</h2>
            {m.idle > 0 && <p className="quiet">Bỏ qua {m.idle} file model và prefab mà game không dùng tới.</p>}
            <div className="shots">
              {m.shots.map((x) => (
                <figure key={x.file}>
                  <a href={file(x.file)} target="_blank" rel="noreferrer">
                    <img src={file(x.file)} alt="" loading="lazy" />
                  </a>
                  <figcaption>{x.asset.split('/').pop()}</figcaption>
                </figure>
              ))}
            </div>
          </section>
        )}
        <div className="more">
          {d.around?.length > 0 && (
            <details>
              <summary>Ảnh chụp quanh {d.around.length} chỗ</summary>
              {d.around.map((x, n) => (
                <div key={n}>
                  <h3>
                    Chỗ {n + 1}, {x.label}
                  </h3>
                  <div className="devices around">
                    {x.shots.map((f) => (
                      <Pic key={f} src={file(f)} alt={`Chỗ ${n + 1}, một hướng nhìn`} />
                    ))}
                  </div>
                </div>
              ))}
            </details>
          )}
        </div>
      </>
    )
  const ph = d.phone
  return (
    <>
      {ph && (
        <section>
          <h2>Trên {ph.name}</h2>
          <dl className="figures">
            {[
              [ph.opened, 'giây từ lúc mở tới lúc có hình'],
              [ph.memory?.[1], 'MB bộ nhớ, lúc nhiều nhất'],
              [ph.frames, 'khung hình đã xem từng khung'],
            ]
              .filter(([v]) => v != null)
              .map(([v, t]) => (
                <div key={t}>
                  <dd>{v.toLocaleString('vi-VN')}</dd>
                  <dt>{t}</dt>
                </div>
              ))}
          </dl>
          {ph.simulated && (
            <p className="hint">
              Đây là iPhone giả lập trên Mac. Hình ảnh, logic và chuyện game tự thoát thì đúng như máy thật; tốc độ và
              độ nóng thì không, nên không tính.
            </p>
          )}
        </section>
      )}
      {p && (
        <section>
          <h2>Tốc độ</h2>
          <dl className="figures">
            {[
              [p.game_p50 ?? p.p50, 'ms mỗi khung, thường gặp'],
              [p.game_p95 ?? p.p95, 'ms mỗi khung, lúc chậm'],
              [p.slow_total, 'lần khựng quá 50 ms'],
              [p.draw_calls, 'lệnh vẽ'],
              [p.triangles, 'tam giác'],
            ]
              .filter(([v]) => v != null)
              .map(([v, t]) => (
                <div key={t}>
                  <dd>{Math.round(v).toLocaleString('vi-VN')}</dd>
                  <dt>{t}</dt>
                </div>
              ))}
          </dl>
          {r.build.endsWith('-editor') && (
            <p className="hint">
              Đo trong Unity Editor nên nặng hơn máy thật. Dùng để so trước và sau khi sửa, không phải để biết FPS trên
              điện thoại.
            </p>
          )}
        </section>
      )}
    </>
  )
}

function Run({ name, attempt, against, projects }) {
  const [chosen, setPart] = useState(attempt ? 'log' : 'found')
  const probe = useApi(`/api/runs/${name}`),
    live = probe.data && LIVE.includes(probe.data.status),
    { data: r, error } = useApi(`/api/runs/${name}`, live ? 2000 : 0)
  if (!r)
    return (
      <>
        <Back />
        <Problem>{error}</Problem>
      </>
    )
  const p = projects.find((x) => x.id === r.project),
    titles = Object.fromEntries((p?.cases || []).map((c) => [c.id, c])),
    all = Object.entries(r.attempts)
      .flatMap(([c, list]) => list.map((a) => ({ ...a, case: c })))
      .filter((a) => titles[a.case]?.steps !== 0)
  const current = all.find((a) => String(a.id) === attempt) || all.find((a) => a.verdict === 'FAIL') || all[0],
    other = all.find((a) => String(a.id) === against)
  const told = ['test', 'models', 'watch'].includes(r.mode)
  const d = told && session(r)?.data,
    parts = [
      ['found', 'Vấn đề', r.found.length],
      ['screens', 'Hình ảnh', new Set((d?.screens || []).map((x) => x.screen)).size || d?.models?.models],
      ['tried', 'Đã thử', d?.missions?.length],
      ['log', 'Diễn biến', d ? -1 : 0],
    ].filter(([k, , n]) => n || k === 'found'),
    part = parts.some(([k]) => k === chosen) ? chosen : 'found',
    done = told && !live
  const link = (a, b) => `#/review/${name}/${a}${b ? `/${b}` : ''}`
  return (
    <article>
      <Back />
      {done ? (
        <Lead r={r} />
      ) : (
        <header className="top">
          <div>
            <h1>{named(r)}</h1>
            <p>
              {r.build.endsWith('-editor') ? 'Unity Editor' : r.build}. {STATUS[r.status]}
              {r.reason && `: ${r.reason}`}. {when(r.started)}
              {r.ended && `, ${took(r.started, r.ended)}`}
            </p>
          </div>
          {!live && (
            <a className="button" href={`/api/runs/${name}/report`} target="_blank" rel="noreferrer">
              Báo cáo đầy đủ
            </a>
          )}
        </header>
      )}
      {r.advice && !['test', 'models', 'watch'].includes(r.mode) && <p className="advice">{r.advice}</p>}
      {r.mode === 'goal' && r.cases[0]?.verdict === 'PASS' && r.goal.until?.length > 0 && (
        <div className="offer">
          <p>
            <b>ReproOwl đã tìm được đường.</b> Giữ lại thành ca cố định thì lần sau chạy lại đúng các bước này, không
            cần AI.
          </p>
          <Act
            kind="main"
            run={async () => {
              await api(`/api/runs/${name}/keep`, {})
              location.hash = '#/knowledge/drafts'
            }}
          >
            Giữ thành ca
          </Act>
        </div>
      )}
      {r.mode === 'learn' && !live && (
        <div className="offer">
          <p>
            <b>ReproOwl đã chơi thử xong.</b> Xem nó hiểu gì về game và các ca nó đề xuất.
          </p>
          <a className="button main" href="#/knowledge">
            Xem
          </a>
        </div>
      )}
      {r.summary.simulated_fault && (
        <p className="note">
          Bản này được cài sẵn lỗi <code>{r.summary.simulated_fault}</code> để thử chính ReproOwl.
        </p>
      )}
      {done && (
        <div className="tabbar">
          <div className="subtabs" role="tablist">
            {parts.map(([k, name, n]) => (
              <button type="button" role="tab" key={k} aria-selected={part === k} onClick={() => setPart(k)}>
                {name}
                {n > 0 && <small>{n}</small>}
              </button>
            ))}
          </div>
          <a href={`/api/runs/${name}/report`} target="_blank" rel="noreferrer">
            Báo cáo đầy đủ
          </a>
        </div>
      )}
      {(!done || part === 'found') &&
        (r.found.length > 0 ? (
          <Found all={r.found} />
        ) : (
          done && <Empty>Không tìm thấy vấn đề nào trong những gì đã thử.</Empty>
        ))}
      {done && part !== 'found' && <Told r={r} part={part} />}
      {!told && r.summary.issues.length > 0 && !r.found.length && (
        <section>
          <h2>Vấn đề</h2>
          <div className="lines">
            {r.summary.issues.map((i) => (
              <a className="issueline" key={i.issue_id} href={`#/issues/${i.issue_id}`}>
                <Verdict of={i.verdict} small />
                <span className={`sev ${i.severity}`}>{i.severity}</span>
                <span className="what">
                  <b>{i.title}</b>
                  <small>
                    {i.case}
                    {i.valid_retries > 0 && `, lặp lại ${i.reproduced}/${i.valid_retries} lần`}
                  </small>
                </span>
                <span className="state">{ISSUE[i.status]}</span>
              </a>
            ))}
          </div>
        </section>
      )}
      {!['test', 'models', 'recheck', 'watch'].includes(r.mode) && (
        <section>
          <h2>Từng ca</h2>
          <ul className="caselist">
            {r.cases.map((c) => (
              <li key={c.id}>
                <Verdict of={c.verdict} />
                <div>
                  <b>{caseName(c.id)}</b> {titles[c.id]?.title}
                  {titles[c.id]?.skip && <small className="block">{titles[c.id].skip}</small>}
                  {(r.attempts[c.id] || []).some((a) => a.reason) && !titles[c.id]?.skip && (
                    <small className="block">{r.attempts[c.id].find((a) => a.reason).reason}</small>
                  )}
                  {titles[c.id]?.steps !== 0 && (
                    <span className="tries">
                      {(r.attempts[c.id] || []).map((a, n) => (
                        <a key={a.id} href={link(a.id)} className={current?.id === a.id ? 'on' : ''}>
                          lượt {n + 1}
                          {a.verdict && a.verdict !== c.verdict ? ` (${a.verdict})` : ''}
                        </a>
                      ))}
                    </span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
      {current && r.mode !== 'models' && (!done || part === 'log') && (
        <section>
          <div className="heading">
            <h2>
              Diễn biến {caseName(current.case)}, lượt{' '}
              {r.attempts[current.case].findIndex((a) => a.id === current.id) + 1}
            </h2>
            <label>
              So với
              <select
                value={other?.id || ''}
                onChange={(e) => {
                  location.hash = link(current.id, e.target.value)
                }}
              >
                <option value="">không so</option>
                {all
                  .filter((a) => a.id !== current.id)
                  .map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.case}, lượt {r.attempts[a.case].findIndex((x) => x.id === a.id) + 1}
                    </option>
                  ))}
              </select>
            </label>
          </div>
          <Timeline key={`${current.id}-${other?.id}`} attempt={current} other={other} live={LIVE.includes(r.status)} />
        </section>
      )}
    </article>
  )
}

const pressed = ({ tap, hold, drag, beat, back, pause, home, relaunch }) =>
  tap
    ? `Chạm ${tap.ui}`
    : hold
      ? `Giữ ${hold.ui} ${hold.seconds} giây`
      : drag
        ? 'Vuốt'
        : beat
          ? `Chạm theo nhịp, mỗi ${beat.every} giây, trong ${beat.seconds} giây`
          : back
            ? 'Bấm nút Back'
            : home
              ? 'Bấm Home rồi quay lại'
              : relaunch
                ? 'Tắt hẳn rồi mở lại'
                : pause
                  ? `Chờ ${pause} giây`
                  : ''

const SAID = {
  launch: () => 'Mở game',
  hello: (e) => `Game đã nối: Unity ${e.unity}, ${e.viewport?.join('×')}`,
  step: (e) => {
    const [k, v] = Object.entries(e.step)[0]
    return `Bước ${e.n}: ${k} ${v?.goal || v?.ui || v?.object || v?.rule || v?.key || (typeof v === 'string' ? v : '')}`
  },
  think: (e) => e.error || `${e.why} → ${said(e.do)}. ${outcome(e.effect)}${e.odd ? `. Thấy lạ: ${e.odd}` : ''}`,
  act: (e) => (!e.op ? pressed(e) : `${e.op} ${e.target_hint || e.object || e.key || e.name || ''}`),
  result: (e) => `${e.status === 'handled' ? 'Trúng' : e.status} ${e.hit || ''}`,
  state: (e) =>
    Object.entries(e.changed)
      .map(([k, v]) => `${k} = ${show(v)}`)
      .join(', '),
  log: (e) => e.message,
  event: (e) => e.name,
  ask_again: () => 'Không nghe trả lời, hỏi lại',
  left_by_back_key: () => 'Phím Back thoát game, ReproOwl mở lại',
  told: (e) => `Bạn nhắn: ${e.text}`,
  held: () => 'Bạn tạm dừng',
  goes_on: () => 'Chạy tiếp',
  person_plays: () => 'Bạn cầm máy chơi',
  person: (e) => `Bạn ${e.did}`,
  enough: () => 'Bạn kết thúc sớm',
  drill: (e) => `Phép thử ${e.kind} không làm được: ${e.refused}`,
  bad_message: (e) => `Gói tin sai: ${e.problem}`,
}
const shotName = (s) => {
  const n = s.replace('.png', ''),
    m = n.match(/^(play-end|explore-end|seen|odd|look|stuck|end)-?(\d+)?$/)
  return m
    ? `${{ 'play-end': 'Lúc kết thúc', 'explore-end': 'Lúc kết thúc', end: 'Lúc kết thúc', seen: 'Màn', odd: 'Chỗ lạ', look: 'Nhìn kỹ', stuck: 'Chỗ dừng' }[m[1]]}${m[2] ? ` ${m[2]}` : ''}`
    : n
}
const FILTERS = { think: 'AI nghĩ gì', all: 'Tất cả', step: 'Bước', act: 'Thao tác', state: 'Trạng thái', log: 'Log' }

function Timeline({ attempt, other, live }) {
  const a = useApi(`/api/attempts/${attempt.id}/timeline`, live ? 3000 : 0),
    b = useApi(other ? `/api/attempts/${other.id}/timeline` : null)
  const [chosen, setFilter] = useState(''),
    [open, setOpen] = useState(null)
  if (!a.data) return <Problem>{a.error}</Problem>
  const thinks = a.data.items.some((e) => e.kind === 'think'),
    filter = chosen || (thinks ? 'think' : 'all')
  const steps = a.data.items.filter((e) => e.kind === 'step'),
    marks = attempt.checks.map((c) => ({
      t: steps.find((s) => s.n === c.step)?.t ?? 0,
      tone: c.verdict.toLowerCase(),
      step: c.step,
    }))
  const shots = a.data.shots,
    shot = shots.includes(open)
      ? open
      : attempt.checks.find((c) => c.shot && (c.verdict === 'FAIL' || c.verdict === 'REVIEW'))?.shot || shots[0]
  const bare = (s) => s?.replace(/^\d+-/, ''),
    twin = b.data?.shots.find((s) => bare(s) === bare(shot))
  const rows = a.data.items.filter(
    (e) => filter === 'all' || e.kind === filter || (filter === 'act' && e.kind === 'result'),
  )
  const pick = (m) => {
    const c = attempt.checks.find((x) => x.step === m.step)
    if (c?.shot) setOpen(c.shot)
  }
  return (
    <>
      <Problem>{b.error}</Problem>
      {shot ? (
        <>
          <div className={other ? 'pair' : 'single'}>
            <figure>
              <a href={`/files/${a.data.folder}/${shot}`} target="_blank" rel="noreferrer">
                <img className="shot" src={`/files/${a.data.folder}/${shot}`} alt={`Ảnh ${shot}`} />
              </a>
              {other && (
                <figcaption>
                  {attempt.case}: {shot}
                </figcaption>
              )}
            </figure>
            {other && (
              <figure>
                {twin ? (
                  <>
                    <a href={`/files/${b.data.folder}/${twin}`} target="_blank" rel="noreferrer">
                      <img className="shot" src={`/files/${b.data.folder}/${twin}`} alt={`Ảnh ${twin}`} />
                    </a>
                    <figcaption>
                      {other.case}: {twin}
                    </figcaption>
                  </>
                ) : (
                  <Empty>{other.case} không chụp ảnh cùng tên ở chỗ này.</Empty>
                )}
              </figure>
            )}
          </div>
          <div className="thumbs">
            {shots.map((s) => (
              <button type="button" key={s} className={s === shot ? 'on' : ''} onClick={() => setOpen(s)}>
                <img src={`/files/${a.data.folder}/${s}`} alt="" loading="lazy" />
                <span>{shotName(bare(s))}</span>
              </button>
            ))}
          </div>
        </>
      ) : (
        <Empty>Lượt này không có ảnh.</Empty>
      )}
      {attempt.checks.length > 0 && (
        <ul className="checks">
          {attempt.checks.map((c, n) => (
            <li key={n}>
              <Verdict of={c.verdict} />
              <div>
                {c.text || c.rule}{' '}
                <small>
                  {c.rule}, bước {c.step}
                </small>
                {c.verdict !== 'PASS' && <Seen expected={c.expected} observed={c.observed} />}
              </div>
              {c.shot && (
                <button type="button" className="link" onClick={() => setOpen(c.shot)}>
                  xem ảnh
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {thinks ? null : <FrameChart perf={a.data.perf} marks={marks} onPick={pick} />}
      <div className="segments" role="group" aria-label="Lọc diễn biến">
        {Object.entries(FILTERS)
          .filter(([k]) => k !== 'think' || thinks)
          .map(([k, v]) => (
            <button type="button" key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>
              {v}
            </button>
          ))}
      </div>
      {rows.length ? (
        <ol className="events">
          {rows.map((e, n) => (
            <li key={n} className={`${e.kind} ${e.level || ''}`}>
              <time>{e.t.toFixed(1)}</time>
              <span>{(SAID[e.kind] || ((x) => x.kind))(e)}</span>
            </li>
          ))}
        </ol>
      ) : (
        <Empty>Không có gì thuộc loại này.</Empty>
      )}
    </>
  )
}
