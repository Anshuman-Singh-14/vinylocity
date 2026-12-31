import { useEffect, useMemo, useRef, useState } from 'react'
import { get, post, remove, type Found } from './api.ts'
import { albums, plain, type Album } from './copies.ts'
import { count, size, time } from './format.ts'
import { Icon } from './Icon.tsx'
import { useStore } from './store.tsx'

export function SoulseekPage() {
  const { soulseek } = useStore()
  const [settingUp, setSettingUp] = useState(false)
  if (!soulseek.installed) return <Install />
  if (!soulseek.username || settingUp) return <Account close={soulseek.username ? () => setSettingUp(false) : undefined} />
  return <Finder setUp={() => setSettingUp(true)} />
}

function Install() {
  const { soulseek, attempt } = useStore()
  const { installing, problem } = soulseek
  return (
    <div className="setup">
      <h1>Add Soulseek</h1>
      <p>Soulseek is a network where people share music files with each other. With it you can search for albums and get them here, straight into your library. The player works fine without it.</p>
      <ul>
        <li>This downloads <b>slskd</b>, a separate free program ({size(soulseek.size)}, from github.com/slskd). It runs in the background only while this app is open.</li>
        <li>You need a Soulseek account. A new name and password make one by themselves.</li>
        <li>Sharing your own files is up to you, and stays off unless you choose a folder.</li>
        <li>Much of the music there is copyrighted. What you download and share is your own responsibility.</li>
      </ul>
      {problem && <p className="problem">{problem}</p>}
      <button className="main-button" disabled={!!installing} onClick={() => void attempt(post('/soulseek/install'))}>{installing ? `Downloading ${Math.round((installing.done / installing.total) * 100)}%` : problem ? 'Try again' : 'Download and add it'}</button>
    </div>
  )
}

function Account({ close }: { close?: () => void }) {
  const { soulseek, attempt } = useStore()
  const [username, setUsername] = useState(soulseek.username ?? '')
  const [password, setPassword] = useState('')
  const [share, setShare] = useState(soulseek.share)
  const [busy, setBusy] = useState(false)
  const choose = async () => {
    const path = window.pywebview ? await window.pywebview.api.choose_folder() : window.prompt('Folder to share')
    if (path) setShare(path)
  }
  const save = async () => {
    setBusy(true)
    const saved = await attempt(post('/soulseek/account', { username, password, share }))
    setBusy(false)
    if (saved) close?.()
  }
  return (
    <form className="setup" onSubmit={(e) => { e.preventDefault(); void save() }}>
      <h1>Soulseek account</h1>
      <p>Use your account, or make up a new name and password. If the name is free, it's yours. Windows encrypts the password for you alone.</p>
      <label className="field"><span>Username</span><input autoComplete="off" value={username} onChange={(e) => setUsername(e.target.value)} /></label>
      <label className="field"><span>Password</span><input type="password" autoComplete="off" value={password} placeholder={soulseek.username ? 'Unchanged' : ''} onChange={(e) => setPassword(e.target.value)} /></label>
      <h2>Share something back?</h2>
      <p>People there expect you to share too, and some don't let you download from them if you don't. On the other hand, uploading copyrighted music is usually riskier legally than downloading it. You choose, and you can change it any time.</p>
      <fieldset>
        <label><input type="radio" checked={!share} onChange={() => setShare(null)} /> Share nothing</label>
        <label><input type="radio" checked={!!share} onChange={choose} /> Share one folder{share && <>: <b>{share}</b> <button type="button" className="link" onClick={choose}>Change</button></>}</label>
      </fieldset>
      <div className="buttons">
        <button className="main-button" disabled={busy}>{busy ? 'Starting…' : 'Save and connect'}</button>
        {close && <button type="button" onClick={close}>Cancel</button>}
        {soulseek.username && <button type="button" onClick={() => void attempt(remove('/soulseek/account')).then(() => close?.())}>Sign out</button>}
      </div>
    </form>
  )
}

const PAGE = 18
let lastSearch: { text: string; found: Found[] } | null = null // still there when you come back to the page

