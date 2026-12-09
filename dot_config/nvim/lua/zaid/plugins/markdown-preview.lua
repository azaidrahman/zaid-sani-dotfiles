return {
    "iamcco/markdown-preview.nvim",
    -- render-markdown.nvim shows markdown in the buffer. This plugin shows it in a browser.
    cmd = { "MarkdownPreviewToggle", "MarkdownPreview", "MarkdownPreviewStop" },
    ft = { "markdown" },
    build = "cd app && yarn install",
    init = function()
        local reader_style = "sepia" -- sepia, paper, or obsidian
        local css_dir = vim.fn.stdpath("config") .. "/assets/markdown-preview"

        vim.g.mkdp_filetypes = { "markdown" }
        vim.g.mkdp_theme = "light"
        vim.g.mkdp_markdown_css = string.format("%s/%s.css", css_dir, reader_style)
        vim.g.mkdp_page_title = "${name} - Markdown"
        vim.g.mkdp_preview_options = {
            disable_filename = 1,
            hide_yaml_meta = 1,
            sync_scroll_type = "middle",
        }

        -- The Rex markdown picker (prefix+t) sets REX_MD_CLIENT to the Rex app
        -- where you pressed the key. The preview server listens on this host
        -- only. open-url.sh forwards its port to the Mac of that app, and opens
        -- the browser there. nvim stops the script, and thus the forward, when
        -- it exits.
        local client = vim.env.REX_MD_CLIENT
        if client and client ~= "" then
            local script = vim.fn.expand("~/.config/rex/scripts/open-url.sh")
            _G.RexMkdpOpen = function(url)
                vim.fn.jobstart({ script, client, url }, {
                    stderr_buffered = true,
                    on_stderr = function(_, lines)
                        local text = vim.trim(table.concat(lines, "\n"))
                        if text ~= "" then
                            vim.notify(text, vim.log.levels.ERROR)
                        end
                    end,
                })
            end
            -- mkdp_browserfunc takes the name of a Vim function.
            vim.cmd([[
                function! RexMkdpOpen(url)
                    call v:lua.RexMkdpOpen(a:url)
                endfunction
            ]])
            vim.g.mkdp_browserfunc = "RexMkdpOpen"
        end
    end,
}
