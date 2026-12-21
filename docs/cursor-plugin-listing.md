# Cursor Marketplace / cursor.directory listing

Publish packaging lives at the repo root:

| File | Role |
|------|------|
| `.cursor-plugin/plugin.json` | Grok Build plugin manifest (skills + rules + MCP variables) |
| `mcp.json` | Marketplace MCP entry — uses `${MAU_REPO}` |
| `.mcp.json` | cursor.directory-friendly paste block — replace `/ABS/PATH/TO/...` |
| `rules/mau-android-agent.mdc` | Host rule bundled with the plugin |
| `skills/mano-android-use/SKILL.md` | Install + Host workflow skill |
| `assets/logo.svg` | Marketplace logo |

mau stays **local stdio** (adb + Grounder keys). The plugin does not ship a cloud MCP.

## Commit / push (when ready)

```bash
cd /Users/wangjinxiang/Desktop/Projects/mano-android-use
git add .cursor-plugin/plugin.json mcp.json .mcp.json rules/mau-android-agent.mdc \
  assets/logo.svg skills/mano-android-use/SKILL.md README.md docs/cursor-plugin-listing.md
git commit -m "$(cat <<'EOF'
Add Cursor plugin packaging for Marketplace and cursor.directory.

EOF
)"
git push origin main
```

Do **not** add `skills/agensi/` (Agensi-only ZIP/listing) or `docs/og/bench/cache/` unless you intend to.

## Official Cursor Marketplace (manual review)

1. Open https://cursor.com/marketplace/publish (signed in).
2. Submit repository: `https://github.com/jimmywang2020/mano-android-use`
3. Checklist already covered: MIT LICENSE, README setup, `.cursor-plugin/plugin.json`, relative logo, `MAU_REPO` declared for `${MAU_REPO}` in `mcp.json`.
4. Wait for Cursor review (identity + code). No SLA published.

## cursor.directory (community, faster)

1. Open https://cursor.directory/plugins/new?type=mcp_server (GitHub/Google sign-in).
2. Prefer **Auto**: paste `https://github.com/jimmywang2020/mano-android-use` → Scan repo.
3. Confirm detected components (`.mcp.json` / `mcp.json`, `rules/`, `skills/`).
4. Publish. Automated security scan; safe → live. If scan wants a clearer MCP block, switch to **Manual** and paste `.mcp.json` after replacing `/ABS/PATH/TO/mano-android-use`.

## Local smoke before submit

```bash
mkdir -p ~/.cursor/plugins/local/mano-android-use
# symlink or copy plugin surfaces into that folder, then Reload Window
# Customize → confirm skill / rule / MCP appear
# Set MAU_REPO to this clone; ready() on a live device
```
