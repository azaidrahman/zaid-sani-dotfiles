-- Open a markdown file that a pane mentions. This is the Rex copy of tmux
-- prefix+) (~/.tmux/scripts/popups/pane-md-preview.sh).
--
-- The md_preview action opens a float over the focused pane. The float runs
-- scripts/md-preview.sh. The script finds each .md file that the screen or
-- the scrollback of the pane names, for example a plan or a spec that Claude
-- printed. Pick a file in fzf, with a bat render of the file on the right.
-- Enter opens the file in a new tab, in `nvim +MarkdownPreview`. The browser
-- preview opens on the Mac of the Rex app where you pressed the key, also if
-- the session runs on another host.
--
-- To run the action without the key, use `rex do md_preview`.

local TERMINAL = "com.superlogical.terminal"
local SHELL = "com.superlogical.terminal.shell"

-- The float can run on a host that did not load this file. The home
-- directory is not the same on each Mac. Thus a shell finds the script on the
-- host that runs the float. See diff_review.lua. A test sets REX_MD_PREVIEW
-- to the script of its checkout.
local GATE = 'exec "${REX_MD_PREVIEW:-${XDG_CONFIG_HOME:-$HOME/.config}/rex/scripts/md-preview.sh}" "$@"'

-- The float fills this fraction of the window. This is the size of the tmux
-- popup (~/.tmux/scripts/popups/md-popup-size.sh).
local WIDTH, HEIGHT = 0.8, 0.8

local function open(ctx)
  local view = assert(rex.session.view{ session_id = ctx.session_id })
  local block_id = ctx.block_id
  if not block_id then
    for _, window in ipairs(view.windows or {}) do
      if window.window_id == view.active_window_id then
        block_id = window.focused_block_id
      end
    end
  end
  if not block_id then error("md_preview: no pane has focus", 0) end

  local process = rex.block.call(TERMINAL, "process", { block_id = block_id }) or {}
  local cwd = (process.foreground or {}).cwd
  if not cwd then error("md_preview: no directory for the pane", 0) end

  return rex.session.new_layer{
    session_id = ctx.session_id,
    window_id = view.active_window_id,
    bounds = { (1 - WIDTH) / 2, (1 - HEIGHT) / 2, WIDTH, HEIGHT },
    focus = true,
    layout = rex.layout.block{
      flavor = SHELL,
      label = "Markdown",
      options = {
        -- The login shell gives the PATH that finds rex, fzf, bat and nvim.
        -- The client is the Rex app where you pressed the key. The browser
        -- preview opens on its Mac (scripts/open-url.sh).
        command = { "sh", "-c", GATE, "md-preview.sh", cwd, ctx.session_id or "", block_id, ctx.client_id or "" },
        cwd = cwd,
      },
    },
  }
end

rex.action{
  name = "md_preview",
  title = "Open Markdown from Pane…",
  description = "Pick a .md file that the focused pane mentions, then open it in nvim with MarkdownPreview.",
  keywords = "markdown md preview open file plan spec readme nvim",
  run = function(ctx) return open(ctx) end,
}
