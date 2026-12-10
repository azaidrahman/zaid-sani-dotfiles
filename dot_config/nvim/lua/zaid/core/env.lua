-- Runtime environment detection. Single source of truth for tmux-aware gating:
-- features tmux already owns (terminals, lazygit popup, workspace switching)
-- only activate when nvim runs standalone.
local M = {}

M.in_tmux = vim.env.TMUX ~= nil and vim.env.TMUX ~= ""

-- Rex sets REX_BLOCK in each pane. Old versions of Rex set REX_SESSION. The
-- rex CLI accepts a block ID or a session ID for -s. Inside tmux in a Rex
-- pane, in_tmux and in_rex are both true.
local function nonempty(value)
	return value ~= nil and value ~= "" and value or nil
end
M.rex_target = nonempty(vim.env.REX_BLOCK) or nonempty(vim.env.REX_SESSION)
M.in_rex = M.rex_target ~= nil

-- Run fn only when nvim is standalone (outside tmux).
function M.when_standalone(fn)
	if not M.in_tmux then
		fn()
	end
end

-- Return the given lazy.nvim key specs when standalone, {} inside tmux.
-- Always returns a caller-owned table (fresh {} per call in tmux), so callers
-- may mutate the result, e.g. via vim.list_extend.
function M.standalone_keys(keys)
	return M.in_tmux and {} or keys
end

return M
