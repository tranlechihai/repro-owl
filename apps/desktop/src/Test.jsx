import { useEffect, useState } from 'react'
import { KIND, LIVE, STATUS, api, named, overall, show, took, useApi, when } from './api.js'
import { Act, Eye, LevelMap, Verdict } from './parts.jsx'

export function RunLine({ r, thumb }) {
  const live = LIVE.includes(r.status)
  return (
    <a className="runline" href={live ? '#/test' : `#/review/${r.run_id}`}>
      {thumb && <span className="thumb">{r.shot ? <img src={r.shot} alt="" loading="lazy" /> : null}</span>}
      <span className="what">
        <b>{named(r)}</b>
        <small>
          {r.build.endsWith('-editor') ? 'Unity Editor' : r.build}, {when(r.created)}
          {r.ended && r.started ? `, ${took(r.started, r.ended)}` : ''}
        </small>
      </span>
      {live || r.status !== 'COMPLETED' ? (
        <span className={`state ${live ? 'going' : ''}`}>{STATUS[r.status]}</span>
      ) : (
        <Verdict of={overall(r)} />
      )}
    </a>
  )
}

const LOOK = { ui: 'Giao diện', perf: 'Hiệu năng', look: 'Hình ảnh' }
const kept = (key, or) => {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? or
  } catch {
    return or
  }
}
const keep = (key, v) => localStorage.setItem(key, JSON.stringify(v))
const short = (n) => n.replace('Apple ', '').replace(' generation', '')

export default function Test({ game, runs, editor, ai, reload }) {
  const live = useApi('/api/live', 900),
    going = live.data?.length > 0
  const waiting = runs.filter((r) => r.status === 'QUEUED').reverse(),
    mine = runs.filter((r) => r.project === game.id && !LIVE.includes(r.status))
  const last = mine.find((r) => r.status === 'COMPLETED' && r.mode !== 'recheck') || mine[0],
    before = mine.filter((r) => going || r !== last)
  const again = () => {
      reload()
      live.reload()
    },
    compose = <Compose game={game} editor={editor} ai={ai} again={again} />
  return (
    <article>
      {!going && (
        <header className="top">
          <div>
            <h1>Test {game.title}</h1>
            <Where editor={editor} game={game} />
          </div>
        </header>
      )}
      {live.data?.map((j) => (
        <Room key={j.run_id} j={j} again={again} />
      ))}
      {waiting.length > 0 && (
        <section>
          <h2>Đang chờ tới lượt</h2>
          <div className="lines">
            {waiting.map((r) => (
              <div className="queued" key={r.run_id}>
                <RunLine r={r} />
                <Act
                  kind="quiet"
                  run={async () => {
                    await api(`/api/runs/${r.run_id}/stop`, { reason: 'Bỏ khỏi hàng chờ' })
                    reload()
                  }}
                >
                  Bỏ
                </Act>
              </div>
            ))}
          </div>
        </section>
      )}
      {going ? (
        <details className="later-on">
          <summary>Xếp thêm một lượt test</summary>
          {compose}
        </details>
      ) : (
        compose
      )}
      {last && !going && <Latest r={last} />}
      {before.length > 0 && (
        <section>
          <div className="heading">
            <h2>Các lần trước</h2>
            {mine.length > 6 && <a href="#/review">Xem tất cả</a>}
          </div>
          <div className="lines">
            {before.slice(0, 6).map((r) => (
              <RunLine key={r.run_id} r={r} thumb />
            ))}
          </div>
        </section>
      )}
    </article>
  )
}

