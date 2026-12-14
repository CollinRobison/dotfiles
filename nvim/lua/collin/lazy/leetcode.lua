return {
  "kawre/leetcode.nvim",
  cmd = "Leet",
  build = ":TSUpdate html",
  dependencies = {
    "nvim-lua/plenary.nvim",
    "MunifTanjim/nui.nvim",
    "nvim-telescope/telescope.nvim",
  },
  opts = {
    -- Keep LeetCode in its own tab so an existing editing session and working
    -- directory survive opening and closing a practice problem.
    plugins = {
      non_standalone = true,
    },
    -- Telescope is already this configuration's picker, so problem, language,
    -- and tab selection behave like the rest of the editor.
    picker = { provider = "telescope" },
    -- Python 3 is a practical default for interview practice. Use <leader>pa
    -- or :Leet lang to select another supported language per question.
    lang = "python3",
    editor = {
      reset_previous_code = true,
      fold_imports = true,
    },
    console = {
      open_on_runcode = true,
      dir = "row",
      size = { width = "90%", height = "75%" },
      result = { size = "60%" },
      testcase = { virt_text = true, size = "40%" },
    },
    description = {
      position = "left",
      width = "40%",
      show_stats = true,
    },
  },
  keys = {
    { "<leader>po", "<cmd>Leet<CR>", desc = "Practice: open LeetCode dashboard" },
    { "<leader>pl", "<cmd>Leet list<CR>", desc = "Practice: browse problem list" },
    { "<leader>pr", "<cmd>Leet random<CR>", desc = "Practice: open random problem" },
    { "<leader>pd", "<cmd>Leet daily<CR>", desc = "Practice: open daily problem" },
    { "<leader>pt", "<cmd>Leet test<CR>", desc = "Practice: run current problem" },
    { "<leader>ps", "<cmd>Leet submit<CR>", desc = "Practice: submit current solution" },
    { "<leader>pc", "<cmd>Leet console<CR>", desc = "Practice: open test console" },
    { "<leader>pi", "<cmd>Leet info<CR>", desc = "Practice: show problem information" },
    { "<leader>pa", "<cmd>Leet lang<CR>", desc = "Practice: choose solution language" },
    { "<leader>pT", "<cmd>Leet tabs<CR>", desc = "Practice: switch open problem tabs" },
    { "<leader>pO", "<cmd>Leet open<CR>", desc = "Practice: open current problem in browser" },
    { "<leader>pR", "<cmd>Leet reset<CR>", desc = "Practice: reset solution to starter code" },
    { "<leader>pS", "<cmd>Leet last_submit<CR>", desc = "Practice: restore last submitted solution" },
    { "<leader>px", "<cmd>Leet exit<CR>", desc = "Practice: exit LeetCode and return to editor" },
  },
}
