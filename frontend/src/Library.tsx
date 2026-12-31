import { useMemo, useState, type ReactNode } from 'react'
import { cover, get, post, remove, type Album, type Artist, type Song } from './api.ts'
import { count, heading, long, quality, time } from './format.ts'
import { Icon } from './Icon.tsx'
import { Rows, useWidth, type Row } from './Rows.tsx'
import { Missing } from './Discover.tsx'
import { useList, useSongMenu, useStore } from './store.tsx'

export function Picture({ name, size = 'small', round }: { name: string | null; size?: 'small' | 'large'; round?: boolean }) {
  return (
    <span className={`picture ${round ? 'round' : ''}`}>
      {name ? <img src={cover(name, size)} alt="" loading="lazy" draggable={false} /> : <Icon name={round ? 'person' : 'disc'} size={40} />}
    </span>
  )
}

export function AlbumCard({ album }: { album: Album }) {
  const { go, play, attempt } = useStore()
  const start = () =>
    void attempt(get<{ songs: Song[] }>(`/albums/${album.id}`)).then((a) => a && play(a.songs, 0, `album:${album.id}`, false))
  return (
    <div className={`card ${album.available ? '' : 'away'}`} title={album.available ? undefined : "This album's drive isn't connected"}>
      <button className="card-open" onClick={() => go({ name: 'album', id: album.id })}>
        <Picture name={album.cover} />
        <b>{album.title}</b>
        <small>{album.artist}{album.year ? ` · ${album.year}` : ''}</small>
      </button>
      {!!album.available && (
        <button className="card-play" aria-label={`Play ${album.title}`} onClick={start}><Icon name="play" /></button>
      )}
    </div>
  )
}

function Shelf({ title, albums }: { title: string; albums: Album[] }) {
  if (!albums.length) return null
  return (
    <section>
      <h2>{title}</h2>
      <div className="shelf">{albums.map((a) => <AlbumCard key={a.id} album={a} />)}</div>
    </section>
  )
}

type LobbyData = Record<'continue' | 'recent' | 'forgotten' | 'unplayed', Album[]>

export function Lobby() {
  const { go, sources, scan } = useStore()
  const data = useList<LobbyData>('/lobby')
  const hour = new Date().getHours()
  const hello = hour < 5 ? 'Late night' : hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening'
  if (!sources.length) return <Welcome />
  if (!data) return null
  return (
    <>
      <h1>{hello}</h1>
      {!data.recent.length && <p className="quiet">{scan ? 'Reading your music. Albums appear here as they are found.' : 'No albums here yet. Songs without album tags are under Songs.'}</p>}
      <Shelf title="Continue listening" albums={data.continue} />
      <Shelf title="Recently added" albums={data.recent} />
      <Shelf title="Forgotten favourites" albums={data.forgotten} />
      {/* With a small library this would only repeat the shelf above. */}
      <Shelf title="Never played" albums={data.recent.length > 6 ? data.unplayed : []} />
      {!!data.recent.length && <button className="wide" onClick={() => go({ name: 'albums' })}>See all albums</button>}
    </>
  )
}

export function useAddFolder() {
  const { attempt } = useStore()
  return async () => {
    const path = window.pywebview ? await window.pywebview.api.choose_folder() : window.prompt('Folder with music')
    if (path) await attempt(post('/sources', { path }))
  }
}

function Welcome() {
  const { go } = useStore()
  const add = useAddFolder()
  return (
    <div className="welcome">
      <div className="record big playing"><i /></div>
      <h1>Bring your music</h1>
      <p>Add the folders you keep your music in, on this PC or an external drive. Your files stay exactly where they are.</p>
      <button className="main-button" onClick={add}>Add a folder</button>
      <button className="link quiet" onClick={() => go({ name: 'soulseek' })}>Find music with Soulseek (optional)</button>
    </div>
  )
}

// Sorting and filtering, remembered for each list while the app is open.

const SORTS = { artist: 'Artist', title: 'A–Z', year: 'Release date', added: 'Recently added', played: 'Last played', plays: 'Most played', duration: 'Length', quality: 'Audio quality' }
const FILTERS = { recent: 'Recently added', lossless: 'Lossless', available: 'Available now', never: 'Never played', favourite: 'Favourites', suspicious: 'Maybe not lossless', info: 'Needs info', kept: 'Kept on this PC' }
const SONGS_ONLY = ['favourite', 'suspicious', 'info', 'kept']
type View = { sort: keyof typeof SORTS; then: keyof typeof SORTS | ''; reverse: boolean; filters: string[] }
const views: Record<string, View> = {
  albums: { sort: 'artist', then: 'year', reverse: false, filters: [] },
  songs: { sort: 'artist', then: '', reverse: false, filters: [] },
}

