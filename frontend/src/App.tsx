import { useCallback, useEffect, useRef, useState } from 'react'
import { post } from './api.ts'
import { size } from './format.ts'
import { Icon, type IconName } from './Icon.tsx'
import { AlbumPage, Albums, ArtistPage, Artists, Folders, Lobby, PlaylistPage, Search, Songs } from './Library.tsx'
import { Files } from './Files.tsx'
import { Bar, Full, Queue } from './Playing.tsx'
import { Checks, Editor } from './Checks.tsx'
import { Discover, SmartEditor, SmartPage } from './Discover.tsx'
import { SettingsPage, StatsPage } from './Settings.tsx'
import { SoulseekPage } from './Soulseek.tsx'
import { useSideButtons } from './mouse.ts'
import { useMood } from './Stage.tsx'
import { useStore, type Page } from './store.tsx'

// pywebview adds this. The methods are WindowButtons in desktop.py.
declare global {
  interface Window {
    pywebview?: { api: Record<'minimize' | 'toggle_maximize' | 'close' | 'mini', () => Promise<void>> & { choose_folder: () => Promise<string | null>; fullscreen: (on: boolean) => Promise<void>; idle: () => Promise<number> } }
  }
}

const places = [
  ['lobby', 'Lobby', 'home'], ['discover', 'Discover', 'spark'], ['albums', 'Albums', 'disc'], ['artists', 'Artists', 'person'],
  ['songs', 'Songs', 'note'], ['folders', 'Folders', 'folder'], ['soulseek', 'Soulseek', 'down2'], ['checks', 'Checks', 'check'], ['stats', 'Stats', 'chart'],
] as const satisfies readonly (readonly [Page['name'], string, IconName])[]

const windowButtons = [
  ['mini', 'Mini player', 'M.5 1.500h9v7h-9zM5 5.500h3.500v2H5z'], ['minimize', 'Minimize', 'M0 5h10'], ['toggle_maximize', 'Maximize or restore', 'M.5.5h9v9h-9z'], ['close', 'Close', 'M0 0l10 10M10 0L0 10'],
] as const

