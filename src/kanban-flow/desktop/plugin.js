import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'
import { ROUTES_AREA, SIDEBAR_NAV_AREA, host, useQuery } from '@hermes/plugin-sdk'

const PULSE_DURATION_MS = 1200
const LANE_ORDER = [
  { key: 'queued', label: 'Queued' },
  { key: 'active', label: 'Running' },
  { key: 'blocked', label: 'Blocked' },
  { key: 'terminal', label: 'Terminal' },
]

const css = `
.kanban-flow-root { color: var(--ui-text-primary, var(--foreground)); background: var(--ui-bg-primary, var(--background)); }
.kanban-flow-toolbar input::placeholder { color: var(--ui-text-tertiary, var(--muted-foreground)); }
.kanban-flow-card:hover { border-color: var(--ui-accent, var(--accent)); }
@media (prefers-reduced-motion: reduce) { .kanban-flow-pulse { display: none; } }
`

export default {
  id: 'kanban-flow',
  name: 'Kanban Flow',
  register(ctx) {
    ctx.registerMany([
      {
        id: 'nav',
        area: SIDEBAR_NAV_AREA,
        data: { path: '/kanban-flow', label: 'Kanban Flow', codicon: 'git-merge' },
      },
      {
        id: 'route',
        area: ROUTES_AREA,
        data: { path: '/kanban-flow' },
        render: () => jsx(KanbanFlowPage, { pluginCtx: ctx }),
      },
    ])
  },
}

export function matchPulse(edge, pulse) {
  const source = String(pulse?.source_task_id || '')
  const target = String(pulse?.target_task_id || '')
  if (!source || !target || source === target) return null
  if (source === edge.source && target === edge.target) return 'forward'
  if (source === edge.target && target === edge.source) return 'reverse'
  return null
}

export function selectLivePulses(pulses, edges, nowMs, maxAgeMs = 5000) {
  const live = []
  for (const pulse of Array.isArray(pulses) ? pulses : []) {
    const createdMs = Number(pulse?.created_at) * 1000
    if (!Number.isFinite(createdMs) || nowMs - createdMs > maxAgeMs) continue
    for (const edge of Array.isArray(edges) ? edges : []) {
      const direction = matchPulse(edge, pulse)
      if (!direction) continue
      live.push({ pulse, edge, direction })
      break
    }
  }
  return live
}

export function buildPulsePath(cursor, board) {
  const params = new URLSearchParams({ after_id: String(Math.max(0, Math.floor(Number(cursor) || 0))) })
  if (String(board || '').trim()) params.set('board', String(board).trim())
  return `/pulses?${params.toString()}`
}

export function pulseClockMs(payload, fallbackMs) {
  const serverSeconds = Number(payload?.server_time)
  return Number.isFinite(serverSeconds) && serverSeconds > 0 ? serverSeconds * 1000 : fallbackMs
}

export function groupTasks(tasks) {
  const groups = { queued: [], active: [], blocked: [], terminal: [] }
  const terminal = new Set(['done', 'failed', 'cancelled', 'archived'])
  for (const task of Array.isArray(tasks) ? tasks : []) {
    const status = String(task?.status || '').toLowerCase()
    if (terminal.has(status)) groups.terminal.push(task)
    else if (status === 'running' || status === 'in_progress') groups.active.push(task)
    else if (status === 'blocked') groups.blocked.push(task)
    else groups.queued.push(task)
  }
  return groups
}

export function geometryIdentity(tasks) {
  return (Array.isArray(tasks) ? tasks : [])
    .map((task) => `${String(task?.id || '')}:${String(task?.status || '')}`)
    .join('|')
}

export function buildEdgePath(source, target, viewportWidth) {
  const sourceCenterX = (source.left + source.right) / 2
  const targetCenterX = (target.left + target.right) / 2
  const sameColumn = Math.abs(sourceCenterX - targetCenterX) < 8
  if (sameColumn) {
    const start = { x: source.right, y: (source.top + source.bottom) / 2 }
    const end = { x: target.right, y: (target.top + target.bottom) / 2 }
    const gutterX = Math.min((Number(viewportWidth) || 0) - 8, Math.max(source.right, target.right) + 24)
    return {
      start,
      end,
      d: `M ${start.x} ${start.y} C ${gutterX} ${start.y}, ${gutterX} ${end.y}, ${end.x} ${end.y}`,
    }
  }
  const goesRight = targetCenterX >= sourceCenterX
  const start = {
    x: goesRight ? source.right : source.left,
    y: (source.top + source.bottom) / 2,
  }
  const end = {
    x: goesRight ? target.left : target.right,
    y: (target.top + target.bottom) / 2,
  }
  const dx = end.x - start.x
  const clampX = (value) => Math.max(0, Math.min(Number(viewportWidth) || 0, value))
  const control1X = clampX(start.x + dx * 0.45)
  const control2X = clampX(end.x - dx * 0.45)
  return {
    start,
    end,
    d: `M ${start.x} ${start.y} C ${control1X} ${start.y}, ${control2X} ${end.y}, ${end.x} ${end.y}`,
  }
}

