import { useEffect, useMemo, useRef, useState } from 'react'
import { cover, post, type Lyrics, type Song } from './api.ts'
import { lineAt, quality, time } from './format.ts'
import { Icon } from './Icon.tsx'
import { useLatest } from './latest.ts'
import { Picture } from './Library.tsx'
import { useSound } from './sound.ts'
import { BarVisual, Stage } from './Stage.tsx'
import { VISUALS, type Visual } from './visuals.ts'
import { useList, useSongMenu, useStore } from './store.tsx'

/** Calls back a few times a second while music plays, without drawing the whole page again. */
function useClock(draw: (position: number) => void) {
  const { position, player } = useStore()
  const latest = useRef(draw)
  latest.current = draw
  useEffect(() => {
    latest.current(position())
    if (player.paused) return
    const timer = setInterval(() => latest.current(position()), 200)
    return () => clearInterval(timer)
  }, [player, position])
}

/** How loud the song is from start to end. The part you've heard is coloured. */
function drawWave(canvas: HTMLCanvasElement, shape: number[], done: number) {
  const sharp = devicePixelRatio
  const [w, h] = [Math.round(canvas.clientWidth * sharp), Math.round(canvas.clientHeight * sharp)]
  if (canvas.width !== w || canvas.height !== h) Object.assign(canvas, { width: w, height: h })
  const g = canvas.getContext('2d')!
  const style = getComputedStyle(canvas)
  g.clearRect(0, 0, w, h)
  const count = Math.min(shape.length, Math.floor(w / (4 * sharp)))
  for (let i = 0; i < count; i++) {
    const level = shape[Math.floor((i / count) * shape.length)]!
    const tall = Math.max(2 * sharp, level ** 1.5 * h)
    const heard = Math.max(0, Math.min(1, done * count - i))
    const draw = (color: string, alpha: number) => {
      g.fillStyle = color
      g.globalAlpha = alpha
      g.beginPath()
      g.roundRect((i / count) * w + 0.5 * sharp, (h - tall) / 2, w / count - 1.5 * sharp, tall, 1.5 * sharp)
      g.fill()
    }
    if (heard < 1) draw(style.outlineColor, 0.26 * (1 - heard))
    if (heard > 0) draw(style.color, heard)
  }
}

function SeekBar() {
  const { player, attempt, settings, position } = useStore()
  const sound = useSound(settings.wave)
  const wave = useRef<HTMLCanvasElement>(null)
  const shape = useMemo(() => sound?.shape(180), [sound])
  const bar = useRef<HTMLInputElement>(null)
  const now = useRef<HTMLSpanElement>(null)
  const dragging = useRef(false)
  const length = player.track?.duration ?? 0
  const show = (position: number) => {
    now.current!.textContent = time(position)
    bar.current!.style.setProperty('--done', `${length ? (position / length) * 100 : 0}%`)
    if (shape && wave.current) drawWave(wave.current, shape, length ? position / length : 0)
  }
  useEffect(() => { show(dragging.current ? Number(bar.current!.value) : position()) }, [shape]) // eslint-disable-line
  useClock((position) => {
    if (dragging.current) return
    if (!bar.current) return // the song just changed
    bar.current.value = String(position)
    show(position)
  })
  return (
    <div className={`seek ${shape ? 'waved' : ''}`}>
      <span ref={now}>0:00</span>
      <div className="seek-track">
      {shape && <canvas ref={wave} aria-hidden="true" />}
      <input
        ref={bar} type="range" className="range" min={0} max={length || 1} step={0.1} defaultValue={0} disabled={!player.track} aria-label="Position"
        onInput={(e) => { dragging.current = true; show(Number(e.currentTarget.value)) }}
        onPointerUp={(e) => { if (dragging.current) void attempt(post('/player/set/seek', { value: Number(e.currentTarget.value) })); dragging.current = false }}
        onKeyUp={(e) => { if (dragging.current) void attempt(post('/player/set/seek', { value: Number(e.currentTarget.value) })); dragging.current = false }}
      />
      </div>
      <span>{time(length)}</span>
    </div>
  )
}