function useView(name: 'albums' | 'songs') {
  const [view, set] = useState(views[name]!)
  const change = (values: Partial<View>) => set((views[name] = { ...view, ...values }))
  const query = new URLSearchParams({ sort: view.sort, then: view.then, reverse: String(view.reverse), filters: view.filters.join() })
  return { view, change, path: `/${name === 'albums' ? 'albums' : 'tracks'}?${query}` }
}

function Saved({ page, view, change }: { page: 'albums' | 'songs'; view: View; change: (v: Partial<View>) => void }) {
  const { settings, change: set } = useStore()
  const [name, setName] = useState<string | null>(null)
  const mine = settings.views.filter((v) => v.page === page)
  const same = mine.find((v) => JSON.stringify(v.view) === JSON.stringify(view))
  const save = () => {
    if (name?.trim()) set({ views: [...settings.views, { name: name.trim(), page, view }] })
    setName(null)
  }
  return (
    <div className="tabs">
      {mine.map((v) => <button key={v.name} aria-pressed={v === same} onClick={() => change(v.view as View)}>{v.name}</button>)}
      {name !== null ? <input autoFocus value={name} placeholder="Name this view" aria-label="Name this view" onChange={(e) => setName(e.target.value)} onBlur={save} onKeyDown={(e) => e.key === 'Enter' && save()} />
        : same ? <button className="link" onClick={() => set({ views: settings.views.filter((v) => v !== same) })}>Remove this view</button>
        : <button className="link" onClick={() => setName('')}>+ Save this view</button>}
    </div>
  )
}

function Tools({ view, change, favourites }: { view: View; change: (v: Partial<View>) => void; favourites?: boolean }) {
  const options = Object.entries(SORTS).map(([value, label]) => <option key={value} value={value}>{label}</option>)
  const flip = (name: string) =>
    change({ filters: view.filters.includes(name) ? view.filters.filter((f) => f !== name) : [...view.filters, name] })
  return (
    <div className="tools">
      <label>Sort by <select value={view.sort} onChange={(e) => change({ sort: e.target.value as View['sort'], reverse: false })}>{options}</select></label>
      <label>then <select value={view.then} onChange={(e) => change({ then: e.target.value as View['then'] })}><option value="">–</option>{options}</select></label>
      <button className="chip" aria-pressed={view.reverse} onClick={() => change({ reverse: !view.reverse })}>{view.reverse ? '↑' : '↓'} Reverse</button>
      <span className="gap" />
      {Object.entries(FILTERS).map(([name, label]) =>
        !SONGS_ONLY.includes(name) || favourites ? (
          <button key={name} className="chip" aria-pressed={view.filters.includes(name)} onClick={() => flip(name)}>{label}</button>
        ) : null,
      )}
    </div>
  )
}

export function AlbumGrid({ albums, sort, memory }: { albums: Album[]; sort: string; memory?: string }) {
  const [ref, width] = useWidth()
  const rows = useMemo(() => {
    const columns = Math.max(2, Math.floor((width + 18) / 188))
    const height = (width - 18 * (columns - 1)) / columns + 66
    const rows: Row[] = []
    let group: string | null | undefined
    let line: Album[] = []
    const finish = () => {
      if (!line.length) return
      const albums = line
      rows.push({ key: albums[0]!.id, height, draw: () => <div className="grid" style={{ gridTemplateColumns: `repeat(${columns}, 1fr)` }}>{albums.map((a) => <AlbumCard key={a.id} album={a} />)}</div> })
      line = []
    }
    for (const album of width ? albums : []) {
      const now = heading(sort, album)
      if (now !== group) {
        finish()
        group = now
        if (now) rows.push({ key: `h-${now}-${album.id}`, height: 46, draw: () => <h3 className="heading">{now}</h3> })
      }
      line.push(album)
      if (line.length === columns) finish()
    }
    finish()
    return rows
  }, [albums, sort, width])
  return <div ref={ref}>{width > 0 && <Rows rows={rows} memory={memory} />}</div>
}

export function Albums() {
  const { view, change, path } = useView('albums')
  const albums = useList<Album[]>(path)
  return (
    <>
      <h1>Albums {albums && <small>{albums.length.toLocaleString('en')}</small>}</h1>
      <Saved page="albums" view={view} change={change} />
      <Tools view={view} change={change} />
      {albums && (albums.length ? <AlbumGrid albums={albums} sort={view.sort} memory={path} /> : <p className="quiet">No albums match.</p>)}
    </>
  )
}

