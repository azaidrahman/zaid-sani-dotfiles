return {
	"dmtrKovalenko/fff.nvim",
	lazy = false,
	build = function()
		require("fff.download").download_or_build_binary()
	end,
	opts = {},
	keys = {
		{
			"<leader>ff",
			function()
				require("fff").find_files()
			end,
			desc = "fff: Find files",
		},
		-- fff is for files only. snacks.picker does grep: <leader>ps, <leader>pws.
	},
}
