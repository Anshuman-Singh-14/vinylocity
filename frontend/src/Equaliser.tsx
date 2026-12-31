import { useEffect, useRef, useState } from 'react'
import { get, post, put } from './api.ts'
import { BANDS, curve, filtersOf, type Eq, type Headphone } from './equaliser.ts'
import { Icon } from './Icon.tsx'
import { useLatest } from './latest.ts'
import { useStore } from './store.tsx'

const MOST = 12
const [WIDE, HIGH] = [1000, 200]
const same = (a: number[], b: number[]) => a.every((g, i) => Math.abs(g - b[i]!) < 0.05)
const label = (f: number) => (f < 1000 ? String(f) : `${f / 1000}k`)
const signed = (g: number) => (Math.abs(g) < 0.05 ? '0' : `${g > 0 ? '+' : '−'}${Math.abs(g).toFixed(1).replace('.0', '')}`)

export function Equaliser() {
  const { settings, change, attempt, tell } = useStore()
  const [eq, setEq] = useState<Eq>(settings.equaliser)
  const [presets, setPresets] = useState<Record<string, number[]>>({})
  const [name, setName] = useState<string | null>(null)
  const touched = useRef(0)
  useEffect(() => { void attempt(get<Record<string, number[]>>('/equaliser/presets')).then((p) => p && setPresets(p)) }, []) // eslint-disable-line
  useEffect(() => { if (Date.now() - touched.current > 700) setEq(settings.equaliser) }, [settings.equaliser])
  const send = useLatest((equaliser: Eq) => attempt(put('/settings', { equaliser })))
  const set = (values: Partial<Eq>) => {
    const next = { ...eq, on: true, ...values }
    touched.current = Date.now()
    setEq(next)
    send(next)
  }
  const own = settings.eq_presets
  const mine = own.find((p) => p.name === eq.preset)
  const known = mine?.gains ?? presets[eq.preset]
  const changed = !!known && !same(known, eq.gains)
  const pick = (value: string) => {
    const gains = own.find((p) => p.name === value)?.gains ?? presets[value]
    if (gains) set({ preset: value, gains: [...gains] })
  }
  const band = (i: number, gain: number) => set({ gains: eq.gains.map((g, j) => (j === i ? Math.round(Math.max(-MOST, Math.min(MOST, gain)) * 10) / 10 : g)) })
  const bands = useRef<HTMLDivElement>(null)
  const latest = useRef(band)
  latest.current = band
  const gains = useRef(eq.gains)
  gains.current = eq.gains
  useEffect(() => {
    const wheel = (e: WheelEvent) => {
      const i = [...bands.current!.children].findIndex((c) => c.contains(e.target as Node))
      if (i < 0 || !(e.target as Element).matches('input')) return // elsewhere the page scrolls as usual
      e.preventDefault()
      latest.current(i, gains.current[i]! - Math.sign(e.deltaY) * 0.5)
    }
    const element = bands.current!
    element.addEventListener('wheel', wheel, { passive: false })
    return () => element.removeEventListener('wheel', wheel)
  }, [])
  const save = () => {
    const title = name!.trim()
    if (!title) return
    if (presets[title]) return tell('That name belongs to a built-in preset. Choose another.')
    void change({ eq_presets: [...own.filter((p) => p.name !== title), { name: title, gains: eq.gains }] })
    set({ preset: title })
    setName(null)
    tell(`Saved “${title}”.`)
  }
  const points = curve(filtersOf(eq))
  const room = Math.max(0, ...points)
  const y = (db: number) => HIGH / 2 - (db / 13) * (HIGH / 2)
  const line = points.map((db, i) => `${i ? 'L' : 'M'}${((i / (points.length - 1)) * WIDE).toFixed(1)} ${y(db).toFixed(1)}`).join('')
  return (
    <section className={`eq ${eq.on ? '' : 'off'}`}>
      <label className="setting"><span><b>Equaliser</b><small>Off means the sound isn't touched at all</small></span><input type="checkbox" role="switch" checked={eq.on} onChange={(e) => set({ on: e.target.checked })} /></label>
      <div className="eq-top">
        <select value={known ? eq.preset : ''} aria-label="Preset" onChange={(e) => pick(e.target.value)}>
          {!known && <option value="" disabled>Custom</option>}
          {!!own.length && <optgroup label="Yours">{own.map((p) => <option key={p.name}>{p.name}</option>)}</optgroup>}
          <optgroup label="Built in">{Object.keys(presets).map((p) => <option key={p}>{p}</option>)}</optgroup>
        </select>
        {changed && <small>changed</small>}
        <span className="drag" />
        {name === null ? (
          <>
            {changed && <button className="chip" onClick={() => pick(eq.preset)}>Undo changes</button>}
            {mine && changed && <button className="chip" onClick={() => void change({ eq_presets: own.map((p) => (p === mine ? { ...p, gains: eq.gains } : p)) })}>Update “{mine.name}”</button>}
            {mine && !changed && <button className="chip" onClick={() => { void change({ eq_presets: own.filter((p) => p !== mine) }); set({ preset: 'Flat', gains: [...presets.Flat!] }) }}>Delete preset</button>}
            <button className="chip" onClick={() => setName('')}>Save as preset</button>
          </>
        ) : (
          <form className="eq-save" onSubmit={(e) => { e.preventDefault(); save() }}>
            <input autoFocus maxLength={60} value={name} placeholder="Name" aria-label="Name of the preset" onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setName(null) } }} />
            <button className="chip" aria-pressed="true" disabled={!name.trim()}>Save</button><button type="button" className="chip" onClick={() => setName(null)}>Cancel</button>
          </form>
        )}
      </div>
      <div className="eq-board">
        <svg viewBox={`0 0 ${WIDE} ${HIGH}`} preserveAspectRatio="none" aria-hidden="true">
          {[-10, -5, 0, 5, 10].map((db) => <line key={db} x1="0" x2={WIDE} y1={y(db)} y2={y(db)} className={db ? '' : 'zero'} />)}
          <path className="fill" d={`${line}L${WIDE} ${HIGH / 2}L0 ${HIGH / 2}Z`} /><path className="line" d={line} />
        </svg>
        <div className="eq-bands" ref={bands}>
          {BANDS.map((f, i) => (
            <label key={f} title="Double-click to reset" onDoubleClick={() => band(i, 0)}>
              <output>{signed(eq.gains[i]!)}</output>
              <input type="range" min={-MOST} max={MOST} step={0.1} value={eq.gains[i]!} aria-label={`${label(f)} hertz`} onChange={(e) => band(i, Number(e.target.value))} />
              <small>{label(f)}</small>
            </label>
          ))}
        </div>
      </div>
      <p className="quiet eq-note">{room > 0.1 ? `Everything plays ${room.toFixed(1)} dB softer, so the boosts can't distort.` : 'No boosts, so nothing is turned down.'}</p>
      <Headphones chosen={eq.headphone} choose={(headphone) => set({ headphone })} />
    </section>
  )
}

