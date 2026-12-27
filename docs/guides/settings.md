# Settings and project settings

Two kinds of setting, kept apart on purpose:

- **Your settings** (`/settings`) belong to your account: how the editor draws
  for you, your profile, your workspaces, how you sign in, the assistant.
  They follow you to every project and every browser you sign in from.
- **Project settings** (`/projects/{name}/settings`) belong to a project and
  apply to everyone working on it: its name, classes, annotation layout,
  pre-annotation defaults, and the Danger zone.

The menu behind the <i class="fa-solid fa-bars"></i> button at the top left
leads to both: your recent projects and workspaces, Settings, Account,
Security, Assistant & MCP, Admin console (for install administrators), the
docs, the API reference, and *Sign out*. A gear on every project card, and in
both editors, opens that project's settings.

## Your settings

| Section | What is there |
|---|---|
| Display | The display preferences below, with a live preview |
| Keyboard shortcuts | The editors' keys, [below](#keyboard-shortcuts) |
| Account | Name, email, company (the old `/auth/profile` address lands here) |
| Workspaces | Your workspaces, their members and roles; create a shared one, invite people, set its logo |
| Security | Password, passkeys, two-step sign-in, sessions, access tokens, API key |
| Assistant & MCP | Chat endpoints and MCP access for external agents |

The workspace the dashboard shows is a setting too (`workspace` in your
preferences), chosen from the switcher in the top bar rather than this page.

### Display preferences