export function App() {
  const store = useStore()
  const { page, go, back, forward, player, settings, playlists, scan, copies, menu, openMenu, notice, offer, attempt, listening, editing, setEditing, filesOf, setFilesOf, smart } = store
  const [newSmart, setNewSmart] = useState(false)
  const mini = useMini()
  const [full, setFull] = useState(false)
  useSideButtons(
    () => (menu ? openMenu(null) : full ? setFull(false) : back?.()),
    () => { if (!menu && forward) { setFull(false); forward() } },
  )
  const [queue, setQueue] = useState(false)
  const { show, setShow } = useShow(mini, () => setFull(true))
  const searchBox = useRef<HTMLInputElement>(null)

  // One colour decides the whole look.
  const plainColor = (settings.theme === 'art' && player.track?.colors?.[0]) || settings.color
  const second = (settings.theme === 'art' && player.track?.colors?.[1]) || ''
  const color = useMood(plainColor, second)
  useEffect(() => {
    const root = document.documentElement
    root.classList.add('frost-color')
    root.classList.toggle('no-glass', !settings.glass)
    root.style.setProperty('--frost-color', color)
    root.style.setProperty('--second', second || plainColor)
    root.style.setProperty('--frost-transparency', `${settings.glass ? settings.clear : 0}%`)
  }, [color, plainColor, second, settings.glass, settings.clear])
  useEffect(() => {
    document.title = player.track && !player.paused ? `${player.track.title} · ${player.track.artist}` : store.name
  }, [player.track, player.paused, store.name])

  useEffect(() => {
    if (show) return
    const press = (e: KeyboardEvent) => {
      const target = e.target instanceof HTMLElement ? e.target : document.body
      const typing = target.matches('input:not([type=range]):not([type=checkbox]), select')
      if (e.key === 'Escape') {
        if (editing) setEditing(null)
        else if (menu) openMenu(null)
        else setFull(false)
      } else if (e.ctrlKey && e.key.toLowerCase() === 'f') {
        e.preventDefault()
        setFull(false)
        searchBox.current?.select()
      } else if (e.key === ' ' && !typing && !target.matches('button, input')) {
        e.preventDefault()
        void attempt(post('/player/do/toggle'))
      }
    }
    window.addEventListener('keydown', press)
    return () => window.removeEventListener('keydown', press)
  }, [menu, openMenu, attempt, editing, setEditing, show])

  const search = page.name === 'search' ? page.text : ''
  const key = JSON.stringify(page.name === 'search' ? 'search' : page)
  return (
    <div className={`app ${full ? 'is-full' : ''} ${mini ? 'mini' : ''} ${show ? 'in-show' : ''}`}>
      <header>
        <div className="header-start">
          <button className="round" aria-label="Back" title="Back" disabled={!back && !full} onClick={() => (full ? setFull(false) : back?.())}><Icon name="back" size={15} /></button>
          <button className="round flip" aria-label="Forward" title="Forward" disabled={!forward} onClick={() => { setFull(false); forward?.() }}><Icon name="back" size={15} /></button>
        </div>
        <label className="search"><Icon name="search" size={15} />
          <input ref={searchBox} placeholder="Search your library" value={search} aria-label="Search your library"
            onChange={(e) => { setFull(false); if (page.name === 'search') back?.(); if (e.target.value) go({ name: 'search', text: e.target.value }) }} />
        </label>
        <div className="header-end">
        {scan && <span className="progress">Reading {scan.done.toLocaleString('en')} of {scan.total.toLocaleString('en')}</span>}
        {listening && !scan && <span className="progress" title="Finds fake lossless files and learns what sounds alike">Listening {listening.done.toLocaleString('en')} of {listening.total.toLocaleString('en')}</span>}
        {copies && <span className="progress">Copying {copies.done + 1} of {copies.total}</span>}
        {window.pywebview && <div className="window-buttons">{windowButtons.map(([action, label, icon]) => (
          <button key={action} className={`window-button ${action}`} aria-label={label} title={label} onClick={() => void window.pywebview!.api[action]()}>
            <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d={icon} fill="none" stroke="currentColor" /></svg>
          </button>
        ))}</div>}
        </div>
      </header>
      <nav className="frost-pane">
        <strong className="brand"><span className="record small"><i /></span>{store.name}</strong>
        {places.map(([name, label, icon]) => (
          <button key={name} aria-current={page.name === name ? 'page' : undefined} onClick={() => { setFull(false); go({ name }) }}><Icon name={icon} />{label}</button>
        ))}
        <h4>Playlists <button aria-label="New playlist" title="New playlist" onClick={() => void attempt(post<{ id: number }>('/playlists', { name: `Playlist ${playlists.length + 1}` })).then((p) => p && go({ name: 'playlist', id: p.id }))}>+</button></h4>
        <div className="playlists">
          {playlists.map((p) => <button key={p.id} aria-current={page.name === 'playlist' && page.id === p.id ? 'page' : undefined} onClick={() => { setFull(false); go({ name: 'playlist', id: p.id }) }}><span>{p.name}</span><small>{p.tracks}</small></button>)}
          {smart.map((s) => <button key={`s${s.id}`} aria-current={page.name === 'smart' && page.id === s.id ? 'page' : undefined} onClick={() => { setFull(false); go({ name: 'smart', id: s.id }) }}><span>{s.name}</span><Icon name="spark" size={12} /></button>)}
          <button className="new-smart" onClick={() => setNewSmart(true)}><span>+ Smart playlist</span></button>
        </div>
        <button aria-current={page.name === 'settings' ? 'page' : undefined} onClick={() => { setFull(false); go({ name: 'settings' }) }}><Icon name="gear" />Settings</button>
      </nav>
      <main className="page frost-pane" key={key}>
        {page.name === 'lobby' && <Lobby />}
        {page.name === 'albums' && <Albums />}
        {page.name === 'artists' && <Artists />}
        {page.name === 'songs' && <Songs />}
        {page.name === 'folders' && <Folders />}
        {page.name === 'stats' && <StatsPage />}
        {page.name === 'discover' && <Discover />}
        {page.name === 'checks' && <Checks />}
        {page.name === 'soulseek' && <SoulseekPage />}
        {page.name === 'smart' && <SmartPage id={page.id} />}
        {page.name === 'settings' && <SettingsPage />}
        {page.name === 'album' && <AlbumPage id={page.id} />}
        {page.name === 'artist' && <ArtistPage artist={page.artist} />}
        {page.name === 'playlist' && <PlaylistPage id={page.id} />}
        {page.name === 'search' && <Search text={page.text} />}
      </main>
      {full && <Full close={() => setFull(false)} show={show} setShow={setShow} />}
      {queue && <Queue close={() => setQueue(false)} />}
      <Bar full={full} setFull={setFull} queue={queue} setQueue={setQueue} />
      {menu && <Menu />}
      {offer && <Offer />}
      {editing && <Editor songs={editing} close={() => setEditing(null)} />}
      {filesOf && <Files song={filesOf} close={() => setFilesOf(null)} />}
      {newSmart && <SmartEditor list={{}} close={() => setNewSmart(false)} />}
      {notice && <div className="notice" role="status">{notice}</div>}
    </div>
  )
}

