export type Kind = 'track' | 'playlist' | 'audiobook' | 'radio'
export type Chapter = { title: string; start_ms: number; media_id: string | null }
export type Details = {
  duration_ms: number
  kind: Kind
  artist: string
  album: string
  cover_url: string | null
  chapters: Chapter[]
}
export type Job = {
  id: string
  title: string
  kind: 'upload' | 'playlist' | 'audiobook' | 'radio'
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
  progress: number
  error: string | null
  media_id: string | null
  created_at: string
}
export const cloudKeys = [
  'enabled',
  'time',
  'content_v1',
  'content_v2',
  'v3_freshness',
  'v3_setup',
  'v3_meta',
  'v3_chapter',
  'v3_ota',
  'claim',
  'freshness',
  'log',
  'ota_check',
  'ota_delivery',
  'cloud_reset',
  'all_tags',
] as const
export type CloudKey = (typeof cloudKeys)[number]
export type CloudOptions = Record<CloudKey, boolean>
export type Delivery = {
  pending: boolean
  sent_at: string | null
  source: 'local' | 'cloud' | 'fallback' | null
  values: {
    speaker: number
    headphones: number
    skip: boolean
    reverse: boolean
    led: number
    field2: number
    field6: number
  } | null
}
export type Profile = {
  override_cloud: boolean
  override_fields: boolean
  field2: number
  field6: number
  sync: Delivery
  cloud: {
    configured: boolean
    limits: CloudOptions
    policy: CloudOptions
    explicit_count: number
    private_count: number
    stream_content: boolean
  }
  id: string
  name: string
  speaker: number
  headphones: number
  skip: boolean
  reverse: boolean
  led: number
  baby_mode: boolean
  lightring_brightness: number
  enabled: boolean
  online: boolean
  last_seen: string | null
  ruid: string | null
  playback: 'idle' | 'starting' | 'playing' | 'stopped' | 'unknown'
  volume: number | null
  charging: boolean | null
  audio_id: number | null
}
export type Diagnostics = {
  listening: boolean
  port: number | null
  client_auth_required: boolean
  connections: number
  authenticated: number
  blocked: number
  http_requests: number
  rtnl_frames: number
  malformed_frames: number
  tls_rejections: number
  last_tls_error: string | null
  last_tls_error_at: string | null
  rejected_signature: string | null
  last_client_signature: string | null
  last_tls_version: string | null
  last_cipher: string | null
  last_authenticated_at: string | null
  certificate_expires_at: string | null
  cloud_enabled: boolean
}
export type Stats = {
  plays: number
  minutes: number
  days: { date: string; plays: number }[]
  titles: { title: string; plays: number }[]
  boxes: { id: string; plays: number }[]
}
export type Report = {
  folders: number
  placements: number
  figures: number
  media: number
  tags: number
  images: number
  conflicts: string[]
  warnings: string[]
}
export type Integrations = {
  mqtt: {
    enabled: boolean
    host: string
    port: number
    tls: boolean
    topic: string
    discovery: boolean
    username: string
    password_set: boolean
  }
  webhook: { enabled: boolean; url: string; secret_set: boolean }
  status: { mqtt: string; webhook: string }
}
export class ApiError extends Error {
  constructor(
    public status: number,
    public detail?: string,
  ) {
    super('API ' + status)
  }
}
export async function api<T = void>(
  path: string,
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE' = 'GET',
  payload?: unknown,
): Promise<T> {
  const response = await fetch('/api' + path, {
    method,
    cache: 'no-store',
    signal: method === 'GET' ? AbortSignal.timeout(15000) : undefined,
    ...(payload instanceof FormData
      ? { body: payload }
      : payload === undefined
        ? {}
        : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }),
  })
  if (response.status === 401) window.location.replace('/login')
  const text = await response.text()
  let parsed
  if (text) {
    try {
      parsed = JSON.parse(text)
    } catch {
      throw new ApiError(response.status)
    }
  }
  if (!response.ok)
    throw new ApiError(
      response.status,
      typeof parsed?.detail === 'string' ? parsed.detail : undefined,
    )
  return parsed as T
}
export function multipart(file: File) {
  const body = new FormData()
  body.set('file', file)
  return body
}
export function uploadJob(file: File, progress: (percent: number) => void, signal: AbortSignal) {
  return new Promise<Job>((resolve, reject) => {
    const req = new XMLHttpRequest()
    req.open('POST', '/api/jobs/upload')
    req.responseType = 'json'
    req.upload.onprogress = (event) => {
      if (event.lengthComputable) progress(Math.floor((event.loaded / event.total) * 100))
    }
    req.onload = () => {
      if (req.status === 401) window.location.replace('/login')
      if (req.status === 202) resolve(req.response)
      else reject(new ApiError(req.status))
    }
    req.onerror = () => reject(new ApiError(0))
    req.onabort = () => reject(new DOMException('Aborted', 'AbortError'))
    const cancel = () => req.abort()
    signal.addEventListener('abort', cancel, { once: true })
    req.onloadend = () => signal.removeEventListener('abort', cancel)
    req.send(multipart(file))
  })
}
