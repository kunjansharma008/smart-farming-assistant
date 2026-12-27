import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Notifications } from './Notifications'
import { apiFetch, staticMode } from './api'
import './style.css'

type Health = { status: string; database: string; version: string }
type Source = { id: number; name: string; website_url: string }
type Article = { id: number; title: string; summary: string | null; original_url: string;
  published_at: string; source: string; categories: string[]; ai_summary: string | null;
  relevance_score: number | null; relevance_reason: string | null; story_id: number | null;
  summary_method: string | null }
type StoryItem = { id: number; title: string; source: string; original_url: string }
const formatDate = (value: string) => new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short'
}).format(new Date(value))

function App() {
  const [health, setHealth] = useState<Health | null>(null)
  const [sources, setSources] = useState<Source[]>([])
  const [articles, setArticles] = useState<Article[]>([])
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [sort, setSort] = useState('relevance')
  const [expanded, setExpanded] = useState<number | null>(null)
  const [related, setRelated] = useState<StoryItem[]>([])
  const [storyError, setStoryError] = useState('')
  async function openStory(id: number) {
    if (expanded === id) { setExpanded(null); return }
    setExpanded(id); setRelated([]); setStoryError('')
    try {
      const response = await apiFetch('/api/v1/stories/' + id)
      if (!response.ok) throw new Error()
      const data = await response.json()
      setRelated(data.items)
    } catch { setStoryError('Related coverage is currently unavailable.') }
  }
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const [h, s, a] = await Promise.all([
          apiFetch('/api/v1/health', { signal: controller.signal }),
          apiFetch('/api/v1/sources', { signal: controller.signal }),
          apiFetch('/api/v1/articles?limit=100&sort=' + sort + '&q=' + encodeURIComponent(search), { signal: controller.signal })
        ])
        if (!h.ok || !s.ok || !a.ok) throw new Error('Backend unavailable')
        setHealth(await h.json())
        setSources(await s.json())
        setArticles((await a.json()).items)
        setError('')
      } catch {
        if (!controller.signal.aborted) setError('Cannot reach the backend. Check that the API is running.')
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    }
    void load()
    const timer = window.setInterval(() => void load(), 60000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [search, sort])
  return <main>
    <header><span className="mark">🌱</span><div><strong>Smart Farming Assistant</strong><small>India agriculture intelligence</small></div></header>
    <Notifications />
    <section className="intro"><p className="eyebrow">INDIA · AGRICULTURE BRIEFING</p><h1>Agriculture news workspace</h1>
      <p>Publisher-linked articles from the last 24 hours.</p></section>
    <section className="panel"><h2>Latest articles</h2>
      <form onSubmit={e => { e.preventDefault(); setSearch(query.trim()) }}>
        <input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search headlines" aria-label="Search headlines" />
        <button type="submit">Search</button>
        <select value={sort} onChange={e => setSort(e.target.value)} aria-label="Sort articles">
          <option value="relevance">Most relevant</option><option value="latest">Newest</option>
        </select>
      </form>
      {loading ? <p>Loading articles…</p> : articles.length ? articles.map(a =>
        <article key={a.id}>
          <small>{a.source} · {formatDate(a.published_at)} IST · {a.categories.join(', ')}</small>
          <h3><a href={a.original_url} target="_blank" rel="noreferrer">{a.title} ↗</a></h3>
          {a.relevance_score !== null && <span className="score" title={a.relevance_reason || ''}>Relevance {a.relevance_score}/100</span>}
          {a.ai_summary ? <p><strong>AI extractive summary</strong> · {a.ai_summary}</p> : a.summary && <p>{a.summary}</p>}
          {a.story_id !== null && <button className="related-button" onClick={() => void openStory(a.story_id!)}>
            {expanded === a.story_id ? 'Hide coverage' : 'View story coverage'}
          </button>}
          {expanded === a.story_id && <div className="related">
            {storyError || (related.length ? related.map(item => <p key={item.id}>
              <a href={item.original_url} target="_blank" rel="noreferrer">{item.source} · {item.title}</a>
            </p>) : 'Loading coverage…')}
          </div>}
        </article>) : <p>No matching articles in the last 24 hours.</p>}
    </section>
    <section className="panel"><h2>System status</h2>
      {error ? <p role="alert">{error}</p> : health ? <p className="ok">{staticMode
        ? 'Published snapshot · Scheduled refresh approximately every 2 hours'
        : '● API connected · Database connected'}</p> : <p>Connecting…</p>}
    </section>
    <section className="panel"><h2>Source directory</h2>
      {sources.length ? <ul>{sources.map(s => <li key={s.id}><a href={s.website_url} target="_blank" rel="noreferrer">{s.name} ↗</a></li>)}</ul>
        : <p>No sources configured yet.</p>}
    </section>
  </main>
}
createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>)
