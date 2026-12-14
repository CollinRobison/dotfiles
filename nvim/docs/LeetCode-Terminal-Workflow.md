# LeetCode terminal workflow

This configuration uses [`kawre/leetcode.nvim`](https://github.com/kawre/leetcode.nvim) for LeetCode practice inside Neovim.

## What it integrates with

- **Telescope** selects problems, languages, and open problem tabs.
- **NvimTree, buffers, tabs, and sessions** remain usable because LeetCode opens in a dedicated tab instead of replacing the current editor session.
- **Existing LSP configuration** can attach to solution buffers when the chosen language server is available.
- **Tree-sitter HTML** formats rendered problem descriptions.
- **Neovim’s standard data/cache directories** hold LeetCode’s local files; no account cookie or solution cache belongs in the dotfiles repository.

The default solution language is **Python 3**. Change it for the current problem with `Space p a` or `:Leet lang`.

## Everyday practice loop

1. `Space p d` for the daily problem, `Space p r` for a random problem, or `Space p l` to browse.
2. State the likely pattern before coding: for example, *sliding window*, *binary search on answer*, or *DFS with memoization*.
3. Solve in the generated editor buffer. Use `Space p t` to run visible test cases and `Space p c` to edit or inspect them.
4. Check boundary cases yourself before submitting: empty/minimum input, duplicates, one-element input, large values, and off-by-one behavior.
5. Use `Space p s` only when the local result makes sense. If restarting is faster, use `Space p R`; use `Space p S` to inspect the latest accepted submission.
6. After an accepted problem, record the recognition cue, complexity, and your original wrong turn in the Learning workspace for spaced review.

## Keymaps

| Key | Action |
| --- | --- |
| `Space p o` | Open LeetCode dashboard |
| `Space p l` | Browse problem list |
| `Space p r` | Open random problem |
| `Space p d` | Open daily problem |
| `Space p a` | Choose solution language |
| `Space p t` | Run current problem |
| `Space p s` | Submit current solution |
| `Space p c` | Open test console |
| `Space p i` | Show problem information |
| `Space p T` | Switch open problem tabs |
| `Space p O` | Open current problem in browser |
| `Space p R` | Reset to starter code |
| `Space p S` | Restore latest submitted code |
| `Space p x` | Exit LeetCode and return to the editor |

The full command reference—including cookie refresh, cache refresh, description layout, and import folding—is in `nvim/docs/Nvim-Dark-Complete-Atlas.pdf` under **LeetCode**.

## Account safety

LeetCode requires its own locally stored browser-session cookie. Enter it only through `:Leet cookie update` on your machine. Treat it like a password: do not paste it into chat, shell history, source files, or Git commits. Use `:Leet cookie delete` to remove it locally.
