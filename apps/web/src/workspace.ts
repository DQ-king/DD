import { useEffect, useRef, useState } from 'react'
import { client, reason, active, type Config, type Run, type Item } from './client'

export function useWorkspace() {
  const [cfg, setCfg] = useState<Config>()
  const [runs, setRuns] = useState<Run[]>([])
  const [run, setRun] = useState<Run>()
  const [items, setItems] = useState<Item[]>([])
  const [events, setEvents] = useState<Awaited<ReturnType<typeof client.timeline>>>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [retry, setRetry] = useState(0)
  const [busy, setBusy] = useState(false)
  const token = useRef<{ cmd: string; key: string } | undefined>(undefined)
  const id = run?.run_id
  const pending = active(run)
  const choose = (r: Run) => {
    setRun(r)
    setItems([])
    setEvents([])
    setError('')
    setLoading(true)
    setRetry((v) => v + 1)
  }
  useEffect(() => {
    let disposed = false
    Promise.all([client.config(), client.history()])
      .then(([config, history]) => {
        if (disposed) return
        setCfg(config)
        setRuns(history)
        // Opening a card creates an evidence snapshot. Keep the last project query
        // as the default ledger, including any incomplete run that needs attention.
        const initial = history.find((entry) => !entry.input.issue_key) ?? history[0]
        if (initial) choose(initial)
        else setLoading(false)
      })
      .catch((e) => !disposed && setError(reason(e)))
    return () => {
      disposed = true
    }
  }, [])
  useEffect(() => {
    if (!id) return
    let disposed = false
    let stream: EventSource | undefined
    let poll: number | undefined
    let fetching = false
    let again = false
    let received: Item[] = []
    async function read(rid: string) {
      if (disposed) return
      if (fetching) {
        again = true
        return
      }
      fetching = true
      try {
        const latest = await client.get(rid)
        const [events, history, items] = await Promise.all([
          client.timeline(rid),
          client.history(),
          client.items(rid, received, latest.counts.distinct),
        ])
        if (disposed) return
        received = items
        setRun(latest)
        setRuns(history)
        setEvents(events)
        setItems(items)
        setLoading(false)
        setError('')
        if (!active(latest)) {
          stream?.close()
          window.clearInterval(poll)
        }
      } catch (e) {
        if (!disposed) setError(reason(e))
      } finally {
        fetching = false
        if (again && !disposed) {
          again = false
          void read(rid)
        }
      }
    }
    void read(id)
    if (pending) {
      stream = client.stream(id)
      stream.onmessage = () => void read(id)
      stream.addEventListener('end', () => {
        stream?.close()
        void read(id)
      })
      // EventSource reconnects with Last-Event-ID. Polling also covers non-retriable disconnects.
      stream.onerror = () => void read(id)
      poll = window.setInterval(() => void read(id), 3500)
    }
    return () => {
      disposed = true
      stream?.close()
      window.clearInterval(poll)
    }
  }, [id, retry, pending])
  async function submit(name: 'start' | 'resume' | 'cancel', input?: Run['input']) {
    if (busy) return
    setBusy(true)
    try {
      const cmd = JSON.stringify([name, name === 'start' ? input : id])
      if (token.current?.cmd !== cmd) token.current = { cmd, key: crypto.randomUUID() }
      const key = token.current.key
      const r =
        name === 'start' && input
          ? await client.start(input, key)
          : await client.act(id!, name as 'cancel' | 'resume', key)
      token.current = undefined
      choose(r)
    } finally {
      setBusy(false)
    }
  }
  return {
    cfg,
    runs,
    run,
    events,
    items,
    error,
    loading,
    busy,
    submit,
    choose,
    refresh: () => {
      if (run) choose(run)
      else window.location.reload()
    },
  }
}
export type Store = ReturnType<typeof useWorkspace>
