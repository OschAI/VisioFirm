# Glossary

**Accept suggestions.** Turn suggestions into annotations: the confidence is
cleared and the person who accepted them is recorded. In the editor, saving an
image accepts the suggestions the filter shows; in bulk, *Accept suggestions*
in the image browser's toolbar, `POST .../predictions/accept`, or
`accept_predictions()` in the SDK, above a minimum confidence. See [Annotating](guides/annotating.md).

**Agent.** A language model that works in VisioFirm through its tools: the
built-in [assistant](guides/assistant.md), or an outside one such as Claude
Code or Codex connected over [MCP](guides/mcp.md). What an agent writes is
recorded with its own origin and can be undone per session.

**Annotation.** A shape (box, rotated box, polygon, 3D box) or an image's class,
with a class, drawn or accepted by a person. It is what an export contains.

**Annotation layout.** A project's drawing style: per class, a colour, line
width, fill opacity and render mode, with defaults for classes that set none.
Set under **Project settings**, the same for everyone on the project. See
[Settings](guides/settings.md#project-settings).

**API key.** One credential per account with all of the account's rights and
no expiry, kept for older scripts. Shown once; issuing a new one invalidates
the old. Prefer a token. See
[Account security](guides/account-security.md#the-api-key).

**Approval.** The assistant's request to run a tool that deletes, replaces
or changes the settings, classes or fields of a project. The chat panel asks you, and the tool runs
only if you approve.

**Archive.** Make a project read-only for everyone. Reads and exports still
work; every write is refused with `409 archived`. An archived project moves to
the dashboard's **Archived** tab. Reversible with *Unarchive*.

**Class.** What an object is: one name of the project's list, such as `car`. The list is ordered; the
order numbers classes in a YOLO export and the <kbd>1</kbd>–<kbd>9</kbd>
shortcuts.

**Commit.** A recorded state of a project's annotations, with a message, an
author and counts, like a git commit. See [Dataset versions](guides/versions.md).

**Depth map.** A per-pixel distance estimate computed from a single photo by a
monocular depth model. The basis of 3D boxes. See
[3D bounding boxes](guides/three-d.md).

**Display preferences.** Your personal drawing settings: opacity, line
thickness, class names, handles, zoom, autosave. They scale the project's
annotation layout for you only, and follow you to every browser. See
[Settings](guides/settings.md#display-preferences).

**Image browser.** The grid or list of a project's images, with filters by
status, class, confidence and origin, used to pick what to open or act on in
bulk. See [The image browser](guides/image-browser.md).

**Job.** Long-running work (pre-annotation, tracking, depth, indexing) that
the server runs in the background. A request that starts one returns its id;
`GET /api/v1/jobs/{id}` reports its state and progress.

**Labelling guide.** A project's written instructions: what each class means
and how to treat edge cases. Annotators read it, and agents read it before
they label.

**MCP.** The Model Context Protocol, an open standard by which an outside
agent discovers and calls tools. `visiofirm-mcp` exposes VisioFirm's tools
over it. See [MCP and your own agents](guides/mcp.md).

**Origin.** Where an annotation or suggestion came from: `human`, a model
(`model:yolo26n.pt`, `model:...`), or an agent session (`agent:...`). Kept on every
row, so you can filter, count or undo by source. Also called provenance.

**Passkey.** A credential stored on your device or in a password manager that
signs you in with a fingerprint, face or device PIN, with no password. Works
only on the site that created it, over HTTPS or at `localhost`. See
[Account security](guides/account-security.md#passkeys).

**Point cloud.** The depth map turned into 3D points with an estimated
camera, shown in the 3D view.

**Pre-annotation.** Running a model over a project so that it proposes
suggestions for people to review. See
[AI pre-annotation](guides/pre-annotation.md).

**Suggestion.** A proposed annotation from a model or an agent, with a
confidence. It is drawn dashed, can be filtered by confidence, and is not
exported until it is accepted.

**Project.** A set of images or videos, an ordered list of classes and a setup
type (Bounding Box, Segmentation, 3D Bounding Box and so on) that fixes what
can be drawn. It belongs to a workspace. See [Concepts](concepts.md#projects).

**Recovery code.** One of ten single-use codes shown when two-step sign-in is
turned on. Each replaces the authenticator code once, for when the phone is
lost. Shown only once.

**Role.** What a member may do in a workspace's projects. `viewer` reads
and exports; `editor` also annotates, imports and changes classes; `owner`
also changes visibility, transfers, archives, deletes and manages members.

**Session.** One signed-in browser. Listed under **Settings > Security** with
its browser, address and last activity, and can be ended from there.

**Tag.** A name for a commit, such as `v1`, used to clone, export or diff a
dataset at that version.

**3D box.** A box in metres, with position, size and rotation, placed on the
point cloud of a photo. The annotation of a `3D Bounding Box` project.

**Token.** An access token, starting `vfp_`: a credential for a script, the
command line or an agent, limited to an access level (read only, read and
annotate, everything), to all projects or some, and given an expiry. Shown
once. See [Account security](guides/account-security.md#access-tokens).

**Tool.** One action an agent can take, such as listing images, writing
suggestions or renaming a class, with a name, a description and checked
arguments. The same tools serve the assistant and MCP clients; `GET
/api/v1/agent/tools` lists them.

**Transfer.** Move a project to another workspace you own, or to another
person's personal workspace. Its members change with it.

**Two-step sign-in.** A code from an authenticator app asked for after the
password. Also called two-factor authentication or TOTP. See
[Account security](guides/account-security.md#two-step-sign-in).

**Upload.** Sending files to the server. Small files travel in batches, large
ones in chunks, and an import then turns the upload into images, videos and
annotations in a project. See [Importing data](guides/importing.md).

**Version.** A project's annotations as they were at a commit, named by a tag,
a branch or the commit's id. `main` is the live annotations.

**Visibility.** Who in a project's workspace sees it: `organisation`, every
member with their role, or `private`, only its creator and the workspace's
owners.

**Worker.** A `visiofirm worker` process that runs jobs taken from a Redis
queue, so models can run on other machines than the web server. See
[Scaling](deployment/scaling.md).

**Workspace.** What projects belong to, with members who each have a role.
Every account has a personal one; a team makes a shared one with **Share** on a
project, or under **Settings > Workspaces**. The API and the SDK call it
`organisation` or `org`.
