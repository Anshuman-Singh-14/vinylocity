import { useEffect } from 'react'
import { post, remove, type Copy, type Song } from './api.ts'
import { quality, size, time } from './format.ts'
import { forget } from './sound.ts'
import { useList, useStore } from './store.tsx'

/** Every file of one song: which one plays, and a way to pick another or remove one. */
export function Files({ song, close }: { song: Song; close: () => void }) {
  const { attempt, play, tell } = useStore()
  const files = useList<Copy[]>(`/tracks/${song.id}/files`)
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopImmediatePropagation(); close() } }
    window.addEventListener('keydown', key, true)
    return () => window.removeEventListener('keydown', key, true)
  }, [close])
  const first = files?.find((f) => f.available)?.id
  const choose = async (file: Copy) => {
    if (await attempt(post(`/tracks/${song.id}/files/${file.id}/choose`).then(() => true))) {
      forget(song.id)
      play([song])
    }
  }
  const recycle = async (file: Copy) => {
    if (await attempt(remove(`/tracks/${song.id}/files/${file.id}`).then(() => true))) {
      forget(song.id)
      tell('That file is in the Recycle Bin.')
      if (files!.length <= 2) close()
    }
  }
  return (
    <div className="dialog-back" onClick={(e) => e.target === e.currentTarget && close()}>
      <div className="dialog wide-dialog" role="dialog" aria-modal="true" aria-labelledby="files">
        <h2 id="files">{song.title}</h2>
        <p>These files have the same title, artist and length. The marked one plays.</p>
        {files?.map((file) => {
          const [name, folder] = [file.path.split('\\').at(-1), file.path.split('\\').slice(0, -1).join('\\')]
          return (
            <div key={file.id} className={`copy ${file.id === first ? 'on' : ''}`}>
              <span><b>{name}</b><small title={folder}>{folder}</small>
                <small>{[time(file.duration), quality(file), size(file.size), file.verdict && file.verdict !== 'fine' && 'maybe not really lossless', !file.available && 'not connected'].filter(Boolean).join(' · ')}</small></span>
              <button className="chip" disabled={!file.available} onClick={() => void choose(file)}>{file.id === first ? 'Play' : 'Play this one'}</button>
              <button className="chip" disabled={!file.available} onClick={() => void attempt(post(`/tracks/${song.id}/explorer?file=${file.id}`))}>Show in Explorer</button>
              <button className="chip" disabled={!file.available || files.length < 2} onClick={() => void recycle(file)}>Recycle</button>
            </div>
          )
        })}
        <div className="buttons"><button onClick={close}>Close</button></div>
      </div>
    </div>
  )
}
