import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import {
  get, log, post, put, remove, type KeepOffer, type Player, type Playlist, type Progress,
  type Settings, type SmartList, type Soulseek, type Download, type Song, type State,
} from './api.ts'

export type Page =
  | { name: 'lobby' | 'albums' | 'artists' | 'songs' | 'folders' | 'stats' | 'settings' | 'discover' | 'checks' | 'soulseek' }
  | { name: 'album'; id: number } | { name: 'artist'; artist: string }
  | { name: 'playlist'; id: number } | { name: 'smart'; id: number } | { name: 'search'; text: string }

export type MenuItem = { label: string; act: () => void; off?: boolean; line?: boolean }
type Menu = { x: number; y: number; items: MenuItem[] }

type Store = State & {
  copies: Progress | null
  listening: Progress | null
  editing: Song[] | null
  setEditing: (songs: Song[] | null) => void
  /** The song whose files are shown. */
  filesOf: Song | null
  setFilesOf: (song: Song | null) => void
  /** What the Soulseek page should look for when it opens. */
  wanted: string
  findOnSoulseek: (text: string) => void
  page: Page
  go: (page: Page) => void
  back: (() => void) | null
  forward: (() => void) | null
  library: number // goes up when the library changed, so lists know to ask again
  notice: string | null
  tell: (text: string) => void
  /** Do something, and show the message if it fails. */
  attempt: <T>(work: Promise<T>) => Promise<T | undefined>
  menu: Menu | null
  openMenu: (menu: Menu | null) => void
  offer: KeepOffer | null
  setOffer: (offer: KeepOffer | null) => void
  play: (songs: Song[], start?: number, origin?: string, shuffle?: boolean) => void
  favourite: (song: Song) => void
  change: (settings: Partial<Settings>) => Promise<unknown>
  /** Seconds into the song now. Moves by itself between news from the player. */
  position: () => number
}

const Context = createContext<Store | null>(null)
export const useStore = () => useContext(Context)!

export function Provider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<State | null>(null)
  const [copies, setCopies] = useState<Progress | null>(null)
  const [{ pages, ahead }, setHistory] = useState<{ pages: Page[]; ahead: Page[] }>({ pages: [{ name: 'lobby' }], ahead: [] })
  const go = (page: Page) => setHistory((h) => ({ pages: [...h.pages.slice(-30), page], ahead: [] }))
  const [listening, setListening] = useState<Progress | null>(null)
  const [editing, setEditing] = useState<Song[] | null>(null)
  const [filesOf, setFilesOf] = useState<Song | null>(null)
  const [wanted, setWanted] = useState('')
  const [library, setLibrary] = useState(0)
  const [notice, setNotice] = useState<string | null>(null)
  const [menu, openMenu] = useState<Menu | null>(null)
  const [offer, setOffer] = useState<KeepOffer | null>(null)
  const clock = useRef({ position: 0, at: 0, paused: true, end: 0 })
  const noticeTimer = useRef(0)

  const setPlayer = useCallback((player: Player) => {
    clock.current = {
      position: player.position, at: performance.now(), paused: player.paused,
      end: player.track?.duration || Infinity,
    }
    setState((s) => s && { ...s, player })
  }, [])

  const tell = useCallback((text: string) => {
    setNotice(text)
    clearTimeout(noticeTimer.current)
    noticeTimer.current = window.setTimeout(() => setNotice(null), 5000)
  }, [])

  const attempt = useCallback(async <T,>(work: Promise<T>) => {
    try {
      return await work
    } catch (error) {
      tell((error as Error).message)
    }
  }, [tell])

  const reload = useCallback(async () => {
    const fresh = await get<State>('/state')
    setState(fresh)
    setPlayer(fresh.player)
  }, [setPlayer])

  useEffect(() => {
    let socket: WebSocket
    let closed = false
    let timer = 0
    const connect = () => {
      socket = new WebSocket(`ws://${location.host}/api/live`)
      socket.onopen = () => void reload().then(() => setLibrary((n) => n + 1)).catch((e) => tell(e.message))
      socket.onmessage = (message) => {
        const { kind, data } = JSON.parse(message.data)
        if (kind === 'player') setPlayer(data)
        else if (kind === 'scan') setState((s) => s && { ...s, scan: data })
        else if (kind === 'settings') setState((s) => s && { ...s, settings: data })
        else if (kind === 'playlists') setState((s) => s && { ...s, playlists: data as Playlist[] })
        else if (kind === 'smart') setState((s) => s && { ...s, smart: data as SmartList[] })
        else if (kind === 'soulseek') setState((s) => s && { ...s, soulseek: data as Soulseek })
        else if (kind === 'downloads') setState((s) => s && { ...s, downloads: data as Download[] })
        else if (kind === 'listening') setListening(data)
        else if (kind === 'copies') {
          const p = data as Progress
          setCopies(p.done < p.total ? p : null)
          if (p.done === p.total) tell(p.failed ? `${p.failed} of ${p.total} copies failed. The log says why.` : 'Kept on this PC.')
        } else if (kind === 'library') {
          setLibrary((n) => n + 1)
          void reload().catch(() => {})
        }
      }
      socket.onclose = () => {
        if (!closed) timer = window.setTimeout(connect, 1000)
      }
    }
    connect()
    const failed = (e: ErrorEvent) => log.error('page.error', { msg: e.message, at: `${e.filename}:${e.lineno}` })
    window.addEventListener('error', failed)
    return () => {
      closed = true
      clearTimeout(timer)
      socket.close()
      window.removeEventListener('error', failed)
    }
  }, [reload, setPlayer, tell])

  const position = useCallback(() => {
    const c = clock.current
    return Math.min(c.end, c.position + (c.paused ? 0 : (performance.now() - c.at) / 1000))
  }, [])

  if (!state) return null
  const settings = state.settings
  const store: Store = {
    ...state, copies, listening, editing, setEditing, filesOf, setFilesOf, wanted,
    findOnSoulseek: (text) => { setWanted(text); go({ name: 'soulseek' }) },
    library, notice, tell, attempt, menu, openMenu, offer, setOffer, position,
    page: pages.at(-1)!,
    go,
    back: pages.length > 1 ? () => setHistory((h) => (h.pages.length > 1 ? { pages: h.pages.slice(0, -1), ahead: [h.pages.at(-1)!, ...h.ahead] } : h)) : null,
    forward: ahead.length ? () => setHistory((h) => (h.ahead.length ? { pages: [...h.pages, h.ahead[0]!], ahead: h.ahead.slice(1) } : h)) : null,
    play: (songs, start = 0, origin = '', shuffle) => {
      const chosen = songs[start]
      const playable = songs.filter((s) => s.available)
      if (!playable.length) return tell("These songs are on a drive that isn't connected.")
      const at = chosen ? Math.max(0, playable.indexOf(chosen)) : 0
      void attempt(post('/player/play', { tracks: playable.map((s) => s.id), start: at, origin, shuffle }))
    },
    favourite: async (song) => {
      const answer = await attempt(post<{ keep: KeepOffer | null }>(`/tracks/${song.id}/favourite`, { value: !song.favourite }))
      setLibrary((n) => n + 1)
      if (!answer?.keep) return
      if (settings.keep_copy === 'ask') setOffer(answer.keep)
      else void attempt(post('/keep', { track: song.id, album: settings.keep_copy === 'album' }))
    },
    change: (values) => {
      setState((s) => s && { ...s, settings: { ...s.settings, ...values } })
      return attempt(put('/settings', values))
    },
  }
  return <Context value={store}>{children}</Context>
}

