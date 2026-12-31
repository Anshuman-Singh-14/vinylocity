// The pictures behind the full view. Each gets the sound of this moment and draws once.
import type { Sound } from './picture.ts'

export type Scene = {
  g: CanvasRenderingContext2D; w: number; h: number
  bands: Float32Array // smoothed: quick to rise, slow to fall
  loud: number; bass: number; beat: number
  time: number; passed: number; seconds: number; sound: Sound
  color: string; second: string
  spot: { x: number; y: number; r: number } // the record, or the cover
  memory: Record<string, any> // eslint-disable-line
  art: ImageData | null // the cover, very small
}
export const VISUALS = { off: 'None', halo: 'Halo', bars: 'Bars', waves: 'Waves', ridges: 'Ridges', stars: 'Stardust', grooves: 'Ripples', art: 'Album art' } as const
export type Visual = keyof typeof VISUALS

const TAU = Math.PI * 2

function halo({ g, bands, spot, bass, beat, color, second, time }: Scene) {
  const count = 144
  const inner = spot.r * (1.05 + bass * 0.03)
  const light = g.createRadialGradient(spot.x, spot.y, spot.r * 0.9, spot.x, spot.y, spot.r * (1.7 + bass * 0.3))
  light.addColorStop(0, color)
  light.addColorStop(1, 'transparent')
  g.globalAlpha = 0.14 + beat * 0.16 + bass * 0.1
  g.fillStyle = light
  g.fillRect(0, 0, g.canvas.width, g.canvas.height)
  g.lineCap = 'round'
  g.lineWidth = Math.max(2, (inner * TAU) / count / 2.1)
  for (let i = 0; i < count; i++) {
    const side = i < count / 2 ? i : count - 1 - i // the same on the left and right
    const level = bands[Math.floor((side / (count / 2)) * (bands.length - 6))]!
    const angle = (i / count) * TAU + Math.PI / 2 + Math.sin(time * 0.1) * 0.06
    const far = inner + 4 + level * level * spot.r * 0.62
    g.globalAlpha = 0.25 + level * 0.7
    g.strokeStyle = i % 3 ? color : second
    g.beginPath()
    g.moveTo(spot.x + Math.cos(angle) * inner, spot.y + Math.sin(angle) * inner)
    g.lineTo(spot.x + Math.cos(angle) * far, spot.y + Math.sin(angle) * far)
    g.stroke()
  }
}

function bars({ g, w, h, bands, color, second }: Scene) {
  const count = bands.length
  const step = w / count
  const fill = g.createLinearGradient(0, h, 0, h * 0.6)
  fill.addColorStop(0, second)
  fill.addColorStop(1, color)
  g.fillStyle = fill
  for (let i = 0; i < count; i++) {
    const tall = Math.max(4, bands[i]! ** 1.6 * h * 0.36)
    g.globalAlpha = 0.14 + bands[i]! * 0.34
    g.beginPath()
    g.roundRect(i * step + step * 0.16, h - tall, step * 0.68, tall + 12, step * 0.3)
    g.fill()
  }
}

function waves({ g, w, h, bands, loud, bass, color, second, time }: Scene) {
  const layers = 5
  for (let layer = 0; layer < layers; layer++) {
    const from = Math.floor((layer / layers) * bands.length)
    let level = 0
    for (let i = from; i < from + 12; i++) level += bands[i]! / 12
    const middle = h * (0.93 - layer * 0.075)
    const tall = h * (0.025 + level * 0.17 + (layer ? 0 : bass * 0.05))
    g.beginPath()
    g.moveTo(0, h)
    for (let x = 0; x <= w + 12; x += 12) {
      const p = x / w
      const y = Math.sin(p * (4 + layer * 1.7) + time * (0.5 + layer * 0.17) + layer) * 0.6 + Math.sin(p * (9 + layer * 2.3) - time * (0.8 + layer * 0.1)) * 0.4
      g.lineTo(x, middle - y * tall - level * h * 0.06)
    }
    g.lineTo(w, h)
    g.closePath()
    g.globalAlpha = 0.13 + loud * 0.1
    g.fillStyle = layer % 2 ? second : color
    g.fill()
    g.globalAlpha = 0.3 + level * 0.5
    g.strokeStyle = layer % 2 ? second : color
    g.lineWidth = 2
    g.stroke()
  }
}

/** The last three seconds as a row of mountains, the newest in front. */
function ridges({ g, w, h, sound, seconds, color }: Scene) {
  const rows = 26
  const [left, wide] = [w * 0.06, w * 0.88]
  const step = 0.11
  const drift = (seconds % step) / step
  for (let row = rows; row >= 0; row--) {
    const then = Math.floor(seconds / step) * step - row * step
    if (then < 0) continue
    const depth = (row + drift) / rows
    const base = h * (0.97 - depth * 0.52)
    const narrow = 1 - depth * 0.35
    g.beginPath()
    for (let i = 0; i <= 96; i++) {
      const p = i / 96
      const away = Math.abs(p - 0.5) * 2 // low notes in the middle
      const level = sound.value(Math.min(sound.bands - 1, Math.floor(away * sound.bands * 0.9)), then)
      const x = left + wide * (0.5 + (p - 0.5) * narrow)
      const y = base - level ** 1.8 * h * 0.17 * narrow * (1 - away ** 4)
      i ? g.lineTo(x, y) : g.moveTo(x, y)
    }
    g.globalCompositeOperation = 'destination-out' // hides the mountains behind
    g.globalAlpha = 0.85
    g.fillStyle = '#000'
    g.fill()
    g.globalCompositeOperation = 'source-over'
    g.globalAlpha = Math.max(0, 1 - depth) ** 1.3 * 0.7
    g.strokeStyle = color
    g.lineWidth = 2
    g.stroke()
  }
}

