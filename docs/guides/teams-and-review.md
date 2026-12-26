# Teams: queues, claims and review

In a shared project -- one owned by a workspace rather than a personal
workspace -- the work can be handed out, worked through in a queue, and
checked by a reviewer before it counts as done. Nothing here is needed to
annotate alone: a personal project never shows it.

It covers image projects. Video projects keep their own flow.

## Where an image stands

Every image has a **stage**, shown in the editor's info strip and in the image
browser's *Stage* column:

| Stage | Means |
|---|---|
| *New* | Nobody has worked on it |
| *In progress* | Someone saved a draft |
| *Submitted* | Its annotator is done; it waits for a reviewer |
| *In review* | A reviewer has it open |
| *Rework* | A reviewer sent it back, with an issue saying what to fix |
| *Done* | Finished: approved, or submitted where nothing is reviewed |

Approve in the editor is the submission: the button reads **Submit** in a
shared project, and **Approve** when a reviewer has a submitted image in front
of them. An image whose annotations came with an import is done already.

## Handing images out

Select images in the image browser, then **Assign**: pick one or more people,
whether it is to annotate or to review, and whether to **share them out**
(each person gets a fair share) or give each person all of them. **Back to the
pool** takes the selected images away from whoever had them. Assigning
replaces the open tasks of that kind on those images. Once one person submits
an image, anyone else given it has nothing left to do on it.

The *Assignee* column shows who has an image; a review task is in purple.
Owners and editors can be given work; viewers cannot, nor can anyone who
does not see the project when it is private. Assigning needs the
review permission, which owners and editors have unless a plugin says
otherwise.

## Your queue

The image browser's **My queue** filter lists what is yours to annotate, with
a count; reviewers also get **Needs review**. While images are assigned to
you, it holds those, the ones you have begun, and the ones sent back to you for
rework. Once those assigned are done, or when none was, the pool follows: the
images assigned to nobody, that nobody else has open. *Needs review* has all
that waits for a reviewer, whether or not some of it was assigned to you.
The API, the SDK, the command line and the agent tools count and hand out the
same queue.

Open an image from a queue and the editor works through it: **Submit & next**
(or **Approve & next**) saves and opens the following task, and **Next task**
jumps to it at any time. The editor's info strip shows the queue you are in.
The *Next* order picker beside **Next task** can also rank the queue by
suggestion uncertainty — *Least confident*, *Smallest margin* or *No
suggestions above* a confidence — so active learning chooses what to label
first. What is assigned to you and rework still come before; what you have begun
is ranked with the rest. See [Model runs and evaluation](evaluation.md#uncertainty-ordering-active-learning-lite).

## Claims: who is on an image

Opening an image you can work on **claims** it, softly: the editor renews the
claim every two minutes while the image is open, and gives it up when you
move on, go back to the image browser or close the page. A claim lapses ten minutes after its last renewal.

A claim tells the others someone is on the image -- the editor shows *Ada is
editing*, the browser's *Editing* column a badge -- and keeps the queues from
handing the image to someone else. It never stops anyone saving. Looking at a
done image, or one waiting for someone else, claims nothing.

## Skipping

**Skip** in the editor's bar passes on an image, with a reason that is posted
as a comment on it. Where a skipped image goes is a project setting:

| Setting | A skipped image |
|---|---|
| *Comes back* | returns at the end of your queue, after the rest of it |
| *Goes to others* | leaves your queue; the others still get it |
| *Leaves the queues* | leaves every queue, until it is assigned to someone |

*Skipping needs a reason* makes the reason required.

## Review

With review on, a submitted image waits in the reviewers' **Needs review**
queue. Opening it puts it *in review*. The reviewer then:

- presses **Approve**: it is done, and they are its reviewer;
- or presses **Send back**: pick what is wrong (*wrong class*, *missing object*,
  *extra object*, *inaccurate shape*, *other*), say what should change, and
  press **Send back** again. The comment becomes an issue on the image, and the
  image goes to rework.

Where an image sent back goes is a setting too: back to whoever submitted it,
to someone else, or to nobody, for the reviewer to fix: their approval then
makes it done. The API can also send it to a named person.

A reviewer does not review their own submissions unless *Review your own
work* is on. Approving an image that waits for a reviewer counts only from
someone who may review it; anyone else's approval leaves it waiting.

### Several annotators per image

With **Annotators per image** above one (on the types that compare passes,
see [Several annotators](multiple-annotators.md)), each person's queue serves
the images that still need a pass from someone, and your task is your own
pass. The image is submitted once enough passes are, and then always waits
for a reviewer to compare and merge them; a reviewer approving the final
annotation is that merge. With review off, someone who made one of the passes
may merge them too. A rejection reopens the passes.

In a shared project you can also annotate your own pass with one annotator
per image: submitting it submits the image, which waits for a reviewer to
merge your pass into the final annotation.

## Issues

An **issue** is a comment that says something is wrong, under a category. In
the comments panel, switch *Comment* to *Issue*, pick the category, and
optionally **Pin to the image**: the next click on the image places it, and a
numbered dot marks it there. Issues are resolved like any thread.

An image that was **sent back** opens with the reason in view: the right panel
stands open on the comments, and what the reviewer wrote is at their top.

The agents' review flags show among them, and resolve the same way. The image
browser's *Issues* column counts the open issues and flags on each image.

## The settings

*Project settings*, **Team workflow**:

| Setting | Default | |
|---|---|---|
| Annotators per image | 1 | Each annotates their own pass; more than one needs a reviewer to merge |
| Review | Off | *Off*, *A sample* (a share of images, the same ones after rework) or *Every image* |
| Sample | 20% | With *A sample* |
| Review your own work | Off | |
| A skipped image | Comes back | |
| Skipping needs a reason | Off | |
| A rejected image | Same person | |
| Task limit | None | Images one person may submit in the project; their queue then stays empty |

## From code

| | |
|---|---|
| REST | `POST /projects/{name}/assignments`, `GET /projects/{name}/queue`, `POST /projects/{name}/queue/next`, `POST /projects/{name}/images/{file}/claim`, `.../release`, `.../skip`, `.../review`; `GET /projects/{name}/images?queue=annotate` and `?stage=rework`; `GET /projects/{name}/comments?kind=issue`; the settings' `workflow` |
| Python SDK | `project.assign(images, to=[...], split=True)`, `project.queue().next()`, `project.next_task()`, `image.claim()`, `image.skip(reason)`, `image.accept()`, `image.reject(reason, category=...)`, `project.comment(file, text, issue="missing_object", at=(x, y))` |
| Command line | `visiofirm assign a.jpg b.jpg --to ada --to tom --split`, `visiofirm queue [--review] [--next] [--order least_confident|margin|no_predictions_above]` |
| Assistant and MCP | `assign_images`, `next_task`, `claim_image`, `skip_image`, `review_image`; `list_comments` and `add_comment` take issues |
| Events | `image.assigned`, `image.submitted`, `image.accepted`, `image.rejected`, `image.skipped`, `issue.created`, `issue.resolved`, `issue.reopened` |