function Controls() {
  const { player, attempt } = useStore()
  const act = (name: string) => void attempt(post(`/player/do/${name}`))
  const set = (name: string, value: unknown) => void attempt(post(`/player/set/${name}`, { value }))
  const following = { off: 'all', all: 'one', one: 'off' }[player.repeat]
  return (
    <div className="controls">
      <button aria-label="Shuffle" title="Shuffle" aria-pressed={player.shuffle} onClick={() => set('shuffle', !player.shuffle)}><Icon name="shuffle" size={16} /></button>
      <button aria-label="Previous" onClick={() => act('previous')}><Icon name="previous" /></button>
      <button className="play" aria-label={player.paused ? 'Play' : 'Pause'} disabled={!player.track} onClick={() => act('toggle')}><Icon name={player.paused ? 'play' : 'pause'} /></button>
      <button aria-label="Next" onClick={() => act('next')}><Icon name="next" /></button>
      <button aria-label={`Repeat: ${player.repeat}`} title={`Repeat: ${player.repeat}`} aria-pressed={player.repeat !== 'off'} onClick={() => set('repeat', following)}>
        <Icon name="repeat" size={16} />{player.repeat === 'one' && <sup>1</sup>}
      </button>
    </div>
  )
}

function Volume() {
  const { player, attempt } = useStore()
  const [value, setValue] = useState(player.volume)
  const exact = useRef(player.volume) // with fractions, for touchpads that scroll in tiny steps
  const touched = useRef(0)
  const box = useRef<HTMLLabelElement>(null)
  const send = useLatest((whole: number) => attempt(post('/player/set/volume', { value: whole })))
  const change = (next: number) => {
    exact.current = Math.max(0, Math.min(100, next))
    touched.current = Date.now()
    const whole = Math.round(exact.current)
    setValue(whole)
    send(whole)
  }
  const latest = useRef(change)
  latest.current = change
  useEffect(() => {
    if (Date.now() - touched.current < 500) return // an older answer, while you're still turning the wheel
    setValue(player.volume)
    exact.current = player.volume
  }, [player.volume])
  useEffect(() => {
    const wheel = (e: WheelEvent) => {
      e.preventDefault()
      const notches = e.deltaMode ? Math.sign(e.deltaY) : e.deltaY / 100
      latest.current(exact.current - Math.max(-3, Math.min(3, notches)) * 5)
    }
    const element = box.current!
    element.addEventListener('wheel', wheel, { passive: false }) // React's own can't stop the page from scrolling
    return () => element.removeEventListener('wheel', wheel)
  }, [])
  return (
    <label ref={box} className="volume" title={`Volume ${value}%`}>
      <Icon name="volume" size={16} />
      <input type="range" className="range" min={0} max={100} value={value} aria-label="Volume" style={{ '--done': `${value}%` } as React.CSSProperties}
        onChange={(e) => change(Number(e.target.value))} />
    </label>
  )
}

const Heart = ({ song }: { song: Song }) => {
  const { favourite } = useStore()
  return <button className={`heart ${song.favourite ? 'on' : ''}`} aria-label="Favourite" aria-pressed={!!song.favourite} onClick={() => favourite(song)}><Icon name="heart" size={17} /></button>
}

export function Bar({ full, setFull, queue, setQueue }: { full: boolean; setFull: (on: boolean) => void; queue: boolean; setQueue: (on: boolean) => void }) {
  const { player, settings, openMenu, attempt } = useStore()
  const menu = useSongMenu()
  const song = player.track
  const stop = (minutes: number) => () => void attempt(post('/player/set/sleep', { value: minutes }))
  const sleeping = [
    ...[15, 30, 45, 60, 90].map((m) => ({ label: `Stop in ${m} minutes`, act: stop(m) })),
    { label: 'Stop after this song', act: stop(-1) }, { label: 'Keep playing', line: true, off: player.sleep === null, act: stop(0) },
  ]
  return (
    <footer className="bar frost-pane">
      {settings.bar_visual && !full && <BarVisual />}
      <div className="bar-song" onContextMenu={(e) => song && menu(e, song)}>
        {song && (
          <>
            <button className="bar-open" onClick={() => setFull(!full)} aria-label={full ? 'Close the full view' : 'Open the full view'}>
              <Picture name={song.cover} /><span><b>{song.title}</b><small>{song.artist}</small></span>
            </button>
            <Heart song={song} />
          </>
        )}
      </div>
      <div className="bar-middle"><Controls /><SeekBar /></div>
      <div className="bar-end">
        <button aria-label="Sleep timer" title={player.sleep === null ? 'Sleep timer' : player.sleep === 'song' ? 'Stops after this song' : `Stops in ${Math.ceil(player.sleep / 60)} min`} aria-pressed={player.sleep !== null}
          onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); openMenu({ x: r.left - 100, y: r.top - 250, items: sleeping }) }}><Icon name="moon" size={16} /></button>
        <button aria-label="Queue" title="Queue" aria-pressed={queue} onClick={() => setQueue(!queue)}><Icon name="queue" size={17} /></button>
        <button aria-label="Full view" title="Full view with lyrics" aria-pressed={full} disabled={!song} onClick={() => setFull(!full)}><Icon name="words" size={17} /></button>
        <Volume />
      </div>
    </footer>
  )
}

