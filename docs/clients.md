# Attaching MCP clients

First populate the demo database:

```bash
.venv/bin/shack demo
```

## Claude Code

The repo ships a project-scoped `.mcp.json` — opening Claude Code inside this
directory offers the `shack` server automatically. To register it manually
(e.g. from another directory), use an absolute path:

```bash
claude mcp add shack -- /path/to/shack-mcp/.venv/bin/shack mcp
```

Then ask things like *"who's been heard on 2m in the last hour?"* or *"which
station was furthest from the WX station?"*

## Claude Desktop

Add to `claude_desktop_config.json` (Settings → Developer → Edit Config):

```json
{
  "mcpServers": {
    "shack": {
      "command": "/path/to/shack-mcp/.venv/bin/shack",
      "args": ["mcp"],
      "env": { "SHACK_DB_PATH": "/path/to/shack-mcp/shack.db" }
    }
  }
}
```

Note `SHACK_DB_PATH` must be absolute here — Desktop launches servers with an
arbitrary working directory.

## Troubleshooting

- `shack status` shows the same numbers the server sees. Empty? Re-run `shack demo`.
- The server logs nothing by design — it must keep stdout clean for the MCP
  stdio transport. (Lesson 07 will cover why printing to stdout breaks everything.)
