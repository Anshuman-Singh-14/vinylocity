import { useRef, useState } from 'react'
import { get, post, type Album, type Progress, type Song } from './api.ts'
import { count, size } from './format.ts'
import { Icon } from './Icon.tsx'
import { AlbumCard, Picture } from './Library.tsx'
import { useList, useStore } from './store.tsx'

type Report = {
  checked: { total: number; done: number }; listening: Progress | null; waiting: number
  suspicious: { id: number; title: string; artist: string; album: string | null; album_id: number | null; verdict: string; cutoff: number; file: string }[]
  twice: { id: number; title: string; artist: string; tracks: number; extra: number }[]
  editions: Album[][]; upgrades: Album[]; info: Song[]
}

export function Checks() {
  const { listening, attempt, go, findOnSoulseek, setEditing } = useStore()
  const report = useList<Report>('/checks')
  if (!report) return null
  const { checked, suspicious, twice, editions, upgrades, info } = report
  const now = listening ?? report.listening
  const albums = Map.groupBy(suspicious, (s) => `${s.artist}|${s.album}`)
  const done = now ? now.done / Math.max(1, now.total) : checked.total ? checked.done / checked.total : 0
  const fine = [
    !suspicious.length && checked.done > 0 && 'No fake lossless files found', !info.length && 'Every song has a title and an album', !twice.length && 'No song is stored twice',
    !editions.length && 'No album is here in several editions', !upgrades.length && 'All your albums are lossless',
  ].filter(Boolean)
  return (
    <div className="checks">
      <h1>Checks</h1>
      <section className="check-main">
        <div>
          <h2>Is it really lossless?</h2>
          <p className="quiet">MP3s lose the highest sounds, and turning one into a FLAC doesn't bring them back. This looks for that cut. Some real recordings have no high sounds either, so it can be wrong.</p>
        </div>
        <div className="check-now">
          <b>{(now ? now.done : checked.done).toLocaleString('en')} <small>of {(now ? now.total : checked.total).toLocaleString('en')} checked</small></b>
          <i style={{ '--part': done } as React.CSSProperties} />
          {(now || report.waiting > 0) && <button className="main-button" disabled={!!now} onClick={() => void attempt(post('/checks/start'))}>{now ? 'Checking…' : `Check ${count(report.waiting, 'song')}`}</button>}
        </div>
      </section>
      {!!albums.size && (
        <section>
          <h2>Probably not lossless <small>{albums.size}</small></h2>
          {[...albums.values()].map((songs) => (
            <div key={songs[0]!.id} className="folder">
              <b>{songs[0]!.album ?? songs[0]!.title}</b>
              <small>{songs[0]!.artist} · {count(songs.length, 'song')} · {songs[0]!.verdict === 'upsampled' ? 'looks like a CD saved with bigger numbers' : `sound stops at ${(songs[0]!.cutoff / 1000).toFixed(1)} kHz`}</small>
              {songs[0]!.album_id && <button className="chip" onClick={() => go({ name: 'album', id: songs[0]!.album_id! })}>Open</button>}
              <button className="chip" onClick={() => findOnSoulseek(`${songs[0]!.artist} ${songs[0]!.album ?? songs[0]!.title} flac`)}>Find a better copy</button>
            </div>
          ))}
        </section>
      )}
      {!!info.length && (
        <section>
          <h2>Needs info <small>{info.length}</small></h2>
          {info.slice(0, 40).map((s) => <div key={s.id} className="folder"><b>{s.title}</b><small>{s.artist}</small><button className="chip" onClick={() => setEditing([s])}>Edit info</button></div>)}
          {info.length > 40 && <p className="quiet">And {info.length - 40} more. See them all under Songs with the filter “Needs info”.</p>}
        </section>
      )}
      {!!twice.length && (
        <section>
          <h2>Stored twice <small>{twice.length}</small></h2>
          {twice.map((a) => <div key={a.id} className="folder"><b>{a.title}</b><small>{a.artist} · {count(a.tracks, 'song')} · {size(a.extra)} extra</small><button className="chip" onClick={() => go({ name: 'album', id: a.id })}>Open</button></div>)}
        </section>
      )}
      {!!editions.length && (
        <section>
          <h2>More than one edition <small>{editions.length}</small></h2>
          {editions.map((group) => <div key={group[0]!.id} className="shelf">{group.map((a) => <AlbumCard key={a.id} album={a} />)}</div>)}
        </section>
      )}
      {!!upgrades.length && (
        <section>
          <h2>Could be better <small>{upgrades.length}</small></h2>
          {upgrades.map((a) => <div key={a.id} className="folder"><span className="tiny"><Picture name={a.cover} /></span><b>{a.title}</b><small>{a.artist} · not lossless</small><button className="chip" onClick={() => findOnSoulseek(`${a.artist} ${a.title} flac`)}>Find a lossless copy</button></div>)}
        </section>
      )}
      {!!fine.length && <ul className="check-fine">{fine.map((text) => <li key={String(text)}><Icon name="check" size={17} />{text}</li>)}</ul>}
    </div>
  )
}

