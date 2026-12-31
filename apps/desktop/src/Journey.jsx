import { useState } from 'react'
import { api, useApi } from './api.js'
import { Act, Problem } from './parts.jsx'

const CAME = {
  new: 'Chưa đi',
  held: 'Đã qua, đúng thiết kế',
  reached: 'Đã qua, chưa kết luận được đúng sai',
  broken: 'Đã qua, có vấn đề',
  missed: 'Chưa qua được',
}

/** The whole game as one road, chapter by chapter: what was tested, what comes next, and how each stretch is played. */
export default function Journey({ game, ready }) {
  const { data: j, error, reload } = useApi(`/api/journey?project=${game.id}`, 6000),
    [open, setOpen] = useState(null)
  if (!j) return <Problem>{error}</Problem>
  const draw = async () => {
    await api('/api/journey', { project_id: game.id })
    reload()
  }
  if (!j.all)
    return (
      <section className="journey none">
        <div>
          <h2>Chưa có bản đồ</h2>
          <p className="hint">
            AI đọc tài liệu và scene trong project, tự viết kịch bản từ đầu tới cuối game, rồi chơi lần lượt từng chặng.
            Game dài thì chơi qua nhiều lượt, lượt sau nối tiếp lượt trước.
          </p>
        </div>
        <Act kind="main" run={draw} disabled={!ready || !game.source || j.drawing}>
          {j.drawing ? 'AI đang đọc game' : 'Lập bản đồ game'}
        </Act>
      </section>
    )
  const next = j.stretches.find((s) => s.next),
    chapters = Object.entries(Object.groupBy(j.stretches, (s) => s.chapter)),
    s = j.stretches.find((x) => x.id === open)
  const play = () => {
    localStorage.setItem('kind', '"whole"')
    location.hash = '#/test'
  }
  return (
    <section className="journey">
      <div className="heading">
        <div>
          <h2>
            Đã qua {j.reached} trên {j.all} chặng
          </h2>
          <p className="hint">
            {next ? (
              <>
                Kế tiếp: <b>{next.title}</b>.
              </>
            ) : (
              'Không còn chặng nào chờ.'
            )}
          </p>
        </div>
        <div className="row">
          <Act kind="quiet" run={draw} disabled={!ready || j.drawing}>
            {j.drawing ? 'AI đang đọc lại' : 'Lập lại bản đồ'}
          </Act>
          <button type="button" className="main" onClick={play} disabled={!ready || !next}>
            {j.reached ? 'Chơi tiếp' : 'Chơi từ đầu'}
          </button>
        </div>
      </div>
      {chapters.map(([name, all]) => (
        <div className="chapter" key={name}>
          <h3>
            {name}{' '}
            <small>
              {all.filter((x) => ['held', 'reached', 'broken'].includes(x.status)).length}/{all.length}
            </small>
          </h3>
          <ol className="road">
            {all.map((x) => (
              <li key={x.id}>
                <button
                  type="button"
                  className={`stop ${x.status}${x === next ? ' next' : ''}`}
                  aria-expanded={open === x.id}
                  aria-label={`${x.title}. ${CAME[x.status]}`}
                  onClick={() => setOpen(open === x.id ? null : x.id)}
                >
                  <i aria-hidden="true">{{ held: '✓', broken: '!', reached: '?' }[x.status] || x.n}</i>
                  <span>{x.title}</span>
                </button>
              </li>
            ))}
          </ol>
          {s && s.chapter === name && (
            <div className="told">
              <p>
                <b>{s.title}.</b> {CAME[s.status]}
                {s.run && (
                  <>
                    , <a href={`#/review/${s.run}`}>xem lượt {s.run}</a>
                  </>
                )}
                {s.note && `. ${s.note}`}
              </p>
              <dl>
                <div>
                  <dt>AI sẽ làm</dt>
                  <dd>{s.goal}</dd>
                </div>
                {s.done && (
                  <div>
                    <dt>Xong khi</dt>
                    <dd>{s.done}</dd>
                  </div>
                )}
                {s.right && (
                  <div>
                    <dt>Phải đúng</dt>
                    <dd>{s.right}</dd>
                  </div>
                )}
                <div>
                  <dt>Lấy từ</dt>
                  <dd>{s.source}</dd>
                </div>
                {s.next && (
                  <div>
                    <dt>Vì sao chọn</dt>
                    <dd>{s.next}</dd>
                  </div>
                )}
              </dl>
              {s.times > 0 && (
                <Act
                  kind="quiet"
                  run={async () => {
                    await api(`/api/journey/${s.id}/again`, {})
                    reload()
                  }}
                >
                  Cho chơi lại từ chặng này
                </Act>
              )}
            </div>
          )}
        </div>
      ))}
    </section>
  )
}