type Star = { angle: number; far: number; speed: number; size: number; second: boolean }
function stars({ g, w, h, spot, bass, loud, beat, passed, color, second, memory }: Scene) {
  const all: Star[] = (memory.stars ??= [])
  const reach = Math.hypot(w, h)
  const born = (far: number): Star => ({ angle: Math.random() * TAU, far, speed: 0.4 + Math.random(), size: 0.8 + Math.random() * 2.2, second: Math.random() < 0.35 })
  while (all.length < 260) all.push(born(spot.r + Math.random() * reach * 0.6))
  if (beat > 0.75 && !memory.hit) for (let i = 0; i < 40 && all.length < 420; i++) all.push(born(spot.r))
  memory.hit = beat > 0.75
  g.lineCap = 'round'
  for (let i = all.length - 1; i >= 0; i--) {
    const star = all[i]!
    const before = star.far
    star.far += star.speed * passed * reach * (0.012 + loud * 0.05 + bass * 0.1 + beat * 0.12) * (0.5 + star.far / reach)
    if (star.far > reach * 0.9) {
      if (all.length > 260) { all.splice(i, 1); continue }
      all[i] = born(spot.r * (0.9 + Math.random() * 0.4))
      continue
    }
    const tail = Math.max(1.5, (star.far - before) * 3)
    const [x, y] = [Math.cos(star.angle), Math.sin(star.angle)]
    g.globalAlpha = Math.min(1, (star.far - spot.r * 0.85) / (spot.r * 0.6)) * (0.3 + loud * 0.5)
    if (g.globalAlpha <= 0) continue
    g.strokeStyle = star.second ? second : color
    g.lineWidth = star.size * (1 + star.far / reach)
    g.beginPath()
    g.moveTo(spot.x + x * star.far, spot.y + y * star.far)
    g.lineTo(spot.x + x * (star.far - tail), spot.y + y * (star.far - tail))
    g.stroke()
  }
}

/** Every hit sends out a ring, shaped by the notes at that moment. */
function grooves({ g, w, h, spot, bands, bass, beat, passed, color, second, memory }: Scene) {
  const rings: { far: number; shape: Float32Array; power: number; second: boolean }[] = (memory.rings ??= [])
  if (beat > 0.2 && !memory.hit) rings.push({ far: spot.r, shape: Float32Array.from(bands), power: beat, second: rings.length % 2 === 1 })
  memory.hit = beat > 0.2
  const reach = Math.hypot(w, h)
  const ring = (far: number, shape: Float32Array, swing: number) => {
    g.beginPath()
    for (let i = 0; i <= 120; i++) {
      const p = i / 120
      const level = shape[Math.floor(Math.abs(1 - p * 2) * (shape.length - 8))]!
      const r = far + level * swing
      const angle = p * TAU + Math.PI / 2
      g.lineTo(spot.x + Math.cos(angle) * r, spot.y + Math.sin(angle) * r)
    }
    g.closePath()
    g.stroke()
  }
  for (let i = rings.length - 1; i >= 0; i--) {
    const one = rings[i]!
    one.far += passed * reach * (0.13 + bass * 0.05)
    const age = (one.far - spot.r) / (reach * 0.7)
    if (age >= 1) { rings.splice(i, 1); continue }
    g.globalAlpha = (1 - age) ** 1.6 * (0.3 + one.power * 0.6)
    g.lineWidth = 1.5 + (1 - age) * 3
    g.strokeStyle = one.second ? second : color
    ring(one.far, one.shape, spot.r * 0.22)
  }
  g.globalAlpha = 0.4 + bass * 0.5
  g.lineWidth = 2.5
  g.strokeStyle = color
  ring(spot.r * 1.04, bands, spot.r * 0.2)
}

/** The cover as a field of dots that swell with the music, low notes in the middle. */
function art({ g, w, h, bands, bass, beat, color, art }: Scene) {
  const across = 54
  const cell = w / across
  const down = Math.ceil(h / cell)
  const [middleX, middleY] = [(across - 1) / 2, (down - 1) / 2]
  const most = Math.hypot(middleX, middleY)
  const side = art ? art.width : 1
  for (let y = 0; y < down; y++) {
    for (let x = 0; x < across; x++) {
      const away = Math.hypot(x - middleX, y - middleY) / most
      const level = bands[Math.floor(away * (bands.length - 8))]!
      let light = 0.5
      if (art) {
        // The cover fills the width, so its top and bottom are cut off.
        const row = Math.floor((0.5 + (y - middleY) / across) * side)
        const at = (Math.max(0, Math.min(side - 1, row)) * side + Math.floor((x / across) * side)) * 4
        const [r, gr, b] = [art.data[at]!, art.data[at + 1]!, art.data[at + 2]!]
        light = (r * 0.3 + gr * 0.6 + b * 0.1) / 255
        g.fillStyle = `rgb(${r} ${gr} ${b})`
      } else g.fillStyle = color
      const size = cell * (0.1 + light * 0.12 + level * 0.36 + beat * 0.05 * (1 - away))
      g.globalAlpha = Math.min(0.9, 0.16 + level * 0.6 + bass * 0.08)
      g.beginPath()
      g.arc((x + 0.5) * cell, (y + 0.5) * cell, size, 0, TAU)
      g.fill()
    }
  }
}

export const DRAW: Record<Exclude<Visual, 'off'>, (scene: Scene) => void> = { halo, bars, waves, ridges, stars, grooves, art }
