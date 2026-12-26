# Design principles

How the app looks, speaks and behaves. The components are in [contributing](contributing.md), and on
`/dev/ui` of the end-to-end server.

## Behaviour

1. **The picture comes first.** Panels can be moved or folded and do not cover what is being worked on.
2. **Say what is happening.** Every list, menu and dialog shows that it loads, is empty or failed. A wait
   of more than a second is named on the page.
3. **"Saved" means the server has it.** Never earlier.
4. **Ask only before a real loss.** Prefer undo to a question.
5. **An error says what happened and what to do next,** in the user's words, without codes.
6. **Everything by keyboard too,** with keys that can be changed. Every page passes the axe checks.
7. **Nothing is cut off** from 1024 px of width.
8. **Tours point at named parts of a page,** never at positions, so a layout can change without them.

## Words

One word for one thing, in the app, the guides, the API's descriptions and MCP.

| Word | Meaning | Not |
|---|---|---|
| class | what an object is | label, category |
| annotation | one marked object | label, shape |
| suggestion | what a model proposes and nobody has accepted | prediction, pre-annotation |
| Save | store the work | |
| Accept, Reject | decide on a suggestion | Approve |
| Approve | a reviewer says that an image or video is done | Accept |
| workspace | what projects belong to and people are members of; `org` in the API | organisation |
| With suggestions | an image that carries suggestions only | To review |
| Needs review | an image that waits for a reviewer | |

Names in the API, the SDK and file formats stay as they are, also where they use another word.
