import { useEffect, useState } from 'react'
import { get, post, remove, type SmartList, type Song } from './api.ts'
import { count } from './format.ts'
import { Icon } from './Icon.tsx'
import { Picture, PlayButtons, SongList } from './Library.tsx'
import { useList, useStore } from './store.tsx'

type Mix = { name: string; songs: Song[] }

export function Discover() {
  const { play, settings, change, listening, attempt, findOnSoulseek } = useStore()
  const mixes = useList<Mix[]>(`/mixes?a=${settings.adventure}`)
  const [open, setOpen] = useState(0)
  const [artists, setArtists] = useState<{ name: string; because: string[] }[] | null>(null)
  const [asking, setAsking] = useState(false)
  const [brave, setBrave] = useState(settings.adventure)
  const chosen = mixes?.[Math.min(open, mixes.length - 1)]
  const find = async () => {
    setAsking(true)
    if (!settings.online_info) await change({ online_info: true })
    setArtists((await attempt(get<{ name: string; because: string[] }[]>('/new-artists'))) ?? null)
    setAsking(false)
  }
  return (
    <>
      <h1>Discover</h1>
      <label className="brave">Familiar
        <input type="range" className="range" min={0} max={100} value={brave} aria-label="How adventurous" style={{ '--done': `${brave}%` } as React.CSSProperties}
          onChange={(e) => setBrave(Number(e.target.value))} onPointerUp={() => change({ adventure: brave })} onKeyUp={() => change({ adventure: brave })} />
        Adventurous
      </label>
      {listening && <p className="quiet">Listening to how your songs sound: {listening.done.toLocaleString('en')} of {listening.total.toLocaleString('en')}. Mixes get better as this goes on.</p>}
      {mixes && !mixes.length && <p className="quiet">Add some music first, and play a few songs. Then your mixes appear here.</p>}
      <div className="mixes">
        {mixes?.map((mix, i) => (
          <button key={mix.name} className="mix" aria-pressed={mix === chosen} onClick={() => setOpen(i)}>
            <span className="mix-art">{[...new Map(mix.songs.map((s) => [s.cover, s])).values()].slice(0, 4).map((s) => <Picture key={s.id} name={s.cover} />)}</span>
            <b>{mix.name}</b><small>{count(mix.songs.length, 'song')}</small>
          </button>
        ))}
      </div>
      {chosen && (
        <section>
          <h2>{chosen.name}</h2>
          <PlayButtons onPlay={(shuffle) => play(chosen.songs, 0, `mix:${chosen.name}`, shuffle)} />
          <SongList songs={chosen.songs} origin={`mix:${chosen.name}`} />
        </section>
      )}
      <h2>New to you</h2>
      {artists ? (
        artists.length ? <div className="found-artists">{artists.map((a) => (
          <div key={a.name} className="folder"><Icon name="person" /><b>{a.name}</b><small>because of {a.because.join(' and ')}</small><button className="chip" onClick={() => findOnSoulseek(a.name)}>Search Soulseek</button></div>
        ))}</div> : <p className="quiet">Nothing new found this time.</p>
      ) : (
        <div className="ask">
          <p className="quiet">Artists you don't have, liked by people who play the same music. This sends the names of your top artists to musicbrainz.org and listenbrainz.org, but not your history.</p>
          <button className="chip" disabled={asking} onClick={find}>{asking ? 'Looking… this takes a few seconds' : settings.online_info ? 'Find new artists' : 'Turn on and find new artists'}</button>
        </div>
      )}
    </>
  )
}

export function Missing({ artist }: { artist: string }) {
  const { settings, change, attempt, findOnSoulseek } = useStore()
  const [found, setFound] = useState<{ known: boolean; missing: { title: string; year: number | null }[] } | null>(null)
  const [asking, setAsking] = useState(false)
  useEffect(() => setFound(null), [artist])
  const look = async () => {
    setAsking(true)
    if (!settings.online_info) await change({ online_info: true })
    setFound((await attempt(get<typeof found>(`/missing?artist=${encodeURIComponent(artist)}`))) ?? null)
    setAsking(false)
  }
  if (!found)
    return <p className="ask"><button className="chip" disabled={asking} onClick={look} title="Sends the artist's name to musicbrainz.org and listenbrainz.org">{asking ? 'Looking…' : 'Which albums am I missing?'}</button>{!settings.online_info && <small> This sends the artist's name to musicbrainz.org and listenbrainz.org.</small>}</p>
  return (
    <section>
      <h2>Missing studio albums</h2>
      {!found.known ? <p className="quiet">MusicBrainz doesn't know this artist.</p> : !found.missing.length ? <p className="quiet">None. You have them all.</p> : found.missing.map((a) => (
        <div key={a.title} className="folder"><Icon name="disc" /><b>{a.title}</b><small>{a.year}</small><button className="chip" onClick={() => findOnSoulseek(`${artist} ${a.title}`)}>Search Soulseek</button></div>
      ))}
    </section>
  )
}