/** One question, what kind of test, and one button. Everything else has a sensible value and stays folded until it is wanted. */
function Compose({ game, editor, ai, again }) {
  const [kind, setKind] = useState(kept('kind', 'quick')),
    [wish, setWish] = useState(''),
    [quick, setQuick] = useState(kept('minutes', 8)),
    [long, setLong] = useState(kept('long', 20)),
    [checks, setChecks] = useState(kept('checks', Object.keys(LOOK))),
    [open, setOpen] = useState(false)
  const [freeze, setFreeze] = useState(kept('freeze', 'auto')),
    [picked, setPicked] = useState(kept('phones', null)),
    [place, setPlace] = useState(''),
    [shapes, setShapes] = useState(kept('shapes', true)),
    [repeat, setRepeat] = useState(kept('repeat', true))
  const way = useApi(`/api/journey?project=${game.id}`, 6000),
    j = way.data
  const builds = game.builds.filter((b) => !b.id.endsWith('-editor')),
    here = place || (editor ? 'editor' : builds[0]?.id || ''),
    inEditor = here === 'editor',
    onPhone = !inEditor && !!builds.find((b) => b.id === here)?.phone,
    ready = ai?.state === 'ready',
    next = j?.stretches?.find((s) => s.next)
  const phones = picked || editor?.suggested || [],
    all = editor?.devices.map((d) => d.name) || [],
    mode = onPhone ? 'quick' : kind,
    whole = mode === 'whole',
    minutes = whole ? long : quick
  const setMinutes = (n) => {
      ;(whole ? setLong : setQuick)(n)
      keep(whole ? 'long' : 'minutes', n)
    },
    setPhones = (p) => {
      setPicked(p)
      keep('phones', p)
    }
  const flip = (c) => {
    const now = checks.includes(c) ? checks.filter((x) => x !== c) : [...checks, c]
    setChecks(now)
    keep('checks', now)
  }
  const go = async () => {
    await api('/api/test', {
      project_id: game.id,
      wish: mode === 'quick' ? wish : '',
      journey: whole,
      minutes: mode === 'watch' ? 60 : minutes,
      checks,
      freeze,
      shapes,
      repeat,
      models: mode === 'models',
      watch: mode === 'watch',
      devices: inEditor ? phones.filter((p) => all.includes(p)) : [],
      ...(inEditor ? {} : { build_id: here }),
    })
    setWish('')
    again()
  }
  if (!here)
    return (
      <div className="offer">
        <p>
          <b>Chưa có chỗ để chơi.</b> Mở project trong Unity đã gắn plugin ReproOwl, hoặc thêm file .apk, .ipa ở mục
          thêm game.
        </p>
        <a className="button main" href="#/setup">
          Xem cách gắn
        </a>
      </div>
    )
  const kinds = {
    quick: ['Thử nhanh', 'AI tự chọn điều đáng thử, hoặc theo lời bạn'],
    whole: ['Cả game', j?.all ? `Đã qua ${j.reached} trên ${j.all} chặng` : 'Đi từng chặng, từ đầu tới cuối'],
    models: ['Model 3D', 'Soi từng model trong project'],
    watch: ['Bạn tự chơi', 'Bạn cầm máy, ReproOwl ghi lỗi'],
  }
  const plays = mode === 'quick' || whole,
    options = mode !== 'models'
  const plan = [
    mode !== 'watch' && `${minutes} phút`,
    inEditor
      ? 'trong Unity Editor'
      : onPhone
        ? builds.find((b) => b.id === here).phone === 'ios'
          ? 'trên iPhone giả lập'
          : 'trên điện thoại Android'
        : `bản build ${here}`,
    plays && inEditor && checks.includes('ui') && `${phones.length} máy`,
  ]
    .filter(Boolean)
    .join(', ')
  const blocked = onPhone ? !ready : whole ? !ready || !next : mode === 'models' ? !editor : false
  return (
    <>
      {ai && !ready && (
        <div className="offer">
          <p>
            <b>Chưa nối AI.</b>{' '}
            {onPhone
              ? 'Bản build trên điện thoại không có plugin, nên cần AI biết nhìn ảnh thì mới chơi được.'
              : 'ReproOwl vẫn tự đi, tự bấm và đo được. Nối AI thì nó mới hiểu luật game và soi được chỗ phi lý trong ảnh.'}
          </p>
          <a className="button" href="#/ai">
            Nối AI
          </a>
        </div>
      )}
      <section className="compose">
        {!onPhone && (
          <fieldset className="kinds">
            <legend className="sr">Kiểu test</legend>
            {Object.entries(kinds).map(([k, [name, about]]) => (
              <label key={k} className={kind === k ? 'on' : ''}>
                <input
                  type="radio"
                  name="kind"
                  className="sr"
                  checked={kind === k}
                  onChange={() => {
                    setKind(k)
                    keep('kind', k)
                  }}
                />
                <b>{name}</b>
                <small>{about}</small>
              </label>
            ))}
          </fieldset>
        )}
        <div className="ask">
          {mode === 'quick' && (
            <textarea
              rows="3"
              maxLength="600"
              value={wish}
              aria-label="Muốn thử gì"
              disabled={ai && !ready}
              placeholder={
                ai && !ready
                  ? 'Nối AI rồi mới giao việc bằng lời được.'
                  : 'Muốn thử gì? Ví dụ: vừa sửa cửa hàng, thử mua khi không đủ tiền. Để trống thì ReproOwl tự chọn.'
              }
              onChange={(e) => setWish(e.target.value)}
            />
          )}
          {whole &&
            (!j ? null : !j.all ? (
              <p>
                Chưa có bản đồ game. AI sẽ đọc tài liệu và scene trong project để tự viết kịch bản từ đầu tới cuối.{' '}
                <a href="#/knowledge">Lập bản đồ</a>
              </p>
            ) : (
              <>
                <p>
                  {next ? (
                    <>
                      Chặng kế tiếp: <b>{next.title}</b>. Hết giờ thì dừng, lần sau chơi tiếp từ đó.
                    </>
                  ) : (
                    'Mọi chặng đều đã đi qua.'
                  )}
                </p>
                <a className="chapters" href="#/knowledge" aria-label="Xem cả hành trình">
                  {Object.entries(Object.groupBy(j.stretches, (s) => s.chapter)).map(([name, list]) => (
                    <span key={name} style={{ flexGrow: list.length }}>
                      <span className="ticks">
                        {list.map((s) => (
                          <i key={s.id} className={s === next ? 'next' : s.status} title={s.title} />
                        ))}
                      </span>
                      <small>{name}</small>
                    </span>
                  ))}
                </a>
              </>
            ))}
          {mode === 'models' && (
            <p>
              {editor
                ? 'ReproOwl mở từng model trong Unity, chụp bốn phía, đo kích thước, tìm mặt thủng, mảnh rời, texture thiếu và animation lỗi.'
                : 'Cần mở project trong Unity thì mới soi được model.'}
            </p>
          )}
          {mode === 'watch' && (
            <p>
              Bạn chơi như bình thường. ReproOwl đứng sau ghi lại hình chớp, lỗi console, chỗ giật và các bước để làm
              lại lỗi.
            </p>
          )}
        </div>
        <div className="foot">
          {options ? (
            <button type="button" className="quiet" aria-expanded={open} onClick={() => setOpen(!open)}>
              {plan}
              <u>{open ? 'Thu gọn' : 'Đổi'}</u>
            </button>
          ) : (
            <span />
          )}
          <Act kind="main" run={go} disabled={blocked || minutes < 1}>
            {
              {
                quick: 'Bắt đầu test',
                whole: j?.reached ? 'Chơi tiếp' : 'Chơi từ đầu',
                models: 'Soi model',
                watch: 'Bắt đầu chơi',
              }[mode]
            }
          </Act>
        </div>
        {open && options && (
          <div className="options">
            <div>
              <b>Chơi ở</b>
              <select aria-label="Chơi ở" value={here} onChange={(e) => setPlace(e.target.value)}>
                {editor && <option value="editor">Unity Editor đang mở</option>}
                {builds.map((b) => (
                  <option key={b.id} value={b.id}>
                    Bản build {b.id}
                  </option>
                ))}
              </select>
            </div>
            {plays && (
              <div>
                <b>Thời gian</b>
                <label className="inline">
                  <input
                    type="number"
                    min="1"
                    max="120"
                    value={minutes}
                    aria-label="Số phút"
                    onChange={(e) => setMinutes(+e.target.value)}
                  />
                  phút
                </label>
              </div>
            )}
            <div>
              <b>Để ý</b>
              <div className="chips">
                {Object.entries(LOOK).map(([k, v]) => (
                  <button
                    type="button"
                    className="chip"
                    key={k}
                    aria-pressed={checks.includes(k)}
                    onClick={() => flip(k)}
                  >
                    {v}
                  </button>
                ))}
                <small>Logic và Console thì luôn để ý</small>
              </div>
            </div>
            {plays && inEditor && editor && checks.includes('ui') && (
              <div>
                <b>Trên máy</b>
                <div className="chips">
                  {[...new Set([...(editor.suggested || []), ...phones])].map((n) => (
                    <button
                      type="button"
                      className="chip"
                      key={n}
                      aria-pressed={phones.includes(n)}
                      onClick={() => setPhones(phones.includes(n) ? phones.filter((p) => p !== n) : [...phones, n])}
                    >
                      {short(n)}
                    </button>
                  ))}
                  <select
                    aria-label="Thêm máy"
                    value=""
                    onChange={(e) => e.target.value && setPhones([...phones, e.target.value])}
                  >
                    <option value="">Thêm máy</option>
                    {all
                      .filter((n) => !phones.includes(n))
                      .sort()
                      .map((n) => (
                        <option key={n}>{n}</option>
                      ))}
                  </select>
                </div>
              </div>
            )}
            {plays && !inEditor && checks.includes('ui') && (
              <div>
                <b>Màn hình</b>
                <label className="tick">
                  <input
                    type="checkbox"
                    checked={shapes}
                    onChange={(e) => {
                      setShapes(e.target.checked)
                      keep('shapes', e.target.checked)
                    }}
                  />
                  {onPhone
                    ? 'Mở lại trên máy nhỏ và máy tính bảng, thêm khoảng 3 phút'
                    : 'Mở lại ở 4 dáng màn hình, thêm khoảng 2 phút'}
                </label>
              </div>
            )}
            {plays && ready && !onPhone && (
              <div>
                <b>Lúc AI nghĩ</b>
                <select
                  aria-label="Lúc AI nghĩ"
                  value={freeze}
                  onChange={(e) => {
                    setFreeze(e.target.value)
                    keep('freeze', e.target.value)
                  }}
                >
                  <option value="auto">Tự dừng game khi cần</option>
                  <option value="always">Luôn dừng game</option>
                  <option value="never">Game vẫn chạy</option>
                </select>
              </div>
            )}
            <div>
              <b>Test xong</b>
              <label className="tick">
                <input
                  type="checkbox"
                  checked={repeat}
                  onChange={(e) => {
                    setRepeat(e.target.checked)
                    keep('repeat', e.target.checked)
                  }}
                />
                Tự làm lại từng lỗi mới 3 lần, rút ngắn các bước và quay clip (tối đa 5 lỗi)
              </label>
            </div>
          </div>
        )}
      </section>
      <Auto game={game} />
    </>
  )
}