export function Queue({ close }: { close: () => void }) {
  const { player, attempt } = useStore()
  const songs = useList<Song[]>(`/queue?v=${player.track?.id}-${player.index}-${player.length}-${player.shuffle}`)
  const [last, setLast] = useState<Song[]>([])
  useEffect(() => { if (songs) setLast(songs) }, [songs])
  const shown = (songs ?? last).slice(player.index, player.index + 100)
  return (
    <aside className="queue frost-pane">
      <h2>Queue <button className="link" onClick={close}>Close</button></h2>
      {!shown.length && <p className="quiet">Nothing is waiting.</p>}
      {shown.map((song, i) => (
        <div key={`${song.id}-${player.index + i}`} className={`queue-song ${i ? '' : 'current'}`}>
          <button onClick={() => i && void attempt(post('/player/set/jump', { value: player.index + i }))}>
            <Picture name={song.cover} /><span><b>{song.title}</b><small>{song.artist}</small></span>
          </button>
          {i > 0 && <button className="link" aria-label={`Remove ${song.title}`} onClick={() => void attempt(post('/player/set/remove', { value: player.index + i }))}>✕</button>}
        </div>
      ))}
    </aside>
  )
}

function LyricsPanel({ song }: { song: Song }) {
  const { settings, change, attempt } = useStore()
  const found = useList<Lyrics>(`/lyrics/${song.id}?online=${settings.online_lyrics}`)
  const box = useRef<HTMLDivElement>(null)
  const [line, setLine] = useState(-1)
  const touched = useRef(0) // when the user last scrolled by hand
  const lines = found?.lines ?? []
  useClock((position) => found?.synced && setLine(lineAt(lines, position + 0.15)))
  useEffect(() => {
    const target = box.current?.children[Math.max(0, line)] as HTMLElement | undefined
    if (!found?.synced || !target || performance.now() - touched.current < 4000) return
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches
    box.current!.scrollTo({ top: target.offsetTop - box.current!.clientHeight * 0.38, behavior: calm ? 'auto' : 'smooth' })
  }, [line, found])
  if (!found) return <div className="lyrics" />
  if (!lines.length)
    return (
      <div className="lyrics none">
        <p>{found.origin === 'offline' ? 'lrclib.net could not be reached.' : 'No lyrics for this song.'}</p>
        {!settings.online_lyrics && (
          <>
            <button onClick={() => change({ online_lyrics: true })}>Look for lyrics online</button>
            <small>This sends the artist, title, album and length of songs you view to lrclib.net. You can turn it off in Settings.</small>
          </>
        )}
      </div>
    )
  return (
    <div className={`lyrics ${found.synced ? 'synced' : ''}`} ref={box} onWheel={() => (touched.current = performance.now())}>
      {lines.map((l, i) => {
        const distance = Math.min(4, Math.abs(i - line))
        return found.synced ? (
          <button key={i} className={i === line ? 'now' : i < line ? 'sung' : ''} data-words={l.text || '♪'} style={{ '--far': distance } as React.CSSProperties}
            onClick={() => { touched.current = 0; void attempt(post('/player/set/seek', { value: l.at })) }}>{l.text || '♪'}</button>
        ) : <p key={i}>{l.text || '\u00a0'}</p>
      })}
    </div>
  )
}