export function SongList({ songs, origin, playlist, numbers, memory }: { songs: Song[]; origin: string; playlist?: number; numbers?: boolean; memory?: string }) {
  const { play, player, favourite, setFilesOf } = useStore()
  const menu = useSongMenu()
  const current = player.track?.id
  const rows = useMemo<Row[]>(
    () =>
      songs.map((song, i) => ({
        key: song.entry ?? `${song.id}-${i}`,
        height: 54,
        draw: () => (
          <div
            className={`song ${song.available ? '' : 'away'} ${song.id === current ? 'current' : ''}`}
            onDoubleClick={() => play(songs, i, origin)}
            onContextMenu={(e) => menu(e, song, playlist)}
          >
            <button className="song-play" aria-label={`Play ${song.title}`} onClick={() => play(songs, i, origin)}>
              <span>{numbers ? (song.track_no ?? '–') : i + 1}</span><Icon name="play" size={14} />
            </button>
            {!numbers && <Picture name={song.cover} />}
            <span className="song-name"><span className="song-title"><b>{song.title}</b>{song.files > 1 && <button className="song-files" title="This song has several files" onClick={() => setFilesOf(song)}>{song.files} files</button>}</span><small>{song.reason ? `${song.artist} · ${song.reason}` : song.artist}</small></span>
            {!numbers && <span className="song-album">{song.album}</span>}
            <span className={`song-quality ${song.suspicious ? 'bad' : ''}`} title={song.suspicious ? 'Maybe not really lossless. See Checks.' : undefined}>{song.suspicious ? '⚠ ' : ''}{quality(song)}</span>
            <span className="song-plays" title="Times played">{song.plays || ''}</span>
            <button className={`heart ${song.favourite ? 'on' : ''}`} aria-label="Favourite" aria-pressed={!!song.favourite} onClick={() => favourite(song)}><Icon name="heart" size={15} /></button>
            <span className="song-time">{time(song.duration)}</span>
          </div>
        ),
      })),
    // The functions change with every draw, but always do the same.
    // eslint-disable-next-line
    [songs, current, origin, playlist, numbers],
  )
  return <Rows rows={rows} memory={memory} />
}

export function Songs() {
  const { view, change, path } = useView('songs')
  const songs = useList<Song[]>(path)
  const { play } = useStore()
  return (
    <>
      <h1>Songs {songs && <small>{songs.length.toLocaleString('en')}</small>}</h1>
      <Saved page="songs" view={view} change={change} />
      <Tools view={view} change={change} favourites />
      {!!songs?.length && <PlayButtons onPlay={(shuffle) => play(songs, 0, 'songs', shuffle)} />}
      {songs && (songs.length ? <SongList songs={songs} origin="songs" memory={path} /> : <p className="quiet">No songs match.</p>)}
    </>
  )
}

export const PlayButtons = ({ onPlay, children }: { onPlay: (shuffle: boolean) => void; children?: ReactNode }) => (
  <div className="buttons">
    <button className="main-button" onClick={() => onPlay(false)}><Icon name="play" size={14} /> Play</button>
    <button onClick={() => onPlay(true)}><Icon name="shuffle" size={15} /> Shuffle</button>
    {children}
  </div>
)

export function AlbumPage({ id }: { id: number }) {
  const album = useList<Album & { songs: Song[] }>(`/albums/${id}`)
  const { play, go, setEditing } = useStore()
  if (!album) return null
  const discs = Map.groupBy(album.songs, (s) => s.disc_no ?? 1)
  return (
    <div style={{ '--album': album.colors?.[0] ?? 'transparent' } as React.CSSProperties} className="album-page">
      <div className="hero">
        <Picture name={album.cover} size="large" />
        <div>
          <small>Album{album.available ? '' : " · its drive isn't connected"}</small>
          <h1>{album.title}</h1>
          <p>
            <button className="link" onClick={() => go({ name: 'artist', artist: album.artist })}>{album.artist}</button>
            {[album.year, album.genre, count(album.tracks, 'song'), long(album.duration)].filter(Boolean).map((t) => ` · ${t}`)}
          </p>
          <PlayButtons onPlay={(shuffle) => play(album.songs, 0, `album:${id}`, shuffle)}><button onClick={() => setEditing(album.songs)}>Edit info</button></PlayButtons>
        </div>
      </div>
      {[...discs].map(([disc, songs]) => (
        <section key={disc}>
          {discs.size > 1 && <h3 className="heading">Disc {disc}</h3>}
          <SongList songs={songs} origin={`album:${id}`} numbers />
        </section>
      ))}
    </div>
  )
}