function Latest({ r }) {
  const { data: d } = useApi(`/api/runs/${r.run_id}`),
    said =
      d &&
      Object.values(d.attempts)
        .flat()
        .find((a) => a.data.summary)?.data.summary,
    n = d?.found.filter((f) => !['closed', 'not_seen'].includes(f.status)).length
  return (
    <section>
      <h2>Lần test gần nhất</h2>
      <a className="latest dark" href={`#/review/${r.run_id}`}>
        <span className="big">{r.shot && <img src={r.shot} alt="" />}</span>
        <span>
          <small>
            {r.build.endsWith('-editor') ? 'Unity Editor' : `Bản build ${r.build}`}, {when(r.created)}
            {r.ended && `, ${took(r.started, r.ended)}`}
          </small>
          <b>{said?.headline || named(r)}</b>
          {n > 0 ? (
            <span className="tally">
              <b>{n}</b> vấn đề cần xem
            </span>
          ) : (
            d && <Verdict of={overall(r)} />
          )}
        </span>
      </a>
    </section>
  )
}

/** Testing by itself after the code changed. Off until someone wants it. */
function Auto({ game }) {
  const { data, reload } = useApi(`/api/coverage?project=${game.id}`, 5000),
    a = data?.auto
  if (!a || !game.source) return null
  return (
    <label className="auto">
      <input
        type="checkbox"
        role="switch"
        checked={a.on}
        onChange={async (e) => {
          await api('/api/prefs', { project_id: game.id, auto: e.target.checked, minutes: a.minutes })
          reload()
        }}
      />
      <span>
        <b>Tự test khi code đổi</b>
        <small>
          {a.on
            ? a.says || 'Đang xem file'
            : `Chờ sửa xong và bạn rời máy một phút, rồi thử đúng phần vừa đổi trong ${a.minutes} phút.`}
        </small>
      </span>
    </label>
  )
}