function Finder({ setUp }: { setUp: () => void }) {
  const { soulseek, downloads, attempt, wanted, sources } = useStore()
  const [text, setText] = useState(wanted || lastSearch?.text || '')
  const [found, setFound] = useState<Found[] | null>(wanted && wanted !== lastSearch?.text ? null : (lastSearch?.found ?? null))
  const [busy, setBusy] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  const [limit, setLimit] = useState(PAGE)
  const [lossless, setLossless] = useState(true)
  const asked = useRef(false)
  const search = async (words: string) => {
    if (!words.trim() || busy) return
    setBusy(true)
    const answer = await attempt(get<Found[]>(`/soulseek/search?q=${encodeURIComponent(words)}`))
    if (answer) {
      setFound((lastSearch = { text: words, found: answer }).found)
      setOpen(null)
      setLimit(PAGE)
    }
    setBusy(false)
  }
  useEffect(() => {
    if (wanted && wanted !== lastSearch?.text && soulseek.online && !asked.current) {
      asked.current = true
      void search(wanted)
    }
  })
  const all = useMemo(() => albums((found ?? []).filter((f) => !lossless || f.lossless), lastSearch?.text ?? ''), [found, lossless])
  const [whole, loose] = [all.filter((a) => !a.loose).sort((a, b) => b.copies.length - a.copies.length), all.filter((a) => a.loose)]
  const hidden = lossless && found ? found.filter((f) => !f.lossless).length : 0
  const card = (a: Album) => <Result key={a.key} album={a} search={lastSearch?.text ?? ''} open={open === a.key} toggle={() => setOpen(open === a.key ? null : a.key)} />
  const home = sources.find((s) => s.home)
  return (
    <>
      <h1>Soulseek <small className={soulseek.online ? 'online' : ''}>{soulseek.online ? `connected as ${soulseek.username}` : soulseek.problem || 'connecting…'}</small></h1>
      <form className="find" onSubmit={(e) => { e.preventDefault(); void search(text) }}>
        <label className="search"><Icon name="search" size={15} /><input autoFocus value={text} placeholder="Artist and album" aria-label="Search Soulseek" onChange={(e) => setText(e.target.value)} /></label>
        <button className="main-button" disabled={busy || !soulseek.online}>{busy ? 'Searching…' : 'Search'}</button>
        <button type="button" className="chip" aria-pressed={lossless} onClick={() => setLossless(!lossless)}>Lossless only</button>
        <button type="button" className="round" aria-label="Account and sharing" title="Account and sharing" onClick={setUp}><Icon name="gear" size={17} /></button>
      </form>
      {(!found || !home) && <p className="quiet">{home ? `Downloads go to ${home.path} and appear in your library right away.` : 'Add a folder on this PC first. Downloads go there.'}</p>}
      {!!downloads.length && (
        <section>
          <h2>Downloads</h2>
          {downloads.map((d) => (
            <div key={d.id} className="download" style={{ '--part': d.done } as React.CSSProperties}>
              <span><b>{d.name}</b><small>{[count(d.files, 'song'), size(d.size), d.username].join(' · ')}</small></span>
              <small className={d.state === 'failed' || d.state === 'partly' ? 'problem' : ''}>{{ waiting: d.speed ? `${Math.round(d.done * 100)}% · ${size(d.speed)}/s` : d.done ? `${Math.round(d.done * 100)}%` : 'Waiting for the other person', adding: 'Adding to your library', done: d.message || 'In your library', partly: d.message, failed: d.message }[d.state]}</small>
              <button className="chip" onClick={() => void attempt(remove(`/downloads/${d.id}`))}>{d.state === 'waiting' ? 'Cancel' : 'Clear'}</button>
            </div>
          ))}
        </section>
      )}
      {found && !all.length && <p className="quiet">Nothing found{hidden ? `, apart from MP3s and similar (${count(hidden, 'folder')}). Turn off “Lossless only” to see them` : ''}.</p>}
      {!!whole.length && <div className="found">{whole.slice(0, limit).map(card)}</div>}
      {whole.length > limit && <button className="chip more" onClick={() => setLimit(limit + PAGE * 2)}>Show more albums</button>}
      {!!loose.length && (
        <details className="loose" open={!whole.length}>
          <summary>Singles and loose songs <small>{loose.length}</small></summary>
          <div className="found">{loose.slice(0, 60).map(card)}</div>
        </details>
      )}
    </>
  )
}

const quality = (f: Found) => f.format + (f.bit_depth && f.sample_rate ? ` ${f.bit_depth}/${f.sample_rate / 1000}` : f.bitrate ? ` ${f.bitrate}` : '')