export function Artists() {
  const artists = useList<Artist[]>('/artists')
  const { go } = useStore()
  return (
    <>
      <h1>Artists {artists && <small>{artists.length.toLocaleString('en')}</small>}</h1>
      <div className="grid artists">
        {artists?.map((a) => (
          <button key={a.name} className="card card-open" onClick={() => go({ name: 'artist', artist: a.name })}>
            <Picture name={a.cover} round /><b>{a.name}</b><small>{count(a.albums, 'album')} · {count(a.tracks, 'song')}</small>
          </button>
        ))}
      </div>
    </>
  )
}

export function ArtistPage({ artist }: { artist: string }) {
  const name = encodeURIComponent(artist)
  const albums = useList<Album[]>(`/albums?sort=year&then=title&artist=${name}`)
  const songs = useList<Song[]>(`/tracks?sort=plays&then=title&artist=${name}`)
  const { play } = useStore()
  if (!albums || !songs) return null
  return (
    <>
      <h1>{artist} <small>{count(albums.length, 'album')} · {count(songs.length, 'song')}</small></h1>
      {!!songs.length && <PlayButtons onPlay={(shuffle) => play(songs, 0, `artist:${artist}`, shuffle)} />}
      <div className="grid artists">{albums.map((a) => <AlbumCard key={a.id} album={a} />)}</div>
      <Missing artist={artist} />
      <h2>Songs, most played first</h2>
      <SongList songs={songs} origin={`artist:${artist}`} />
    </>
  )
}

export function PlaylistPage({ id }: { id: number }) {
  const { playlists, play, attempt, go } = useStore()
  const about = playlists.find((p) => p.id === id)
  const songs = useList<Song[]>(`/playlists/${id}?v=${about?.tracks}`)
  const [sure, setSure] = useState(false)
  if (!about || !songs) return null
  return (
    <>
      <h1>{about.name} <small>{count(songs.length, 'song')} · {long(about.duration)}</small></h1>
      <PlayButtons onPlay={(shuffle) => play(songs, 0, `playlist:${id}`, shuffle)}>
        <button onBlur={() => setSure(false)} onClick={() => (sure ? void attempt(remove(`/playlists/${id}`)).then(() => go({ name: 'lobby' })) : setSure(true))}>
          {sure ? 'Delete this playlist? Click again' : 'Delete'}
        </button>
      </PlayButtons>
      {songs.length ? <SongList songs={songs} origin={`playlist:${id}`} playlist={id} /> : <p className="quiet">Empty. Right-click a song and choose “Add to playlist”.</p>}
    </>
  )
}

export function Folders() {
  const { sources } = useStore()
  const [place, setPlace] = useState<{ source: number; path: string } | null>(null)
  const found = useList<{ folders: { name: string; tracks: number }[]; songs: Song[] }>(
    place && `/folders/${place.source}?path=${encodeURIComponent(place.path)}`,
  )
  const source = sources.find((s) => s.id === place?.source)
  const steps = place?.path ? place.path.split('\\') : []
  return (
    <>
      <h1>Folders</h1>
      {place && source ? (
        <div className="crumbs">
          <button className="link" onClick={() => setPlace(null)}>All sources</button>
          {['', ...steps].map((step, i) => (
            <button key={i} className="link" onClick={() => setPlace({ ...place, path: steps.slice(0, i).join('\\') })}>› {step || source.path}</button>
          ))}
        </div>
      ) : (
        sources.map((s) => (
          <button key={s.id} className={`folder ${s.available ? '' : 'away'}`} onClick={() => setPlace({ source: s.id, path: '' })}>
            <Icon name="folder" /> <b>{s.path}</b> <small>{s.available ? count(s.tracks, 'song') : 'not connected'}</small>
          </button>
        ))
      )}
      {place && found?.folders.map((f) => (
        <button key={f.name} className="folder" onClick={() => setPlace({ ...place, path: [...steps, f.name].join('\\') })}>
          <Icon name="folder" /> <b>{f.name}</b> <small>{count(f.tracks, 'song')}</small>
        </button>
      ))}
      {!!found?.songs.length && <SongList songs={found.songs} origin="folder" />}
    </>
  )
}

export function Search({ text }: { text: string }) {
  const found = useList<{ albums: Album[]; songs: Song[] }>(text.trim() ? `/search?q=${encodeURIComponent(text)}` : null)
  if (!found) return null
  if (!found.albums.length && !found.songs.length) return <p className="quiet">Nothing in your library matches “{text}”.</p>
  return (
    <>
      <Shelf title="Albums" albums={found.albums} />
      {!!found.songs.length && <><h2>Songs</h2><SongList songs={found.songs} origin="search" /></>}
    </>
  )
}
