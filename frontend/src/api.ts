import type { Eq } from './equaliser.ts'
import type { Visual } from './visuals.ts'

export type Song = {
  id: number; title: string; artist: string; album_id: number | null; album: string | null
  album_artist: string | null; track_no: number | null; disc_no: number | null; year: number | null
  genre: string | null; duration: number; cover: string | null; favourite: number; lossless: number
  codec: string; bitrate: number | null; sample_rate: number | null; bit_depth: number | null
  available: number; on_pc: number; suspicious: number; needs_info: number; kept: number; files: number; reason?: string; last_played: number | null; plays: number; added_at: number; entry?: number
}
export type Copy = {
  id: number; path: string; duration: number; size: number; codec: string; lossless: number; bitrate: number | null
  sample_rate: number | null; bit_depth: number | null; verdict: string | null; external: number; available: boolean
}
export type Album = {
  id: number; title: string; artist: string; year: number | null; genre: string | null
  cover: string | null; colors: string[] | null; tracks: number; duration: number; lossless: number
  available: number; plays: number; last_played: number | null; added_at: number
}
export type Artist = { name: string; albums: number; tracks: number; plays: number; cover: string | null }
export type Source = {
  id: number; path: string; external: number; home: number; tracks: number; size: number; available: boolean; mode: 'leave' | 'organised'
}
export type Playlist = { id: number; name: string; tracks: number; duration: number; cover: string | null }
export type Player = {
  track: (Song & { colors: string[] | null }) | null; index: number; length: number; paused: boolean; position: number
  volume: number; shuffle: boolean; repeat: 'off' | 'all' | 'one'; sleep: null | 'song' | number
}
export type Settings = {
  theme: 'art' | 'color'; color: string; glass: boolean; blur: number; clear: number; disc: boolean
  equaliser: Eq; eq_presets: { name: string; gains: number[] }[]
  visual: Visual; visual_strength: number; pulse: boolean; glow: boolean; bar_visual: boolean; wave: boolean; mood: boolean; idle_show: number; crossfade: number
  keep_copy: 'ask' | 'song' | 'album' | 'never'; autoplay: boolean; online_lyrics: boolean; online_info: boolean; analyse: boolean; adventure: number
  replaygain: 'off' | 'track' | 'album'; pattern: string
  views: { name: string; page: 'albums' | 'songs'; view: unknown }[]
}
export type Progress = { done: number; total: number; failed?: number }
export type State = {
  name: string; version: string; built: string; settings: Settings; sources: Source[]; playlists: Playlist[]
  player: Player; scan: Progress | null; smart: SmartList[]; soulseek: Soulseek; downloads: Download[]
}
export type SmartList = { id: number; name: string; rules: Record<string, string | number | boolean> }
export type Soulseek = {
  installed: boolean; installing: Progress | null; username: string | null; share: string | null
  running: boolean; online: boolean; problem: string; size: number
}
export type Download = {
  id: number; username: string; name: string; files: number; size: number; done: number
  state: 'waiting' | 'adding' | 'done' | 'partly' | 'failed'; message: string; speed: number
}
export type Found = {
  username: string; folder: string; name: string; size: number; lossless: boolean; format: string
  bit_depth: number | null; sample_rate: number | null; bitrate: number | null; free: boolean; waiting: number
  speed: number; files: { filename: string; size: number; name: string; length: number | null }[]
}
export type Lyrics = { synced: boolean; origin: string | null; lines: { at: number | null; text: string }[] }
export type KeepOffer = {
  track: number; title: string; album: string | null; size: number; album_songs: number; album_size: number
}
export type Stats = {
  total: { plays: number; seconds: number; artists: number; skips: number | null }
  artists: { name: string; seconds: number }[]
  songs: { id: number; name: string; artist: string; seconds: number }[]
  days: { day: string; seconds: number }[]
}

type Channel = Record<'info' | 'warning' | 'error', (event: string, data?: object) => void>
declare const Logloom: {
  createLoom(o: object): { channel(name: string): Channel }
  consoleSink(o: object): unknown
  batchSink(o: object): unknown
  httpSender(url: string): unknown
}
const loom = Logloom.createLoom({
  source: 'page',
  levels: 'info',
  sinks: [
    Logloom.consoleSink({ levels: 'warning' }),
    Logloom.batchSink({ send: Logloom.httpSender('/api/logs') }),
  ],
})
export const log = loom.channel('ui')
const network = loom.channel('network')

/** Throws an Error whose message can be shown to the user. */
async function ask<T>(method: string, path: string, body?: unknown): Promise<T> {
  let answer: Response
  try {
    answer = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new Error("The player isn't answering. Try restarting it.")
  }
  if (!answer.ok) {
    const detail = await answer.json().then((d) => d.detail, () => null)
    network.warning('request.failed', { method, path: path.split('?')[0], status: answer.status })
    throw new Error(typeof detail === 'string' ? detail : 'Something went wrong. The log has the details.')
  }
  return answer.json()
}
export const get = <T,>(path: string) => ask<T>('GET', path)
export const post = <T = null,>(path: string, body?: unknown) => ask<T>('POST', path, body)
export const put = <T,>(path: string, body: unknown) => ask<T>('PUT', path, body)
export const remove = (path: string) => ask<null>('DELETE', path)

export const cover = (name: string | null, size: 'small' | 'large' = 'small') =>
  name ? `/covers/${name}/${size}` : undefined