function Headphones({ chosen, choose }: { chosen: Headphone | null; choose: (h: Headphone | null) => void }) {
  const { attempt } = useStore()
  const [text, setText] = useState('')
  const [found, setFound] = useState<{ name: string; by: string; path: string }[] | null>(null)
  const [busy, setBusy] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const work = async <T,>(promise: Promise<T>) => {
    setBusy(true)
    const answer = await attempt(promise)
    setBusy(false)
    return answer
  }
  const take = (answer: Headphone | undefined) => {
    if (!answer) return
    choose(answer)
    setFound(null)
    setText('')
  }
  return (
    <div className="headphones">
      <h3>Your headphones</h3>
      <p className="quiet">Evens out what your model gets wrong, from lab measurements. It works together with the bands above.</p>
      {chosen && <div className="folder chosen"><Icon name="check" size={18} /><b>{chosen.name}</b><small>{chosen.by && `Measured by ${chosen.by}`}</small><button className="chip" onClick={() => choose(null)}>Remove</button></div>}
      <form className="find" onSubmit={(e) => { e.preventDefault(); if (text.trim()) void work(get<NonNullable<typeof found>>(`/equaliser/headphones?q=${encodeURIComponent(text)}`)).then((f) => f && setFound(f)) }}>
        <label className="search"><Icon name="search" size={15} /><input value={text} placeholder="Such as HD 600 or AirPods Pro" aria-label="Find your headphones" onChange={(e) => setText(e.target.value)} /></label>
        <button className="chip" disabled={busy || !text.trim()}>{busy ? 'Looking…' : 'Find'}</button>
        <button type="button" className="chip" onClick={() => file.current?.click()}>Load a file</button>
        <input ref={file} type="file" accept=".txt" hidden onChange={async (e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) take(await work(post<Headphone>('/equaliser/read', { text: await f.text(), name: f.name.replace(/\.txt$/i, '').replace(/ ParametricEQ$/i, '') }))) }} />
      </form>
      {found && (found.length ? (
        <div className="headphone-list">{found.map((h) => <button key={h.path} className="folder" disabled={busy} onClick={() => void work(post<Headphone>('/equaliser/headphones', { path: h.path })).then(take)}><b>{h.name}</b><small>{h.by}</small></button>)}</div>
      ) : <p className="quiet">Not in the list. Try only the model number.</p>)}
      <small>The first search downloads AutoEq's free list from GitHub, and picking a model fetches its file. Files for Equalizer APO work too.</small>
    </div>
  )
}
