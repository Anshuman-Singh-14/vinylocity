import { useEffect, useRef, useState, type RefObject } from 'react'
import { cover } from './api.ts'
import { useStore } from './store.tsx'
import { calm, useFrames, useSound } from './sound.ts'
import { DRAW, type Visual } from './visuals.ts'

/** Keep a canvas as sharp as the screen, and give its colours. */
function prepare(canvas: HTMLCanvasElement) {
  const sharp = Math.min(1.5, devicePixelRatio)
  const [w, h] = [Math.round(canvas.clientWidth * sharp), Math.round(canvas.clientHeight * sharp)]
  if (canvas.width !== w || canvas.height !== h) Object.assign(canvas, { width: w, height: h })
  const style = getComputedStyle(canvas)
  const g = canvas.getContext('2d')!
  g.clearRect(0, 0, w, h)
  return { g, w, h, sharp, color: style.color, second: style.outlineColor }
}

function smooth(bands: Float32Array, value: (band: number) => number, passed: number) {
  for (let i = 0; i < bands.length; i++) bands[i] = Math.max(value(i), bands[i]! - passed * 2.2)
}

/** Everything in the full view that moves with the music: the picture behind it, the cover, the light and the lyrics. */
export function Stage({ full, visual }: { full: RefObject<HTMLDivElement | null>; visual: Visual }) {
  const { player, settings } = useStore()
  const picture = useRef<ImageData | null>(null)
  const image = cover(player.track?.cover ?? null, 'large')
  useEffect(() => {
    picture.current = null
    if (visual !== 'art' || !image) return
    let current = true
    const loaded = new Image()
    loaded.onload = () => {
      if (!current) return
      const small = Object.assign(document.createElement('canvas'), { width: 54, height: 54 }).getContext('2d')!
      small.drawImage(loaded, 0, 0, 54, 54)
      picture.current = small.getImageData(0, 0, 54, 54)
    }
    loaded.src = image
    return () => { current = false }
  }, [visual, image])
  const sound = useSound(visual !== 'off' || settings.pulse || settings.glow)
  const canvas = useRef<HTMLCanvasElement>(null)
  const light = useRef<HTMLDivElement>(null)
  const state = useRef({ bands: new Float32Array(64), memory: {} as Record<string, unknown>, visual: '', shown: 0 })
  const still = calm()
  useFrames(!!sound && !still, (seconds, passed) => {
    if (!sound) return // the song just ended
    const now = state.current
    if (now.visual !== visual) Object.assign(now, { visual: visual, memory: {} })
    // It sinks down when you pause, and comes back gently.
    now.shown = Math.max(0, Math.min(1, now.shown + (player.paused ? -passed * 1.6 : passed * 1.2)))
    const power = now.shown * (0.35 + settings.visual_strength / 100)
    const [loud, bass, beat] = [sound.loud(seconds) * now.shown, sound.bass(seconds) * now.shown, sound.beat(seconds) * now.shown]
    smooth(now.bands, (i) => sound.value(i, seconds) * now.shown, passed)
    const box = full.current!
    if (visual !== 'off') {
      if (!canvas.current) return // it was just turned off
      const { g, w, h, sharp, color, second } = prepare(canvas.current!)
      canvas.current!.style.opacity = String(Math.min(1, 0.25 + settings.visual_strength / 110))
      const target = box.querySelector('.sleeve .record') ?? box.querySelector('.sleeve')!
      const [a, b] = [target.getBoundingClientRect(), box.getBoundingClientRect()]
      const spot = { x: (a.x - b.x + a.width / 2) * sharp, y: (a.y - b.y + a.height / 2) * sharp, r: (target.matches('.record') ? a.width / 2 : a.width * 0.72) * sharp }
      if (now.shown > 0) DRAW[visual]({ g, w, h, bands: now.bands.map((v) => v * Math.min(1.15, power)), loud, bass, beat, time: performance.now() / 1000, passed, seconds, sound: sound, color, second, spot, memory: now.memory, art: picture.current })
      g.globalAlpha = 1
    }
    const sleeve = box.querySelector<HTMLElement>('.sleeve')!
    sleeve.style.scale = settings.pulse ? String(1 + (bass * 0.012 + beat * 0.014) * power) : ''
    light.current!.style.opacity = settings.pulse ? String(Math.min(1, (0.1 + bass * 0.45 + beat * 0.3) * power)) : '0'
    box.querySelector<HTMLElement>('.lyrics .now')?.style.setProperty('--pulse', settings.glow ? String(0.35 + loud * 0.4 + beat * 0.25) : '0.6')
  })
  return (
    <>
      <div className="full-light" ref={light} />
      {visual !== 'off' && !still && <canvas className="full-visual" data-visual={visual} ref={canvas} aria-hidden="true" />}
    </>
  )
}

/** A quiet spectrum behind the player bar. */
export function BarVisual() {
  const { player } = useStore()
  const sound = useSound(true)
  const canvas = useRef<HTMLCanvasElement>(null)
  const bands = useRef(new Float32Array(64))
  const shown = useRef(0)
  const still = calm()
  useFrames(!!sound && !still, (seconds, passed) => {
    if (!sound) return
    const before = shown.current
    shown.current = Math.max(0, Math.min(1, before + (player.paused ? -passed * 2 : passed * 1.5)))
    if (!shown.current && !before) return
    smooth(bands.current, (i) => sound.value(i, seconds) * shown.current, passed)
    if (!canvas.current) return
    const { g, w, h, color } = prepare(canvas.current!)
    const count = 128
    g.fillStyle = color
    for (let i = 0; i < count; i++) {
      const away = Math.abs(i - (count - 1) / 2) / (count / 2) // low notes in the middle, the same on both sides
      const level = bands.current[Math.floor(away * 60)]!
      const tall = level ** 1.7 * h * 0.8
      g.globalAlpha = 0.05 + level * 0.17
      g.beginPath()
      g.roundRect((i / count) * w + 1, h - tall, w / count - 2, tall + 6, 3)
      g.fill()
    }
  })
  return <canvas className="bar-visual" ref={canvas} aria-hidden="true" />
}

/** The colour for this part of the song: calmer when it is quiet, stronger when it is loud. */
export function useMood(color: string, second: string): string {
  const { settings, player, position } = useStore()
  const sound = useSound(settings.mood)
  const root = useRef(1)
  const [part, setPart] = useState(1)
  useEffect(() => {
    if (!sound || !settings.mood || calm()) return setPart(1)
    const look = () => {
      const now = sound.part(position())
      if (now !== root.current) setPart((root.current = now))
    }
    look()
    if (player.paused) return
    const timer = setInterval(look, 500)
    return () => clearInterval(timer)
  }, [sound, settings.mood, player, position])
  if (part === 0) return second && second !== color ? `color-mix(in oklab, ${color} 40%, ${second})` : `oklch(from ${color} l calc(c * 0.8) calc(h - 30))`
  if (part === 2) return `oklch(from ${color} l min(calc(c * 1.45 + 0.015), 0.24) calc(h + 10))`
  return color
}
