# Changelog

## 0.5.7 (preview)

- Conversations on Claude Opus 5.6, Sonnet 5.6, Fable 5.2 and Mythos 5.2 show their limit, bar and context warning again. AI Baton did not know these models' context window, so it showed only the token count ("Context 204k").
- New models are recognized without an AI Baton update: their context window is read from the model list Claude Code keeps on your computer. Without that list, a new version gets the window of the closest older one in its family. In the rare case nothing is known, the card says "limit unknown".
- Compactions have their own highlighted line on the card, instead of being the last item in the small grey text.

## 0.5.6 (preview)

- Claude Code conversations are measured against Claude Code's auto-compact window, where it compacts the conversation, instead of the model's whole window. Since Claude Code 2.1.334 that window is about 400k tokens on most 1M models ("Autocompact now defaults to 400k tokens"), so a conversation showed about 37% of 1M just before it was compacted and the context warning (default 50%) never came. The card now shows, for example, "Context 300k of 400k" with "auto-compact window ~400k". AI Baton reads the window the way Claude Code resolves it: `CLAUDE_CODE_AUTO_COMPACT_WINDOW`, then your settings (`/autocompact` or **Keep 1M** saves there; managed, project and user settings), then Claude Code's tuned default ("~" when inferred). With auto-compaction turned off, or a 1M window kept, the model's window is used as before. A `--autocompact` flag given when starting Claude Code is not saved anywhere and cannot be seen.

## 0.5.5 (preview)

- In a folder not set up with **Initialize project** yet, the agent cards list only that folder's conversations; before, they listed the recent conversations of every project. Project usage counts only that folder too, and after switching folders the previous folder's conversations are no longer shown while the new ones load.

## 0.5.4 (preview)

- Conversations on an agent's card are listed newest first. One with a context warning still keeps a place among the three shown, in its time order, instead of jumping to the top (after **Continue fresh** the new conversation was listed below the old one).
- **Dismiss** on a context warning is remembered when the panel is hidden and shown again (for example after switching to another view); before, the warning came back.

## 0.5.3 (preview)

- **Context size** on the Claude Code and Codex cards: the project's conversations from the last 24 hours, named as the agent lists them (with **Open** for that exact chat), each with the input of its last request (what it re-reads every turn), the model, its age and how often it was compacted. When the model's window is known it also shows the share of it ("Context X of Y"); right after a compaction the size returns with the next request. Past `aiBaton.contextWarning` (default 50%, 0 turns it off) it suggests what to do at a good stopping point, with **Dismiss**. Recent work shows the same chat titles. Titles are read locally from the agents' own files and dropped when the transcript is deleted.
- **Continue fresh** on each conversation in an agent's card: a new Claude Code or Codex conversation that reads the messages you typed in that one (not replies or tool output), after a confirmation. The request to read them is typed into Claude's input or copied for Codex; you send it. CLI: `baton continue --agent claude|codex --session <id>`: dated, paginated (`--from`, `--part`; long messages are split, never cut), secrets masked (best effort), with a report of what was left out (tool results, agent notes, rewound branches, images) and of any history it could not read. Only messages with a recorded human origin count; conversations of other projects, reviews and subagents are refused, and so are rolled-back Codex conversations for now.

## 0.5.2 (preview)

- The panel no longer freezes when Claude reports a 5-hour window that has not started yet (no reset time): usage stayed at "Calculating usage…" and Recent work could not be opened. Such a window now shows "No reset time yet", and each panel section renders on its own, so one bad section cannot stop the rest.
- AGENTS.md rule: for work that is left, the handoff copies the user's requirements as they gave them (exact formats, names, messages, options), since the next agent may not have seen that conversation. In a small exploratory pilot (Codex hands over to Claude; the spec existed only in the previous chat), continuations completed 3/4 with the rule vs 2/4 before. Projects get the rule when they run Initialize project again.

## 0.5.1 (preview)

