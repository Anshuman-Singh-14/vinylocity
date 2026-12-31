import { useState } from 'react'
import { get, post, type Source } from './api.ts'
import { count, size } from './format.ts'
import { useList, useStore } from './store.tsx'

type Plan = { moves: { old: string; new: string }[]; count: number }
type Result = { moved: number; failed: { file: string; reason: string }[] }

/** For one source: leave its files as they are, or keep them tidy. */
export function TidyButton({ source }: { source: Source }) {
  const { attempt, tell } = useStore()
  const [plan, setPlan] = useState<Plan | null>(null)
  const set = async (mode: string) => {
    const result = await attempt(post<Result>(`/sources/${source.id}/mode`, { mode }))
    setPlan(null)
    if (result && mode === 'organised') tell(`${count(result.moved, 'file')} moved.${result.failed.length ? ` ${result.failed.length} couldn't be: ${result.failed[0]!.reason}.` : ''}`)
  }
  return (
    <>
      <select aria-label={`Files in ${source.path}`} disabled={!source.available} value={source.mode}
        onChange={async (e) => (e.target.value === 'leave' ? set('leave') : setPlan((await attempt(get<Plan>(`/sources/${source.id}/tidy`))) ?? null))}>
        <option value="leave">Leave files as they are</option><option value="organised">Keep organised</option>
      </select>
      {plan && (
        <div className="dialog-back">
          <div className="dialog wide-dialog" role="dialog" aria-modal="true" aria-labelledby="tidy">
            <h2 id="tidy">Keep this folder organised?</h2>
            <p>{plan.count ? `${count(plan.count, 'file')} would be moved or renamed inside ${source.path}. New files are tidied by themselves later. You can undo this.` : 'Everything is already in place. New files are tidied by themselves from now on.'}</p>
            <div className="moves">{plan.moves.map((m) => <div key={m.old}><small>{m.old}</small><span>→ {m.new}</span></div>)}{plan.count > plan.moves.length && <small>And {plan.count - plan.moves.length} more</small>}</div>
            <div className="buttons"><button className="main-button" onClick={() => set('organised')}>{plan.count ? `Move ${count(plan.count, 'file')}` : 'Keep organised'}</button><button autoFocus onClick={() => setPlan(null)}>Cancel</button></div>
          </div>
        </div>
      )}
    </>
  )
}

type Merge = { copy: number; size: number; already: number; home: string; originals: number; originals_size: number }

export function Tidying() {
  const { sources, attempt, tell, settings, change, copies } = useStore()
  const last = useList<{ files: number; at: number } | null>('/tidy/last')
  const [chosen, setChosen] = useState<number[]>([])
  const [plan, setPlan] = useState<Merge | null>(null)
  const [sure, setSure] = useState(false)
  const [pattern, setPattern] = useState(settings.pattern)
  const others = sources.filter((s) => !s.home && s.available)
  const look = async () => setPlan((await attempt(post<Merge>('/merge/preview', { sources: chosen }))) ?? null)
  return (
    <>
      <label className="setting"><span><b>Names for tidied files</b><small>{'You can use {artist} {album_artist} {album} {year} {track} {title} {genre}'}</small></span>
        <input className="pattern" value={pattern} onChange={(e) => setPattern(e.target.value)} onBlur={() => pattern !== settings.pattern && void change({ pattern }).then((ok) => !ok && setPattern(settings.pattern))} /></label>
      {last && <div className="setting"><span><b>Last tidying</b><small>{count(last.files, 'file')} moved on {new Date(last.at * 1000).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' })}</small></span><button className="chip" onClick={() => void attempt(post<Result>('/tidy/undo')).then((r) => r && tell(`${count(r.moved, 'file')} moved back.`))}>Undo</button></div>}
      {!!others.length && (
        <div className="merge">
          <b>Bring everything into one folder</b>
          <small>Copies the music from other folders into your home folder and checks every copy. The originals stay until you say otherwise.</small>
          {others.map((s) => <label key={s.id}><input type="checkbox" checked={chosen.includes(s.id)} onChange={(e) => { setPlan(null); setSure(false); setChosen(e.target.checked ? [...chosen, s.id] : chosen.filter((i) => i !== s.id)) }} /> {s.path} <small>{size(s.size)}</small></label>)}
          {!!chosen.length && !plan && <button className="chip" onClick={look}>See what would happen</button>}
          {plan && <>
            <p>{plan.copy ? `${count(plan.copy, 'song')} (${size(plan.size)}) would be copied to ${plan.home}.` : 'Everything is in your home folder already.'}{plan.already > 0 && ` ${count(plan.already, 'song')} ${plan.already === 1 ? 'is' : 'are'} already there.`}</p>
            <div className="buttons">
              {plan.copy > 0 && <button className="main-button" disabled={!!copies} onClick={() => void attempt(post('/merge', { sources: chosen })).then(() => setPlan(null))}>Copy {count(plan.copy, 'song')}</button>}
              {plan.originals > 0 && <button onBlur={() => setSure(false)} onClick={() => sure ? void attempt(post<{ recycled: number }>('/merge/recycle', { sources: chosen })).then((r) => { setPlan(null); if (r) tell(`${count(r.recycled, 'file')} moved to the Recycle Bin.`) }) : setSure(true)}>{sure ? `Move ${count(plan.originals, 'original')} to the Recycle Bin? Click again` : `Remove originals that are safely copied (${size(plan.originals_size)})`}</button>}
            </div>
          </>}
        </div>
      )}
    </>
  )
}
