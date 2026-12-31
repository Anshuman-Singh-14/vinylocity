/** What the song looks like, 50 times a second. See visual.py. */
export class Sound {
  readonly fps: number
  readonly width: number
  readonly length: number
  readonly bands: number
  private data: Uint8Array
  constructor(buffer: ArrayBuffer) {
    const head = new DataView(buffer)
    if (head.getUint32(0) !== 0x534e4431) throw new Error('not a sound picture')
    this.fps = head.getUint16(4, true)
    this.width = head.getUint16(6, true)
    this.length = head.getUint32(8, true)
    this.bands = this.width - 3
    this.data = new Uint8Array(buffer, 12)
  }
  /** One value at a moment, between two measurements if needed. 0 to 1. */
  value(column: number, seconds: number): number {
    const at = Math.max(0, Math.min(this.length - 1, seconds * this.fps))
    const row = Math.floor(at)
    const one = this.data[row * this.width + column]!
    const two = this.data[Math.min(this.length - 1, row + 1) * this.width + column]!
    return (one + (two - one) * (at - row)) / 255
  }
  loud = (seconds: number) => this.value(this.bands, seconds)
  bass = (seconds: number) => this.value(this.bands + 1, seconds)
  /** The last hit, fading out over a third of a second. */
  beat(seconds: number): number {
    let best = 0
    const now = Math.floor(seconds * this.fps)
    for (let i = Math.max(0, now - 20); i <= Math.min(this.length - 1, now); i++) best = Math.max(best, (this.data[i * this.width + this.bands + 2]! / 255) * Math.exp(-(seconds - i / this.fps) * 8))
    return best
  }
  /** Is this a quiet part (0), a normal one (1) or a loud one (2) of this song? Changes a few times per song. */
  part(seconds: number): number {
    this.parts ??= this.findParts()
    return this.parts[Math.max(0, Math.min(this.parts.length - 1, Math.floor(seconds)))] ?? 1
  }
  private parts?: number[]
  private findParts(): number[] {
    const count = Math.max(1, Math.floor(this.length / this.fps))
    const each = this.shape(count)
    const calm = each.map((_, i) => {
      const near = each.slice(Math.max(0, i - 3), i + 4)
      return near.reduce((a, b) => a + b, 0) / near.length
    })
    const sorted = [...calm].sort((a, b) => a - b)
    const at = (part: number) => sorted[Math.floor(part * (count - 1))]!
    const spread = at(0.95) - at(0.05)
    if (spread < 0.15) return calm.map(() => 1) // the same all the way
    const [low, high] = [at(0.05) + spread * 0.38, at(0.05) + spread * 0.74]
    const parts = calm.map((v) => (v < low ? 0 : v > high ? 2 : 1))
    // A part shorter than ten seconds belongs to the one before it.
    for (let i = 1, start = 0; i <= count; i++) {
      if (i < count && parts[i] === parts[start]) continue
      if (i - start < 10 && start > 0) parts.fill(parts[start - 1]!, start, i)
      start = i
    }
    return parts
  }
  /** How loud each part of the song is, for the seek bar. */
  shape(parts: number): number[] {
    return Array.from({ length: parts }, (_, i) => {
      const [from, to] = [Math.floor((i * this.length) / parts), Math.max(1, Math.floor(((i + 1) * this.length) / parts))]
      let sum = 0
      for (let row = from; row < to; row++) sum += this.data[row * this.width + this.bands]!
      return sum / Math.max(1, to - from) / 255
    })
  }
}