- GitHub Copilot shares memory through its own hooks, like Claude Code and Codex: **Install hooks** on its card writes `~/.copilot/hooks/ai-baton.json`. Each message gets the shared context (newer checkpoints included), and each final answer is saved once as Copilot's checkpoint, without the agent having to call a tool (a turn with megabytes of tool output may be skipped; the previous checkpoint then stays). The hooks run only in **Copilot CLI** chats (Copilot's agent runtime); a **Local** chat runs none and gets no memory from them. **New chat** on the card opens a Copilot CLI chat. Chats already open pick the hooks up from their next message.
- With the hooks installed, Connect memory tools is optional (e.g. to search older checkpoints), and `baton_context` no longer asks a chat whose hooks ran to call `baton_checkpoint`, so no turn is saved twice (once the hooks are removed, it asks again).
- Tested with the real Copilot in a real VS Code (`tests/live/run.js`): context on every turn, after a reload and in a new chat, replies saved once, hooks with the memory tools, hooks removed and installed again with a chat open.
- A purple "reviewing" badge on an agent's card while it reviews (`baton review`).
- `baton review --base main` reviews a whole branch, as a pull request shows it (the panel shows the reviewing badge meanwhile, and the reviewer's hooks save nothing).
- Ask for review: **Other model…** takes any model id. Claude's reviews no longer change the model shown as last used.
- A test .vsix with the same version as the installed one now updates the CLI in `~/.ai-baton` (it is installed per build).

## 0.5.0 (preview)

- Agents without hooks (Copilot, Cline, Continue, Gemini and other MCP clients) can share AI Baton's memory through its local MCP server, `baton mcp --agent <id>`: tools `baton_context`, `baton_checkpoint` and `baton_recall`. Their checkpoints show up in Recent work and reach Claude and Codex.
- Connect memory: one click on GitHub Copilot's card gives it these tools, through VS Code's MCP provider API (no settings file is edited); Disconnect turns them off. Add agent offers Copilot Chat again now that VS Code ships it built in.
- Claude Code keeps saving checkpoints after the agent runs `cd` into another folder (e.g. a sibling repo from `additionalDirectories`): hooks find the project from the folder the session started in. Before, that session saved nothing more and looked busy to other conversations for up to 45 minutes.
- Claude Code hook files run by another agent (GitHub Copilot in VS Code can read them) no longer count as Claude's turns.
- The context a new chat gets stays within its size budget however many agents saved checkpoints: the newest come first, older ones arrive with the next prompt.

## 0.4.2 (preview)

- A new chat gets the agent's own latest checkpoint from its other conversations, not only other agents' checkpoints: one agent alone carries its work into the next chat, and parallel chats see each other's progress.
- Ask for review: any agent can review, as configured or with another model and effort for that review only (e.g. a cheap model for everyday changes, a strong one for big ones). The last choice per agent is offered again. CLI: `baton review --agent claude --model opus --effort high`.

## 0.4.1 (preview)

- Clearer Marketplace listing: name, description and keywords say what AI Baton works with (Claude Code, Codex; VS Code, Cursor and Windsurf through Open VSX).
- A short demo at the top of the README: one agent picks up and reviews the other's work.

## 0.4.0 (preview)

- Windows support (Python 3.11 or newer): the CLI, memory hooks and the CLI installer work on Windows; Python is found through the `py` launcher or `python`.
- Two conversations of the same agent no longer overwrite each other's working state; a second chat is warned that the first one is still working.
- Cancelling a review on Windows also stops the reviewing agent the CLI started.
- Tests run on Linux, Windows and macOS for every change, including the extension in a real VS Code and the real Claude Code and Codex CLIs running the hooks.

## 0.3.0 (preview)

First public preview.

- Shared memory between Claude Code and Codex through lifecycle hooks, installed once for all projects.
- Project knowledge in `AGENTS.md` and `docs/`; Initialize project sets it up.
- Ask for review: another agent critiques the current changes read-only; send the review back to the author's conversation.
- Recent work: sessions with saved checkpoints and their summaries; reopen conversations.
- Usage per day and plan limits; model and effort pickers for new conversations.
- Add, remove and find agents; warnings when hooks are missing or not approved.
- `baton uninstall-hooks` removes the memory hooks from the agents' settings.