const fields = [
  ['genre', 'Genre contains', 'text'], ['artist', 'Artist contains', 'text'], ['from_year', 'From year', 'number'], ['to_year', 'To year', 'number'],
  ['added_days', 'Added in the last … days', 'number'], ['min_plays', 'Played at least … times', 'number'], ['max_plays', 'Played at most … times', 'number'],
  ['unplayed_days', 'Not played for … days', 'number'], ['favourite', 'Only favourites', 'checkbox'], ['lossless', 'Only lossless', 'checkbox'],
] as const

export function SmartEditor({ list, close }: { list: Partial<SmartList>; close: () => void }) {
  const { attempt, go } = useStore()
  const [name, setName] = useState(list.name ?? '')
  const [rules, setRules] = useState<Record<string, string | number | boolean>>(list.rules ?? {})
  const save = async () => {
    const saved = await attempt(post<{ id: number }>('/smart', { id: list.id ?? null, name, rules }))
    if (!saved) return
    close()
    go({ name: 'smart', id: saved.id })
  }
  return (
    <div className="dialog-back">
      <form className="dialog" role="dialog" aria-modal="true" aria-labelledby="smart" onSubmit={(e) => { e.preventDefault(); void save() }}>
        <h2 id="smart">Smart playlist</h2>
        <p>It fills itself with songs that fit every rule you set.</p>
        <label className="field"><span>Name</span><input autoFocus value={name} onChange={(e) => setName(e.target.value)} /></label>
        {fields.map(([key, label, type]) => (
          <label key={key} className="field"><span>{label}</span>
            {type === 'checkbox' ? <input type="checkbox" checked={!!rules[key]} onChange={(e) => setRules({ ...rules, [key]: e.target.checked })} />
              : <input type={type} min={0} value={String(rules[key] ?? '')} onChange={(e) => setRules({ ...rules, [key]: e.target.value })} />}
          </label>
        ))}
        <label className="field"><span>Order</span><select value={String(rules.sort ?? 'random')} onChange={(e) => setRules({ ...rules, sort: e.target.value })}><option value="random">Random</option><option value="added">Newest first</option><option value="plays">Most played first</option><option value="oldest">Longest not played first</option></select></label>
        <label className="field"><span>At most … songs</span><input type="number" min={1} value={String(rules.limit ?? 100)} onChange={(e) => setRules({ ...rules, limit: e.target.value })} /></label>
        <div className="buttons"><button className="main-button">Save</button><button type="button" onClick={close}>Cancel</button></div>
      </form>
    </div>
  )
}

export function SmartPage({ id }: { id: number }) {
  const { smart, play, attempt, go } = useStore()
  const about = smart.find((s) => s.id === id)
  const songs = useList<Song[]>(about ? `/smart/${id}?v=${encodeURIComponent(JSON.stringify(about.rules))}` : null)
  const [editing, setEditing] = useState(false)
  if (!about) return null
  return (
    <>
      <h1>{about.name} <small>smart playlist{songs && ` · ${count(songs.length, 'song')}`}</small></h1>
      {songs && (
        <PlayButtons onPlay={(shuffle) => play(songs, 0, `smart:${id}`, shuffle)}>
          <button onClick={() => setEditing(true)}>Change rules</button>
          <button onClick={() => void attempt(remove(`/smart/${id}`)).then(() => go({ name: 'lobby' }))}>Delete</button>
        </PlayButtons>
      )}
      {songs && (songs.length ? <SongList songs={songs} origin={`smart:${id}`} /> : <p className="quiet">No songs fit these rules.</p>)}
      {editing && <SmartEditor list={about} close={() => setEditing(false)} />}
    </>
  )
}
