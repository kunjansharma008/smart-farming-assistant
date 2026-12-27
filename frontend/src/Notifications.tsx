import { useEffect, useState } from 'react'
import { apiFetch, staticMode } from './api'

type BriefArticle = { id: number; title: string; source: string; url: string;
  summary: string | null; relevance_score: number }
type Notice = { id: number; title: string; created_at: string; read_at: string | null; articles: BriefArticle[] }
type Status = { next_run_at: string | null; collecting: boolean }
const format = (date: string) => new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short'
}).format(new Date(date))

export function Notifications() {
  const [notices, setNotices] = useState<Notice[]>([])
  const [status, setStatus] = useState<Status | null>(null)
  const [open, setOpen] = useState(false)
  const [selected, setSelected] = useState<number | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const [n, s] = await Promise.all([
          apiFetch('/api/v1/notifications', { signal: controller.signal }),
          apiFetch('/api/v1/scheduler/status', { signal: controller.signal })
        ])
        if (!n.ok || !s.ok) throw new Error()
        setNotices(await n.json()); setStatus(await s.json()); setError('')
      } catch { if (!controller.signal.aborted) setError('Notification service unavailable.') }
    }
    void load()
    const timer = window.setInterval(() => void load(), 30000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [])
  async function read(notice: Notice) {
    setSelected(notice.id)
    if (notice.read_at) return
    try {
      const response = await apiFetch('/api/v1/notifications/' + notice.id + '/read', { method: 'POST' })
      if (!response.ok) throw new Error()
      const data = await response.json()
      setNotices(items => items.map(n => n.id === notice.id ? { ...n, read_at: data.read_at } : n))
    } catch { setError('Could not mark the briefing as read.') }
  }
  const unread = notices.filter(n => !n.read_at).length
  return <div className="notifications">
    <button onClick={() => setOpen(!open)} aria-expanded={open}>Briefings {unread > 0 && <b>{unread}</b>}</button>
    {open && <section className="inbox" aria-label="In-app briefings">
      <h2>Local briefings</h2>
      <p className="muted">{staticMode ? 'Briefings refresh when the scheduled deployment completes.' : status?.collecting ? 'Collecting news now' : status?.next_run_at
        ? 'Next collection: ' + format(status.next_run_at) + ' IST' : 'Scheduler has not run yet.'}</p>
      {error && <p role="alert">{error}</p>}
      {!notices.length && <p>No briefings yet.</p>}
      {notices.map(n => <div className="notice" key={n.id}>
        <button className="notice-title" onClick={() => void read(n)}>
          {n.read_at ? '' : '● '}{n.title} · {format(n.created_at)}
        </button>
        {selected === n.id && (n.articles.length ? <ol>{n.articles.map(a => <li key={a.id}>
          <small>{a.source} · {a.relevance_score}/100</small>
          <a href={a.url} target="_blank" rel="noreferrer">{a.title} ↗</a>
          {a.summary && <p><strong>AI extractive summary</strong> · {a.summary}</p>}
        </li>)}</ol> : <p>No qualifying articles were available for this briefing.</p>)}
      </div>)}
    </section>}
  </div>
}