/** The big view: the cover, the record that slides out of it and spins, and the lyrics. */
export function Full({ close, show, setShow }: { close: () => void; show: boolean; setShow: (on: boolean) => void }) {
  const { player, settings, go, change } = useStore()
  const box = useRef<HTMLDivElement>(null)
  const [choosing, setChoosing] = useState(false)
  const [pure, setPure] = useState(false) // only the cover and the picture
  const [discOnly, setDiscOnly] = useState(false)
  const menu = useSongMenu()
  const song = player.track
  useEffect(() => {
    if (show) return
    const press = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.altKey || (e.target instanceof HTMLElement && e.target.matches('input:not([type=range]), select'))) return
      const all = Object.keys(VISUALS) as Visual[]
      if (e.key.toLowerCase() === 'v') void change({ visual: all[(all.indexOf(settings.visual) + 1) % all.length]! })
      if (e.key.toLowerCase() === 'h') setPure((on) => !on)
      if (e.key.toLowerCase() === 'f') setShow(true)
    }
    window.addEventListener('keydown', press)
    return () => window.removeEventListener('keydown', press)
  })
  if (!song) return null
  const art = cover(song.cover, 'large')
  const visit = (page: Parameters<typeof go>[0]) => { close(); go(page) }
  return (
    <div className={`full ${pure || show ? 'pure' : ''} ${show ? 'show' : ''}`} ref={box} onClick={() => choosing && setChoosing(false)}>
      {art && <div className="full-back" key={song.cover} style={{ backgroundImage: `url(${art})` }} />}
      <Stage full={box} visual={show && settings.visual === 'off' ? 'halo' : settings.visual} />
      {show && <p className="show-song" key={`show-${song.id}`}><b>{song.title}</b><span>{song.artist}</span></p>}
      <div className="full-buttons" onClick={(e) => e.stopPropagation()}>
        <button aria-label="Visuals" title="Visuals" aria-expanded={choosing} onClick={() => setChoosing(!choosing)}><Icon name="spark" size={17} /></button>
        <button aria-label="Close the full view" title="Close" onClick={close}><Icon name="down" size={17} /></button>
        {choosing && (
          <div className="visual-menu">
            <div className="visual-list">{(Object.keys(VISUALS) as Visual[]).map((v) => <button key={v} className="chip" aria-pressed={settings.visual === v} onClick={() => void change({ visual: v })}>{VISUALS[v]}</button>)}</div>
            <label className="setting"><span>Strength</span><input type="range" className="range" min={0} max={100} defaultValue={settings.visual_strength} style={{ '--done': `${settings.visual_strength}%` } as React.CSSProperties} onChange={(e) => void change({ visual_strength: Number(e.target.value) })} /></label>
            <label className="setting"><span>Hide lyrics and title</span><input type="checkbox" role="switch" checked={pure} onChange={(e) => setPure(e.target.checked)} /></label>
            <button className="chip" onClick={() => { setChoosing(false); setShow(true) }}>Fill the screen</button>
            <small>Keys: V next picture, H hide words, F fill the screen</small>
          </div>
        )}
      </div>
      <div className="full-left">
        <button className={`sleeve ${discOnly ? 'disc-only' : ''} ${settings.disc ? 'with-disc' : ''}`} onClick={() => settings.disc && setDiscOnly(!discOnly)}
          onContextMenu={(e) => menu(e, song)} aria-label={discOnly ? 'Show the cover' : 'Show the record'}>
          {settings.disc && <div className={`record ${player.paused ? '' : 'playing'}`}><i style={art ? { backgroundImage: `url(${art})` } : undefined} /></div>}
          <span className="sleeve-art" key={song.cover ?? song.id}>{art ? <img src={art} alt="" draggable={false} /> : <Icon name="disc" size={90} />}</span>
        </button>
        <div className="full-names">
          <h1>{song.title}</h1>
          <p>
            <button className="link" onClick={() => visit({ name: 'artist', artist: song.album_artist ?? song.artist })}>{song.artist}</button>
            {song.album_id && <> · <button className="link" onClick={() => visit({ name: 'album', id: song.album_id! })}>{song.album}</button></>}
            {song.year ? ` · ${song.year}` : ''}
          </p>
          <span className="tag">{quality(song)}</span>
        </div>
      </div>
      <LyricsPanel key={song.id} song={song} />
    </div>
  )
}
