# Product principles

What VisioFirm is for, and how we decide. How the code is built: [architecture](architecture.md).

## What it is

An annotation tool for images, video and 3D: a model makes the first pass, a person reviews and corrects.
It runs on a laptop with one command, or as a server for a team, from the same code.

## Principles

1. **No annotation is ever lost.** Not by two people saving at once, a slow network, an upgrade or a crash.
   When in doubt, refuse and say why; never overwrite or delete in silence.
2. **AI proposes, a person decides.** A suggestion is not an annotation until it is accepted, and accepting many
   at once can be undone.
3. **As smooth as a desktop app.** Speed is a feature with budgets: [performance](development/performance.md).
4. **Clear the first time.** A new user gets from an empty dashboard to an export without the manual.
5. **The same everywhere.** What the web app does is also in the API, the SDK and MCP where it makes sense.
6. **Yours to run.** It works offline on your own machine. Images leave it only when you set that up.
7. **Upgrades keep everything.** Data, documented imports, routes and commands of the last release go on working.

## Editions

| Edition | What belongs there |
|---|---|
| Community (this repository) | Everything one person or a small team needs to annotate: all annotation types, fast drawing, one-click AI, review, analytics, import and export |
| Enterprise (`visiofirm-ee`) | What larger organisations need: company sign-in, roles, audit, cloud storage, measuring and assuring quality |

Nothing that is free becomes paid. Enterprise extends the community edition through its plugin hooks and
never needs a changed copy of it.

VisioFirm, `visiofirm-mcp` and `visiofirm-ee` share their first two version numbers: any 2.0.x works with
any other 2.0.x.
