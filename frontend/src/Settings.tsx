import { useState } from 'react'
import { post, remove, type Stats } from './api.ts'
import { Equaliser } from './Equaliser.tsx'
import { count, long, size } from './format.ts'
import { useAddFolder } from './Library.tsx'
import { useList, useStore } from './store.tsx'
import { Tidying, TidyButton } from './Tidy.tsx'
import { VISUALS, type Visual } from './visuals.ts'

const Switch = ({ label, about, on, set }: { label: string; about?: string; on: boolean; set: (on: boolean) => void }) => (
  <label className="setting">
    <span><b>{label}</b>{about && <small>{about}</small>}</span>
    <input type="checkbox" role="switch" checked={on} onChange={(e) => set(e.target.checked)} />
  </label>
)

const tabs = { library: 'Library', look: 'Look', sound: 'Sound', online: 'Online' } as const
type Tab = keyof typeof tabs
let lastTab: Tab = 'library'

const Slider = ({ label, about, value, set, most = 100 }: { label: string; about?: string; value: number; set: (value: number) => void; most?: number }) => (
  <label className="setting"><span><b>{label}</b>{about && <small>{about}</small>}</span><input type="range" className="range" min={0} max={most} value={value} style={{ '--done': `${(value / most) * 100}%` } as React.CSSProperties} onChange={(e) => set(Number(e.target.value))} /></label>
)

