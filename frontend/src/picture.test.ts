import { expect, test } from 'vitest'
import { Sound } from './picture.ts'

/** 50 pictures a second, with 64 bands and then loudness, bass and beats. */
function make(seconds: number[]) {
  const buffer = new ArrayBuffer(12 + seconds.length * 50 * 67)
  const head = new DataView(buffer)
  head.setUint32(0, 0x534e4431)
  head.setUint16(4, 50, true)
  head.setUint16(6, 67, true)
  head.setUint32(8, seconds.length * 50, true)
  const data = new Uint8Array(buffer, 12)
  seconds.forEach((v, s) => data.fill(v, s * 50 * 67, (s + 1) * 50 * 67))
  return new Sound(buffer)
}
const times = (n: number, v: number) => Array<number>(n).fill(v)

test('finds the quiet and the loud parts', () => {
  const sound = make([...times(40, 40), ...times(40, 130), ...times(40, 230)])
  expect([10, 60, 110].map((s) => sound.part(s))).toEqual([0, 1, 2])
})

test('a short break does not change the colours', () => {
  const sound = make([...times(50, 40), ...times(50, 230), ...times(3, 40), ...times(50, 230)])
  expect(sound.part(101)).toBe(2)
})

test('a song that is equally loud all the way has one colour', () => {
  expect(new Set(Array.from({ length: 60 }, (_, s) => make(times(60, 150)).part(s)))).toEqual(new Set([1]))
})
