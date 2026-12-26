# The tour and the sample project

## The tour

**Tutorial**, at the top right, shows you around the page you are on. The page
darkens, one control stays lit, and a few words beside it say what it is for.

| Page | Tours |
|---|---|
| Dashboard | Your projects |
| Image project | Annotate a picture, Review and export |
| 3D scene project | Annotate a 3D scene, Review and export |
| Video project | Annotate a video |

- Some steps ask you to try something, such as drawing a box. The tour goes on
  by itself when you have done it. **Next** goes on without.
- What you do in a tour is real: a box you draw stays. In a project of your own
  the first step says so and offers the sample project, and nobody asks you to
  press *Approve*.
- If you can only look at a project, the steps that change it are left out.
- **Skip** or `Esc` leaves. The arrow keys go back and forth.
- A step about something your project does not have is left out.

A new account is offered the tour once, on a small card. The tours you have
started have a tick in the menu. Both are in your
[preferences](settings.md#display-preferences), as `offer_tour` and
`tours_seen`, and stay as they are when you reset the others.

## Sample project

**Try a sample project**, on an empty dashboard and at the end of its tour,
opens a small project to practise on: five drawings of a harbour, with
sailboats, buoys and lighthouses. Two are labelled. Three have suggestions
waiting for you, and in two of those something was missed and is yours to draw.
It needs no model and no download.

It is an ordinary project, in the workspace you are working in, and yours: each
person has one of their own. Change it as you
like, and delete it from its settings when you are done. If you ask again, you
get the one you have; once it is deleted or archived, you get a new one. In a
shared workspace you need the right to make projects.

| From | |
|---|---|
| REST | `POST /api/v1/projects/sample`, with `{"org": "field-lab"}` or `{}`; answers `{"project": "Sample_project_7", "created": true}` |
| Python | `vf.sample_project()` |
| Command line | `visiofirm sample` |
| Assistant and MCP | ask for a sample project; the tool is `create_sample_project` |