function KanbanFlowPage({ pluginCtx }) {
  const canUseBackend = typeof pluginCtx?.rest === 'function'
  const [boardDraft, setBoardDraft] = useState('')
  const [board, setBoard] = useState('')
  const [cursor, setCursor] = useState(0)
  const [activePulses, setActivePulses] = useState([])
  const [layoutRevision, setLayoutRevision] = useState(0)
  const canvasRef = useRef(null)
  const cardRefs = useRef(new Map())

  const graphPath = useMemo(() => {
    const selected = String(board || '').trim()
    if (!selected) return '/graph'
    const params = new URLSearchParams({ board: selected })
    return `/graph?${params.toString()}`
  }, [board])

  const graphQuery = useQuery({
    queryKey: ['kanban-flow', 'graph', board],
    queryFn: () => pluginCtx.rest(graphPath),
    enabled: canUseBackend,
    staleTime: 750,
    refetchInterval: 2000,
  })
  const pulseQuery = useQuery({
    queryKey: ['kanban-flow', 'pulses', board, cursor],
    queryFn: () => pluginCtx.rest(buildPulsePath(cursor, board)),
    enabled: canUseBackend,
    staleTime: 250,
    refetchInterval: 1250,
  })

  const graph = graphQuery.data && typeof graphQuery.data === 'object'
    ? graphQuery.data
    : { board, tasks: [], edges: [] }
  const tasks = Array.isArray(graph.tasks) ? graph.tasks : []
  const edges = Array.isArray(graph.edges) ? graph.edges : []
  const grouped = useMemo(() => groupTasks(tasks), [tasks])
  const taskIdentity = geometryIdentity(tasks)

  useEffect(() => {
    const payload = pulseQuery.data
    if (!payload || typeof payload !== 'object') return
    const nextCursor = Number(payload.cursor)
    if (Number.isFinite(nextCursor) && nextCursor > cursor) setCursor(nextCursor)
    const live = selectLivePulses(payload.pulses, edges, pulseClockMs(payload, Date.now()), 5000)
    if (!live.length) return
    const expiresAt = Date.now() + PULSE_DURATION_MS
    setActivePulses((current) => {
      const byId = new Map(current.map((item) => [String(item.pulse.id), item]))
      for (const item of live) byId.set(String(item.pulse.id), { ...item, expiresAt })
      return [...byId.values()]
    })
  }, [pulseQuery.data, edges, cursor])

  useEffect(() => {
    if (!activePulses.length) return undefined
    const earliest = Math.min(...activePulses.map((item) => item.expiresAt))
    const timer = window.setTimeout(() => {
      const now = Date.now()
      setActivePulses((current) => current.filter((item) => item.expiresAt > now))
    }, Math.max(0, earliest - Date.now()) + 24)
    return () => window.clearTimeout(timer)
  }, [activePulses])

  useLayoutEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return undefined
    let frame = 0
    const schedule = () => {
      window.cancelAnimationFrame(frame)
      frame = window.requestAnimationFrame(() => setLayoutRevision((value) => value + 1))
    }
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(schedule) : null
    observer?.observe(canvas)
    for (const node of cardRefs.current.values()) observer?.observe(node)
    window.addEventListener('resize', schedule)
    schedule()
    return () => {
      window.cancelAnimationFrame(frame)
      observer?.disconnect()
      window.removeEventListener('resize', schedule)
    }
  }, [taskIdentity])

  const visualEdges = useMemo(() => {
    const canvas = canvasRef.current
    if (!canvas) return []
    const canvasRect = canvas.getBoundingClientRect()
    const width = canvas.clientWidth
    const toLocalRect = (node) => {
      const rect = node.getBoundingClientRect()
      return {
        left: rect.left - canvasRect.left,
        right: rect.right - canvasRect.left,
        top: rect.top - canvasRect.top,
        bottom: rect.bottom - canvasRect.top,
      }
    }
    const result = []
    for (const edge of edges) {
      const sourceNode = cardRefs.current.get(String(edge.source))
      const targetNode = cardRefs.current.get(String(edge.target))
      if (!sourceNode || !targetNode) continue
      result.push({
        ...edge,
        geometry: buildEdgePath(toLocalRect(sourceNode), toLocalRect(targetNode), width),
      })
    }
    return result
  }, [edges, layoutRevision])

  const applyBoard = (event) => {
    event.preventDefault()
    setBoard(String(boardDraft || '').trim())
    setCursor(0)
    setActivePulses([])
  }

  const error = graphQuery.error || pulseQuery.error
  const errorMessage = error ? String(error.message || error) : ''

  const toolbar = jsxs('div', {
    className: 'kanban-flow-toolbar',
    style: {
      display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.75rem 1rem',
      borderBottom: '1px solid var(--ui-stroke-secondary, var(--border))', flexWrap: 'wrap',
    },
    children: [
      jsxs('form', {
        onSubmit: applyBoard,
        style: { display: 'flex', gap: '0.4rem', alignItems: 'center' },
        children: [
          jsx('input', {
            value: boardDraft,
            onChange: (event) => setBoardDraft(event.target.value),
            placeholder: 'Active board (blank) or board name',
            'aria-label': 'Kanban board',
            style: {
              width: '17rem', maxWidth: '48vw', height: '2rem', borderRadius: '0.35rem',
              border: '1px solid var(--ui-stroke-secondary, var(--border))',
              background: 'var(--ui-bg-secondary, var(--card))', color: 'inherit', padding: '0 0.6rem',
            },
          }),
          jsx('button', {
            type: 'submit',
            style: {
              height: '2rem', borderRadius: '0.35rem', border: '1px solid var(--ui-stroke-secondary, var(--border))',
              background: 'var(--ui-bg-tertiary, var(--muted))', color: 'inherit', padding: '0 0.7rem', cursor: 'pointer',
            },
            children: 'Open',
          }),
        ],
      }),
      jsx('button', {
        type: 'button',
        onClick: () => host.navigate('/kanban'),
        style: {
          marginLeft: 'auto', height: '2rem', border: 0, background: 'transparent',
          color: 'var(--ui-accent, var(--accent))', cursor: 'pointer', padding: '0 0.25rem',
        },
        children: 'Edit in Kanban →',
      }),
    ],
  })

  let body
  if (!canUseBackend) {
    body = jsx('div', {
      role: 'alert',
      style: { padding: '1rem', color: 'var(--ui-text-secondary, var(--muted-foreground))' },
      children: 'This Desktop build does not expose pluginCtx.rest. Update Hermes Desktop before enabling Kanban Flow.',
    })
  } else if (graphQuery.isLoading && !tasks.length) {
    body = jsx('div', { style: { padding: '1rem' }, children: 'Loading Kanban graph…' })
  } else if (errorMessage && !tasks.length) {
    body = jsxs('div', {
      role: 'alert', style: { padding: '1rem' },
      children: [jsx('strong', { children: 'Kanban Flow backend unavailable' }), jsx('div', { children: errorMessage })],
    })
  } else if (!tasks.length) {
    body = jsx('div', {
      style: { padding: '1rem', color: 'var(--ui-text-secondary, var(--muted-foreground))' },
      children: 'No tasks on this board.',
    })
  } else {
    const lanes = LANE_ORDER.map((lane) => jsxs('section', {
      'data-flow-lane': lane.key,
      style: {
        minWidth: '15rem', borderRadius: '0.5rem', padding: '0.55rem',
        background: 'var(--ui-bg-secondary, var(--card))',
        border: '1px solid var(--ui-stroke-secondary, var(--border))',
      },
      children: [
        jsxs('header', {
          style: {
            display: 'flex', justifyContent: 'space-between', alignItems: 'center',
            marginBottom: '0.5rem', fontSize: '0.75rem', fontWeight: 600,
            color: 'var(--ui-text-secondary, var(--muted-foreground))',
          },
          children: [jsx('span', { children: lane.label }), jsx('span', { children: grouped[lane.key].length })],
        }),
        jsx('div', {
          style: { display: 'grid', gap: '0.45rem' },
          children: grouped[lane.key].map((task) => jsxs('article', {
            ref: (node) => {
              const id = String(task.id)
              if (node) cardRefs.current.set(id, node)
              else cardRefs.current.delete(id)
            },
            className: 'kanban-flow-card',
            'data-flow-task-id': String(task.id),
            style: {
              position: 'relative', zIndex: 2, minHeight: '4.35rem', padding: '0.6rem', borderRadius: '0.4rem',
              border: '1px solid var(--ui-stroke-secondary, var(--border))',
              background: 'var(--ui-bg-primary, var(--background))', overflow: 'hidden',
            },
            children: [
              jsx('div', {
                title: String(task.title || ''),
                style: { fontSize: '0.82rem', fontWeight: 600, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
                children: String(task.title || task.id),
              }),
              jsxs('div', {
                style: {
                  display: 'flex', gap: '0.4rem', marginTop: '0.55rem', fontSize: '0.68rem',
                  color: 'var(--ui-text-secondary, var(--muted-foreground))', whiteSpace: 'nowrap',
                },
                children: [
                  jsx('span', { children: String(task.status || 'todo') }),
                  task.assignee ? jsx('span', { children: `· ${task.assignee}` }) : null,
                  Number.isFinite(Number(task.priority)) ? jsx('span', { children: `· P${task.priority}` }) : null,
                ],
              }),
            ],
          }, String(task.id))),
        }),
      ],
    }, lane.key))

    const edgeLayers = visualEdges.flatMap((edge) => {
      const id = `${edge.source}-${edge.target}`
      const pulses = activePulses.filter((item) => item.edge.source === edge.source && item.edge.target === edge.target)
      return [
        jsx('path', {
          d: edge.geometry.d,
          fill: 'none',
          stroke: 'var(--ui-text-tertiary, var(--muted-foreground))',
          strokeWidth: 1.25,
          opacity: 0.5,
          markerEnd: 'url(#kanban-flow-arrow)',
          'data-edge-source': edge.source,
          'data-edge-target': edge.target,
        }, `base-${id}`),
        ...pulses.flatMap((item) => {
          const reverse = item.direction === 'reverse'
          const motion = {
            dur: `${PULSE_DURATION_MS}ms`,
            path: edge.geometry.d,
            keyPoints: reverse ? '1;0' : '0;1',
            keyTimes: '0;1',
            calcMode: 'linear',
            fill: 'freeze',
          }
          return [
            jsx('circle', {
              className: 'kanban-flow-pulse', r: 8, opacity: 0.18,
              fill: 'var(--ui-accent, var(--accent))',
              'data-flow-pulse': String(item.pulse.id),
              'data-direction': item.direction,
              children: jsx('animateMotion', motion),
            }, `glow-${item.pulse.id}`),
            jsx('circle', {
              className: 'kanban-flow-pulse', r: 3.4,
              fill: 'var(--ui-accent, var(--accent))',
              children: jsx('animateMotion', motion),
            }, `core-${item.pulse.id}`),
          ]
        }),
      ]
    })

    body = jsx('div', {
      style: { position: 'relative', overflow: 'auto', flex: 1, minHeight: 0, padding: '0.75rem' },
      children: jsxs('div', {
        ref: canvasRef,
        'data-kanban-flow-canvas': true,
        style: { position: 'relative', minWidth: '66rem', minHeight: '100%', padding: '0.25rem 0.25rem 2rem' },
        children: [
          jsxs('svg', {
            'aria-hidden': true,
            style: { position: 'absolute', inset: 0, width: '100%', height: '100%', zIndex: 1, pointerEvents: 'none', overflow: 'visible' },
            children: [
              jsx('defs', {
                children: jsx('marker', {
                  id: 'kanban-flow-arrow', viewBox: '0 0 8 8', refX: 7, refY: 4,
                  markerWidth: 5, markerHeight: 5, orient: 'auto-start-reverse',
                  children: jsx('path', { d: 'M 0 0 L 8 4 L 0 8 z', fill: 'var(--ui-text-tertiary, var(--muted-foreground))' }),
                }),
              }),
              edgeLayers,
            ],
          }),
          jsx('div', {
            style: { position: 'relative', zIndex: 2, display: 'grid', gridTemplateColumns: 'repeat(4, minmax(15rem, 1fr))', gap: '1.5rem' },
            children: lanes,
          }),
        ],
      }),
    })
  }

  return jsxs('div', {
    className: 'kanban-flow-root',
    style: { height: '100%', minHeight: 0, display: 'flex', flexDirection: 'column' },
    children: [jsx('style', { children: css }), toolbar, errorMessage && tasks.length ? jsx('div', { role: 'status', style: { padding: '0.35rem 1rem', fontSize: '0.72rem' }, children: errorMessage }) : null, body],
  })
}
