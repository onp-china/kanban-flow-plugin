# Kanban Flow for Hermes

A paired Hermes plugin that renders the current Kanban dependency graph and animates a line **only when one task successfully comments to another task**.

- Exact direction: `source task -> target task`
- Static dependency lines at rest
- One 1.2 second pulse per successful `kanban_comment`
- Forward and reverse communication supported on the same dependency edge
- No comment body, prompt, credential, or endpoint is stored or returned
- No Hermes core patch and no packaged `Hermes.app` modification
- Windows, macOS, and Linux paths handled by one Python installer

## Architecture

```text
post_tool_call hook
  successful kanban_comment only
        |
        | {source_task_id, target_task_id, board, event id, timestamp}
        v
plugin-owned SQLite (WAL)
        |
        +--> /api/plugins/kanban-flow/pulses

clean Hermes kanban_db public read API
        |
        +--> /api/plugins/kanban-flow/graph

Desktop disk plugin (/kanban-flow)
  React Query polling -> SVG dependency graph -> one-shot pulse
```

The source task comes from the Hermes `post_tool_call` hook's `task_id`; the target comes from `kanban_comment` arguments. Failed calls, self-comments, calls with missing endpoint IDs, and non-comment tools do not create pulses.

## Install

Requires Python 3.10+ and a Hermes version that exposes paired plugin REST APIs (`pluginCtx.rest`) and the `post_tool_call` hook.

### macOS / Linux

```bash
python install.py
hermes plugins enable kanban-flow --no-allow-tool-override
```

### Windows

Run from Git Bash, Terminal, or Command Prompt:

```text
python install.py
hermes plugins enable kanban-flow --no-allow-tool-override
```

The installer uses platform-native defaults:

| Platform | Default Hermes home |
|---|---|
| Windows | `%LOCALAPPDATA%/hermes` |
| macOS | `~/.hermes` |
| Linux | `~/.hermes` |

Override the destination when needed:

```bash
python install.py --hermes-home /custom/hermes/home
python install.py --profile work
```

A non-default profile installs under `<hermes-home>/profiles/<profile>`.

After installation:

1. Fully quit and reopen Hermes Desktop so the Python backend is imported.
2. Open **Settings -> Plugins** and enable **Kanban Flow** for the renderer.
3. Open **Kanban Flow** from the sidebar.
4. Leave the board field blank for the active board, or enter a board name and press **Open**.

> Backend enablement and the Desktop plugin toggle are separate gates. Enabling only one side is not enough.

## Update

Pull the new source and rerun:

```bash
python install.py
```

The installer updates code in place and preserves `plugins/kanban-flow/data/activity.sqlite3`.

## Behavior and layout

- Four dense lanes: Queued, Running, Blocked, Terminal.
- Done, failed, cancelled, and archived cards stay visible when returned by Hermes, so their dependency geometry remains inspectable.
- `ResizeObserver` remeasures paths after window/column resize and after status-driven lane changes.
- The graph page is observational; task edits and drag/drop remain in the built-in Kanban page via **Edit in Kanban**.
- Initial pulse reads are capped to the newest 200 rows; stale history advances the cursor but is not replayed as animation.
- HTTP polling is the compatibility path, including remote/OAuth configurations where plugin WebSockets may be disabled.

## Security and data minimization

The plugin-owned pulse table persists only:

```text
source_task_id, target_task_id, board, tool_call_id, created_at
```

`tool_call_id` is retained only for event deduplication and is never returned by the REST endpoint. The hook's `session_id` value is deliberately discarded. Comment bodies are never passed to `record_pulse` and never stored. The renderer receives only task graph metadata and the redacted pulse fields.

## Development

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
node --experimental-vm-modules --test tests/flow-model.test.mjs
```

Verify the installed disk plugin with Hermes' official verifier:

```bash
node /path/to/hermes-desktop-plugin-development/scripts/verify-disk-plugin.cjs \
  /path/to/hermes-home/desktop-plugins/kanban-flow/plugin.js
```

## Repository layout

```text
install.py
src/kanban-flow/
  plugin.yaml
  __init__.py
  store.py
  dashboard/
    manifest.json
    plugin_api.py
  desktop/
    plugin.js
tests/
```

## License

MIT