/** Said only when it matters: the menu already shows that all is well. */
function Where({ editor, game }) {
  if (!editor && game.builds[0]?.phone)
    return (
      <p className="where">
        <i className="dot good" />
        {game.builds[0].phone === 'ios'
          ? 'ReproOwl tự mở iPhone giả lập, cài bản build vào, nhìn màn hình và chơi. Không cần mở Unity.'
          : 'ReproOwl chơi trên điện thoại Android đang cắm vào máy này, hoặc tự mở máy Android giả lập. Không cần mở Unity.'}
      </p>
    )
  const says = !editor
    ? ['', 'Unity Editor chưa mở, nên sẽ chơi trên bản build']
    : editor.errors
      ? ['bad', `Code đang lỗi biên dịch: ${editor.errors.slice(0, 140)}`]
      : editor.state === 'playing' && !editor.mine
        ? ['warn', 'Bạn đang Play. Dừng Play thì AI mới vào chơi được']
        : editor.mine
          ? ['good', 'AI đang chơi trong Unity Editor']
          : editor.state === 'ready'
            ? ['good', `Unity đang mở scene ${editor.scene || 'chưa đặt tên'}`]
            : ['warn', 'Unity đang biên dịch']
  return (
    <p className="where">
      <i className={`dot ${says[0]}`} />
      {says[1]}
    </p>
  )
}