export function SettingsPage() {
  const { settings, change, sources, attempt, version, built, name, scan } = useStore()
  const add = useAddFolder()
  const [sure, setSure] = useState<number | null>(null)
  const [tab, setTab] = useState(lastTab)
  const show = (name: Tab) => setTab((lastTab = name))
  return (
    <div className="settings">
      <h1>Settings <small>{name} {version} · {built}</small></h1>
      <div className="segments" role="tablist">{(Object.keys(tabs) as Tab[]).map((t) => <button key={t} role="tab" aria-selected={tab === t} onClick={() => show(t)}>{tabs[t]}</button>)}</div>
      {tab === 'library' && <>
      <p className="quiet">Your files stay where they are. New copies go into the home folder.</p>
      {sources.map((s) => (
        <div key={s.id} className={`source frost-pane ${s.available ? '' : 'away'}`}>
          <span><b>{s.path}</b><small>{[s.available ? null : 'Not connected', s.external ? 'External drive' : 'This PC', count(s.tracks, 'song'), size(s.size)].filter(Boolean).join(' · ')}</small></span>
          {s.home ? <span className="tag">Home</span> : !s.external && <button onClick={() => void attempt(post(`/sources/${s.id}/home`))}>Make home</button>}
          <TidyButton source={s} />
          <button onBlur={() => setSure(null)} onClick={() => (sure === s.id ? void attempt(remove(`/sources/${s.id}`)) : setSure(s.id))}>{sure === s.id ? 'Remove from the library? Files stay' : 'Remove'}</button>
        </div>
      ))}
      <div className="buttons">
        <button className="main-button" onClick={add}>Add a folder</button>
        <button disabled={!!scan || !sources.length} onClick={() => void attempt(post('/scan'))}>{scan ? 'Scanning…' : 'Scan again'}</button>
      </div>

      {sources.length > 0 && <Tidying />}
      <h2>Copies</h2>
      <label className="setting">
        <span><b>When I favourite a song on an external drive</b></span>
        <select value={settings.keep_copy} onChange={(e) => change({ keep_copy: e.target.value as typeof settings.keep_copy })}>
          <option value="ask">Ask about a copy</option><option value="song">Copy the song to this PC</option><option value="album">Copy the whole album</option><option value="never">Do nothing</option>
        </select>
      </label>
      <Switch label="Listen through songs in the background" about="Finds fake lossless files, and learns what sounds alike. Only on mains power, and nothing leaves this PC" on={settings.analyse} set={(analyse) => void change({ analyse })} />
      </>}
      {tab === 'look' && <>
      <Switch label="Colours from the album cover" about="The whole app follows the song that's playing" on={settings.theme === 'art'} set={(on) => change({ theme: on ? 'art' : 'color' })} />
      <label className="setting"><span><b>Your colour</b><small>{settings.theme === 'art' ? 'Used when nothing plays' : 'Used everywhere'}</small></span><input type="color" value={settings.color} onChange={(e) => change({ color: e.target.value })} /></label>
      <Switch label="Glass" about="Shows your desktop through the window" on={settings.glass} set={(glass) => change({ glass })} />
      {settings.glass && <Slider label="Blur" about="0 is clear, 100 is fully blurred" value={settings.blur} set={(blur) => change({ blur })} />}
      {settings.glass && <Slider label="See-through" about="0 is solid, 100 shows all of what is behind" value={settings.clear} set={(clear) => change({ clear })} />}
      <Switch label="Spinning record" about="In the full view. Click the cover to see only the record" on={settings.disc} set={(disc) => change({ disc })} />
      <h2>Moving with the music</h2>
      <div className="setting"><span><b>Picture in the full view</b><small>Press V there to change it</small></span><select value={settings.visual} onChange={(e) => void change({ visual: e.target.value as Visual })}>{Object.entries(VISUALS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></div>
      <Slider label="Strength" value={settings.visual_strength} set={(visual_strength) => change({ visual_strength })} />
      <Switch label="Cover and light" about="They move softly with the bass" on={settings.pulse} set={(pulse) => change({ pulse })} />
      <Switch label="Glowing lyrics" about="The glow follows the music" on={settings.glow} set={(glow) => change({ glow })} />
      <Switch label="Colours follow the song" about="Calmer in quiet parts, stronger in loud ones" on={settings.mood} set={(mood) => change({ mood })} />
      <label className="setting"><span><b>Fill the screen when I'm away</b><small>While music plays and this window is in front. Move the mouse to come back</small></span><select value={settings.idle_show} onChange={(e) => void change({ idle_show: Number(e.target.value) })}><option value={0}>Never</option>{[1, 2, 5, 10, 20].map((m) => <option key={m} value={m}>After {m} {m === 1 ? 'minute' : 'minutes'}</option>)}</select></label>
      <Switch label="Player bar" about="A quiet spectrum behind the buttons" on={settings.bar_visual} set={(bar_visual) => change({ bar_visual })} />
      <Switch label="Song shape" about="The seek bar shows the loud and quiet parts" on={settings.wave} set={(wave) => change({ wave })} />
      </>}
      {tab === 'sound' && <>
      <Equaliser />
      <h2>Playback</h2>
      <Slider label={settings.crossfade ? `Crossfade: ${settings.crossfade} seconds` : 'Crossfade: off'} about="Songs overlap. An album played in order stays as it is" value={settings.crossfade} set={(crossfade) => change({ crossfade })} most={12} />
      <Switch label="Keep playing similar songs" about="When the queue ends, carry on with songs from your library" on={settings.autoplay} set={(autoplay) => change({ autoplay })} />
      <label className="setting"><span><b>Play everything equally loud</b><small>Uses the ReplayGain tags in your files, if they have them</small></span><select value={settings.replaygain} onChange={(e) => void change({ replaygain: e.target.value as typeof settings.replaygain })}><option value="off">Off</option><option value="track">Every song</option><option value="album">Every album</option></select></label>
      </>}
      {tab === 'online' && <>
      <p className="quiet">All off unless you turn them on.</p>
      <Switch label="Look for lyrics online" about="Sends the artist, title, album and length of songs you view to lrclib.net" on={settings.online_lyrics} set={(online_lyrics) => change({ online_lyrics })} />
      <Switch label="Music info online" about="For missing albums, new artists and looking up tags. Sends artist and album names to musicbrainz.org and listenbrainz.org" on={settings.online_info} set={(online_info) => void change({ online_info })} />
      </>}
    </div>
  )
}

export function StatsPage() {
  const [days, setDays] = useState<number | null>(30)
  const stats = useList<Stats>(`/stats${days ? `?days=${days}` : ''}`)
  const { go } = useStore()
  const most = Math.max(1, ...(stats?.artists.map((a) => a.seconds) ?? []))
  const mostSong = Math.max(1, ...(stats?.songs.map((a) => a.seconds) ?? []))
  return (
    <>
      <h1>Your listening</h1>
      <div className="tools">
        {([[7, '7 days'], [30, '30 days'], [365, 'A year'], [null, 'All time']] as const).map(([n, label]) => (
          <button key={label} className="chip" aria-pressed={days === n} onClick={() => setDays(n)}>{label}</button>
        ))}
      </div>
      {stats && (stats.total.seconds < 1 ? <p className="quiet">Nothing yet. Play something, and it shows up here.</p> : (
        <>
          <div className="totals">
            {[[long(stats.total.seconds), 'listened'], [stats.total.plays, 'songs played'], [stats.total.artists, 'artists'], [stats.total.skips ?? 0, 'skipped']].map(([n, label]) => (
              <div key={label} className="frost-pane"><b>{n}</b><small>{label}</small></div>
            ))}
          </div>
          <div className="charts">
            <section><h2>Top artists</h2>
              {stats.artists.map((a) => <button key={a.name} className="chart" onClick={() => go({ name: 'artist', artist: a.name })} style={{ '--part': a.seconds / most } as React.CSSProperties}><b>{a.name}</b><small>{long(a.seconds)}</small></button>)}
            </section>
            <section><h2>Top songs</h2>
              {stats.songs.map((s) => <div key={s.id} className="chart" style={{ '--part': s.seconds / mostSong } as React.CSSProperties}><b>{s.name} <small>{s.artist}</small></b><small>{long(s.seconds)}</small></div>)}
            </section>
          </div>
        </>
      ))}
    </>
  )
}