/** Ask for a list, and again whenever the library changes. Shows the old one meanwhile. */
export function useList<T>(path: string | null): T | null {
  const { library, attempt } = useStore()
  const [found, setFound] = useState<{ path: string; data: T } | null>(null)
  useEffect(() => {
    if (!path) return
    let current = true
    void attempt(get<T>(path)).then((data) => current && data !== undefined && setFound({ path, data }))
    return () => {
      current = false
    }
  }, [path, library, attempt])
  return found?.path === path ? found.data : null
}

/** The right-click menu of a song. */
export function useSongMenu() {
  const store = useStore()
  const { attempt, playlists, tell, go, openMenu } = store
  return (event: { clientX: number; clientY: number; preventDefault: () => void }, song: Song, playlist?: number) => {
    event.preventDefault()
    const at = { x: event.clientX, y: event.clientY }
    const add = (id: number, name: string) =>
      void attempt(post(`/playlists/${id}/tracks`, { tracks: [song.id] }).then(() => tell(`Added to ${name}.`)))
    const lists = () =>
      openMenu({
        ...at,
        items: [
          { label: 'New playlist', act: () => void attempt(post<{ id: number }>('/playlists', { name: song.title }).then(({ id }) => add(id, song.title))) },
          ...playlists.map((p, i) => ({ label: p.name, line: i === 0, act: () => add(p.id, p.name) })),
        ],
      })
    openMenu({
      ...at,
      items: [
        { label: 'Play', off: !song.available, act: () => store.play([song]) },
        { label: 'Play next', off: !song.available, act: () => void attempt(post('/player/add', { tracks: [song.id], now: true })) },
        { label: 'Add to queue', off: !song.available, act: () => void attempt(post('/player/add', { tracks: [song.id] })) },
        { label: 'Play something like this', off: !song.available, act: () => void attempt(get<Song[]>(`/radio/${song.id}`)).then((more) => more && store.play([song, ...more], 0, `radio:${song.id}`, false)) },
        { label: 'Add to playlist…', line: true, act: lists },
        { label: song.favourite ? 'Remove from favourites' : 'Add to favourites', act: () => store.favourite(song) },
        ...(playlist !== undefined && song.entry !== undefined
          ? [{ label: 'Remove from this playlist', act: () => void attempt(remove(`/playlists/${playlist}/tracks/${song.entry}`)) }]
          : []),
        { label: 'Go to album', line: true, off: !song.album_id, act: () => go({ name: 'album', id: song.album_id! }) },
        { label: 'Go to artist', act: () => go({ name: 'artist', artist: song.album_artist ?? song.artist }) },
        { label: 'Edit info…', line: true, act: () => store.setEditing([song]) },
        { label: "Don't suggest this", act: () => void attempt(post(`/tracks/${song.id}/block`, { value: true }).then(() => tell("It won't be suggested any more."))) },
        ...(song.kept ? [{ label: 'Remove the copy on this PC', act: () => void attempt(remove(`/kept/${song.id}`).then(() => tell('The copy is in the Recycle Bin.'))) }] : []),
        ...(song.files > 1 ? [{ label: `Show all ${song.files} files…`, line: true, act: () => store.setFilesOf(song) }] : []),
        { label: 'Show in Explorer', line: song.files < 2, off: !song.available, act: () => void attempt(post(`/tracks/${song.id}/explorer`)) },
      ],
    })
  }
}