Watch it in a short film: [Display settings](https://oshai.dev/docs/getting-started/video-tutorials/#display-settings).

Saved on the server for your account, so they are the same on every device.
A change shows at once in every open VisioFirm tab, including an editor open
beside the settings page; the editor's **Display** menu holds the ones you
tune most often while labelling.

| Preference | Default | Range | Effect |
|---|---|---|---|
| `annotation_opacity` | 1.0 | 0.1–1 | Fades your annotations |
| `annotation_thickness` | 1.0 | 0.25–4 | Multiplies the project's line width |
| `prediction_opacity` | 1.0 | 0.1–1 | Fades suggestions waiting for review |
| `prediction_thickness` | 1.0 | 0.25–4 | Multiplies the line width of suggestions |
| `prediction_outline` | `dashed` | `dashed`, `dotted`, `solid` | How a suggestion is told apart from an annotation |
| `show_labels` | false | | Write each shape's class beside it, not only on hover |
| `show_confidence` | true | | Add a suggestion's confidence to its class name |
| `label_font_size` | 12 | 9–28 px | Size of the class names and the hover tag |
| `handle_size` | 4 | 2–14 px | Vertices and resize handles of the selected shape |
| `crosshair` | false | | Guide lines across the image at the pointer |
| `dim_unselected` | false | | Fade every shape but the selected one |
| `initial_zoom` | `fit` | `fit`, `actual` | Open each image fitted to the view, or at 100% |
| `autosave` | true | | Save your edits as a draft a second after the last one, and when you leave the image or the video; what is approved waits for *Save* |
| `confirm_delete` | false | | Ask before *Delete* removes a shape |
| `theme` | `light` | `light`, `dark`, `system` | The look of every page; `system` follows your computer's own |
| `browser_layout` | `grid` | `grid`, `list` | How the image browser opens |
| `thumbnail_size` | `medium` | `small`, `medium`, `large` | Thumbnail size in the grid |

A value out of range is refused with the field named, and nothing is changed.

### Keyboard shortcuts

**Settings > Keyboard shortcuts** lists every action of the image and video
editors with its keys. Search by name or by key, press **Change**, then the key
you want, alone or with <kbd>Ctrl</kbd>, <kbd>Alt</kbd> or <kbd>Shift</kbd>,
and **Save**. *No key* leaves the action to the
[command palette](annotating.md#command-palette). **Reset** puts one action
back, **Reset all** every one; resetting the display preferences leaves your
keys alone. They belong to your account, and an editor open in another tab
follows at once.

A key is refused, with the reason, when:

- another action that can be in hand at the same time has it. The dialog then
  offers to take it from that action. Two actions that never meet, such as
  *Brush* and *3D box*, may share a key;
- the browser keeps it (<kbd>Ctrl</kbd>+<kbd>W</kbd>, <kbd>Ctrl</kbd>+<kbd>T</kbd>,
  <kbd>F5</kbd>…);
- it is <kbd>Esc</kbd>, <kbd>Enter</kbd> or <kbd>Tab</kbd>, or a digit: digits
  pick classes, attributes, item fields and tasks.

On some layouts a default sits on a digit's key and cannot be pressed, such as
<kbd>-</kbd> on AZERTY or <kbd>/</kbd> on a German keyboard: give that action
another key here ([which ones](annotating.md#other-keyboard-layouts)).

A class can have [a key of its own](fields-columns.md#class-keys), the same for
everyone on its project. Where it is also one of yours, the class wins in that
project, and a warning under the action names the class and the project.

From code: `GET`, `PUT` and `PATCH /me/shortcuts`,
[`vf.me.shortcuts`](python-sdk.md#preferences-and-project-settings),
`visiofirm prefs shortcuts`, and the `shortcuts` preference.

### Project layout and your preferences

The **project owns what a class looks like**: its colour, line width, fill
opacity and render mode, set in its annotation layout, so everyone labelling
it sees the same classes the same way. **Your preferences only scale that
layout, for you**: opacity fades the whole shape, thickness multiplies the
project's line width, and the outline style marks suggestions. At the default
preferences you see the project's layout exactly as it was set.

A class without a colour of its own takes one from a fixed palette, by its
position in the class list, so it is the same colour in the image editor, the
video editor and on the settings pages.

## Project settings

Watch it in a short film: [Project settings](https://oshai.dev/docs/getting-started/video-tutorials/#project-settings).

Anyone who may write to a project (an owner or an editor) changes these; a
viewer sees them read-only.

**General.** The display name shown on the dashboard (the address and folder
never change), a description, and the **labelling guide**: what each class
means and the edge cases. Annotators [read it in the
editor](annotating.md#the-labelling-guide), where each change opens it again
until they say they have read it, and agents read it before they label.

**Classes.** Add, rename, reorder and delete. Renaming a class to the name of
another merges the two. Every change applies to the annotations that use the
class; deleting asks first and says how many annotations go with it. The
order numbers a YOLO export and the <kbd>1</kbd>–<kbd>9</kbd> shortcuts; a
class can have [a key of its own](fields-columns.md#class-keys) as well. A
class's layout follows it through a rename. The sliders button beside a class
opens its [attributes](attributes.md) and, on a keypoints task, its
[skeleton](keypoints.md) template.

**Annotation layout.** The defaults (render mode, line width, fill opacity,
selected line width, suggestion fill opacity) and, per class, a colour, line
width, fill opacity and render mode. An empty cell takes the default.

**Pre-annotation.** Where the pre-annotation dialog's detection threshold
starts, the confidence below which the editor's suggestion filter hides
suggestions until you lower it, and **Reveal suggestions**: *Always show*, or
*On first draw or request* (`reveal: "on_demand"`) to keep suggestions hidden
until the annotator draws a first region or asks to reveal them. See
[Model runs and evaluation](evaluation.md#reveal-suggestions-on-demand).

**Several annotators.** In a shared project, whether blind mode is on: nobody
sees another member's pass of an image before submitting their own. On by
default; see [Several annotators per image](multiple-annotators.md#blind-mode).

**Team workflow.** In a shared project, how work is handed out and checked:
annotators per image, whether submitted images wait for a reviewer (all of
them or a sample), self-review, where skipped and rejected images go, whether
skipping needs a reason, and a per-person task limit; see
[Teams, queues and review](teams-and-review.md#the-settings).

**Webhooks.** Project-scoped subscriptions to the event catalogue, with their
delivery log and a test send; see [Webhooks](webhooks.md).

## Danger zone

Owners of the project's workspace only, and each action asks first.
Transfer and delete ask you to type the project's name as the page shows it.

| Action | What it does |
|---|---|
| Change visibility | `organisation`: every member of the owning workspace sees it, with their role. `private`: only the person who created it and the workspace's owners. In a personal workspace both mean "just you". There is no public, signed-out access. |
| Transfer ownership | Move it to another workspace you own, or to another person's personal workspace. Its members change with it: you may lose access. |
| Archive / unarchive | Archived, a project is read-only for everyone: reads and exports work, every write is refused with `409 archived`. It leaves the dashboard for the **Archived** tab, and its editor says so. Nothing is deleted. |
| Delete | Removes its media, annotations and history for everyone. Cannot be undone. |

## From a script or an agent

Everything above is in the API, the SDK and the command line, and all but
the credentials are agent tools.

| | REST | Python SDK | CLI |
|---|---|---|---|
| Preferences | `GET`, `PATCH`, `DELETE /api/v1/me/preferences` | `vf.preferences()`, `vf.set_preferences(...)`, `vf.reset_preferences()` | `visiofirm prefs [show\|set\|reset]` |
| Project settings | `GET`, `PATCH /api/v1/projects/{name}/settings` | `p.settings()`, `p.update_settings(...)` | |
| Class order | `PUT /api/v1/projects/{name}/classes` | `p.reorder_classes([...])` | |
| Ask for a class change | `POST /api/v1/projects/{name}/classes/requests` | `p.request_class_change({...})` | |
| Visibility | `PUT /api/v1/projects/{name}/visibility` | `p.set_visibility("private")` | |
| Transfer | `POST /api/v1/projects/{name}/transfer` | `p.transfer(org=...)` or `p.transfer(user=...)` | |
| Archive | `POST /api/v1/projects/{name}/archive`, `/unarchive` | `p.archive()`, `p.unarchive()` | `visiofirm projects archive\|unarchive <name>` |
| Delete | `DELETE /api/v1/projects/{name}` | `p.delete()` | `visiofirm projects delete <name>` |

The agent tools are `get_preferences`, `set_preferences`,
`get_project_settings`, `update_project_settings`, `reorder_classes`, `request_class_change`,
`set_project_visibility`, `transfer_project`, `archive_project` and
`delete_project`. The last four are destructive: called without `confirm`
they only say what would happen, and the chat panel asks you before running
them. Passwords, passkeys, two-step sign-in, sessions and tokens have no agent
tool and need a signed-in browser.

## The admin console

Install administrators open it from the menu, or at `/admin`. Anyone else gets
a page saying it is for administrators, and the API answers them
`403 admin_required`.

| Section | What is there |
|---|---|
| Overview | Accounts, active accounts, workspaces, projects, annotations, storage; work per day; what needs attention; storage by workspace; projects by type; what is running; recent audited actions. Each panel links to its section. |
| Usage | Work per day over 7 to 365 days, for the install or one workspace, and per workspace: people, accepted and rejected suggestions, accuracy and active annotation time |
| Users | Every account: workspaces, two-step sign-in, last seen, projects, state. Disable or enable, reset two-step sign-in, make or remove an administrator, sign out everywhere. |
| Workspaces | Owners, members, projects and disk use of each; personal workspaces together |
| Projects | Every project's workspace, type, item count, disk use and creator: names and sizes, not data |
| Access & sign-up | The sign-up policy, the administrators, and admin tokens |
| Agents & MCP | The install's agents switch, *Agents may use admin tokens*, and the MCP clients holding a token |
| System & storage | Version, database, disk split, model weights on disk, the click model, background jobs, disk use per project |
| Incidents | Unexpected errors from the server, background jobs, agents and browsers, grouped, with their tracebacks, latest event and breadcrumbs; resolve, ignore, copy as a redacted GitHub issue. See [Errors and incidents](../deployment/errors-and-incidents.md). |
| Webhooks | Workspace-wide [webhook](webhooks.md) subscriptions: create, edit, enable, delete, send a test delivery and read the delivery log with redelivery |
| Audit log | Invitations, members, sign-ups, account actions, administrators, tokens, policy, projects moved or deleted, with the channel each came through |

**Work per day** counts two things, both recorded as they happen: images and
video frames a person marked finished (on the day of their last review), and
suggestions accepted in bulk or by an agent. A suggestion a
person keeps by saving the frame counts as that person's work, since saving is
what reviewing it means.

**Sign-up policy.** *Open*: anyone who reaches the server may register.
*Invite only*: only through an invitation link. *Closed*: nobody registers,
not even with an invitation link (existing accounts can still accept one);
accounts come from `visiofirm users add` or single sign-on. The first
account on a new install can always register: such a server opens on *Create an
account* ([security](../security.md#the-first-account-and-sign-up)). Registering
asks for a username, an email address and a password, and signs you in; your name
and company can be told later under *Account*. *Require two-step sign-in*
sends every browser without an authenticator to **Settings > Security**, and
until it is set up the API refuses that account's other requests with
`403 two_factor_required`, whether they come from the browser, an API key or
an access token (made before the rule or not), so scripts, the SDK and MCP
agents stop with that message too. Service accounts are exempt: nobody can
set it up for them.

**Admin tokens** have the `admin` scope and are made here, by an
administrator, from a browser. One works for the console's API only while its
owner is still an administrator. An MCP agent, or the assistant, may use the
console's tools only while *Agents may use admin tokens* is on; it is off by
default.
