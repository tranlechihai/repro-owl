import { useState } from 'react'
import { api } from './api.js'
import { Act, Problem } from './parts.jsx'

const STEPS = ['Giao Claude', 'Claude xem và sửa', 'Test lại', 'Đã hết']
const AT = { waiting: 0, claude: 1, objected: 1, ready: 2, retest: 2, gone: 4 }
const NOW = {
  waiting: 'Đang xếp hàng chờ Claude',
  claude: 'Claude đang đọc code',
  ready: 'Đã sửa, chuẩn bị test lại',
  retest: 'ReproOwl đang làm lại đúng các bước cũ',
  gone: 'Test lại không còn thấy lỗi',
}
/** Claude puts names from the code between backticks. */
const words = (text) => text.split('`').map((part, n) => (n % 2 ? <code key={n}>{part}</code> : part))
const short = (says) => (says ? says[0].toLowerCase() + says.slice(1) : '')

/** In the list: where the loop stands, in a few words. */
export const standing = (l) =>
  l.asking
    ? 'chờ bạn trả lời'
    : l.stage === 'claude'
      ? 'Claude đang sửa'
      : l.working
        ? short(l.says || NOW[l.stage])
        : ''

/** One problem on its way: Claude fixes or disagrees, ReproOwl plays it again, and a person decides when it has to be. */
export function Loop({ id, loop, reload }) {
  const [text, setText] = useState('')
  const say = (what) => async () => {
    await api(`/api/issues/${id}/loop`, { do: what, note: text })
    setText('')
    reload()
  }
  const at = AT[loop.stage],
    disagrees = loop.stage === 'objected',
    changed = loop.files?.length > 0
  if (loop.stage === 'stopped' && !changed) return null
  return (
    <section className={`loop${loop.asking ? ' asking' : ''}`} aria-live="polite">
      {at !== undefined && (
        <ol className="path">
          {STEPS.map((name, n) => (
            <li
              key={name}
              className={n < at ? 'past' : n === at ? 'now' : ''}
              aria-current={n === at ? 'step' : undefined}
            >
              {name}
            </li>
          ))}
        </ol>
      )}
      <p className="now-at">
        <b>{loop.says || NOW[loop.stage]}</b>
        {loop.round > 1 && (
          <span>
            vòng {loop.round}/{loop.rounds}
          </span>
        )}
        {loop.stage === 'retest' && <a href={`#/review/${loop.run}`}>Xem lượt {loop.run}</a>}
      </p>
      {loop.said && (
        <blockquote>
          <b>Claude:</b> {words(loop.said)}
          {loop.cause && (
            <details>
              <summary>Nguyên nhân trong code</summary>
              <p>{words(loop.cause)}</p>
            </details>
          )}
        </blockquote>
      )}
      {changed && (
        <details>
          <summary>Xem {loop.files.length} file Claude đã sửa</summary>
          <pre className="diff">
            {loop.diff.split('\n').map((l, n) => (
              <span key={n} className={l[0] === '+' ? 'plus' : l[0] === '-' ? 'minus' : ''}>
                {l || ' '}
              </span>
            ))}
          </pre>
        </details>
      )}
      {loop.asking && (
        <label>
          Nói thêm với Claude, không bắt buộc
          <textarea rows="2" maxLength="1000" value={text} onChange={(e) => setText(e.target.value)} />
        </label>
      )}
      <div className="row">
        {loop.asking && (
          <Act kind={disagrees ? '' : 'main'} run={say('insist')}>
            {disagrees ? 'Vẫn sửa' : 'Cho Claude làm tiếp'}
          </Act>
        )}
        {loop.stage === 'yours' && <Act run={say('test_again')}>Test lại</Act>}
        {disagrees && <Act run={say('agree')}>Đồng ý, bỏ qua lỗi này</Act>}
        {loop.stage === 'ready' && loop.says.includes('Test lại ngay') && (
          <Act kind="main" run={say('loaded')}>
            Test lại ngay
          </Act>
        )}
        {loop.working && <Act run={say('stop')}>Dừng</Act>}
        {changed && !['claude', 'retest'].includes(loop.stage) && (
          <Act run={say('undo')}>Hoàn tác code Claude đã sửa</Act>
        )}
      </div>
    </section>
  )
}

/** Hands problems to the loop. A game that came as a finished build is asked once where its code is. */
export function useLoop(game, after) {
  const [ask, setAsk] = useState(null), // the problems that wait for the folder
    [path, setPath] = useState(''),
    [wrong, setWrong] = useState('')
  const give = async (ids) => {
    try {
      await api('/api/loop', { ids })
    } catch (e) {
      if (!e.message.includes('thư mục code')) throw e
      return setAsk(ids)
    }
    after?.()
  }
  const form = ask && (
    <form
      className="note"
      onSubmit={async (e) => {
        e.preventDefault()
        try {
          await api('/api/source', { project_id: game.id, path })
          setAsk(null)
          setWrong('')
          await give(ask)
        } catch (x) {
          setWrong(x.message)
        }
      }}
    >
      <p>
        Code của {game.title} nằm ở đâu? Claude chỉ được đọc và sửa trong thư mục này. Chỉ hỏi một lần cho mỗi game.
      </p>
      <div className="row grow">
        <label>
          Thư mục code
          <input
            type="text"
            required
            value={path}
            placeholder="/Users/ten/MyGame"
            onChange={(e) => setPath(e.target.value)}
          />
        </label>
        <button className="main">Giao Claude</button>
        <button type="button" className="quiet" onClick={() => setAsk(null)}>
          Thôi
        </button>
      </div>
      <Problem>{wrong}</Problem>
    </form>
  )
  return [give, form]
}