type Release = { id: string; title: string; artist: string; year: string; tracks: number; country: string | null; format: string }
const texts = [['title', 'Title'], ['artist', 'Artist'], ['album', 'Album'], ['album_artist', 'Album artist'], ['track_no', 'Track'], ['disc_no', 'Disc'], ['year', 'Year'], ['genre', 'Genre']] as const

export function Editor({ songs, close }: { songs: Song[]; close: () => void }) {
  const { attempt, settings, change, tell } = useStore()
  const one = songs.length === 1
  const shared = (key: keyof Song) => (songs.every((s) => s[key] === songs[0]![key]) ? String(songs[0]![key] ?? '') : '')
  const [start] = useState(() => Object.fromEntries(texts.map(([key]) => [key, shared(key)])))
  const [values, setValues] = useState<Record<string, string>>(start)
  const [inFiles, setInFiles] = useState(false)
  const [picture, setPicture] = useState<string | null>(null)
  const [releases, setReleases] = useState<Release[] | null>(null)
  const [busy, setBusy] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const album = songs[0]!.album_id
  const finish = (result: { failed: { file: string; reason: string }[] } | undefined) => {
    setBusy(false)
    if (!result) return
    if (result.failed.length) tell(`${count(result.failed.length, 'file')} couldn't be changed: ${result.failed[0]!.reason}.`)
    else close()
  }
  const save = async () => {
    const changes = Object.fromEntries(Object.entries(values).filter(([key, value]) => value !== start[key]))
    if (!Object.keys(changes).length && !picture) return close()
    setBusy(true)
    finish(await attempt(post('/edit', { tracks: songs.map((s) => s.id), changes, in_files: inFiles, cover: picture?.split(',')[1] ?? null })))
  }
  const look = async () => {
    setBusy(true)
    if (!settings.online_info) await change({ online_info: true })
    setReleases((await attempt(get<Release[]>(`/lookup?artist=${encodeURIComponent(values.album_artist || values.artist || '')}&album=${encodeURIComponent(values.album || '')}`))) ?? null)
    setBusy(false)
  }
  const pick = (chosen?: File) => {
    if (!chosen) return
    const reader = new FileReader()
    reader.onload = () => setPicture(String(reader.result))
    reader.readAsDataURL(chosen)
  }
  return (
    <div className="dialog-back">
      <form className="dialog wide-dialog" role="dialog" aria-modal="true" aria-labelledby="edit" onSubmit={(e) => { e.preventDefault(); void save() }}>
        <h2 id="edit">{one ? 'Edit info' : `Edit ${count(songs.length, 'song')}`}</h2>
        <div className="edit">
          <button type="button" className="edit-cover" onClick={() => file.current!.click()} title="Choose another cover">
            {picture ? <span className="picture"><img src={picture} alt="" /></span> : <Picture name={songs[0]!.cover} />}<small>Change cover</small>
          </button>
          <input ref={file} type="file" accept="image/jpeg,image/png" hidden onChange={(e) => pick(e.target.files?.[0])} />
          <div>
            {texts.filter(([key]) => one || (key !== 'title' && key !== 'track_no')).map(([key, label]) => (
              <label key={key} className="field"><span>{label}</span><input value={values[key]} placeholder={!one && !start[key] ? 'Different, or empty' : ''} onChange={(e) => setValues({ ...values, [key]: e.target.value })} /></label>
            ))}
          </div>
        </div>
        {album !== null && values.album && (releases ? (
          <div className="releases">
            <small>{releases.length ? 'Pick your version. All songs of the album get its titles, year and cover.' : 'MusicBrainz found nothing.'}</small>
            {releases.map((r) => <button type="button" key={r.id} disabled={busy} onClick={async () => { setBusy(true); finish(await attempt(post('/lookup', { album, release: r.id, in_files: inFiles }))) }}><b>{r.title}</b><small>{[r.artist, r.year, count(r.tracks, 'song'), r.format, r.country].filter(Boolean).join(' · ')}</small></button>)}
          </div>
        ) : <p><button type="button" className="chip" disabled={busy} onClick={look}>{busy ? 'Looking…' : 'Look up this album online'}</button> <small>Sends the artist and album name to musicbrainz.org.</small></p>)}
        <fieldset>
          <label><input type="radio" checked={!inFiles} onChange={() => setInFiles(false)} /> Only in this app. Your files stay as they are</label>
          <label><input type="radio" checked={inFiles} onChange={() => setInFiles(true)} /> Inside the files too, so other players see it</label>
        </fieldset>
        <div className="buttons"><button className="main-button" disabled={busy}>Save</button><button type="button" onClick={close}>Cancel</button></div>
      </form>
    </div>
  )
}
