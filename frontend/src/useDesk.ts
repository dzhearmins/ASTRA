import { useEffect, useState } from 'react'
import { api, base, consume, HttpError, message, type Change, type Status, type Task } from './api'

export function useDesk(id: string | undefined, page: string, expired: () => void) {
  const [status, setStatus] = useState<Status>()
  const [list, setList] = useState<{page: string; rows: Task[]; next?: string | null}>()
  const [record, setRecord] = useState<Task>()
  const [events, setEvents] = useState<Change[]>([])
  const [syncTime, setSyncTime] = useState<Date>()
  const [live, setLive] = useState(false)
  const [issue, setIssue] = useState('')
  const [generation, setGeneration] = useState(0)
  const refresh = () => setGeneration(n => n + 1)

  useEffect(() => {
    let disposed = false, running = false, dirty = false, cursor = 0
    let source: EventSource | undefined
    let timer: number | undefined
    setIssue('')
    setLive(false)
    function schedule() {
      dirty = true
      if (!document.hidden && timer === undefined) {
        timer = window.setTimeout(() => { timer = undefined; void load() }, 160)
      }
    }
    function subscribe() {
      source = new EventSource(`${base}/stream?after=${cursor}`)
      source.onopen = () => { setLive(true); schedule() }
      source.onerror = () => {
        setLive(false)
        if (source?.readyState === EventSource.CLOSED) source = undefined
        schedule()
      }
      source.onmessage = ({ data }) => {
        const change = consume(cursor, data)
        if (!change) return
        if (change === 'resync') {
          source?.close(); setEvents([]); refresh(); return
        }
        cursor = change.id
        setEvents(old => [change, ...old.filter(e => e.id < change.id)].slice(0, 12))
        schedule()
      }
    }
    async function load() {
      if (disposed || running) return
      running = true
      dirty = false
      try {
        const snapshot = await api<Status>('/system/status')
        if (disposed) return
        setStatus(snapshot.data)
        if (!source) { cursor = snapshot.data.event_cursor; subscribe() }
        const tasks = await Promise.allSettled([
          api<Task[]>('/research?limit=20' + (page ? '&cursor=' + encodeURIComponent(page) : '')),
          id ? api<Task>('/research/' + id) : Promise.resolve(undefined),
        ])
        if (disposed) return
        const [rows, detail] = tasks
        if (rows.status === 'fulfilled') setList({ page, rows: rows.value.data, next: rows.value.meta.next_cursor })
        if (detail.status === 'fulfilled') setRecord(detail.value?.data)
        if (detail.status === 'rejected') throw detail.reason
        if (rows.status === 'rejected') throw rows.reason
        setIssue(''); setSyncTime(new Date())
      } catch (err) {
        if (disposed) return
        if (err instanceof HttpError && (err.status === 401 || err.status === 403)) expired()
        else setIssue(message(err))
      } finally {
        running = false
        if (dirty && !disposed) schedule()
      }
    }
    void load()
    const poll = window.setInterval(() => { if (!document.hidden) schedule() }, 15000)
    document.addEventListener('visibilitychange', schedule)
    return () => {
      disposed = true; source?.close(); clearInterval(poll); clearTimeout(timer)
      document.removeEventListener('visibilitychange', schedule)
    }
  }, [generation, id, page, expired])
  return { status, list: list?.page === page ? list : undefined, record: record?.task_id === id ? record : undefined,
    events, syncTime, live, issue, refresh }
}
