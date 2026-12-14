#!/usr/bin/env python3
"""Build a source-driven, searchable Neovim field guide.

Run from the dotfiles root:
    python3 nvim/scripts/keymap-atlas/regenerate-keymap-atlas.py

The document is regenerated from the current Lua configuration. Built-in Vim
reference material is intentionally stable; every configured mapping is parsed
from source each run, so changed/new keys replace their prior entries instead of
being appended to a frozen PDF.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from atlas_guide_content import BUILTIN_COMMANDS, BUILTIN_FUNCTIONS, CORE_SECTIONS, INDEX_PROMPTS

NVIM = Path(__file__).resolve().parents[2]
LUA = NVIM / "lua"
DESKTOP = Path.home() / "Desktop"
HTML_OUT = DESKTOP / "Nvim-Dark-Complete-Atlas.html"
PDF_OUT = DESKTOP / "Nvim-Dark-Complete-Atlas.pdf"
REPO_PDF = NVIM / "docs" / "Nvim-Dark-Complete-Atlas.pdf"
CATEGORY_FILE = Path(__file__).with_name("atlas-categories.json")
sys.path.insert(0, str(NVIM / "scripts" / "keymap-browser"))
from catalog import mode_codes, runtime_snapshot, source_payload

MODE_NAMES = {"n": "Normal", "x": "Visual", "o": "Operator-pending", "i": "Insert", "s": "Select", "c": "Command", "l": "Language", "t": "Terminal"}
AI_CATEGORY = "AI assisted"
AI_PLUGIN_SOURCES = {Path("lua/collin/lazy/codecompanion.lua")}
CATEGORY = {
    "dap": "Debugging", "neotest": "Testing", "lsp": "LSP, Completion & Diagnostics",
    "markdown": "Markdown", "mermaid_preview": "Markdown", "gitsigns": "Git", "telescope": "Find & Navigate",
    "nvimtree": "NvimTree", "lazygit": "Git", "todo-comments": "Find & Navigate",
    "bufferlines": "Buffers & Windows", "auto-session": "Workspaces & Sessions",
    "indent-blankline": "UI & Editing", "autopairs": "UI & Editing", "remap": "Personal Controls",
    "which-key": "Personal Controls", "alpha": "Dashboard", "leetcode": "LeetCode",
}

# This is reference material, not a snapshot of a mutable plugin mapping.
ESSENTIALS = {
    "Move precisely, then act": [
        ("Normal", "h j k l", "Move left / down / up / right."),
        ("Normal", "w b e", "Next word start / previous word start / word end."),
        ("Normal", "0 ^ $", "Line start / first nonblank / line end."),
        ("Normal", "gg G", "First / last line of the file."),
        ("Normal", "f{char} ; ,", "Find on a line; repeat forward / backward."),
        ("Normal", "/text n N", "Search; next / previous result."),
        ("Normal", "Ctrl-o Ctrl-i", "Older / newer jump location; after gd, Ctrl-o returns to the previous location."),
        ("Normal", "Ctrl-] Ctrl-t", "With a tags file, jump to the tag under the cursor / return from the tag jump."),
    ],
    "Edit with operators & text objects": [
        ("Normal", "d c y", "Delete / change / yank; pair with a motion or object."),
        ("Normal", "ciw daw yi\"", "Change inner word / delete a word / yank inside quotes."),
        ("Normal", "i( a( ip ap", "Inner / around parentheses; inner / around paragraph."),
        ("Normal", "dd cc yy", "Delete / change / yank a whole line."),
        ("Normal", "p P", "Paste after / before the cursor or line."),
        ("Normal", "u Ctrl-r .", "Undo / redo / repeat the last change."),
    ],
    "Files, windows & working memory": [
        ("Command", ":e {file} :w :q", "Open file / save / quit."),
        ("Normal", ":b {buffer}", "Switch buffer by name or number."),
        ("Normal", "Ctrl-w h j k l", "Move between split windows."),
        ("Normal", "za zc zo", "Toggle / close / open a fold."),
        ("Normal", "m{a} '{a}", "Set a mark / jump to its line."),
        ("Normal", "q{a} q @a @@", "Record macro / stop / run / repeat macro."),
    ],
    "Select, complete & inspect": [
        ("Visual", "v V Ctrl-v", "Character / line / block selection."),
        ("Normal", "]s [s z=", "Next misspelling / previous / suggestions."),
        ("Insert", "Ctrl-n Ctrl-p", "Built-in next / previous completion candidate."),
        ("Insert", "Ctrl-y Ctrl-e", "Accept / cancel built-in completion."),
        ("Normal", ":help {topic}", "Open built-in help; use Ctrl-] to follow tags."),
    ],
}

@dataclass(frozen=True)
class Mapping:
    mode: str
    key: str
    description: str
    category: str
    source: str
    context: str = "Global"


@dataclass(frozen=True)
class Command:
    name: str
    description: str
    source: str
    category: str = ""


def balanced(text: str, start: int, opener: str = "{", closer: str = "}") -> tuple[str, int] | None:
    """Return one balanced Lua-ish block, respecting quoted strings."""
    depth = 0; quote = None; escaped = False
    for i in range(start, len(text)):
        char = text[i]
        if quote:
            if escaped: escaped = False
            elif char == "\\": escaped = True
            elif char == quote: quote = None
            continue
        if char in "\"'": quote = char; continue
        if char == opener: depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0: return text[start:i + 1], i + 1
    return None


def split_top_level(block: str) -> list[str]:
    """Split a Lua table body into entries at top-level commas."""
    items, start, depth, quote, escaped = [], 0, 0, None, False
    for i, char in enumerate(block):
        if quote:
            if escaped: escaped = False
            elif char == "\\": escaped = True
            elif char == quote: quote = None
            continue
        if char in "\"'": quote = char
        elif char in "{(": depth += 1
        elif char in "})": depth -= 1
        elif char == "," and depth == 0:
            items.append(block[start:i]); start = i + 1
    items.append(block[start:])
    return items


LUA_STRING = r'''(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')'''


def quoted_values(value: str) -> list[str]:
    return [literal[1:-1] for literal in re.findall(LUA_STRING, value)]


def literal_desc(value: str) -> str:
    match = re.search(rf'\bdesc\s*=\s*({LUA_STRING})', value)
    return match[1][1:-1] if match else ""


def display_key(key: str) -> str:
    key = key.replace("<leader>", "Space ").replace("<localleader>", "LocalSpace ")
    key = key.replace("<C-Space>", "Ctrl-Space").replace("<CR>", "Enter")
    key = key.replace("<Esc>", "Esc").replace("<Tab>", "Tab").replace("<S-Tab>", "Shift-Tab")
    key = re.sub(r"<C-([^>]+)>", r"Ctrl-\1", key)
    key = re.sub(r"<S-([^>]+)>", r"Shift-\1", key)
    return key


def best_effort_description(rhs: str) -> str:
    command = re.search(r'<cmd>\s*([^<]+)<CR>', rhs)
    if command:
        return "Run " + command.group(1).strip()
    target = re.search(r'(?:require\(["\']([^"\']+)["\']\)|([\w.]+))', rhs)
    if target:
        return "Use " + next(value for value in target.groups() if value)
    return "Custom callback (add a Lua desc to refine this explanation)"


def modes(value: str) -> list[str]:
    found = quoted_values(value)
    return [MODE_NAMES.get(mode, mode) for mode in mode_codes(found)] or ["Normal"]


def file_context(path: Path) -> str:
    stem = path.stem
    if stem == "markdown": return "Markdown buffer"
    if stem == "lsp": return "LSP buffer (when attached)"
    if stem == "nvimtree": return "NvimTree"
    if stem == "alpha": return "Dashboard buffer"
    return "Global"


def category(path: Path) -> str:
    """Group a configuration-relative Lua path; do not infer AI from keys or descriptions."""
    if path.is_relative_to("lua/collin/ai") or path in AI_PLUGIN_SOURCES:
        return AI_CATEGORY
    return CATEGORY.get(path.stem, "Other configured mappings")


def source_mapping(path: Path, mode: str, key: str, action: str, context: str) -> Mapping:
    group = category(path)
    source = path.as_posix() if group == AI_CATEGORY else path.name
    return Mapping(mode, key, action, group, source, context)


def extract_table_entries(text: str, marker: str, path: Path) -> list[Mapping]:
    """Extract Lazy/which-key entries containing key plus desc from a table."""
    out: list[Mapping] = []
    cursor = 0
    while True:
        hit = text.find(marker, cursor)
        if hit < 0: break
        start = text.find("{", hit)
        found = balanced(text, start) if start >= 0 else None
        cursor = (found[1] if found else hit + len(marker))
        if not found: continue
        table = found[0][1:-1]
        for entry in split_top_level(table):
            entry = entry.strip()
            if not entry.startswith("{"): continue
            values = quoted_values(entry)
            if not values: continue
            action = literal_desc(entry) or best_effort_description(values[1] if len(values) > 1 else "")
            mode_match = re.search(rf'mode\s*=\s*({{[^}}]+}}|{LUA_STRING})', entry)
            context = file_context(path) if "buffer" in entry else "Global"
            for mode in modes(mode_match.group(1) if mode_match else '"n"'):
                out.append(source_mapping(path, mode, display_key(values[0]), action, context))
    return out


def extract_keymap_calls(text: str, path: Path) -> list[Mapping]:
    """Extract vim.keymap.set calls, including callback mappings with desc."""
    out: list[Mapping] = []; marker = "vim.keymap.set("; cursor = 0
    while True:
        hit = text.find(marker, cursor)
        if hit < 0: break
        start = hit + len(marker) - 1
        found = balanced(text, start, "(", ")")
        cursor = found[1] if found else hit + len(marker)
        if not found: continue
        call = found[0][1:-1]
        args = split_top_level(call)
        if len(args) < 3: continue
        key_values = quoted_values(args[1])
        if not key_values: continue
        opts = args[-1] if len(args) >= 4 else ""
        action = literal_desc(opts) or best_effort_description(args[2])
        context = file_context(path) if re.search(r'\bbuffer\s*=', opts) else "Global"
        for mode in modes(args[0]):
            out.append(source_mapping(path, mode, display_key(key_values[0]), action, context))
    return out


def extract_wrapper_maps(text: str, path: Path) -> list[Mapping]:
    """Extract local map(lhs, rhs, desc) calls used by DAP and Neotest."""
    out: list[Mapping] = []
    for hit in re.finditer(r'(?<!function\s)\bmap\(', text):
        found = balanced(text, hit.end() - 1, "(", ")")
        if not found: continue
        call = found[0][1:-1]
        args = split_top_level(call)
        if len(args) < 3: continue
        key_values = quoted_values(args[0]); desc_values = quoted_values(args[-1])
        if key_values and desc_values:
            out.append(source_mapping(path, "Normal", display_key(key_values[0]), desc_values[-1], "Global"))
    return out


def extract_special_mappings(text: str, path: Path) -> list[Mapping]:
    """Cover configured mappings expressed as data rather than a desc-bearing API call."""
    out: list[Mapping] = []
    if path.stem == "alpha":
        marker = "launcher_keys ="
        hit = text.find(marker)
        start = text.find("{", hit) if hit >= 0 else -1
        found = balanced(text, start) if start >= 0 else None
        if found:
            dashboard_actions = {
                "ene": "Start a new empty file", "Telescope find_files": "Find files", "Telescope keymaps": "Find keymaps",
                "Telescope project": "Switch projects", "Telescope oldfiles": "Open recent files", "Telescope live_grep": "Search project text",
                "LazyGit": "Open LazyGit", "NvimTreeToggle": "Toggle file explorer", "Lazy": "Open plugin manager",
                "qa": "Quit Neovim", "AutoSession search": "Find and restore a session",
            }
            for key, command in re.findall(r'(\w+)\s*=\s*"([^"]+)"', found[0]):
                action = command.removeprefix("<cmd>").removesuffix("<CR>")
                action = dashboard_actions.get(action, next((label for prefix, label in (("Telescope project", "Switch projects"), ("Telescope oldfiles", "Open recent files"), ("Telescope find_files", "Find files"), ("Telescope live_grep", "Search project text")) if action.startswith(prefix)), f"Run {action}"))
                out.append(Mapping("Normal", display_key(key), action, "Dashboard", path.name, "Dashboard buffer"))
    if path.stem == "markdown":
        enter = re.search(r'MkdnEnter\s*=\s*{\s*({[^}]+})\s*,\s*"(<CR>)"\s*}', text)
        if enter:
            for mode in modes(enter.group(1)):
                out.append(Mapping(mode, display_key(enter.group(2)), "Mkdnflow smart Enter", "Markdown", path.name, "Markdown buffer"))
    return out


def legacy_source_mappings() -> list[Mapping]:
    entries: list[Mapping] = []
    for file in sorted(LUA.rglob("*.lua")):
        text = file.read_text(errors="replace")
        path = file.relative_to(NVIM)
        entries.extend(extract_table_entries(text, "keys =", path))
        entries.extend(extract_table_entries(text, "which_key.add(", path))
        entries.extend(extract_keymap_calls(text, path))
        entries.extend(extract_wrapper_maps(text, path))
        entries.extend(extract_special_mappings(text, path))
    return entries


def load_source_payload() -> dict | None:
    try:
        return source_payload(NVIM)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return None


def extract_mappings(payload: dict | None) -> list[Mapping]:
    legacy = legacy_source_mappings()
    if payload is None:
        entries = legacy
    else:
        # Retain curated descriptions when the declaration agrees with the legacy extractor.
        labels = {(item.source, item.mode, item.key, item.context): item.description for item in legacy}
        entries = []
        for item in payload["rows"]:
            path = Path(item["file"]).relative_to(NVIM)
            key = display_key(item["key"])
            for mode in mode_codes(item["modes"]):
                name = MODE_NAMES.get(mode, mode)
                entry = source_mapping(path, name, key, item.get("desc") or "", item["context"])
                if not entry.description:
                    description = labels.get((entry.source, name, key, entry.context)) or best_effort_description(item["rhs"])
                    entry = replace(entry, description=description)
                entries.append(entry)
    # Prefer exact context/source entries, but avoid duplicate key-description rows.
    seen: set[tuple[str, str, str, str]] = set(); output=[]
    for entry in entries:
        key = (entry.mode, entry.key, entry.description, entry.context)
        if key not in seen:
            seen.add(key); output.append(entry)
    return sorted(output, key=lambda item: (item.category, item.context, item.key.lower(), item.key))


def mapping_identity(item: Mapping) -> str:
    return "|".join((item.source, item.mode, item.key, item.context))


def apply_saved_categories(entries: list[Mapping], interactive: bool) -> list[Mapping]:
    data = json.loads(CATEGORY_FILE.read_text()) if CATEGORY_FILE.exists() else {"mapping_categories": {}}
    saved: dict[str, str] = data.setdefault("mapping_categories", {})
    available = sorted({*CATEGORY.values(), AI_CATEGORY})
    changed = False; output: list[Mapping] = []
    for item in entries:
        identity = mapping_identity(item)
        target = saved.get(identity, item.category)
        if target == "Other configured mappings":
            if interactive and sys.stdin.isatty():
                print(f"\nNew atlas mapping: {item.key} — {item.description} ({item.source})")
                print("Categories: " + ", ".join(available))
                answer = input("Category (or type a new name): ").strip()
                if answer:
                    target = answer; saved[identity] = target; changed = True
            else:
                target = "New / uncategorized configuration"
        output.append(Mapping(item.mode, item.key, item.description, target, item.source, item.context))
    if changed:
        CATEGORY_FILE.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        print(f"Saved category choices: {CATEGORY_FILE}")
    return output


def extract_tools() -> list[tuple[str, str]]:
    """Inventory plugins plus configured language/debug/format/lint tools."""
    tools: set[tuple[str, str]] = set()
    for path in sorted(LUA.rglob("*.lua")):
        text = path.read_text(errors="replace")
        for plugin in re.findall(r'["\']([\w.-]+/[\w.-]+)["\']', text):
            tools.add((f"Plugin: {plugin}", path.name))
        for server in re.findall(r'vim\.lsp\.config\(\s*["\']([^"\']+)["\']', text):
            tools.add((f"LSP server: {server}", path.name))
        for executable in re.findall(r'(?:command|executable)\s*=\s*["\']([^"\']+)["\']', text):
            tools.add((f"Executable: {executable}", path.name))
        for executable in re.findall(r'executable\(\s*["\']([^"\']+)["\']', text):
            tools.add((f"Executable: {executable}", path.name))
        for adapter in re.findall(r'dap\.adapters\.([\w_-]+)', text):
            tools.add((f"DAP adapter: {adapter}", path.name))
        if path.stem == "markdown":
            for formatter in re.findall(r'formatters_by_ft\s*=\s*{([\s\S]*?)}\s*,', text):
                for name in quoted_values(formatter): tools.add((f"Formatter: {name}", path.name))
            for linter in re.findall(r'linters_by_ft\.\w+\s*=\s*{([^}]+)}', text):
                for name in quoted_values(linter): tools.add((f"Linter: {name}", path.name))
    return sorted(tools, key=lambda item: item[0].lower())


def describe_command(command: str) -> str:
    """Explain source-declared command entry points in reader-facing language."""
    lower = command.lower()
    exact = {
        "bdelete": "Close the current buffer without quitting Neovim.", "BufferLineCycleNext": "Select the next buffer in the buffer line.", "BufferLineCyclePrev": "Select the previous buffer in the buffer line.",
        "BufferLinePick": "Show letter labels so you can jump directly to an open buffer.", "ene": "Open a new empty buffer.", "IBLToggle": "Show or hide indentation guides.",
        "IBLToggleScope": "Show or hide the current indentation scope highlight.", "qa": "Quit all Neovim windows.", "TodoQuickFix": "Collect TODO-style comments in the quickfix list.",
        "TodoLocList": "Collect TODO-style comments in the current window’s location list.", "MkdnFollowLink": "Open the Markdown link under the cursor.", "MkdnNextLink": "Jump to the next Markdown link.",
        "MkdnPrevLink": "Jump to the previous Markdown link.", "MkdnTableFormat": "Align and format the Markdown table at the cursor.", "MkdnToggleToDo": "Toggle the Markdown task checkbox at the cursor.",
        "MkdnFoldSection": "Fold the Markdown section at the cursor.", "MkdnUnfoldSection": "Unfold the Markdown section at the cursor.",
        "Mason": "Open Mason's package manager.", "MasonInstall": "Install one or more Mason packages.",
        "NvimTreeOpen": "Open the file explorer.", "NvimTreeToggle": "Open or close the file explorer.",
        "TodoTelescope": "Search TODO-style comments in Telescope.", "normal": "Execute Normal-mode keys on the current line or range.",
        "Keymaps": "Browse and edit Neovim shortcuts in a local browser tab.",
        "KeymapAtlas": "Regenerate and open this PDF field guide.",
        "colorscheme": "Select the active colorscheme.", "tcd": "Change the current tab's working directory.",
    }
    if command in exact:
        return exact[command]
    known = {
        "masoninstalldebugadapters": "Install the debugger adapters configured for this Neovim setup.",
        "telescope": "Open a searchable picker; the following argument selects files, text, help, Git, or another source.",
        "nvimtreetoggle": "Open or close the file explorer.",
        "lazygit": "Open the terminal Git interface for the repository.",
        "autosession": "Save, search, or restore an editor workspace session.",
        "markview": "Toggle rendered Markdown, hybrid view, or a preview split.",
        "mkdn": "Use Mkdnflow to navigate Markdown links and edit tasks, tables, or headings.",
        "test": "Run the configured test target (nearest test, file, or suite).",
        "dap": "Control a debug session, breakpoints, stepping, and inspection.",
        "conform": "Inspect or invoke configured formatting behavior.",
        "lazy": "Open the plugin manager.",
    }
    for needle, description in known.items():
        if needle in lower:
            return description
    return "User-facing command declared by this configuration; run it after typing a colon in Normal mode."


def declared_command(name: str, desc: str, path: Path) -> Command:
    group = category(path)
    source = path.as_posix() if group == AI_CATEGORY else path.name
    return Command(name, desc or describe_command(name), source, group)


def extract_commands(payload: dict | None) -> list[Command]:
    """Collect literal declarations and supplement them with referenced commands."""
    commands: dict[str, Command] = {}
    if payload is not None:
        for item in payload["commands"]:
            path = Path(item["file"]).relative_to(NVIM)
            commands[item["name"]] = declared_command(item["name"], item.get("desc") or "", path)
    files = sorted(LUA.rglob("*.lua"))
    if (NVIM / "init.lua").is_file():
        files.insert(0, NVIM / "init.lua")
    for file in files:
        path = file.relative_to(NVIM)
        text = file.read_text(errors="replace")
        if payload is None:
            pattern = rf'(?m)^[ \t]*vim\.api\.nvim_create_user_command\s*\(\s*({LUA_STRING})'
            for match in re.finditer(pattern, text):
                name = match[1][1:-1]
                call = balanced(text, text.index("(", match.start()), "(", ")")
                args = split_top_level(call[0][1:-1]) if call else []
                desc = literal_desc(args[-1]) if len(args) >= 3 else ""
                commands[name] = declared_command(name, desc, path)
        # References alone do not prove an AI integration owns a command.
        for pattern in (r'<cmd>([A-Za-z][A-Za-z0-9_]*)', r'vim\.cmd\.([A-Za-z][A-Za-z0-9_]*)\s*\(',
                        r'vim\.cmd\(\s*["\']([A-Za-z][A-Za-z0-9_]*)'):
            for name in re.findall(pattern, text):
                commands.setdefault(name, Command(name, describe_command(name), path.name))
    return sorted(commands.values(), key=lambda item: item.name.lower())


def describe_function(function: str) -> str:
    """Describe a Lua/API call found in the configuration without guessing arguments."""
    exact = {
        "vim.cmd": "Run an Ex command from Lua.",
        "vim.keymap.set": "Create a keymap with a description and optional buffer or mode.",
        "vim.notify": "Show a Neovim notification.",
        "vim.schedule": "Defer a callback until it is safe to update the UI.",
        "vim.api.nvim_create_autocmd": "Run a callback when a Neovim event occurs.",
        "vim.api.nvim_create_augroup": "Create or reset a named autocommand group.",
        "vim.api.nvim_create_user_command": "Define a custom Ex command.",
        "vim.diagnostic.open_float": "Show the diagnostic message at the cursor.",
        "vim.diagnostic.jump": "Jump to a previous or next diagnostic.",
        "vim.lsp.buf.format": "Format the current buffer through an LSP or formatter.",
        "vim.lsp.buf.code_action": "Request available LSP fixes and refactors.",
        "vim.lsp.completion.get": "Request completion items at the cursor.",
        "vim.lsp.inlay_hint.enable": "Enable or disable inline type and parameter hints.",
        'require("lint").try_lint': "Run configured linters and publish their findings as diagnostics.",
        'require("conform").format': "Run the configured formatter.",
    }
    if function in exact:
        return exact[function]
    lowered = function.lower()
    if lowered.startswith("vim.lsp.buf."):
        return "Request a language-aware navigation, edit, or information action."
    if lowered.startswith("vim.diagnostic."):
        return "Read or navigate editor diagnostics."
    if lowered.startswith("vim.fn."):
        return "Call a built-in Vimscript function from Lua."
    if lowered.startswith("vim.api."):
        return "Call a Neovim API function from Lua."
    if lowered.startswith("vim.fs."):
        return "Inspect project files or roots from Lua."
    if lowered.startswith('require("'):
        return "Call a configured plugin API from Lua."
    return "Lua/API function used by this configuration. See the source for its arguments."


def extract_functions() -> list[tuple[str, str, str]]:
    """Inventory callable Neovim and plugin APIs that the Lua configuration uses."""
    functions: dict[str, tuple[str, str]] = {}
    patterns = (
        r'(?<![\w.])(vim(?:\.(?:api|cmd|diagnostic|fn|fs|json|keymap|lsp|notify|schedule|system|tbl|uv))?(?:\.[A-Za-z_][A-Za-z0-9_]*)*)\s*\(',
        r'(require\(["\'][^"\']+["\']\)(?:\.[A-Za-z_][A-Za-z0-9_]*)+)\s*\(',
    )
    for path in sorted(LUA.rglob("*.lua")):
        text = path.read_text(errors="replace")
        for pattern in patterns:
            for name in re.findall(pattern, text):
                functions.setdefault(name, (describe_function(name), path.name))
    return [(name, description, source) for name, (description, source) in sorted(functions.items(), key=lambda item: item[0].lower())]


def command_rows(items: list[Command]) -> str:
    return "".join(f"<tr><td><code>:{html.escape(item.name)}</code></td><td>{html.escape(item.description)}</td><td><code>{html.escape(item.source)}</code></td></tr>" for item in items)


def runtime_description(desc: str, rhs: str) -> str:
    """Turn runtime map metadata into a reader-facing action where possible."""
    if desc.startswith(":help "):
        return "Vim built-in; see " + desc
    commands = {
        ":bprevious": "Switch to previous buffer", ":bnext": "Switch to next buffer", ":bfirst": "Switch to first buffer", ":blast": "Switch to last buffer",
        ":tabprevious": "Switch to previous tab", ":tabnext": "Switch to next tab", ":tabfirst": "Switch to first tab", ":tablast": "Switch to last tab",
        ":rewind": "Jump to the first item in the argument list", ":previous": "Jump to the previous argument-list item", ":next": "Jump to the next argument-list item",
        ":bdelete": "Delete the current buffer", ":edit": "Open a file for editing", ":quit": "Quit the current window",
    }
    return commands.get(desc, desc or best_effort_description(rhs))


def runtime_audit() -> tuple[list[Mapping], str]:
    """Collect active user-facing runtime maps for the appendix and cross-check source."""
    payload, warning = runtime_snapshot(NVIM)
    if warning:
        return [], warning
    entries = []
    seen = set()
    counts: dict[str, int] = defaultdict(int)
    for item in payload["rows"]:
        if not item.get("desc") or "<Plug>" in item["key"]:
            continue
        scope = item["scope"]
        context = {"": "Global", "markdown": "Markdown buffer", "NvimTree": "NvimTree"}.get(scope, item["context"])
        key = "Space " + display_key(item["key"][1:]) if item["key"].startswith(" ") else display_key(item["key"])
        mode = MODE_NAMES.get(item["mode"], item["mode"])
        description = runtime_description(item["desc"], item.get("rhs") or "")
        identity = (mode, key, description, context)
        if identity not in seen:
            seen.add(identity)
            counts[context] += 1
            entries.append(Mapping(mode, key, description, "Runtime-discovered keymaps", f"runtime:{scope or 'global'}", context))
    contexts = ", ".join(f"{label} {count}" for label, count in counts.items())
    return entries, f"Runtime cross-check: {contexts}; LSP clients attached {payload.get('lsp_clients', 0)}"


def keycaps(value: str) -> str:
    return " ".join(f"<kbd>{html.escape(part)}</kbd>" for part in value.split(" / "))


def mapping_rows(items: list[Mapping]) -> str:
    return "".join(f"<tr><td>{html.escape(item.mode)}</td><td>{keycaps(item.key)}</td><td>{html.escape(item.description)}</td><td>{html.escape(item.context)}</td></tr>" for item in items)


def describe_tool(tool: str) -> str:
    """Plain-English capability for the configured integration inventory."""
    lowered = tool.lower()
    known = {
        "telescope": "Search files, text, buffers, help, keymaps, and Git information.",
        "nvim-tree": "Browse files and reveal the current file in a tree.",
        "gitsigns": "Navigate, preview, stage, reset, and blame changed Git hunks.",
        "neotest": "Run tests, inspect output, and debug a test through DAP.",
        "nvim-dap": "Pause a program, step through execution, and inspect debugger state.",
        "markview": "Render Markdown while you edit it.",
        "mkdnflow": "Follow links, manage tasks, tables, headings, and Markdown navigation.",
        "lazygit": "Open a terminal Git interface for status, commits, branches, and logs.",
        "auto-session": "Save and restore working layouts and open buffers.",
        "image.nvim": "Display supported images inline in Neovim when the terminal graphics backend is available.",
        "bufferline": "Show open buffers as a navigable tab-like strip.",
        "nvim-autopairs": "Automatically insert and manage matching quotes, brackets, and parentheses while typing.",
        "lualine": "Show file, Git, diagnostic, mode, and status information in the statusline.",
        "indent-blankline": "Draw indentation guides and optionally highlight the current scope.",
        "nvim-web-devicons": "Provide file-type icons to the file explorer, bufferline, Telescope, and status UI.",
        "mini.icons": "Provide compact file-type icons to Neovim UI integrations.",
        "treesitter": "Use syntax-aware parsing for highlighting, text objects, indentation, and code structure.",
        "todo-comments": "Recognize TODO-style annotations and make them searchable through lists and Telescope.",
        "alpha-nvim": "Show a start dashboard with shortcuts for files, projects, sessions, Git, and plugins.",
        "which-key": "Display available keybinding continuations after a key prefix.",
        "mason": "Install and manage external language servers, formatters, linters, and debug adapters.",
        "nvim-lint": "Run configured linters and publish their findings as diagnostics; this setup does not apply markdownlint fixes automatically.",
        "copilot": "Show AI-generated code suggestions while editing.",
        "codecompanion": "Use AI chat and editing assistance from Neovim.",
    }
    for needle, description in known.items():
        if needle in lowered: return description
    if tool.startswith("LSP server:"): return "Adds language-aware diagnostics, navigation, completion, formatting, and refactors when attached."
    if tool.startswith("DAP adapter:"): return "Connects Neovim’s debugging controls to this language/runtime."
    if tool.startswith("Formatter:"): return "Rewrites source into the project’s configured formatting style."
    if tool.startswith("Linter:"): return "Checks source for style, correctness, or writing issues."
    if tool.startswith("Executable:"): return "External command used by a configured editor integration."
    return "Configured integration; use its matching mapping or command in this guide."


def tool_rows(items: list[tuple[str, str]]) -> str:
    return "".join(f"<tr><td><code>{html.escape(tool)}</code></td><td>{html.escape(describe_tool(tool))}</td><td><code>{html.escape(source)}</code></td></tr>" for tool, source in items)


def reference_rows(items: list[tuple[str, str, str]]) -> str:
    return "".join(f"<tr><td class='reference-area'>{html.escape(category)}</td><td><code>{html.escape(entry)}</code></td><td>{html.escape(description)}</td></tr>" for category, entry, description in items)


def function_rows(items: list[tuple[str, str, str]]) -> str:
    return "".join(f"<tr><td><code>{html.escape(function)}</code></td><td>{html.escape(description)}</td><td><code>{html.escape(source)}</code></td></tr>" for function, description, source in items)


def essential_entries(items: dict[str, list[tuple[str, str, str]]]) -> list[tuple[str, str, str]]:
    rows = []
    for section, entries in items.items():
        rows.extend((section, key, desc) for mode, key, desc in entries)
    return rows


def quick_card(number: str, title: str, detail: str) -> str:
    return f"<div class='quick'><span>{number}</span><div><b>{html.escape(title)}</b><p>{html.escape(detail)}</p></div></div>"


def page_header(title: str, eyebrow: str, count: int) -> str:
    title_class = " compact" if len(title) > 30 else ""
    return f"<header><div><p class='eyebrow'>{html.escape(eyebrow)}</p><h1 class='{title_class.strip()}'>{html.escape(title)}</h1></div><div class='meta'>Collin’s setup • Leader = Space<br><b>Last regenerated: {date.today().isoformat()}</b><br>{count} configured mappings</div></header><div class='rule'></div>"


def teaching_page(title: str, subtitle: str, columns: list[tuple[str, list[tuple[str, str]]]], note: str, highlights: list[Mapping], count: int) -> str:
    cards = "".join(f"<div class='teach-card'><h2>{html.escape(heading)}</h2><table><tbody>" + "".join(f"<tr><td>{keycaps(key)}</td><td>{html.escape(action)}</td></tr>" for key, action in rows) + "</tbody></table></div>" for heading, rows in columns)
    current = ""
    if highlights:
        current = "<div class='current'><b>Your current configuration</b><table><thead><tr><th>Key</th><th>Action</th><th>Context</th></tr></thead><tbody>" + "".join(f"<tr><td>{keycaps(row.key)}</td><td>{html.escape(row.description)}</td><td>{html.escape(row.context)}</td></tr>" for row in highlights[:6]) + "</tbody></table></div>"
    return f"<section>{page_header(title,'BUILT-IN VIM LANGUAGE + YOUR CONFIGURATION',count)}<div class='teach-grid'>{cards}</div><div class='callout'>{html.escape(note)}</div>{current}</section>"


def command_pages(items: list[Command], title: str, note: str, count: int) -> list[str]:
    parts = max(1, (len(items) + 11) // 12)
    chunk_size = max(1, (len(items) + parts - 1) // parts)
    pages = []
    for start in range(0, len(items), chunk_size):
        suffix = "" if start == 0 else f" · part {start // chunk_size + 1} of {parts}"
        pages.append(f"<section>{page_header(title + suffix,'COMPLETE GENERATED APPENDIX',count)}<p class='section-note'>{note}</p><table><thead><tr><th>Command</th><th>What it does</th><th>Configuration source</th></tr></thead><tbody>{command_rows(items[start:start + chunk_size])}</tbody></table></section>")
    return pages


def build_html(entries: list[Mapping], tools: list[tuple[str, str]], commands: list[Command], functions: list[tuple[str, str, str]], runtime_count: int, runtime_note: str) -> str:
    grouped: dict[str, list[Mapping]] = defaultdict(list)
    for entry in entries: grouped[entry.category].append(entry)
    active = {(row.source, row.description): row.key for row in entries}
    # Use the same current mapping in teaching examples and the generated appendix.
    examples = {
        "Space f f": ("telescope.lua", "Find files"), "Space f g": ("telescope.lua", "Find text"),
        "Space f /": ("telescope.lua", "Find in buffer"), "Space f k": ("telescope.lua", "Find keymaps"),
        "Space l g": ("lazygit.lua", "LazyGit dashboard"), "Space l f": ("lsp.lua", "Format buffer"),
        "Space l d": ("lsp.lua", "Show diagnostic"), "Space l a": ("lsp.lua", "LSP code action"),
        "Space l i": ("lsp.lua", "Toggle inlay hints"), "Ctrl-Space": ("lsp.lua", "Trigger LSP completion"),
        "Space ld": ("lsp.lua", "Show diagnostic"), "Space lf": ("lsp.lua", "Format buffer"),
        "Space mv": ("mermaid_preview.lua", "Open Mermaid browser preview"),
        "Space mD": ("mermaid_preview.lua", "Toggle Mermaid preview light/dark theme"),
        "Space mb": ("markdown.lua", "Browser preview (Mermaid)"),
        "Space mw": ("markdown.lua", "Add project spelling word"),
        "Space mW": ("markdown.lua", "Add all project spelling words"), "Space md": ("markdown.lua", "Lint Markdown"),
    }
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, examples)) + r")(?!\w)")

    def current(text: str) -> str:
        return pattern.sub(lambda match: active.get(examples[match[0]], match[0]), text)

    quick = "".join([
        quick_card("1", "Find", current("Space f f opens files; Space f g searches project text.")),
        quick_card("2", "Move", "w / b move by word; / then n searches; gg / G jump in a file."),
        quick_card("3", "Change", "Use operator + object: ciw changes a word, daw deletes a word."),
        quick_card("4", "Check", current("Space l f formats an LSP buffer; :w saves; Space l g opens LazyGit.")),
    ])
    cover_header = page_header("Neovim\nComplete\nField Guide", "BUILT-INS + YOUR VERIFIED CONFIGURATION", len(entries))
    pages = [f"""<section class='cover'>{cover_header}<p class='lede'>A practical, searchable map of the Vim language and the mappings declared in this checkout. Every custom row below is rebuilt from the current Lua configuration—new or changed keys replace the old documentation.</p><div class='quick-grid'>{quick}</div><div class='callout'><b>How to read this:</b> <em>Space</em> is the leader key in this setup. Read each key sequence from left to right. Context labels identify keys that only appear in Markdown, NvimTree, dashboard, or LSP-attached buffers.</div><p class='audit'>{html.escape(runtime_note)}: {runtime_count} described runtime mappings observed. The source inventory is the published command truth; runtime data is used as a cross-check.</p></section>"""]
    core_categories = [
        ["Personal Controls"], ["UI & Editing"], ["Find & Navigate"], ["Buffers & Windows", "Workspaces & Sessions"],
        ["Git", "LSP, Completion & Diagnostics"], ["Markdown"], ["UI & Editing"], ["Dashboard", "Workspaces & Sessions", "Personal Controls"],
        ["Testing", "Debugging", "LSP, Completion & Diagnostics"], ["LeetCode"],
    ]
    for index, (title, subtitle, columns, note) in enumerate(CORE_SECTIONS):
        highlights = [row for name in core_categories[index] for row in grouped.get(name, [])]
        columns = [(heading, [(current(key), current(action)) for key, action in rows]) for heading, rows in columns]
        pages.append(teaching_page(title, subtitle, columns, current(note), highlights, len(entries)))
    ai_commands = [item for item in commands if item.category == AI_CATEGORY]
    index_prompts = list(INDEX_PROMPTS)
    if ai_commands or AI_CATEGORY in grouped:
        index_prompts.append((AI_CATEGORY, "AI workflow, inline suggestions, chat, configured AI shortcuts and Ex commands"))
    index_cards = "".join(f"<div class='index-card'><b>{html.escape(title)}</b><p>{html.escape(words)}</p></div>" for title, words in index_prompts)
    pages.append(f"<section>{page_header('Ctrl+F index','FIND THE COMMAND BY WHAT YOU WANT TO DO',len(entries))}<p class='lede'>Search this PDF for an exact key string or an ordinary word. The guide repeats literal keys in the teaching sections and keeps a complete generated appendix after them.</p><div class='index-grid'>{index_cards}</div><div class='callout'><b>Discover anything else:</b> {html.escape(current('Space f k'))} opens searchable active keymaps. <code>:help keyword</code> explains built-ins; <code>:map</code>, <code>:nmap</code>, and <code>:imap</code> inspect mappings directly; <code>:checkhealth</code> diagnoses the setup.</div></section>")
    tool_parts = (len(tools) + 11) // 12
    tool_chunk_size = (len(tools) + tool_parts - 1) // tool_parts
    for start in range(0, len(tools), tool_chunk_size):
        chunk = tools[start:start + tool_chunk_size]
        suffix = "" if start == 0 else f" · part {start // tool_chunk_size + 1} of {tool_parts}"
        pages.append(f"<section>{page_header('Configured Tooling' + suffix,'COMPLETE GENERATED APPENDIX',len(entries))}<p class='section-note'>Declared integrations are listed even when they do not expose a direct user mapping.</p><table><thead><tr><th>Tool / plugin</th><th>What it enables</th><th>Configuration source</th></tr></thead><tbody>{tool_rows(chunk)}</tbody></table></section>")
    reference_pages = [
        ("Essential Vim keys", essential_entries(ESSENTIALS), "The key language behind Normal, Visual, and Insert mode editing."),
        ("Common Ex & plugin commands", BUILTIN_COMMANDS, "Commands are entered after : in Normal mode. Arguments in braces are placeholders; the final entries are plugin commands from this setup."),
        ("Neovim Lua functions", BUILTIN_FUNCTIONS, "Use these inside Lua callbacks or with :lua. Parentheses show a callable example, not a mapping."),
    ]
    for title, reference, note in reference_pages:
        parts = max(1, (len(reference) + 14) // 15)
        chunk_size = max(1, (len(reference) + parts - 1) // parts)
        for start in range(0, len(reference), chunk_size):
            chunk = reference[start:start + chunk_size]
            suffix = "" if start == 0 else f" · part {start // chunk_size + 1} of {parts}"
            pages.append(f"<section>{page_header(title + suffix,'BUILT-IN REFERENCE',len(entries))}<p class='section-note'>{html.escape(note)}</p><table><thead><tr><th>Area</th><th>Command / function</th><th>What it does</th></tr></thead><tbody>{reference_rows(chunk)}</tbody></table></section>")
    function_parts = max(1, (len(functions) + 17) // 18)
    function_chunk_size = max(1, (len(functions) + function_parts - 1) // function_parts)
    for start in range(0, len(functions), function_chunk_size):
        chunk = functions[start:start + function_chunk_size]
        suffix = "" if start == 0 else f" · part {start // function_chunk_size + 1} of {function_parts}"
        pages.append(f"<section>{page_header('Functions used by this configuration' + suffix,'SOURCE-DISCOVERED REFERENCE',len(entries))}<p class='section-note'>Callable Neovim, Vimscript, and plugin APIs found in the Lua source. These are useful from <code>:lua</code> or inside a callback.</p><table><thead><tr><th>Function</th><th>What it does</th><th>Source</th></tr></thead><tbody>{function_rows(chunk)}</tbody></table></section>")
    command_note = "Type these after <code>:</code> in Normal mode."
    pages.extend(command_pages([item for item in commands if item.category != AI_CATEGORY], "Commands & automatic behavior",
                               command_note + " The tooling inventory explains capabilities that happen automatically or do not have a direct keybinding.", len(entries)))
    pages.extend(command_pages(ai_commands, AI_CATEGORY + " · Ex commands", command_note, len(entries)))
    for title in sorted(grouped):
        rows = grouped[title]
        sources = html.escape(', '.join(sorted({row.source for row in rows})))
        # Balance continuation pages while keeping at most 15 rows per page;
        # a category of 16 maps becomes two useful 8-row pages, not 15 + 1.
        parts = (len(rows) + 14) // 15
        chunk_size = (len(rows) + parts - 1) // parts
        for start in range(0, len(rows), chunk_size):
            chunk = rows[start:start + chunk_size]
            suffix = "" if start == 0 else f" · part {start // chunk_size + 1} of {parts}"
            pages.append(f"<section>{page_header(title + suffix,'COMPLETE GENERATED APPENDIX',len(entries))}<p class='section-note'>Extracted from <code>{sources}</code>.</p><table><thead><tr><th>Mode</th><th>Key</th><th>Action</th><th>Context</th></tr></thead><tbody>{mapping_rows(chunk)}</tbody></table></section>")
    return f"""<!doctype html><html><head><meta charset='utf-8'><title>Neovim Complete Field Guide</title><style>
