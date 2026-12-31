// Many people share the same album. This turns their folders into one entry per album.
import type { Found } from './api.ts'

export type Album = { key: string; title: string; artist: string | null; year: string | null; copies: Found[]; loose: boolean }

const DIFFERENT = /remix|live|instrumental|demo|acoustic|unplugged|session|soundtrack|cover|karaoke|part|vol|disc|cd ?\d/i // a different record, not another copy
const NOISE = /\b(flac|mp3|wav|alac|ape|lossless|web|webrip|cd-?rip|vinyl ?rip|cd|lp|24 ?-?bit|16 ?-?bit|\d{2,3}(\.\d)? ?k?hz|320|v0|kbps|hi-?res|scene|log|cue)\b/gi
const EDITION = /[\s,-]*\b(complete|deluxe|expanded|special|limited|anniversary|japan(ese)?|bonus( track)?)( edition| version)$/i
const SHELF = /^(.|\d+|0-9|#|music|musik|my music|downloads?|complete|completed|albums?|singles?|eps?|discography|artists?|audio|media|library|shared?|soulseek.*|slsk.*|various( artists)?|va|flac|mp3|lossless|electronic|rock|pop|jazz|new|sorted|unsorted)$/i
const YEAR = /\b(19[2-9]\d|20[0-4]\d)\b/

export const plain = (text: string) => text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase().replace(/&/g, ' and ').replace(/[^\p{L}\p{N}]+/gu, ' ').trim()

/** The artist, title and year in a name such as "Artist - 2014 - Title (Deluxe) [FLAC 24-96]". */
export function read(name: string): { parts: string[]; year: string | null } {
  const kept = name.replace(/_/g, ' ').replace(/[([{]([^)\]}]*)[)\]}]/g, (whole, inside: string) => (DIFFERENT.test(inside) ? whole.replace(/ - /g, ' ') : ' '))
  const parts = kept.split(/\s+[-–—]+\s+/).map((part) => {
    const bare = part.replace(/^\s*(19[2-9]\d|20[0-4]\d)[\s.-]+(?=\S)/, '').replace(NOISE, ' ').replace(EDITION, '')
    return bare.replace(/\s+/g, ' ').replace(/^[\s.,-]+|[\s,-]+$/g, '')
  })
  return { parts: parts.filter((p) => p && !/^\d{4}$/.test(p) && !/^\d{1,2}$/.test(p)), year: name.match(YEAR)?.[0] ?? null }
}

function most<T>(values: T[]): T | null {
  const counts = new Map<T, number>()
  for (const value of values) if (value !== null) counts.set(value, (counts.get(value) ?? 0) + 1)
  return [...counts].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null
}

/** One entry per album. The folders come best first, and stay in that order unless one has songs missing. */
export function albums(found: Found[], search: string): Album[] {
  const asked = new Set(plain(search).split(' '))
  const about = found.map((copy) => {
    const above = copy.folder.replaceAll('/', '\\').split('\\').slice(0, -1).reverse()
    let { parts, year } = read(copy.name)
    if (!parts.length && /^\d{4}$/.test(copy.name.trim())) [parts, year] = [[copy.name.trim()], null] // an album called "1989"
    if (!parts.length) ({ parts, year } = read(above.find((a) => read(a).parts.length && !SHELF.test(a.trim())) ?? copy.name))
    const title = parts.at(-1) ?? copy.name
    const parent = above.find((a) => !SHELF.test(a.trim()) && !a.startsWith('@@') && plain(a) !== plain(title))
    const artist = parts.length > 1 ? parts[0]! : parent ? (read(parent).parts[0] ?? null) : null
    return { copy, title, artist, year, named: parts.length > 1 }
  })
  // "Artist" alone is somebody's folder of single songs, if others use that name as the artist.
  const artists = new Set(about.filter((a) => a.named).map((a) => plain(a.artist!)))
  const titles = new Set(about.filter((a) => a.named).map((a) => plain(a.title)))
  const groups = new Map<string, typeof about>()
  for (const one of about) {
    const title = plain(one.title)
    // With only a title in the search, albums of different artists can share it.
    const byArtist = [...asked].every((word) => title.split(' ').includes(word))
    const loose = one.copy.files.length < 3 || (artists.has(title) && !titles.has(title))
    const key = `${loose ? 'loose' : 'album'}|${title}|${byArtist || loose ? plain(one.artist ?? '') : ''}`
    groups.set(key, [...(groups.get(key) ?? []), one])
  }
  return [...groups].map(([key, members]) => {
    const usual = most(members.map((m) => m.copy.files.length))!
    const whole = (copy: Found) => copy.files.length >= usual
    const copies = members.map((m) => m.copy)
    return {
      key, copies: [...copies.filter(whole), ...copies.filter((c) => !whole(c))], loose: key.startsWith('loose'),
      title: most(members.map((m) => m.title))!, artist: most(members.map((m) => m.artist)), year: most(members.map((m) => m.year)),
    }
  })
}
