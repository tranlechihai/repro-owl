import '@fontsource/be-vietnam-pro/400.css'
import '@fontsource/be-vietnam-pro/600.css'
import '@fontsource/be-vietnam-pro/800.css'
import { Component, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { LIVE, api, useApi } from './api.js'
import { Eye, Problem } from './parts.jsx'
import Test from './Test.jsx'
import Bugs from './Bugs.jsx'
import Setup from './Setup.jsx'
import AddGame from './AddGame.jsx'
import NewRun from './NewRun.jsx'
import Review from './Review.jsx'
import Knowledge from './Knowledge.jsx'
import './style.css'

/** Four places: do it, what came out, what is known of the game, what it needs to work. */
const PAGES = {
  test: ['Test', Test, 'M8 5.500v13l10.500-6.500z'],
  issues: ['Lỗi', Bugs, 'M12 3.500 21.500 20h-19zM12 10v4.500M12 17v.3'],
  knowledge: [
    'Game',
    Knowledge,
    'M7 8h10a4.500 4.500 0 0 1 4.400 5.400l-.6 2.800a2.300 2.300 0 0 1-4 1L15 15H9l-1.800 2.200a2.300 2.300 0 0 1-4-1l-.6-2.800A4.500 4.500 0 0 1 7 8ZM8 10.500v2.500M6.700 11.700h2.600M16 11.700h.1',
  ],
  setup: ['Cài đặt', Setup, 'M4 7h9M17 7h3M4 17h3M11 17h9M15 4.500v5M9 14.500v5'],
}
const INSIDE = {
  review: ['test', Review],
  new: ['knowledge', NewRun],
  game: ['knowledge', Knowledge],
  ai: ['setup', Setup],
  add: ['', AddGame],
} // pages reached from one of the four

function route() {
  const [page, ...rest] = location.hash.replace(/^#\/?/, '').split('/').map(decodeURIComponent)
  return { page: PAGES[page] || INSIDE[page] ? page : 'test', rest }
}

/** One screen that breaks must not take the menu with it. */
class Shield extends Component {
  state = {}
  static getDerivedStateFromError = (error) => ({ error })
  render() {
    return this.state.error ? (
      <Problem>Màn hình này gặp lỗi: {this.state.error.message}. Tải lại trang để thử lại.</Problem>
    ) : (
      this.props.children
    )
  }
}

function App() {
  const [at, setAt] = useState(route)
  const [picked, setPicked] = useState(() => localStorage.getItem('game') || '')
  useEffect(() => {
    const move = () => {
      setAt(route())
      scrollTo(0, 0)
    }
    addEventListener('hashchange', move)
    return () => removeEventListener('hashchange', move)
  }, [])
  const health = useApi('/api/health', 4000),
    projects = useApi('/api/projects', 15000),
    runs = useApi('/api/runs?limit=60', 3000),
    editors = useApi('/api/editors', 3000),
    ai = useApi('/api/ai', 5000)
  const usable = projects.data?.filter((p) => !p.error) || [],
    open = editors.data || [],
    game = usable.find((p) => p.id === picked) || usable.find((p) => open.some((e) => e.project === p.id)) || usable[0]
  const pick = (id) => {
    localStorage.setItem('game', id)
    setPicked(id)
  }
  const shown = at.rest[0],
    theirs = at.page === 'review' && runs.data?.find((r) => r.run_id === shown)?.project
  useEffect(() => {
    // a link to a problem or a test of another game brings that game with it
    if (theirs) {
      if (theirs !== game?.id) pick(theirs)
    } else if (at.page === 'issues' && shown)
      api(`/api/issues/${shown}`).then(
        (i) => i.project !== game?.id && pick(i.project),
        () => {},
      )
  }, [at.page, shown, theirs, !game])
  const Page = (PAGES[at.page] || INSIDE[at.page])[1],
    tab = INSIDE[at.page]?.[0] ?? at.page,
    editor = open.find((e) => e.project === game?.id),
    going = runs.data?.some((r) => LIVE.includes(r.status))
  const reload = () => {
    runs.reload()
    projects.reload()
    ai.reload()
  }
  return (
    <div className="app">
      <nav aria-label="Màn hình">
        <a className="brand" href="#/test">
          <img src="/owl.svg" alt="" width="26" height="26" />
          <span>ReproOwl</span>
        </a>
        {game && (
          <select
            className="gamepick"
            aria-label="Game đang test"
            value={game.id}
            onChange={(e) => {
              if (e.target.value === '+') location.hash = '#/add'
              else pick(e.target.value)
            }}
          >
            {usable.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title}
              </option>
            ))}
            <option value="+">Thêm game…</option>
          </select>
        )}
        <div className="tabs">
          {Object.entries(PAGES).map(([key, [name, , icon]]) => (
            <a key={key} href={`#/${key}`} className="tab" aria-current={tab === key ? 'page' : undefined}>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d={icon} />
              </svg>
              <span>{name}</span>
              {key === 'issues' && game?.open_problems > 0 && (
                <b className="count" title={`${game.open_problems} lỗi đang mở`}>
                  {game.open_problems}
                </b>
              )}
              {key === 'test' && going && (
                <span className="busy" title="Đang test">
                  <Eye on />
                </span>
              )}
            </a>
          ))}
        </div>
        {game && (
          <ul className="ready" aria-label="Kết nối">
            {!editor && game.builds[0]?.phone ? (
              <li>
                <a href="#/test">
                  <i className="dot good" />
                  Điện thoại<small>{game.builds[0].phone === 'ios' ? 'iPhone giả lập' : 'Android'}</small>
                </a>
              </li>
            ) : (
              <li>
                <a href="#/setup">
                  <i
                    className={`dot ${editor ? (editor.errors ? 'bad' : editor.state === 'ready' || editor.mine ? 'good' : 'warn') : ''}`}
                  />
                  Unity
                  <small>
                    {editor
                      ? editor.errors
                        ? 'lỗi code'
                        : editor.mine
                          ? 'AI đang chơi'
                          : { ready: 'sẵn sàng', playing: 'bạn đang Play' }[editor.state] || 'đang biên dịch'
                      : 'chưa mở'}
                  </small>
                </a>
              </li>
            )}
            <li>
              <a href="#/ai">
                <i className={`dot ${{ ready: 'good', checking: 'warn', failed: 'bad' }[ai.data?.state] || ''}`} />
                AI
                <small>
                  {{ ready: 'đã nối', checking: 'đang thử', failed: 'mất kết nối' }[ai.data?.state] || 'chưa nối'}
                </small>
              </a>
            </li>
          </ul>
        )}
      </nav>
      <main className={tab}>
        <Problem>{health.error || projects.error || health.data?.short}</Problem>
        {projects.data
          ?.filter((p) => p.error)
          .map((p) => (
            <Problem key={p.id}>
              Hồ sơ {p.id} không đọc được: {p.error}
            </Problem>
          ))}
        {projects.data &&
          (game || ['add', 'setup', 'ai'].includes(at.page) ? (
            <Shield key={at.page}>
              <Page
                key={`${at.page}${game?.id}`}
                game={game}
                pick={pick}
                projects={usable}
                runs={runs.data || []}
                editor={editor}
                page={at.page}
                ai={ai.data}
                rest={at.rest}
                reload={reload}
              />
            </Shield>
          ) : (
            <Setup editor={null} ai={ai.data} reload={reload} />
          ))}
      </main>
    </div>
  )
}

createRoot(document.getElementById('root')).render(<App />)