function Result({ album, search, open, toggle }: { album: Album; search: string; open: boolean; toggle: () => void }) {
  const { attempt, tell } = useStore()
  const [chosen, setChosen] = useState(0)
  const [every, setEvery] = useState(false)
  const [only, setOnly] = useState<Set<string>>(new Set()) // the ticked songs. None means the whole album
  const [asked, setAsked] = useState(false)
  const copy = album.copies[chosen] ?? album.copies[0]!
  const files = only.size ? copy.files.filter((f) => only.has(f.filename)) : copy.files
  const words = plain(search).split(' ')
  const artist = album.artist && !plain(album.artist).split(' ').every((w) => words.includes(w)) ? album.artist : null
  const download = async () => {
    setAsked(true)
    if (await attempt(post('/downloads', { username: copy.username, folder: copy.folder, files }))) tell(`Downloading ${only.size ? `${count(files.length, 'song')} from ` : ''}${album.title}.`)
    else setAsked(false)
  }
  const choose = (index: number) => {
    setChosen(index)
    setOnly(new Set())
    setAsked(false)
  }
  return (
    <div className={`result ${open ? 'open' : ''}`}>
      <div className="result-top">
        <button className="result-name" aria-expanded={open} onClick={toggle}><b>{album.title}</b><small>{[artist, album.year, count(copy.files.length, 'song'), quality(copy)].filter(Boolean).join(' · ')}</small></button>
        <button className="chip" disabled={asked} onClick={download}>{asked ? 'Added' : only.size ? `Get ${count(files.length, 'song')}` : open ? 'Get all' : 'Get'}</button>
      </div>
      {open && (
        <div className="result-more">
          <div>
            <h3>{album.copies.length > 1 ? `${album.copies.length} copies` : 'Shared by'}</h3>
            {album.copies.slice(0, every ? undefined : 5).map((c, i) => (
              <label key={c.username + c.folder} className="copy"><input type="radio" checked={c === copy} onChange={() => choose(i)} />
                <span><b>{quality(c)} · {count(c.files.length, 'song')}</b><small title={c.folder}>{c.name}</small><small>{[size(c.size), c.free ? `free now, ${size(c.speed)}/s` : `${c.waiting} waiting`, c.username].join(' · ')}</small></span></label>
            ))}
            {!every && album.copies.length > 5 && <button className="chip" onClick={() => setEvery(true)}>Show all {album.copies.length}</button>}
          </div>
          <div>
            <Songs files={copy.files} picked={only} pick={(next) => { setOnly(next); setAsked(false) }} />
          </div>
        </div>
      )}
    </div>
  )
}

/** Click a song to tick it, or hold the button and move over several. They all get what the first one got. */
function Songs({ files, picked, pick }: { files: Found['files']; picked: Set<string>; pick: (next: Set<string>) => void }) {
  const drag = useRef<{ from: number; on: boolean; before: Set<string> } | null>(null)
  useEffect(() => {
    const end = () => { drag.current = null }
    window.addEventListener('pointerup', end)
    window.addEventListener('pointercancel', end)
    return () => { window.removeEventListener('pointerup', end); window.removeEventListener('pointercancel', end) }
  }, [])
  const reach = (to: number) => {
    const { from, on, before } = drag.current!
    const next = new Set(before)
    // The whole stretch, because a fast mouse skips rows.
    for (const f of files.slice(Math.min(from, to), Math.max(from, to) + 1)) on ? next.add(f.filename) : next.delete(f.filename)
    pick(next)
  }
  const start = (index: number) => {
    drag.current = { from: index, on: !picked.has(files[index]!.filename), before: picked }
    reach(index)
  }
  const all = picked.size === files.length
  return (
    <>
      <div className="songs-top"><h3>Songs</h3><button className="chip" onClick={() => pick(new Set(all ? [] : files.map((f) => f.filename)))}>{all ? 'Deselect all' : 'Select all'}</button></div>
      <div className="songs">
        {files.map((f, i) => (
          <div key={f.filename} className={`result-file ${picked.has(f.filename) ? 'picked' : ''}`}
            onPointerDown={(e) => { if (e.button === 0) { e.currentTarget.releasePointerCapture?.(e.pointerId); start(i) } }}
            onPointerEnter={(e) => {
              if (!drag.current) return
              if (!e.buttons) { drag.current = null; return } // let go outside the window
              reach(i)
              e.currentTarget.scrollIntoView({ block: 'nearest' })
            }}>
            <input type="checkbox" aria-label={f.name} checked={picked.has(f.filename)} onChange={() => { start(i); drag.current = null }} />
            <span>{f.name}</span><small>{f.length ? time(f.length) : size(f.size)}</small>
          </div>
        ))}
      </div>
    </>
  )
}