const KINDS = {
  test: 'ReproOwl tự chọn điều đáng thử',
  models: 'Soi model 3D',
  learn: 'AI làm quen với game',
  watch: 'Bạn chơi, ReproOwl ghi lỗi',
}

/** Everything that goes on in one game at this moment. */
function Room({ j, again }) {
  const [tick, setTick] = useState(0),
    [shape, setShape] = useState(16 / 9),
    tall = shape < 1,
    [text, setText] = useState('')
  useEffect(() => {
    const t = setInterval(() => setTick((n) => n + 1), 700)
    return () => clearInterval(t)
  }, [])
  const yours = j.hands === 'person',
    began = Object.keys(j.facts).length > 0,
    steers = (j.steers || j.mode === 'watch') && began
  const facts = Object.entries(j.facts).filter(([, v]) => v !== '' && v !== null),
    thoughts = [...j.thoughts].reverse(),
    found = [...j.found].reverse(),
    more = j.level || j.wall?.length > 0
  const steer = (what) => async () => {
    await api(`/api/runs/${j.run_id}/steer/${what}`, {})
    again()
  }
  const tell = async () => {
    await api(`/api/runs/${j.run_id}/tell`, { text })
    setText('')
    again()
  }
  const caught = (
    <div>
      <h3>{found.length ? `Đã thấy ${found.length} vấn đề` : 'Chưa thấy vấn đề nào'}</h3>
      {found.length > 0 && (
        <ul className="caught">
          {found.slice(0, 8).map((f, n) => (
            <li key={n}>
              <span className={`sev ${f.severity}`}>{f.severity}</span>
              <span>
                {f.title.slice(0, 90)}
                <small>
                  {' '}
                  {KIND[f.kind]}
                  {!f.sure && ', nghi ngờ'}
                </small>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
  return (
    <section className={`room dark${tall ? ' tall' : ''}`}>
      <header>
        <div>
          <h1>{j.title || KINDS[j.mode] || j.run_id}</h1>
          <small>
            {j.editor ? 'Unity Editor' : `Bản ${j.build}`}, {took(j.started)}.{' '}
            {j.step.replace(/^[A-Z-]+ · /, '') || 'Chuẩn bị'}
            {j.frozen && !j.held && ', game đang dừng chờ AI'}
          </small>
        </div>
        <div className="controls">
          {steers &&
            j.steers &&
            (yours ? (
              <Act kind="main" run={steer('go')}>
                Trả lại cho {j.ai ? 'AI' : 'ReproOwl'}
              </Act>
            ) : (
              <>
                <Act kind={j.held ? 'main' : ''} run={steer(j.held ? 'go' : 'hold')}>
                  {j.held ? 'Chạy tiếp' : 'Tạm dừng'}
                </Act>
                {j.can.includes('hands') && <Act run={steer('hands')}>Để tôi chơi</Act>}
              </>
            ))}
          {steers && !['goal', 'learn'].includes(j.mode) && (
            <Act kind={j.mode === 'watch' ? 'main' : ''} run={steer('finish')}>
              Xem kết quả luôn
            </Act>
          )}
          <Act
            kind="danger"
            run={async () => {
              await api(`/api/runs/${j.run_id}/stop`, { reason: 'Dừng từ giao diện' })
              again()
            }}
          >
            Hủy
          </Act>
        </div>
      </header>
      <div className="floor">
        <div className="stage" style={{ aspectRatio: shape }}>
          {j.picture ? (
            <img
              src={`${j.picture}?${tick}`}
              alt="Màn hình game lúc này"
              onLoad={(e) => setShape(e.target.naturalWidth / e.target.naturalHeight)}
            />
          ) : (
            <span>{j.mode === 'models' ? 'Đang xem từng model' : began ? 'Chưa có ảnh' : 'Đang mở game'}</span>
          )}
        </div>
        {j.lanes?.length > 0 ? (
          <ul className="lanes" aria-label="Những việc đang chạy cùng lúc">
            {j.lanes.map((l) => (
              <li key={l.id}>
                <Eye on={l.on} />
                <p>
                  <b>{l.name}</b>
                  <span>
                    {l.of ? `${l.done}/${l.of}` : l.done.toLocaleString('vi-VN')} {l.unit}
                  </span>
                </p>
                <small>
                  {l.doing}
                  {l.more && `, ${l.more}`}
                </small>
                {l.of > 0 && <progress value={l.done} max={l.of} aria-label={l.name} />}
              </li>
            ))}
            {tall && <li className="tail">{caught}</li>}
          </ul>
        ) : (
          caught
        )}
      </div>
      {j.talk.length > 0 && (
        <ul className="talk">
          {j.talk.map((t, n) => (
            <li key={n} className={t.who}>
              {t.text}
            </li>
          ))}
        </ul>
      )}
      {steers && j.ai && !yours && j.steers && (
        <form
          className="saying"
          onSubmit={(e) => {
            e.preventDefault()
            if (text.trim()) tell()
          }}
        >
          <input
            type="text"
            maxLength="600"
            value={text}
            onChange={(e) => setText(e.target.value)}
            aria-label="Nhắn AI đang chơi"
            placeholder="Nhắn AI: thử mua khi hết tiền, hoặc chỉ nó cách chơi"
          />
          <Act run={tell} disabled={!text.trim()}>
            Gửi
          </Act>
        </form>
      )}
      {(more || (j.lanes?.length > 0 && !tall)) && (
        <div className="under">
          <div>
            {j.wall?.length > 0 && (
              <>
                <h3>Camera trinh sát vừa chụp</h3>
                <div className="wall">
                  {j.wall.slice(-18).map((w) => (
                    <a key={w} href={w} target="_blank" rel="noreferrer">
                      <img src={w} alt="" loading="lazy" />
                    </a>
                  ))}
                </div>
              </>
            )}
            {j.lanes?.length > 0 && !tall && caught}
          </div>
          {j.level && (
            <div>
              <h3>Khu vực đã khám phá</h3>
              <LevelMap level={j.level} />
            </div>
          )}
        </div>
      )}
      {(thoughts.length > 0 || facts.length > 0) && (
        <div className="more">
          {thoughts.length > 0 && (
            <details>
              <summary>Người chơi đang nghĩ gì</summary>
              <ol className="thoughts">
                {thoughts.map((t) => (
                  <li key={t.n}>
                    {t.why}
                    {t.do && (
                      <small>
                        {said(t.do)}. {outcome(t.effect)}
                      </small>
                    )}
                  </li>
                ))}
              </ol>
            </details>
          )}
          {facts.length > 0 && (
            <details className="facts">
              <summary>Số liệu đọc từ game ({facts.length})</summary>
              <dl>
                {facts.map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{show(v)}</dd>
                  </div>
                ))}
              </dl>
            </details>
          )}
        </div>
      )}
    </section>
  )
}

/** What the AI did, in the reader's language. The model works with English action names. */
const WAY = { left: 'sang trái', right: 'sang phải', up: 'lên', down: 'xuống' }
export const said = (d = '') =>
  d
    .replace(/^wait 2 seconds and watch$/, 'Chờ 2 giây và quan sát')
    .replace(/^wait\b.*/, 'Chờ và quan sát')
    .replace(/^back\b.*/, 'Bấm nút Back của máy')
    .replace(/^beat /, 'Chạm theo nhịp: ')
    .replace(/^pulse /, 'Giữ và thả theo nhịp: ')
    .replace(/^hold (?!the )/, 'Giữ ')
    .replace(/^swipe (?!left|right|up|down)/, 'Vuốt ')
    .replace(/^tap the middle of the screen.*/, 'Chạm giữa màn hình')
    .replace(/^press and hold button (\S+)/, 'Giữ nút $1')
    .replace(/^press button (\S+)/, 'Bấm nút $1')
    .replace(/^press the (\S+) key.*/, 'Nhấn phím $1')
    .replace(/^tap /, 'Chạm ')
    .replace(/^use /, 'Dùng ')
    .replace(/^swipe (left|right|up|down).*/, (_, w) => `Vuốt ${WAY[w]}`)
    .replace(/^hold the (\S+) key.*/, 'Giữ phím $1')
    .replace(/^drag (.*) (left|right|up|down)$/, (_, p, w) => `Kéo ${p} ${WAY[w]}`)
    .replace(/^drag (.*) onto (.*)$/, 'Kéo $1 vào $2')
    .replace(/^touch /, 'Chạm ')
    .replace(/^walk to (.*), (\d+) m away$/, 'Đi tới $1, cách $2 m')
export const outcome = (e = '') =>
  e === 'nothing changed' || e === 'nothing visible changed'
    ? 'Không có gì đổi'
    : e === 'the screen changed'
      ? 'Màn hình có đổi'
      : e === 'the whole screen changed'
        ? 'Sang màn khác'
        : e === 'moved'
          ? 'Đã di chuyển'
          : e.startsWith('the game closed')
            ? 'Phím này thoát game, ReproOwl đã mở lại'
            : e
                .split('; ')
                .filter((p, _, all) => !p.startsWith('text.') || all.every((x) => x.startsWith('text.')))
                .slice(0, 4)
                .map((p) =>
                  p
                    .replace(/^text\.(?:[^:]*\/)?/, '')
                    .replace(/^([^:]+): None → /, '$1 hiện ')
                    .replace(/^([^:]+): .* → None$/, '$1 biến mất'),
                )
                .join(', ')