/** The picture over the whole screen: when you ask for it, or when nobody has touched the PC for a while. */
function useShow(mini: boolean, openFull: () => void) {
  const { player, settings } = useStore()
  const [show, set] = useState(false)
  const alone = useRef(false) // it started by itself, so any movement ends it
  const open = useRef(openFull)
  open.current = openFull
  const setShow = useCallback((on: boolean, byItself = false) => {
    alone.current = byItself
    if (on) open.current()
    set(on)
    void window.pywebview?.api.fullscreen(on)
  }, [])
  const waiting = settings.idle_show > 0 && !player.paused && !!player.track && !mini && !show
  useEffect(() => {
    if (!waiting) return
    const timer = setInterval(async () => {
      const idle = await window.pywebview?.api.idle()
      if (idle !== undefined && idle >= settings.idle_show * 60) setShow(true, true)
    }, 3000)
    return () => clearInterval(timer)
  }, [waiting, settings.idle_show, setShow])
  useEffect(() => {
    if (!show) return
    let from: { x: number; y: number } | null = null
    const since = performance.now()
    const end = (e: Event) => { e.preventDefault(); e.stopImmediatePropagation(); setShow(false) }
    const key = (e: KeyboardEvent) => { if (alone.current || ['Escape', 'f', 'F'].includes(e.key)) end(e) }
    const move = (e: MouseEvent) => {
      from ??= { x: e.screenX, y: e.screenY }
      // The window changing size also counts as a movement, so not in the first second.
      if (performance.now() - since < 1000) from = { x: e.screenX, y: e.screenY }
      else if (alone.current && Math.hypot(e.screenX - from.x, e.screenY - from.y) > 12) end(e)
    }
    window.addEventListener('keydown', key, true)
    window.addEventListener('mousemove', move, true)
    window.addEventListener('mousedown', end, true)
    return () => { window.removeEventListener('keydown', key, true); window.removeEventListener('mousemove', move, true); window.removeEventListener('mousedown', end, true) }
  }, [show, setShow])
  return { show, setShow }
}

/** The mini player is the same page in a small window. */
function useMini() {
  const [mini, setMini] = useState(false)
  useEffect(() => {
    const look = () => setMini(innerHeight < 260)
    look()
    window.addEventListener('resize', look)
    return () => window.removeEventListener('resize', look)
  }, [])
  return mini
}

function Menu() {
  const { menu, openMenu } = useStore()
  const { x, y, items } = menu!
  const height = Math.min(items.length * 36 + 50, innerHeight - 20)
  return (
    <div className="menu-back" onClick={() => openMenu(null)} onContextMenu={(e) => { e.preventDefault(); openMenu(null) }}>
      <div className="menu" role="menu" style={{ left: Math.min(x, innerWidth - 240), top: Math.min(y, innerHeight - height - 10), maxHeight: height }}>
        {items.map((item, i) => (
          <button key={i} role="menuitem" autoFocus={i === 0} disabled={item.off} className={item.line ? 'line' : ''} onClick={(e) => { e.stopPropagation(); openMenu(null); item.act() }}>{item.label}</button>
        ))}
      </div>
    </div>
  )
}

/** After favouriting a song on the external drive. The song is a favourite whatever is chosen here. */
function Offer() {
  const { offer, setOffer, attempt, change } = useStore()
  const [remember, setRemember] = useState(false)
  const { track, title, album, size: bytes, album_songs, album_size } = offer!
  const choose = (choice: 'song' | 'album' | 'never') => {
    if (remember) change({ keep_copy: choice })
    if (choice !== 'never') void attempt(post('/keep', { track, album: choice === 'album' }))
    setOffer(null)
  }
  return (
    <div className="dialog-back">
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="keep">
        <h2 id="keep">Keep a copy on this PC?</h2>
        <p>“{title}” is on your external drive. A copy lets you play it when the drive isn't connected.</p>
        <div className="buttons">
          <button className="main-button" autoFocus onClick={() => choose('song')}>This song · {size(bytes)}</button>
          {album && album_songs > 1 && <button onClick={() => choose('album')}>Whole album · {size(album_size)}</button>}
          <button onClick={() => choose('never')}>Not now</button>
        </div>
        <label><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} /> Remember my choice</label>
      </div>
    </div>
  )
}
