-- Retired. The app refuses client.tab.move_to_next_session when the config
-- asks for it ("isn't available here right now"), and the server cannot move
-- a block to another session. Thus each press only made an empty session.
-- Use Move Tab to Next Session in the menu of the app.

-- Move the current tab into a new session. This is the Rex copy of tmux
-- prefix+!, which breaks a pane out into a new window.
--
-- The server cannot move a tab to another session. The app can: it moves a
-- tab to the next session in the session list (client.tab.move_to_next_session).
-- Thus the tab_to_new_session action does these steps:
--
--   1. Make an empty session with the name of the tab.
--   2. Put the new session just after the current session.
--   3. Tell the app to move the tab to the next session.
--
-- To run the action without the key, use `rex do tab_to_new_session`.

local function fail(msg)
  error("tab_to_new_session: " .. tostring(msg), 0)
end

local function move(ctx)
  local sid = ctx.session_id
  if not sid then fail("no session") end

  local view = assert(rex.session.view{ session_id = sid })
  local label
  for _, window in ipairs(view.windows or {}) do
    if window.window_id == view.active_window_id then
      label = window.window_label or window.label
    end
  end

  -- The session that comes after the current session. The new session goes
  -- just before it. If there is none, the new session goes to the end.
  local list, err = rex.call("session.list")
  if not list then fail(err) end
  local sessions = list.sessions or {}
  local before
  for i, s in ipairs(sessions) do
    if s.session_id == sid then before = (sessions[i + 1] or {}).session_id end
  end

  -- If another session has the name of the tab, let the server pick a name.
  local created = rex.call("session.create", { label = label })
  if not created then created, err = rex.call("session.create", {}) end
  if not created then fail(err) end
  local new = created.session_id

  -- session.move works only on a session that the connection attached to.
  local ok
  ok, err = rex.call("session.attach", { session_id = new })
  if not ok then fail(err) end
  ok, err = rex.call("session.move", { session_id = new, before_session_id = before })
  if not ok then fail(err) end

  rex.client.queue("client.tab.move_to_next_session")
end

rex.action{
  name = "tab_to_new_session",
  title = "Move Tab to New Session",
  description = "Move the current tab into a new session, with the name of the tab.",
  keywords = "tab window move new session break detach",
  run = function(ctx) return move(ctx) end,
}
