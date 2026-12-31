import { useEffect, useRef, useState } from 'react'
import { useStore } from './store.tsx'
import { Sound } from './picture.ts'


const cache = new Map<number, Promise<Sound | null>>()

function load(track: number): Promise<Sound | null> {
  const known = cache.get(track)
  if (known) return known
  const asked = fetch(`/api/visual/${track}`).then(async (answer) => (answer.status === 200 ? new Sound(await answer.arrayBuffer()) : null)).catch(() => null)
  void asked.then((sound) => { if (!sound) cache.delete(track) })
  cache.set(track, asked)
  while (cache.size > 6) cache.delete(cache.keys().next().value!)
  return asked
}

/** Another file of this song is going to play. */
export const forget = (track: number) => void cache.delete(track)

/** The picture of the song that is playing, or null while it isn't there yet. */
export function useSound(on: boolean): Sound | null {
  const { player, library } = useStore()
  const track = on ? player.track?.id : undefined
  const [found, setFound] = useState<{ track: number; sound: Sound | null } | null>(null)
  useEffect(() => {
    if (track === undefined) return
    let current = true
    void load(track).then((sound) => current && setFound({ track, sound }))
    return () => { current = false }
  }, [track, library])
  return found && found.track === track ? found.sound : null
}

export const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches

/** Draws for every new picture on the screen while it is on. Nothing runs while the window is hidden. */
export function useFrames(on: boolean, draw: (seconds: number, passed: number) => void) {
  const { position, player } = useStore()
  const latest = useRef(draw)
  latest.current = draw
  useEffect(() => {
    if (!on) return
    let next = 0
    let before = performance.now()
    const end = player.paused ? before + 1500 : Infinity // long enough to fade out
    const step = (now: number) => {
      latest.current(position(), Math.min(0.1, (now - before) / 1000))
      before = now
      if (now < end) next = requestAnimationFrame(step)
    }
    next = requestAnimationFrame(step)
    return () => cancelAnimationFrame(next)
  }, [on, position, player.paused])
}
