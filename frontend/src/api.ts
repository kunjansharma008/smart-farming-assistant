export const staticMode = import.meta.env.VITE_STATIC_SNAPSHOT === 'true'

type Snapshot = {
  health: unknown
  sources: unknown
  articles: { items: Array<{ title: string; relevance_score: number; published_at: string }> }
  notifications: Array<{ id: number; read_at: string | null }>
  status: unknown
  stories: Record<string, unknown>
}

export async function apiFetch(path: string, options?: RequestInit): Promise<Response> {
  if (!staticMode) return fetch(path, options)
  const response = await fetch(import.meta.env.BASE_URL + 'snapshot.json', {
    signal: options?.signal, cache: 'no-store'
  })
  if (!response.ok) return response
  const snapshot: Snapshot = await response.json()
  const url = new URL(path, window.location.origin)
  const reply = (data: unknown) => new Response(JSON.stringify(data), {
    headers: { 'Content-Type': 'application/json' }
  })
  if (url.pathname === '/api/v1/health') return reply(snapshot.health)
  if (url.pathname === '/api/v1/sources') return reply(snapshot.sources)
  if (url.pathname === '/api/v1/scheduler/status') return reply(snapshot.status)
  if (url.pathname === '/api/v1/notifications') {
    return reply(snapshot.notifications.map(n => ({
      ...n, read_at: localStorage.getItem('farm-read-' + n.id + '-' + (n as { created_at?: string }).created_at) || n.read_at
    })))
  }
  const read = url.pathname.match(/^\/api\/v1\/notifications\/(\d+)\/read$/)
  if (read) {
    const notice = snapshot.notifications.find(n => n.id === Number(read[1]))
    const stamp = new Date().toISOString()
    if (notice) localStorage.setItem('farm-read-' + notice.id + '-' + (notice as { created_at?: string }).created_at, stamp)
    return reply({ id: Number(read[1]), read_at: stamp })
  }
  if (url.pathname === '/api/v1/articles') {
    const query = (url.searchParams.get('q') || '').toLowerCase()
    const items = snapshot.articles.items.filter(a => a.title.toLowerCase().includes(query))
    if (url.searchParams.get('sort') === 'latest') items.sort((a, b) => b.published_at.localeCompare(a.published_at))
    return reply({ items })
  }
  const story = url.pathname.match(/^\/api\/v1\/stories\/(\d+)$/)
  if (story && snapshot.stories[story[1]]) return reply(snapshot.stories[story[1]])
  return new Response(null, { status: 404 })
}