@page{{size:letter landscape;margin:.42in;background:#090f17;@bottom-right{{content:'Neovim Field Guide • Ctrl-F searchable • source-driven regeneration';color:#aabccc;font:8pt Arial,sans-serif}}}}*{{box-sizing:border-box}}body{{margin:0;background:#090f17;color:#e7edf5;font:11pt/1.3 Arial,sans-serif}}section{{min-height:7.4in;position:relative;page-break-after:always;padding-bottom:.28in}}header{{display:flex;justify-content:space-between;align-items:flex-start}}.eyebrow{{color:#46e3d8;font-size:9pt;font-weight:bold;letter-spacing:1.8px;margin:0 0 5px}}h1{{white-space:pre-line;color:#f5f8fc;font-size:31pt;line-height:.97;margin:0}}h1.compact{{font-size:24pt;line-height:1.05}}.meta{{color:#b7c8d6;text-align:right;font-size:9pt;line-height:1.55}}.meta b{{color:#d5f5f3}}.rule{{height:3px;background:#35d4d1;margin:16px 0}}.lede{{font-size:14pt;max-width:8.5in;color:#d5e1ed;margin:0 0 17px}}.quick-grid{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}.teach-grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}}.teach-card{{background:#102331;border:1px solid #285e76;border-radius:8px;padding:9px}}.teach-card h2{{font-size:11pt;margin:0 0 6px;color:#65e6dc}}.teach-card table{{font-size:8.5pt}}.teach-card td{{padding:5px}}.teach-card td:first-child{{width:45%;min-width:140px;padding-right:9px}}.current{{margin-top:11px}}.current b{{color:#65e6dc}}.current table{{font-size:8.5pt;margin-top:5px}}.index-grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}}.index-card{{background:#102331;border:1px solid #285e76;border-radius:8px;padding:13px;min-height:86px}}.index-card b{{color:#65e6dc;font-size:12pt}}.index-card p{{color:#c4d1dd;margin:6px 0 0}}.quick{{display:flex;gap:12px;background:#102331;border:1px solid #285e76;border-radius:8px;padding:13px;min-height:92px}}.quick span{{color:#49ddd6;font-size:25pt;font-weight:bold;line-height:1}}.quick b{{color:#eaf5ff;font-size:13pt}}.quick p{{margin:4px 0 0;color:#c4d1dd}}.callout{{margin-top:15px;padding:13px;background:#123d43;border-left:5px solid #20d5ae;color:#d8f6ef}}.audit{{margin:10px 0 0;color:#aabccc;font-size:8.5pt}}h2{{color:#55e3d7;letter-spacing:1px}}.section-note{{color:#b9cad8;margin:0 0 10px}}code{{color:#c9f3f4}}table{{width:100%;border-collapse:collapse;font-size:9.3pt}}th{{background:#14394d;color:#dffaff;text-align:left;padding:7px}}td{{border:1px solid #28556a;padding:7px;vertical-align:top;overflow-wrap:anywhere;word-break:normal}}.reference-area{{width:13%;min-width:82px;white-space:nowrap}}tr:nth-child(even){{background:#0d1d2b}}kbd{{display:inline-block;line-height:1.2;margin:0 4px 0 0;vertical-align:middle;background:#183c50;border:1px solid #4183a1;border-radius:4px;color:#c9f7fb;font:bold 9pt monospace;padding:3px 5px;white-space:nowrap}}</style></head><body>{''.join(pages)}</body></html>"""


def render(html_path: Path, pdf_path: Path) -> None:
    weasy = shutil.which("weasyprint")
    command = [weasy, str(html_path), str(pdf_path)] if weasy else None
    if command is None:
        uv = shutil.which("uv")
        if not uv: raise RuntimeError("Install weasyprint or uv to render the atlas.")
        command = [uv, "run", "--with", "weasyprint", "weasyprint", str(html_path), str(pdf_path)]

    env = os.environ.copy()
    if sys.platform == "darwin":
        brew = shutil.which("brew")
        if brew:
            brew_prefix = subprocess.run([brew, "--prefix"], capture_output=True, text=True, check=False)
            if brew_prefix.returncode == 0:
                brew_lib = Path(brew_prefix.stdout.strip()) / "lib"
                if brew_lib.is_dir():
                    env["DYLD_FALLBACK_LIBRARY_PATH"] = os.pathsep.join(
                        filter(None, [str(brew_lib), env.get("DYLD_FALLBACK_LIBRARY_PATH")])
                    )
    elif sys.platform == "win32":
        msys_pango_bin = Path(r"C:\\msys64\\mingw64\\bin")
        if msys_pango_bin.is_dir():
            env["WEASYPRINT_DLL_DIRECTORIES"] = os.pathsep.join(
                filter(None, [str(msys_pango_bin), env.get("WEASYPRINT_DLL_DIRECTORIES")])
            )

    subprocess.run(command, check=True, env=env)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-runtime-audit", action="store_true", help="Do not launch Neovim for the runtime cross-check.")
    parser.add_argument("--non-interactive", action="store_true", help="Put unmapped categories in the temporary appendix instead of prompting.")
    parser.add_argument("--desktop-artifacts", action="store_true", help="Also write HTML and PDF preview artifacts to ~/Desktop.")
    args = parser.parse_args()
    payload = load_source_payload()
    source_entries = extract_mappings(payload)
    runtime_entries, runtime_note = ([], "Runtime audit skipped") if args.skip_runtime_audit else runtime_audit()
    # Source rows provide curated categories; runtime-only rows make every active typed key discoverable.
    source_keys = {(item.mode, item.key, item.context) for item in source_entries}
    source_entries.extend(item for item in runtime_entries if (item.mode, item.key, item.context) not in source_keys)
    entries = apply_saved_categories(source_entries, interactive=not args.non_interactive)
    tools = extract_tools()
    commands = extract_commands(payload)
    functions = extract_functions()
    if not entries: raise RuntimeError(f"No mappings found under {LUA}")
    if not tools: raise RuntimeError(f"No configured tools found under {LUA}")
    if not commands: raise RuntimeError(f"No user-facing commands found under {LUA}")
    REPO_PDF.parent.mkdir(parents=True, exist_ok=True)
    document = build_html(entries, tools, commands, functions, len(runtime_entries), runtime_note)
    desktop_lines: list[str] = []
    with tempfile.TemporaryDirectory(prefix="nvim-atlas-render-", dir=REPO_PDF.parent) as temp:
        temp_root = Path(temp)
        temp_html = temp_root / "atlas.html"
        temp_pdf = temp_root / "atlas.pdf"
        temp_html.write_text(document, encoding="utf-8")
        render(temp_html, temp_pdf)
        os.replace(temp_pdf, REPO_PDF)
        if args.desktop_artifacts:
            DESKTOP.mkdir(parents=True, exist_ok=True)
            shutil.copy2(temp_html, HTML_OUT)
            shutil.copy2(REPO_PDF, PDF_OUT)
            desktop_lines = [f"HTML: {HTML_OUT}", f"Desktop PDF: {PDF_OUT}"]
    print("\n".join([f"Mappings: {len(entries)} (source {len(source_keys)}, runtime-only {len(entries) - len(source_keys)})", f"Tooling entries: {len(tools)}", f"Commands: {len(commands)}", f"Functions: {len(functions)}", f"{runtime_note}: {len(runtime_entries)} active runtime mappings", *desktop_lines, f"Repository PDF: {REPO_PDF}"]))
    return 0

if __name__ == "__main__": raise SystemExit(main())
