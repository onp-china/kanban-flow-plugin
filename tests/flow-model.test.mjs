import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import vm from 'node:vm'

const pluginUrl = new URL('../src/kanban-flow/desktop/plugin.js', import.meta.url)

async function loadPlugin() {
  let source
  try {
    source = await readFile(pluginUrl, 'utf8')
  } catch {
    assert.fail('desktop/plugin.js is missing')
  }
  const context = vm.createContext({ console, setTimeout, clearTimeout, URLSearchParams })
  const module = new vm.SourceTextModule(source, { context, identifier: pluginUrl.href })
  await module.link(async (specifier) => {
    const exportsBySpecifier = {
      react: ['useCallback', 'useEffect', 'useLayoutEffect', 'useMemo', 'useRef', 'useState'],
      'react/jsx-runtime': ['jsx', 'jsxs'],
      '@hermes/plugin-sdk': ['ROUTES_AREA', 'SIDEBAR_NAV_AREA', 'host', 'useQuery'],
    }
    const names = exportsBySpecifier[specifier]
    assert.ok(names, `unexpected import: ${specifier}`)
    const values = {
      jsx: (type, props) => ({ type, props: props || {} }),
      jsxs: (type, props) => ({ type, props: props || {} }),
      ROUTES_AREA: 'routes',
      SIDEBAR_NAV_AREA: 'sidebar.nav',
      host: { navigate() {} },
      useQuery: () => ({ data: undefined }),
    }
    return new vm.SyntheticModule(names, function () {
      for (const name of names) this.setExport(name, values[name] ?? (() => undefined))
    }, { context })
  })
  await module.evaluate()
  return module.namespace
}

test('matchPulse returns exact forward and reverse directions only', async () => {
  const { matchPulse } = await loadPlugin()
  const edge = { source: 'parent', target: 'child' }

  assert.equal(matchPulse(edge, { source_task_id: 'parent', target_task_id: 'child' }), 'forward')
  assert.equal(matchPulse(edge, { source_task_id: 'child', target_task_id: 'parent' }), 'reverse')
  assert.equal(matchPulse(edge, { source_task_id: 'other', target_task_id: 'child' }), null)
  assert.equal(matchPulse(edge, { source_task_id: 'parent', target_task_id: 'parent' }), null)
})

test('buildEdgePath anchors a cross-column edge at facing card sides', async () => {
  const { buildEdgePath } = await loadPlugin()
  const source = { left: 20, right: 220, top: 30, bottom: 90 }
  const target = { left: 360, right: 560, top: 150, bottom: 210 }

  const geometry = buildEdgePath(source, target, 640)

  assert.equal(geometry.start.x, 220)
  assert.equal(geometry.start.y, 60)
  assert.equal(geometry.end.x, 360)
  assert.equal(geometry.end.y, 180)
  assert.match(geometry.d, /^M 220 60 C /)
  assert.match(geometry.d, / 360 180$/)
})

test('buildEdgePath routes same-column cards through an outside gutter', async () => {
  const { buildEdgePath } = await loadPlugin()
  const source = { left: 20, right: 220, top: 30, bottom: 90 }
  const target = { left: 20, right: 220, top: 150, bottom: 210 }

  const geometry = buildEdgePath(source, target, 280)

  assert.equal(geometry.start.x, 220)
  assert.equal(geometry.end.x, 220)
  assert.match(geometry.d, /^M 220 60 C 244 60, 244 180, 220 180$/)
})

test('default plugin registers a matching route and sidebar navigation entry', async () => {
  const plugin = (await loadPlugin()).default
  const entries = []

  plugin.register({ registerMany(items) { entries.push(...items) } })

  assert.equal(plugin.id, 'kanban-flow')
  assert.equal(entries.length, 2)
  assert.equal(entries[0].data.path, '/kanban-flow')
  assert.equal(entries[1].data.path, '/kanban-flow')
  assert.equal(typeof entries[1].render, 'function')
})

test('route render passes the scoped plugin context into the page', async () => {
  const plugin = (await loadPlugin()).default
  const entries = []
  const pluginCtx = { rest() {}, registerMany(items) { entries.push(...items) } }
  plugin.register(pluginCtx)

  const element = entries.find((entry) => entry.id === 'route').render()

  assert.equal(typeof element.type, 'function')
  assert.equal(element.props.pluginCtx, pluginCtx)
})

test('pulseClockMs prefers backend time and falls back for older backends', async () => {
  const { pulseClockMs } = await loadPlugin()

  assert.equal(pulseClockMs({ server_time: 1234.5 }, 999), 1234500)
  assert.equal(pulseClockMs({}, 999), 999)
})

test('selectLivePulses ignores stale and unrelated history while preserving reverse direction', async () => {
  const { selectLivePulses } = await loadPlugin()
  const edges = [{ source: 'parent', target: 'child' }]
  const pulses = [
    { id: 1, source_task_id: 'parent', target_task_id: 'child', created_at: 90 },
    { id: 2, source_task_id: 'other', target_task_id: 'child', created_at: 99 },
    { id: 3, source_task_id: 'child', target_task_id: 'parent', created_at: 99 },
  ]

  const live = selectLivePulses(pulses, edges, 100_000, 5_000)

  assert.equal(live.length, 1)
  assert.equal(live[0].pulse.id, 3)
  assert.equal(live[0].edge.source, 'parent')
  assert.equal(live[0].direction, 'reverse')
})

test('buildPulsePath encodes cursor and optional board safely', async () => {
  const { buildPulsePath } = await loadPlugin()

  assert.equal(buildPulsePath(7, ''), '/pulses?after_id=7')
  assert.equal(buildPulsePath(7, '研究 board'), '/pulses?after_id=7&board=%E7%A0%94%E7%A9%B6+board')
})

test('groupTasks keeps terminal tasks visible in a dedicated lane', async () => {
  const { groupTasks } = await loadPlugin()
  const tasks = [
    { id: 'a', status: 'todo' },
    { id: 'b', status: 'running' },
    { id: 'c', status: 'blocked' },
    { id: 'd', status: 'done' },
    { id: 'e', status: 'failed' },
  ]

  const groups = groupTasks(tasks)

  assert.equal(groups.queued.length, 1)
  assert.equal(groups.active.length, 1)
  assert.equal(groups.blocked.length, 1)
  assert.equal(groups.terminal.length, 2)
})

test('geometryIdentity changes when a task moves status lanes', async () => {
  const { geometryIdentity } = await loadPlugin()

  const running = geometryIdentity([{ id: 'same-task', status: 'running' }])
  const done = geometryIdentity([{ id: 'same-task', status: 'done' }])

  assert.notEqual(running, done)
})
