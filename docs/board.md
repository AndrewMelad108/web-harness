# The task board

Every project has its own board: **Backlog**, **To do**, **In progress** and **Done**. Open
the project in the virtual office and choose **Board** at the top.

- **New card** (or **Add card** under any column) adds a task with title, optional details,
  column and type (`Task`, `Bug`, `Feature`). Inline **Add card** lets you pick a type and
  press Enter right away, or click **Details…** for the full form.
- **Edit & move**: drag a card between columns, or click a card to change its title,
  details, column and type.
- **Delete & Undo**: click the trash icon on any card (or **Delete** inside the card) to
  remove it immediately, use **Select** to pick multiple cards and delete them together, or
  click a column's clear icon to empty that column. Every deletion shows an **Undo** banner
  that restores the removed card(s) to their original positions and IDs.
- **Ask your Lead** in the box below the columns, by typing or by voice: "add a bug about the
  login crash", "move B3 to done", "remove B3", "bring my Zoho tasks". Adding a card does
  not start work.
- **Start** gives a card to the team. The card moves to In progress, then to Done when you
  close the task, or back to To do when you cancel it or roll it back.

## Importing from a tracker

**Import tasks** asks where from (Zoho Sprints, Linear, Jira, GitHub Issues, YouTrack or
another tracker), which project there, and what to bring. The Lead reads the tickets with the
tracker's MCP server and saves them on the board, so an import uses some of its tokens.

- Nothing changes in the tracker. Moving or deleting a card here does not change the ticket
  there.
- Import again to update: a ticket is matched by its key. A card moves only when its status
  in the tracker changed since the last import, so your own moves stay. Cards are never
  removed by an import, and a card the team is working on is not moved.
- The board picks the column from the status. "Solved" and "Ready to retest" count as done,
  "Reopened" as to do, a review as in progress, and an unknown status as to do. The card
  shows the tracker's own status.

The Lead needs the tracker's server. Add it as in [Tickets](tickets.md); for Zoho Sprints:

```bash
web-harness connections import     # brings in the servers your CLIs already have
web-harness mcp add zoho-sprints   # in the project; use your server's name
```

In the office, a Claude Code Lead may call the tools of tracker servers without Claude
Code's own prompt. The guard still checks each call: reading is free, and every tool that
changes a ticket waits for your approval.

## Commands

The Lead uses these, and so can you:

```bash
web-harness board                                # the board; --column todo, --json
web-harness board add "Dark mode" --column backlog --type feature --notes -
web-harness board show B3
web-harness board move B3 B4 --to done
web-harness board edit B3 --title "Dark mode for charts"
web-harness board remove B3 B4
web-harness board clear done
web-harness board import - --from zoho-sprints   # tickets as JSON on stdin
web-harness task new "Dark mode" --card B3       # the card follows this task
```

The board is `.web-harness/board.json`: on this computer only, never in git, with secrets
masked. In a project you set up before the board existed, run `web-harness rules sync`
once so the Lead learns these commands.
