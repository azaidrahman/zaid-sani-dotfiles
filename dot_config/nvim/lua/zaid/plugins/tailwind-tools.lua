-- tailwindcss-colorizer-cmp was an nvim-cmp source, and blink.cmp does not use
-- it. Its spec is in lua/zaid/plugins_archive/tailwindcss-colorizer-cmp.lua.
return {
    {
        "NvChad/nvim-colorizer.lua",
        ft = { "html", "css", "javascript", "typescript", "javascriptreact", "typescriptreact", "vue", "svelte" },
        dependencies = { "nvim-treesitter/nvim-treesitter" },
        config = function()
            require("colorizer").setup({
                user_default_options = {
                    rgb_fn = true,
                    RRGGBBAA = true,
                    tailwind = true,
                },
                filetypes = { "html", "css", "javascript", "typescript", "javascriptreact", "typescriptreact", "vue", "svelte" },
            })
        end,
    },
}
