# Changelog

## 2.0.1

- **Photos that a phone stores on their side are upright everywhere.** A camera writes into the file how it is to be turned (the EXIF
  orientation), and browsers do so. VisioFirm did not: it gave a photo of 3000 x 4000 pixels as 4000 x 3000, models got it lying on its side and
  put their boxes elsewhere, and exports divided by the wrong side. Size, models, one click, text reading, depth, search, what the assistant sees,
  crops, masks and the numbers in every export are now those of the picture as you see it. The files themselves stay as they are.
- **The sizes of pictures already in a project are corrected by themselves** after the upgrade, while VisioFirm runs. What people drew was right
  and stays. What models found on such photos before was for the picture on its side, and nothing tells it from what people drew: the log names
  the projects, run the model on them again. Label maps are turned with their picture; depth maps of such photos are made again when asked for.
- **Export again what has such photos in it**: YOLO and Label Studio files, masks, and the sizes in COCO, Pascal VOC, CVAT, LabelMe and PAGE-XML were wrong.
- **An import refuses labels made for the picture on its side**, where the file gives its size, and says so. They were put in the wrong place.
  This holds for exports of 2.0.0 and before too: export those again.
- WebP pictures stay as they are stored: Chrome and Firefox do not turn them.
- **Saving on a branch keeps every annotation.** One sent with a confidence, by the API, the SDK or an AI agent, was counted as saved and left out.
- **The angle in KITTI exports was 90° off**, for photographs and 3D scans: `rotation_y` counts from +x, and VisioFirm wrote its yaw, which counts
  from +z. Export again what was exported before, or take 1.5708 (π/2) from the last number of each line. nuScenes exports were right.
- **Arabic text is read again.** RapidOCR needs the package `python-bidi` for it, which was not installed. If you do not install VisioFirm anew,
  add it: `pip install python-bidi`. A package that a model misses is now named in the message.

## 2.0.0

- **A dark theme**: **Settings > Display > Theme**, and the editors' **Display** menu, have *Light*, *Dark* and *Like my computer*.
  Every open tab follows at once. `PATCH /me/preferences` takes it as `theme`.
- **An open menu or panel stays in the window** when the window changes, as when a phone is turned.
- **Small windows**: every page fits a phone from 360 pixels, and a page at 200 %. The picture keeps its height in the editors, which scroll
  where all does not fit; menus and panels stay inside the window, and whatever scrolls can be scrolled with the keyboard. In Safari an open
  project menu lay under the next row.
- **A long class name on a card** ends with "…" and leaves room for the next class, which was out of sight.
- **The image browser shows what is there**: cards are as tall as the fullest one needs, classes have their colours, and the answers to choice
  fields are coloured tags without a column made for them. The list leaves out built-in columns nobody has a value for until you choose
  columns, and keeps the filename in sight. Models go by their names. Images and `query_images` have the final answers as `fields`.
- **Compare has a larger picture**, and shapes that lie on one another share an outline in everybody's colours, where the last hid the others.
- **Fields and tags belong to each person's own pass**: until a pass was first saved, the editor stored them in the final annotation, so that
  two people annotating one image were refused each other's saves and lost them from their pass. A merge fills the final fields that are
  empty with what most passes answered; `GET .../compare` gives it as `merged` for each field.
- **A video plays in Firefox and Safari**: it jumped to its first frame there and stayed.
- **One click boxes an object in a sparse 3D scan**, as from a car: it gave a box of one centimetre, or said that only the floor was there.
- **A YOLO export that is not split can be trained**: `val` in its `data.yaml` is the training images then. It was empty, and Ultralytics stopped.
- **What is not installed says how to install it**: one click without its model answers `501` with `not_installed` and the command, and files no
  incident; the pre-annotation dialog offers Grounding DINO only where it can run.
- **A text line just drawn** is in the list at once, to type in, not only once the model has read it.
- **An address that shows nothing** (a project you cannot open, a mistyped address) answers a browser with a page and a way back, not with JSON.
- **After an upgrade, a 3D scan that the browser had kept** no longer has each new tab say "VisioFirm was updated: reload".
- **A click with the rectangle tool selects the shape under it**, as in a video.
- **A project's own ZIP makes the project again**: a new project looks into ZIP and TAR archives, lists the classes and attributes of the
  COCO and YOLO files in them, and takes them with one click; classes keep their numbers. `GET /uploads/{id}/annotations` gives them as
  `classes`, and `POST /projects`, `create_project()` and the assistant's tool take `attributes`.
- **An import brings back which images were checked and have nothing on them**: from an empty YOLO label file, and from COCO files of
  VisioFirm. They are done then. An image that has annotations keeps them.
- **An import says what it leaves out**: annotations of classes that the project does not have, and values of attributes that the class
  does not have or take. Files that lack the same are named in one line.
- **A class name with characters that no database can hold** (NUL, half of a surrogate pair) is read without them, by the look into
  an upload and by the import alike; one that has no others is `?`. The preview gave such names garbled and did not offer them.
- A class with a comma, a semicolon or a dot in its name can be typed in "quotes" where classes are entered.
- **An export says how many images it holds**, before and after: the dialog counts those annotated, those approved as empty and those
  left out, and a switch takes the images that nobody annotated too. The API has `unannotated` and `POST /projects/{name}/exports/contents`,
  the SDK `unannotated=` and `export_contents()`, `VFExporter` `unannotated=`, the assistant's `export_dataset` says `contents`, `visiofirm clone` has `--unannotated`.
- **Changed: images approved or done with nothing on them are in every export** of the live annotations, as empty ones. Until now they were
  left out without a word, and so a model never saw a picture that was checked to have nothing. Saved versions hold the images they did.
- **Changed: an export of one of several tasks leaves out images that only another task annotated**, also of a saved version. They went out as
  images with nothing on them, which nobody had said. Class numbers stay; a split of such an export can fall differently.
- With `unannotated`, COCO marks such an image `"annotated": false`, and YOLO gives it no label file: an empty one says that somebody looked.
- **The export dialog does not split the dataset unless asked to**; ten images became seven, two and one without a word.
- **COCO files name no licence.** Each said "CC BY 4.0", which nobody had chosen.
- **A track in a CVAT XML export ends where it ends**: CVAT holds a box until the next one, so it stayed to the end of the video, and
  through the frames where the object was away. The file says `outside="1"` there now; a skeleton's joints say `keyframe="1"` too.
  The import takes a skeleton with all joints outside for gone, as CVAT writes it. Not tried in CVAT itself.
- **The image has more room in the editor**: at 1440 by 900 a 4:3 image takes 54 % of the window, where it took 35 %. The strip
  is narrower, and the right panel is folded unless the project has attributes, joints or text to fill in. It no longer opens
  by itself when you select something, and stays as you leave it. On a phone the strip is one row and the panel lies under the image.
- **An image that was sent back opens with the reason**, at the top of the comments.
- **A list of the objects on the image**, in the right panel: class, colour, select, hide and lock, one by one. What is locked
  cannot be selected, moved or deleted by mistake. Hiding and locking are for your eyes only, and are not saved.
- **The address names the image that is open**: loading the page again opens it, and so does the link you send
  (`/annotation/<project>?image=<filename>`). Back goes to the grid.
- **A guided tour does not cover what you draw on**, also in a window of 1,024 pixels. On a phone the top bar fits: *Tutorial* is its icon there,
  and a tour no longer moves the page aside.
- **Small things in the editor and the grid**: the stage in the header is right after the last approval of a queue, and the
  queues are counted anew; a card says *1 issue*; the shortcuts say *Cmd* on a Mac,
  where clicks and the wheel take it now as well.
- **Share a project from where you are**: *Share* on its card, in the image and video editors and in its settings moves a
  project of yours to a shared workspace, picked or made there, and invites people into it, in one dialog. Who may not invite
  sees who the members are. Rights are as before.
- **A new server opens on *Create an account***, and registering signs you in. It asks for a username, an email address and a
  password; name and company can wait. `POST /auth/register` no longer needs `first_name` and `last_name`, and answers with a
  session and the way to the dashboard instead of the sign-in page. Sent from another site, it makes the account and signs
  nobody in. Who may register is unchanged ([security](docs/security.md#the-first-account-and-sign-up)).
- **An email address means its owner**: an account with somebody else's address as its username kept them from signing in by
  email, and got the roles and projects meant for them. A new username can be an address only if it is your own; accounts that
  have one already still sign in with it. Nobody can take an address that is somebody else's username
  ([security](docs/security.md#usernames-and-addresses)).
- **The server wants 8 characters for a new password** wherever one is set: only the page and the API did, so `visiofirm users add`,
  `users passwd`, the setup wizard and a form sent without the page took shorter ones. Existing passwords go on working.
- **A sign-in form sent from another site is refused** when the browser says so (`Sec-Fetch-Site: cross-site`): it could have a
  visitor work in somebody else's account unawares.
- **A new project is private unless you choose otherwise**: with *All workspaces* in the top bar, a shared workspace could be
  preselected, and its members saw the project.
- **What projects belong to is called a workspace everywhere**; pages, messages and help also said *organisation*. The names in
  the API and the SDK stay (`org`, `organisation`), as do the addresses.
- **A field or an attribute takes a name, a type and its values**, and one *Save*, which stores it; the other settings are
  folded under *More settings*, and shown when in use. Beside other unsaved changes it waits for *Save changes* with them.
- **The menu of the project settings marks the section you read**, and stays under the pointer when you choose from it.
- **Images with suggestions only are listed as *With suggestions***, not *To review*, which was easily taken for *Needs review*.
- **The command palette opens over the image browser too** (`Ctrl+K`), and *Skip to the images* is the first stop of the Tab key.
- **Your edits save themselves, on images and in videos**, as a draft about a second after the last one and when you leave the
  image or the page; a reload loses no work any more. A draft approves and submits nothing. **What is approved, or a pass you
  submitted, waits for your own *Save***: a nudge while you look at it changes nothing. In 3D and on label maps, where
  drafts were saved before, this is new too. An image whose save has not come through has a dot in the strip. *Autosave* was off until you turned it on, and saved only when you left an image: it is **on for everybody
  now**, and can be turned off in the settings. In the API, `autosave` of `/me/preferences` is `true` by default.
- **Drafts of an image by the same person, one soon after another, are one line in its history**, also those saved through
  the API. **Webhooks hear of them once**: `annotations.saved` with `reviewed: false` comes up to 30 seconds later, with the
  last count. An approval is told at once, as before. For plugins the event of a draft that goes on from the last says
  `goes_on`. The frames of a video, as `GET .../videos/{id}/frames` lists them, say whether they are `reviewed`.
- **A wrong click in a polygon, a polyline or a pose can be taken back**: <kbd>Ctrl</kbd>+<kbd>Z</kbd> or <kbd>Backspace</kbd>
  takes the last point; <kbd>Ctrl</kbd>+<kbd>Z</kbd> removed the shape before it. **<kbd>Enter</kbd> finishes the shape and
  <kbd>Esc</kbd> drops it**, on images and in videos; <kbd>Esc</kbd> finished it before. Undo brings a dropped shape back.
- **<kbd>Delete</kbd> removes the selected point of a polygon, a polyline or a pose**, and not all of it; so does
  <kbd>Alt</kbd>+click.
- **The handles of the selected shape can be dragged with a drawing tool in hand**; it drew a stray box or point.
- **The picture is moved by dragging empty ground with *Select***, or with <kbd>Space</kbd> held under any tool.
- **A video opens with its first class picked**, as an image does: the first box you drew was thrown away with *Pick a class
  first*. A click on the class in hand keeps it; it used to let go of it.
- **Two models that load at the same moment no longer spoil each other**: about one load in a hundred ended with *Could not load …:
  NotImplementedError*. They load one after the other now; a download keeps nobody waiting.
- **`visiofirm push`, `create` and `uploads` name each file the server refuses**, with the reason, and end with exit code 1; `push`
  said *Pushed 0 of 1* as a success. In the SDK, `import_files` has them all, and a project just created in `refused`.
  Files whose name the project already has are counted, and are no failure: you can push a folder again. The API marks them `taken`.
- **Whoever may annotate can add classes on the settings page**, as in the API: where a plugin gives roles, the page let only
  owners. Changing the classes there are stays with owners. The API tells both beforehand: `class_lock` and `class_add_lock`.
- **The bulk panel offers what the server lets you do**: where a plugin gives roles, *Assign*, *Accept suggestions*, *Reject
  suggestions* and, where images are reviewed, the status *Done* are for reviewers. Without a plugin nothing changes.
- **So do the buttons beside it and in the video editor**: *Accept suggestions* is there for reviewers, *Pre-annotate* for who
  may annotate. Viewers had both, and the server refused them.
- **The previews of the project types are new**, smaller, and made of pictures whose authors and licences are known; they
  are listed in `static/img/CREDITS.md`. The films about VisioFirm are 24 now, on the documentation site.
- **A note never covers the open assistant**: *Added 12 suggestions* lay over its input and its *Approve* and *Reject*
  buttons. It stands beside the assistant now, or above it in a narrow window.
- **Nor the controls of an editor**: in the image, 3D and video editors a note stands over the picture, beside its tools. In a
  small window it lay over the bar with *Approve* or the side panel, or partly outside the window; in a video over the timeline.
- **Nor the buttons of a dialog**: a new account that opened *Pre-annotate* found *New here?* over *Cancel* and *Run
  pre-annotation*. While a dialog is open, notes stand under it and the dialog makes room for them.
- **The card of ready-made detectors is called *Pretrained***, not *Pretrained (COCO)*: some of its models were trained on
  Objects365 or Open Images V7. The menu groups them by data set, as before.
- **The dashboard shows what the assistant did**: a project it made was missing until you loaded the page again.
- **A full disk on the server is said as such**, whatever you were doing: starting an upload or saving on SQLite was an
  *unexpected error*. The API answers 507 (`insufficient_storage`), a job and the assistant say it in words, and the
  editor shows *Server disk full · will retry* and keeps your work. A pre-annotation stops there instead of leaving out
  image after image.
- **An image with too many pixels is refused as too large**, with the limit of 178,956,970; it was called *not a readable
  image*.
- **A very thin image can be drawn with its boxes** (`/render`, and the assistant's look at it): one of 3000 by 1 pixels
  was an unexpected error.
- **The similarity filter finds images by a description**: it asked for a score of 0.3, which a text hardly ever reaches,
  and so found none. For a text you choose how many of the best images to keep, 20 to begin with; for an example image it
  is a minimum score as before.
- **And shows the best match first**: the images were the right ones, but in upload order. The sort says *Best match* while
  such a rule is on, and *Next* in the editor follows it; an order you pick yourself stays. The API, the SDK and the assistant
  answer in the same order when you give none (`order=-similarity`).
- **Plugins are told what somebody is about to do** with a project's files, exports and settings (`media`, `export`,
  `settings`; [architecture](docs/architecture.md#plugins)), from the page, the API, the assistant, MCP and jobs that waited. What a
  plugin refuses, the pages do not offer. Without a plugin nothing changes.
- **`?ref=` on a request that has no use for it means nothing**: it let a write to `main` pass as one to a branch where
  a plugin protects `main`.
- **Deleting annotations on more than one image in one step takes the right to review**, as turning suggestions down does;
  the frames of one video count as one image. Owners and editors have it. **A token for *Read and annotate* does not**: it
  is refused (403) where it could delete, clear or empty many images at once, and still can one image at a time.
- **A bulk status does not take a reviewer's place**: where images are reviewed, setting many to *Done*, or moving those
  that wait, takes the right to review and somebody else's work, as reviewing one image does.
- **Setting splits and deleting a tag** are changes of the project's settings to a plugin with roles.
- **Where a plugin protects `main`, a batch, a commit and the assistant's save reach a branch**; only the save of one
  image did.
- **The pages offer what the server will let you do**: they went by your role in the organisation, whatever a plugin had
  given you on the project. If a rule keeps you from annotating, the editor says which. A viewer's page has no
  *Delete* button any more.
- **The webhooks of an archived project cannot be changed**, like everything else of it (409).
- **Deleting a project deletes its files in the object storage** that a plugin brings; they stayed there. If the storage
  does not let go of all of them, the project stays, archived, with 503, and is deleted when you ask again. Files outside
  the project's own folder stay, and the log names them. The command line and scripts open the storage for it too.
  Images are not deleted while the storage could not be opened.
- **What did not become part of a project leaves the storage again**: the files of a creation that failed, or of an
  upload that did. While the storage does not answer, that waits for the next start.
- **Deleting an image keeps its file while another project names it.**
- **An image imported from a folder is as old as its import**; it kept the date of its file, so a rule on how long images
  are kept could take one that had just come.
- **The assistant's question says who asks**: VisioFirm, or a rule of your organisation. And *Edit the guide* is there only
  for those who may.
- **The menu of the administration stays in view** on a long page; it left with the first screen.
- **While a video plays, each box is on its own picture**, also on a busy computer: a frame could show the boxes of the one
  before it for a moment.
- **Accepting, deleting or exporting everything of a project that was just imported** does not depend on how PostgreSQL
  guesses its size: now and then it compared every object with every image.
- **With separate workers, the dialog offers what the workers have**: models, OCR engines and GPU. The server listed its
  own, so beside a worker with every model it said *None installed*. While no worker is there it says so. `GET /models` and
  `/devices`, the SDK and the assistant answer alike; `?on=server` tells what the server itself can run on one image.
  3D scenes need their extra where they are converted, no longer on the server too.
- **A worker started with Docker Compose has every setting of the server.** It lacked the secret key among others, so
  with a key in `.env` the webhooks of its jobs could not be signed and failed. A worker now starts once the server is
  up, which after an upgrade moves the database first; it has 5 minutes to end its job when it is stopped, and is no
  longer shown as unhealthy.
- **Behind nginx on another port than 80** signing in led to an address without the port. If you copied our
  configuration, put `$http_host` where it has `$host`.
- **`docker build .` gives the platform image**, as the guide says; it gave the one with the models. Both contain the licence.
- **Two servers that start at once on one new volume** use the same secret key.
- **The SDK says when a refusal comes from a 1.x server**, which does not know the fields of 2.0.
- **What needs a picture says that a 3D scene is none**: drawing its boxes on it was an unexpected error.
- **A YOLO model on an install without extras** names the extra that brings all it needs, `visiofirm[ultralytics]`.
- **The counts of the image browser follow your work**: after *Approve*, or a first draft, *Annotated*, *With suggestions* and
  *Not annotated* are right at once, without a click on a filter. The images shown stay where they are.
- **The side panel stays folded** when you fold it: it was open again on the next page.
- **What the assistant stores shows on the page**, whatever tool it used: a 3D box it lifted from a picture, for one, went
  untold. A pre-annotation it started is followed in the corner of the page, as your own are.
- **The 3D box panel names the class the box has**, also after it gets another one, by you, by *Undo* or by the assistant.
- **Only detectors are offered for boxes**: a model that reads text stood in the list, and was picked for you. The
  `yolov8x-pose-p6` model is offered for keypoints, where it belongs.
- **An evaluation says how many of its images have no suggestion from the run**: if the run did not go over them, their
  objects count as missed all the same. The page, the API (`without_predictions`), the SDK, the command line and the
  assistant tell it, for the baseline too.
- **Pages and the assistant call a project by its name**, `Street Scenes`, no longer by its folder, `Street_Scenes`.
  To delete a project you type its name as you know it.
- **Times are right in every time zone.** With SQLite many times were sent without their zone, and the page read them as
  the reader's own: a flag just raised was *1 h ago* in Paris. Every time in the API now ends in its zone, on both databases.
- **A class's name has 255 characters at most, everywhere**: a longer one was an unexpected error when a project was
  created or a class added, and as a label SQLite kept what PostgreSQL could not. Both answer 422 with the name now; an
  import says which class of the file it left out. A longer label that is there already stays readable, savable and exported.
- **An LLM endpoint that does not answer** is no error of VisioFirm's: *Test* says why, with `ok: false` and `reason`,
  the list of its models answers 502 `endpoint_failed`, and administrators get no incident. An API key with a
  character that cannot be sent is refused when it is entered.
- **What a request has wrong is said in words**, where it was an unexpected error: `null` for a value that has to be there
  names the field, a click without a point and a `crop` that is no rectangle answer 400, and a click or a box where a
  scene or a depth map has nothing answers 422 `nothing_there` with what to do. A body that cannot be read, an unknown
  address and a wrong method answer in the shape of all other errors.
- **An imported pose keeps its box** when its picture is saved from the page: a box larger than the joints, as COCO has it,
  shrank to them. It goes round the joints once one is moved.
- **`visiofirm projects show`, `archive`, `unarchive` and `delete`** take the name a project is shown with too, not only
  its folder's. Where two are called the same, they ask for the folder. `delete` names both before it deletes.
- **Pre-annotation from the assistant** and `detect` keep what is 0.2 sure or more, as the page and the API do. It was 0.25.
- **`create_project(tasks=[...])`** of the SDK takes dicts as well as `TaskCreate`.
- **What you answer in the first setup holds at once.** The first account and the first server still went by the
  settings of before: with PostgreSQL chosen, all of that first session was stored in SQLite and seemed to be gone at
  the next start. If that happened to you, it is still there, in `visiofirm.db` in the cache folder:
  `visiofirm config set database_url=` goes back to it. A database password with characters such as `@` or `/` works there too.
- **A session that ends while you work** loses nothing: the page says so, you sign in again in a new tab, and
  it goes on with the very save, picture or form it was at. Put off, the save chip says *Signed out · not
  saved*; and another account that signs in meanwhile saves nothing of yours. A page opened without a session
  leads to the sign-in page and back, where it showed the API's error; a wrong password keeps the way.
- **An open page works for the person it was made for**: if somebody else signs in on the same browser, every
  request, upload and form of the page is refused before anything is read or saved (`another_account`), and
  the page says who is signed in now, keeps the work and offers to sign in again.
- **A class named `.` or `..` no longer endangers its project**: the browser read *delete this class* as *delete
  this project*, already when the settings only asked how much uses it. Such a request is not sent any more.
- **Any class can be renamed and deleted**, also one whose name has a slash in it, such as `and/or`, or is only dots.
  The settings page and the SDK name it in the body, `POST .../classes/rename` and `.../classes/delete`; the
  addresses with the name in them stay, for names that fit there.
- **Text with a broken character** in it (half of a surrogate pair) answers 422 `invalid_request`, no longer an error.
- **A model run shows a weight file by its name**, no longer with the folders of the server; runs of before too.
- **Pages stand alone in their window**: no page that opened VisioFirm, or that it opened, can move it to
  another address. **This breaks embedding**: no other site can show VisioFirm in a frame any more
  (`Content-Security-Policy: frame-ancestors 'self'`, `X-Frame-Options: SAMEORIGIN`), and no setting allows
  it. Who shows it inside another page links to it instead.
- **A wrong current password** given to confirm a change of your account, and a passkey that is not known or
  not verified, answer 401 `wrong_credential`, no longer `unauthenticated`.
- **Apple's GPU is used from the page**: pre-annotation said *No GPU found* on a Mac and ran on the CPU. *GPU*,
  in the video tracker too, is now the one the server has, NVIDIA's or Apple's: most models are two to four
  times as fast on it as on the CPU of an M5, with the same results. `GET /devices` and `GET /tracking` name it in `gpu` (`cuda`, `mps` or none).
  SAM 2.1 lost objects on Apple's GPU that it followed on the CPU, and does so no more.
- **EoMT for semantic segmentation**, two scene models beside UperNet and SegFormer, both MIT and with nothing
  more to install. `eomt-small-coco` knows 127 classes of COCO panoptic, is the quickest of the MIT models and
  the page's first choice; `eomt-large-ade` knows ADE20K's 150 and is the more exact one for them. If your classes
  are named as ADE20K names them, pick EoMT large or UperNet, which works as before.
- **A project's webhooks** name its organisation's subscriptions too, which hear it as well, in the settings
  page, `GET /webhooks?project=`, the SDK's `project.webhooks.list()` and the agents' `list_webhooks`: `scope` tells them apart.
- **A class renamed, merged or deleted by the assistant** or an agent reaches webhooks too, as `class.renamed`,
  `class.merged` and `class.deleted`: once for each change, whoever makes it. A merge that finds nothing to merge
  sends nothing.
- **A dry run of merging or deleting a class** is refused where the change would be: under a locked class list with
  409, without the right to change classes with 403, for a class the project does not have with 404, and for one in
  use with 400 unless `delete_annotations` is sent. It answered 200.
- **Options stand anywhere on the command line**: `visiofirm create Cars --type OCR a.png b.png` was refused on
  Python 3.11, and `a.png --json b.png` on every version. Before, between or after the names and files, options
  are now read alike by every command.
- **Video trackers that disappeared** with `visiofirm[all]`, `[ocr]` or `[ultralytics]`: these bring
  another OpenCV, which can overwrite VisioFirm's: CSRT, KCF and four others were gone without a word. `pip`
  cannot be told otherwise, so one more command is needed after the install; `visiofirm doctor` prints it, the
  *Track* dialog and `GET /tracking` (`opencv_missing`, `opencv_hint`) name what is missing. On a Linux without a
  desktop, where VisioFirm could not start at all, it says why, with the command. See *Getting started*.
  docTR, which brought that OpenCV, has an extra of its own now: `visiofirm[doctr]`, no longer in `[inference]` or `[all]`.
- **The `area` of a polygon in a COCO export** has the same digits on Python 3.11 as on later versions (73.50000000000001,
  not 73.5).
- **Tracking without naming a tracker** uses the best the server has: CSRT as before, or another where it is missing.
  In the API, the SDK, the command line and the agents' `track_video`, `tracker_type` has no fixed default any more.
- **A personal workspace has one member, from the command line too**: `visiofirm workspaces invite` put a second
  person into it, whom nobody could remove. It refuses, and one who is there from before can be removed.
  New is `visiofirm workspaces remove`. Changing a role there is recorded and sent as `member.role_changed`,
  no longer as `member.added`, and a change that changes nothing is neither.
- **For plugins**, provisional: a card of their own in a project's settings (`settings_panels`), and the rule that
  the labelling guide is read before anybody annotates (`guide_first`).
- **An upgrade under a running server** is taken up by the next page: no more *This page did not load
  completely* until a restart. A page that was open says once *VisioFirm was updated: reload*, and keeps
  what is not saved. While an upgrade rolls over several servers, a tab says it once too.
  **Reload the pages left open from 1.6.1 yourself**: they do not know to say so.
  Every answer names the server's version, as `X-VisioFirm-Version`.
- **New project by keyboard**: the project types, the templates and the suggested classes are one Tab stop
  each, with the arrow keys between them.
- **Whole tracks, from the timeline**: click the name of a track to split it at the current frame, merge it
  into another or give it another class. Undo takes it back from any frame. The names are in reach of the
  keyboard, and the rows scroll: a video with fifty tracks shows them all, and the picture keeps its room.
- **A track is split, merged, deleted or given another class in one step**: on every frame or on none, also when
  the connection breaks or the page is closed in the middle, where half of it could be done. A frame that a
  colleague saved meanwhile stops it, and nothing is changed. *Delete the track* is new. So are, for scripts,
  `POST .../tracks/{id}/split`, `/merge` and `/delete`, `etags` on `PATCH .../tracks/{id}`,
  `PUT .../videos/{id}/annotations` for up to 10,000 frames at once, the SDK methods and commands (`track-split`,
  `track-merge`, `track-delete`, `track-class`) and assistant tools of these names, and the event `track.deleted`.
  **Saving frames of a video now sends `annotations.saved`**, as saving an image does: one for each save, with
  `video_id` and `frame_number`, or for frames saved together how many they are, the first and the last.
  Undo of what the assistant did brings a track that went back with its values and its class.
  A track on more than 10,000 frames cannot be put back at once: the page says so before it is changed.
- **From a new project straight to work**: a project just made opens, instead of the dashboard; the export
  says to pick a format; and what one does with the pictures of a project is one row from 1024 px on.
- **Lists on every page say how they are**: model runs, evaluations, tasks, fields, schema versions,
  templates, passkeys, sessions, tokens, endpoints, webhooks and the audit log say that they load, that they
  are empty or that they could not be read, with a way to try again. So does the workspace menu.
- **My queue holds what you were given**: while images are assigned to you it shows and counts those, what
  you have begun and work that came back to you. Images assigned to nobody follow once those are done.
  **A change for scripts**: `GET /queue`, `POST /queue/next`, `GET /images?queue=annotate`, bulk actions with
  `queue`, and the SDK, commands and agent tools that use them, hold the same.
  The frames of a video are in no queue any more: a video is worked on as a whole.
- **A locked class list is locked everywhere**: saving a schema, a colour, a task, an undo, a merge and the
  assistant's tools no longer pass the lock of a governance plugin. The settings page says that the list is
  locked and offers *Ask for this change*, and an import names the classes that are not in the list. Plugins:
  `class_policy.LOCKS` takes one function that returns a `ClassLock`, and `CHECKS` is gone.
- **The label schema has one status**, *Saved* or *Unsaved changes*, and no older message beside it.
- **`visiofirm status`** no longer asks you to pull after your own commit from the clone.
- **One suggestion at a time**: select one in the image editor and accept or reject it with the buttons
  above the picture, or with `Y` and `N`; `U` goes to the next. The others stay, and one undo takes it back.
- **Save and Approve are two acts**: *Save* (`Ctrl+S`) stores a picture as it stands and leaves its
  suggestions alone, as in a video; *Approve* says it is done and has a key of its own, `Ctrl+Shift+S`.
- **One word for one thing**: *class* for what an object is, *suggestion* for what a model proposes. A
  suggestion is accepted or rejected; a reviewer approves an image or sends it back. Names in the API,
  the SDK, the commands and the files are as they were.
- **What a colleague accepted is not lost**: when two people had one image open, *Compare & merge* said that
  there was nothing new and the next save removed what the other had accepted, or made it a suggestion again.
  It now takes what they decided on what you left alone, keeps what you did where they did nothing, and where
  you both changed the same thing keeps both and asks. One undo takes the merge back. For videos and label maps too.
- **Undo does not go over a colleague's save**: it starts anew, and says so, when you come back to an image that
  somebody else saved meanwhile.
- **The Track dialog, the model runs, Compare and a video say how they are**: that they load, that there is
  nothing in them, or that they did not load, with *Retry* in their place. Y and N leave a suggestion the
  filter hides alone.
- **What you draw is selected**, rectangles, one-click objects and videos included, to adjust or delete at
  once. A class picked right after is for the next object, and changes the one just drawn no more.
- **The 3D box panel** is dragged by its head or moved with the arrow keys, folds, and is found again where
  you left it. It shows its numbers only while a box is selected, and begins folded where the window is so small
  that it would stand over the middle of the scene.
- **Before a class goes**, by deleting it, by merging it or on a track, the question names the class and says how many
  objects are deleted or get the other one. *Keep mine* and *Keep theirs* say what was kept, and undo in a video says
  when a frame has nothing more to take back. Fields that do not load are said once.
- **Small windows**: from 1024 px on nothing is cut off. The picture keeps the most of the image editor, the
  settings of a label map are under it, not over it, and the controls of a video are one row.
- **Menus and lists say how they are**: models, OCR engines, depth models, comments and saves say that they
  load or that they did not, with *Retry*; a search that finds no class says so.
- **Class colours** given by default are unlike each other, twenty of them; a project that set no colours
  of its own shows the new ones.
- **A webhook for every model run that ends**: `preannotation.completed`, `depth.completed` and
  `tracking.completed` beside `ocr.completed`, each with what the run did.
- **Suggestions name the YOLO weight or the RT-DETR model** that made them: their `origin` is `model:yolo26n.pt` or
  `model:rtdetr-v2-r18`, where every one wrote `model:yolo` or `model:rtdetr`. So one that replaces what another
  suggested on several images needs the review permission, as with any other model. Older suggestions stay as they
  are. **The filter by origin takes a part of it**, so `model:yolo` finds both, in the page, the API and the
  assistant's tools. What accepts, rejects or deletes by origin takes the whole: there it is `model:yolo*`.
- **A steadier editor**: the picture no longer moves as unsaved edits are counted, and nothing flashes dark while a project opens.
- **One suggestion by its id**: accepting `annotation_ids` in the API and the SDK takes them however unsure
  they are; with no `min_confidence` given, those under 0.5 were passed over without a word.
- **A class picked is for the next shape**: opening a picture, or changing to
  another task, no longer selects its first shape, which a click on a class then
  renamed. Undo and redo keep the shape you selected and select no other, in
  videos too. A shape you select is still renamed, and the *Rectangle* tool lets go
  of it as the other tools do.
- **People who can only look** get no tool, button or handle that edits, in
  pictures, videos and 3D; they still open, play, zoom, and select an object to read its attributes.
- **Nothing refused is lost or in the way**: one track or frame of a video that
  the server refuses no longer stops the others from being saved; it is marked, with the
  reason and a way to it, and can be given another class there. An object that has to
  wait for it says so. Answers to fields, events and segments that were not
  stored count as unsaved, are sent again, and are asked about before you leave.
- **Fields, events and segments of two people**: when a colleague changed them since you
  opened the item, your edits no longer replace theirs by themselves. You are asked whether to overwrite
  or take theirs, and nothing is sent over theirs until you answer.
- **Two people on one frame of a video**: who saves second is asked whether to
  overwrite or take theirs, instead of replacing their boxes unseen. The other
  frames are saved meanwhile, and nobody is asked about their own work. If it was
  tracking or the assistant that added proposals there, the question says so.
- **"Overwrite" is over what you were asked about**, in pictures, videos and
  fields: a change that comes after the question is asked about again. In a
  picture it was written over unseen.
- **Deleting what is annotated on a range of frames** says how many objects go, after
  it has shown what others drew there meanwhile, and deletes these only.
  Where frames could not be saved first, it says that nothing was deleted; so do accepting, tracking and exporting.
- **A value set on a track, or tracked boxes accepted**, are no longer undone by a save made
  before the server has answered, or by an undo of something else.
- **Boxes on the picture they belong to**: a video goes to the times the server
  has of its frames, so what you see is what is tracked and exported, also where the
  rate varies. A box no longer runs one frame ahead while you scrub, and the
  last picture is shown of files that start above zero.
- **Ctrl+S from a text field** saves, with what you just typed in it.
- **A damaged or missing frame** of a video locks itself only: you step, scrub
  and play past it. Exports and tracking go on behind it as well, where they
  took the video to end there, and an export names the frames whose picture is damaged.
- **Every frame of an HEVC video shows its own picture**: going to one of the last frames before a keyframe,
  Chrome shows the keyframe instead; the server's picture is shown there now. What was drawn on such frames
  before may be a few pictures off, as many as the file has B-frames in a row: up to 8 in the files measured.
- **A video that the browser cannot play** opens too, as HEVC in some browsers or one whose beginning is damaged:
  the server sends its pictures one by one, and a note says so. So does one of whose frames the browser fails at some,
  as in some H.264 files, from the first of them on. HEVC with a damaged beginning opened in Chrome before, with its
  frames counted from the first whole picture: what was drawn on them there is as many frames too early as are damaged.
- **A video whose pixels are not square** was shown stretched, and its boxes were stored in the stretched size, while
  exports and trackers take the size that the file stores. All take that one now. Boxes drawn on such a video
  before are not changed, and may sit beside their objects, on the page as in exports: open these videos and check
  a few boxes. They are the videos whose picture looks narrower, or wider, than it did before.
- **A server that does not answer** no longer leaves *Saving…* on for good: after half
  a minute without a word the chip says *No answer · will retry*, it is looked up
  whether the save was stored, and the saves behind it go on.
  In pictures and fields too, a save whose answer was lost is no longer asked about as somebody else's.
- **A box dragged out of a video's picture** in one quick move, over the tools or beside it, is drawn.
- **The assistant does what you may do yourself, and no more**: `detect`, `detect_frame`, `find_similar` and a
  dry run of `set_schema` were open to viewers and read-only tokens, whom the API refuses them. **Viewers lose
  them, over MCP too.** Rejecting suggestions on more than one image (`discard_predictions`, `delete_annotations`)
  asks for the right to review; whoever may write may use `add_classes`, unless the classes are locked.
  The list of tools is in another order, by feature.
- **Only you approve what the assistant deletes or replaces.** `set_schema` and `add_field` removed fields and
  classes in use when the model itself said `confirm: true`; the panel now asks, and shows what would go.
  Over MCP and the API `confirm` works as before. An approval counts once, on any number of servers.
- **The assistant asks before it overwrites what Undo does not bring back**, not only before deleting: settings,
  the labelling guide, schema and classes, values and metadata, assignments, tracks, imports, and `track_video` and
  `run_preannotation` on named images, which replace other models' suggestions, and `estimate_depth` with `refresh`. What Undo brings back or what only
  adds runs unasked: suggestions, flags, comments, the next image, a new project, a batch run on the images without
  any. An organisation's rule that allows a tool still skips the question. One yes is enough for a field that drops values.
- **The assistant's `get_annotations` and `view_image` list the first 200** annotations and suggestions of an image,
  or `limit`, where they gave every one: 2.9 MB for 20,000 objects. `total` says how many there are. Over MCP too.
- **`GET /agent/tools` says `asks_first`**, true for each tool the assistant always asks about, the destructive included.
- **Undo keeps who approved an image** that was approved before and after; it cleared the name and set a new time.
- **An odd answer of a language model no longer ends the conversation**: token counts of any shape, an empty list
  of calls in another form and text in parts are read. A call whose arguments were cut short or are no JSON object
  runs nothing (it ran with none, on the whole project): the model is told, and can send it again. A character that
  cannot be stored made a conversation unreadable for good; those conversations open again.
- **A job that waited checks your right again when it starts**: one that a removed or disabled account, or
  somebody who is a viewer by now, had left in the queue ends as refused, and says why. Recomputing columns and
  converting a scene still run, as the project needs them.
- **The MCP server counts as an agent whatever key it has**, also an administrator's own and with `--no-session`: the
  administrator's tools need *Agents may use admin tokens*, and the audit trail names `mcp`.
- **An approval in the chat is answered by its person**: the route refuses (403) an MCP client's token, a request marked
  as an agent's, an application's token, a service account and a read-only token. In a service account's
  conversation the question lapses with the next message.
- **A revoked access token starts nothing more**: a job that was sent with it and still waits ends as refused.
- **A language model's answer that was cut off runs no tool**, also when it was cut before the first argument, and with
  any reason for its end that is not known as a complete one. A call that comes without any arguments runs only where
  the endpoint says that its answer is complete.
- **A message sent during a run is refused on every server** (409); another server started a second run beside it.
  After a server was killed in a run, a conversation takes messages again after a minute, by the database's clock.
- **Stop works on every server**, not only on the one that runs the conversation; a message sent before the step it is
  on has ended is refused (409). Another server marked the conversation idle, and a second run could then run a call you
  had approved twice. An approved call is marked before it starts, and is never run again by itself: if its result is
  missing, the model is told that it may have run. A run that was stopped or taken over while it worked out a question
  no longer asks it, and a question nobody can answer any more lapses with *Stop* or the next message.
- **`set_class_style(hotkey=null)`** clears a hotkey, as its description says. `set_meta` with `replace` and no
  `meta` is refused; it cleared the item's metadata.
- **A shape saved while its picture or video is read again** stays. When the assistant's
  changes, or boxes just accepted, came in at that moment, it could go from the page, and with the next save from the server.
  *Take theirs* no longer lets what you gave up come back, or a value just set on a track go,
  while the video is read. What has to wait for the server's answer to a save says so.

### Added

- **`visiofirm users enable NAME`** lets an account sign in again that was disabled, also when nobody is left who can
  do it in the administration pages. It is in the audit trail.
- **`visiofirm evaluate --evaluation ID` and `visiofirm evaluations`** say on standard error which scores were measured
  by an older method and are not to be compared with new ones, and the first how to measure them again.
- **A video's frame is not replaced unseen**: `PUT
  /projects/{name}/videos/{id}/frames/{n}/annotations` takes `If-Match` as an
  image's does, and refuses (412) when somebody changed the frame since. The tags
  come with `GET .../videos/{id}/annotations`; a frame without annotations has the
  video's `empty_frame_etag`. SDK `save_frame_annotations(if_match=...)`, tool
  `set_frame_annotations` with `if_match`.
- **The server's public address**: `VISIOFIRM_PUBLIC_URL`, for example
  `https://label.example.com`, is the address in invitation links, the MCP
  setup and passkeys, whatever address a proxy sends requests to. Passkeys made at another host
  name stop working once it is set. Plugins read
  it with `visiofirm.config.public_url(request)`. Unset, nothing changes.
- **Security: a class called `..` could cost the whole project** (1.6.1 has this too). Browsers take `..` out of
  an address, so asking in the settings what deleting that class would remove arrived as the deletion of the
  project, by way of a redirect, and was carried out when the owner asked. Three things hold it back now:
  - A request that changes something is no longer redirected for a slash at the end: it gets a 404 and
    changes nothing. `GET` and `HEAD` are led on as before.
  - Every `DELETE`, a plugin's too, refuses a query parameter it does not know (422) before it reads anything.
  - No new class, tag, branch or username is only dots, nor has a part between slashes that is. A class that
    has such a name still works. Rename it by merging it into a new name (`POST /projects/{name}/classes/merge`,
    which takes names in the body) or with the assistant's `rename_class`, which keeps its attributes too.
- **Stricter: estimating depth needs the right to write.** It stores the result, for one image or the whole
  project. Viewers and read-only tokens still see every depth map there is, its points and the boxes measured
  in it; for an image without one, the API, the SDK, `visiofirm depth`, a click with a 3D box and the tools now
  refuse them.
  The tool `estimate_depth` reads the map there is when no model is named, whichever model made it.
- **Stricter: what would remove suggestions on more than one image needs the review permission** (the `review`
  scope of a token), whatever it is called: `DELETE /predictions`, deleting or clearing annotations with the
  suggestions among them, a batch with nothing for the images it names, the bulk action, the SDK,
  `visiofirm discard` and the tools. The refusal says how to go on: `kind=annotations`, or `predictions=false`
  for `DELETE /annotations`, leaves the suggestions and takes the right to write alone. So does one image,
  and the frames of one video count as one. Saving what you annotated on many images still settles theirs.
  Pre-annotation of several named images needs it too where other models' suggestions would go; a run that only
  adds, or that replaces its own model's, does not.
- **A plugin's rules hold in the browser too**: a project that an authorizer refuses, or opens to somebody,
  is refused or opened for its pictures and videos as well as for the API. A check of the account
  (`account_checks`: accounts that were closed, allowed addresses) is made for pages, files, passwords,
  passkeys and tokens too, not for the API alone.
- **Who accepted an invitation** is named in the audit trail, with their address; it said that nobody did.
- **One slow request holds up nobody else**: signing a request in, and some eighty routes, waited for the
  database in the thread that answers everybody. While slow requests hold all the threads, `/health`,
  signing out, following a job and cancelling it still answer.
- **A large file may upload for longer than an hour**: the next upload anybody started deleted it. An upload is swept an
  hour after its last chunk.
- **An upload is put together once**: asked again, as a browser does after a time-out, `POST /uploads/{id}/files`
  gives the answer of the first time, or a 409 while the file is still being assembled. Two at once could leave
  a wrong file behind a 200.
- **The same request twice at once is no error**: a double click on creating a project or a template, registering,
  setting up two-step sign-in or changing a setting could answer 500 and file an incident. The second is now
  done too, or gets a 409 that says somebody else stored the same.
- **A plugin that refuses access says why**: an authorizer may return
  `Refused("...")`, whose reason the API, the pages and the SDK show in place of
  "Your project role does not allow this". A project that somebody may not see
  stays "not found" for them, also when a plugin refuses.
- **A limit on wrong passwords and codes**: after a few, each further one doubles
  the wait before the next, counted in the database by account and by address,
  at sign-in, at the second step and wherever the password is asked for again.
  Nothing is locked for good: it replaces the lock of 15 minutes on two-step
  sign-in. A browser you have signed in on before is counted by itself, so other
  people's guesses do not make you wait there. The answers do not tell whether an account exists, and the audit
  trail records `user.sign_in_limited`. The API answers 429
  `too_many_attempts`, the SDK raises `TooManyAttempts`. Plugins use
  `visiofirm.accounts.attempts`. Migration `0027_sign_in_attempts`. See
  [Security](docs/security.md#guessing-passwords).
- **Guided tours**: *Tutorial*, at the top of the dashboard and of the
  editors, darkens the page and shows one control at a time with a line on what
  it does: your projects, labelling a picture, a video or a 3D scene, and
  reviewing and exporting. A step goes on when you have done it, or with *Next*;
  Esc or *Skip* leaves. A new account is offered the tour once. What was seen is
  in your preferences (`offer_tour`, `tours_seen`).
- **Sample project**: five drawings of a harbour, two labelled and three with
  suggestions to check, to practise on without a model or files of your own.
  *Try a sample project* on the empty dashboard, `POST /projects/sample`, SDK
  `sample_project()`, CLI `visiofirm sample`, and the tool
  `create_sample_project`. Asked for again, it opens the one you have.
- **Keyboard**: every action of both editors comes from one list
  (`visiofirm/shortcuts.py`), which the keys, the *Shortcuts* card, the
  tooltips, the command palette and the server's checks all read. **Shortcuts
  of your own** (Settings > Keyboard shortcuts): record a key, with conflicts
  refused by name and settled on the spot, reset one or all; `GET`, `PUT` and
  `PATCH /me/shortcuts`, the `shortcuts` preference, SDK `vf.me.shortcuts`
  (sync and async), CLI `visiofirm prefs shortcuts`. **Keys for classes**
  beyond 1–9: a letter or a digit, alone or with Shift, stored with the class
  and set on Tasks & fields, through REST, `class_schema(hotkey=...)` or
  the `set_class_style` tool. **Command palette** (`Ctrl+K`) over every action
  and class. **Attribute mode** (`A`) in both editors: Tab goes from object to
  object, the view follows, digits set the values. **The labelling guide in the
  editor**, opening on the first visit and after each change until it is
  acknowledged (`GET /projects/{name}/guide`, `POST .../guide/ack`, SDK
  `guide_status()`, `acknowledge_guide()`). **History pane**: the image's undo
  steps to jump between, and every change of its annotations, the bulk
  accepts, imports, API edits and merges too (`GET
  /projects/{name}/images/{filename}/history`, SDK `history()`). The video
  editor gains redo, duplicate, and field and attribute hotkeys. Migration
  `0022_keyboard`.
- **Days in your time zone**: the Analytics page, the admin console's *Usage* and
  *Overview*, and the *Updated* filter count days from your own midnight, over
  clock changes too; they used to mix the browser's days with UTC's. `tz` (an
  IANA name, UTC by default) on `GET /projects/{name}/analytics`,
  `/admin/usage`, `/admin/overview` and the `updated` filter rule, the SDK's
  `analytics()`, `admin.usage()` and `admin.overview()`, the
  `project_analytics` tool, and `--tz` on `visiofirm analytics` and
  `visiofirm admin overview`.
- **A run can be evaluated on the images you approved**: what each run predicted
  is kept (`run_prediction`, migration `0023_run_predictions`), whatever people
  then accept, correct or discard. Images no one has annotated or approved are
  left out and counted (`unannotated`) instead of reading as false positives.
- **Every option from every interface.** The SDK reaches every API route and
  option, and the agent and MCP tools every SDK method and argument; what one of
  them leaves out has its reason written beside the test that checks it
  (`tests/test_sdk_routes.py`, `test_sdk_tools.py`). The command line covers the work done from a
  terminal, checked the same way.
  - *Python SDK*: `AsyncClient` has every method and argument of `Client`; both
    are written from one source (`tools/sync_sdk.py`). New: `Client.sign_in`
    (a password sign-in, with two-step sign-in), `create_token`,
    `change_password`, `create_api_key`, two-step sign-in and passkey methods,
    `sign_out_others`, `suggest_project_name`, `client.assistant` (conversations,
    LLM endpoints, MCP setup), `admin.create_token`, `image_position`,
    `grid_view`, `set_annotation_style`, `depth_preview`, `point_cloud` and
    `scene_points` (numpy arrays), and `Video` objects that take answers and
    metadata. The options the API had and the SDK lacked: `draft`, `ref`,
    `origin`, `run_id`, `annotation_ids`, `if_match`, `task`, `device`, `hfov`,
    `up_axis`, `force` and others. Every field builder takes `default_from`.
  - *Agent and MCP tools*: organisations (`list_orgs`, `create_org`,
    `set_member`, `remove_member`, `invite_member`, `cancel_invitation`), final
    annotations (`save_annotations`, label maps included), your own pass of an
    image (`save_annotation_set`, `delete_annotation_set`), webhooks
    (`create_webhook`, `update_webhook`, `delete_webhook`, `send_webhook`), tasks,
    fields and columns (`update_task`, `delete_task`, `delete_field`,
    `update_column`, `delete_column`), `get_attributes`, uploads
    (`inspect_upload`, `discard_upload`), scenes (`convert_scene`,
    `set_scene_up`) and `get_server_info`. `accept_predictions`,
    `discard_predictions`, `delete_annotations` and `compare_annotations` take a
    `run_id`; `create_project` an `ocr_language`; `estimate_depth` every image at
    once, a `device`, the lens's `hfov` and a `preview`; `set_preferences` a
    `reset`. `set_frame_annotations` and `save_annotations` take `draft` (and
    `if_match`, `origin` and `ref` for images), `detect` a `task`, `mode` and
    `device`, `segment` a `mask`, `box3d` and `whole_object`, `lift_box3d` a
    `polygon`, `write_predictions` an `origin` and a `run_id`,
    `run_preannotation` a `device` and a `segmenter`, `track_video` an
    `output_type` and `bbox_padding_px`, `delete_annotations` a video's frames
    and `create_tag` `protected`. Anything destructive or that reaches
    outside is a dry run until confirmed, and no tool returns a credential
    ([what agents are not given](docs/guides/mcp.md#what-agents-are-not-given)).
  - *Command line*: `create`, `uploads`, `preannotate`, `accept`, `discard`,
    `evaluations`, `uncertainty`, `flags`, `comments`, `sets`, `compare`, `bulk`,
    `similar`, `depth`, `log-time` and `document`; `tasks --add`, `--update` and
    `--remove`, `templates --save` and `--delete`, `webhooks update` and `secret`.
  - *API*: `POST /webhooks/{id}/secret` replaces a webhook's signing secret;
    `POST …/annotations/batch` takes `draft`, `if_match` and `ref`; an upload's
    unfinished files are listed by name.

- **Prediction runs, evaluation and uncertainty**: every pre-annotation,
  detection, tracker, agent and import write is recorded as a `prediction_run`
  (kind, model, version, parameters, who, when, image/prediction counts and
  per-class counts), and predictions carry `annotation.run_id`. The editor's
  prediction filter picks a run, Compare's model participant picks a run
  (`?run_id=`), custom prediction columns are run-aware (`source.run_id`,
  `Column.prediction(..., run_id=...)`) and accept/discard filter by run.
  Evaluating a run against the Final set (`POST /projects/{name}/runs/{id}/evaluate`,
  `GET /evaluations/{id}`, listing routes) reports per task per-class
  precision, recall, F1, AP, mAP@0.5 and mAP@0.5:0.95, a confusion matrix with
  background, per-image TP/FP/FN counts, OKS for keypoints, temporal matching
  for video events/segments, classification accuracy, and OCR detection F1,
  CER, WER and per-language accuracy; `baseline_run_id` evaluates two runs side
  by side. Reveal predictions on demand is a project pre-annotation setting
  (`preannotation.reveal: "always" | "on_demand"`) hiding an image's
  predictions until a first draw or a *Reveal predictions* action.
  Uncertainty ordering (`GET /projects/{name}/uncertainty` and
  `POST /queue/next?order=least_confident|margin|no_predictions_above`, with
  `threshold`, `task`, `run_id`) powers a "label next by uncertainty" queue
  order in the editor. Pose pre-annotation uses YOLO-pose weights through the
  existing `[ultralytics]` extra. New **Runs & evaluation** page
  (`/projects/{name}/runs`) with run list, side-by-side metrics, sortable
  per-image errors, confusion matrices and saved evaluations; project settings
  link and reveal control; compare and editor run pickers; queue order picker.
  SDK `project.runs()`, `run.evaluate()`, `project.evaluate_run/evaluations/
  evaluation/uncertainty` (sync and async), `save_predictions(run_id=...)`,
  `next_task(order=...)`, `compare(run_id=...)`; MCP/assistant tools
  `list_runs`, `get_run`, `evaluate_run`, `list_evaluations`,
  `get_evaluation`, `uncertain_images`; CLI `runs`, `evaluate`, `queue --order`;
  migration `0019_prediction_runs`. New guide: *Prediction runs and evaluation*.

- **Data manager and analytics**: a structured **filter builder** in the
  image browser (class, attribute, tag, annotator, reviewer, status, stage,
  confidence, agreement, comments, size, origin, updated range, similarity,
  split, item fields, metadata; nested AND/OR groups), persisted in the URL
  (`filter=` JSON) and the saved grid view, compiled by one server-side
  compiler (`visiofirm/services/filter_rules.py` and `visiofirm/db/filters/`) that folds in custom
  column filters and works on SQLite and PostgreSQL. Sort by updated,
  confidence (min and max), agreement, uncertainty, objects and comments beside
  the custom columns. **Bulk actions on selected or all matching images**
  (`POST /projects/{name}/images/bulk`) as background jobs in the activity
  tray: assign, set status, accept or discard predictions, set split, tag,
  flag, export and delete. **Time tracking**: the editor reports active
  seconds per image visit (idle gaps above 60 s are not counted) to
  `annotation_time` (`POST /projects/{name}/images/{filename}/time`). A
  **project Analytics** page (`/projects/{name}/analytics`, `GET
  /projects/{name}/analytics`) shows per person images, objects, active time
  per image, prediction accept rate, reviews, agreement and accuracy (pass
  agreement), and per-day throughput, with CSV export; the admin console's
  **Usage** page gains active time and prediction accuracy. SDK
  `project.images(where={"filter": ...})`, `project.bulk(...)`,
  `project.analytics()`, `project.log_time(...)` (sync and async); MCP/assistant
  tools `query_images`, `bulk_images`, `log_time`, `project_analytics`; CLI
  `visiofirm analytics`; migration `0020_analytics` (`annotation_time`,
  `image.updated_at` indexed and `image.split`, with an `image.updated_at`
  backfill); exports keep bulk-assigned splits. New guide: *Analytics and time
  tracking*.

- **Interoperability formats**: CVAT XML 1.1 import and export for
  images (boxes, polygons, polylines, points, skeleton keypoints, object
  attributes) and video (persistent `<track>`s, skeleton tracks, per-track and
  per-frame attributes); Label Studio JSON import and export with regions as
  percentages, attributes in `meta.attributes` and `predictions` kept as
  predictions; LabelMe JSON (rectangle, polygon, linestrip, point) and DOTA
  oriented boxes. All are registered through the annotation-type registry
  (formats lists in `GET /annotation-types`, the export dialog and the task
  editor follow automatically); imports are detected by file content on the
  same upload path (`POST /projects/{name}/imports`). Round-trip tests cover
  the new formats and COCO/YOLO/OBB/pose/OCR.
- **Webhooks**: project- or organisation-scoped subscriptions to the
  curated event catalogue (`GET /webhooks/events`, covering annotations,
  predictions, workflow, comments and issues, classes/tasks/schema/columns,
  video tracks, OCR, versions, projects and organisation events; globs and
  `*` supported). Deliveries are JSON with `X-VisioFirm-Signature:
  sha256=<HMAC-SHA256>`, `X-VisioFirm-Event`, `X-VisioFirm-Delivery` and
  `X-VisioFirm-Timestamp`, sent on threads of their own, so that a receiver
  that is down or slow holds up no background job, each attempt by one process
  however many there are, retried with exponential backoff on transport errors,
  5xx and 429, timed out after 10 s, resumed after a restart, with a delivery log
  (status, attempts, response status and excerpt, error, latency, next retry),
  a synchronous `webhooks.test` event, redelivery, enable/disable, URL
  validation (http/https, no credentials or link-local/metadata targets) and
  secrets sealed at rest with `secretbox` (shown once). API:
  `GET/POST /webhooks`, `GET/PATCH/DELETE /webhooks/{id}`, `POST
  /webhooks/{id}/test`, `GET /webhooks/{id}/deliveries`, `POST
  /webhooks/{id}/deliveries/{delivery_id}/redeliver`, `GET /deliveries`;
  SDK `project.webhooks` (sync and async); read-only agent/MCP tools
  `list_webhooks`, `list_webhook_deliveries`; CLI `visiofirm webhooks`; a
  Webhooks panel in project settings and the admin console; migration
  `0021_webhooks` (`webhook_delivery`, project-scoped and sealed `webhook`
  columns). New service events include `track.created`/`track.updated`,
  `ocr.completed`, `schema.updated`, `response.updated`, `meta.updated` and
  `column.created`/`column.updated`/`column.deleted`.
- **Persistent video tracks**: a new `video_track` table gives every video
  object one identity across frames (`annotation.track_id`). Drawing a frame
  creates its track, the tracker, interpolation, *Accept tracked* and frame
  saves keep it, and the migration backfills existing videos by chaining
  `tracker.match` across keyframes. Timeline rows are per track. API:
  `GET`/`POST /projects/{name}/videos/{id}/tracks`,
  `PATCH /projects/{name}/tracks/{id}`; SDK `project.tracks(video_id)`,
  `track.set(...)`; MCP/assistant `list_tracks`, `create_track`,
  `update_track`, `set_track_attribute`; CLI `tracks` and `track-attr`.
- **Attributes on video, per track and per frame**: `scope: "track"` values
  live on the track and change every frame; `scope: "frame"` values live on
  each frame's annotation, edited for this frame, until the next change
  (default) or to the track end (`PATCH .../tracks/{id}/attributes`). The
  video panel shows both forms with the three choices; the timeline draws one
  lane per attribute as coloured segments whose boundaries drag. Interpolated
  and tracked frames inherit the per-frame values of the keyframe before them.
- **Keypoints in video**: a **Video Keypoints** preset (and keypoints tasks
  beside a shape task) with per-joint keyframes; interpolation is linear per
  joint (a joint hidden in both keyframes stays hidden, occlusion follows the
  earlier keyframe); Lucas–Kanade optical flow tracks each point and snaps to
  the next keyframe, spreading drift back; optional YOLO-pose through
  `[ultralytics]` associates detections to tracks by OKS. The canvas draws
  keyframed joints solid, interpolated/tracked ones hollow, and a ghost trail
  of previous frames; **Make keyframe** (`K`) and **Track points** sit in the
  object panel.
- **Video exports**: COCO video carries `track_id`, merged track/frame
  `attributes`, keypoints per frame and the skeleton in `categories`; MOT
  writes real track ids; `COCO_VIDEO` is available to Video Keypoints
  projects.
- **API, SDK, MCP, CLI for video tracks and keypoints**: `POST
  .../videos/{id}/tracking` takes `kind: "keypoints"` and methods `flow` and
  `pose`; `PUT .../frames/{n}/annotations` keeps `track_id`, `attributes` and
  `keypoints`; SDK `project.track_keypoints(...)`, `project.create_track`,
  `project.update_track`, `project.set_track_attribute`; CLI `track --kind
  keypoints --method flow`, `tracks`, `track-attr`; migration
  `0017_video_tracks`.
- **Fields, metadata and custom columns**: typed item fields
  (`number`, `count`, `text`, `choice`/`select`, `multi`, `boolean`/`bool`,
  `rating`, `date`, `datetime`) with required/min/max/pattern/`show_if`/
  hotkey/group/`default_from: meta.<key>` and counts derived from events
  (`must_match` or `suggest`); read-only item metadata from CSV/JSON upload
  sidecars or `PATCH /items/{id}/meta`; video timeline `event` and `segment`
  registry types with per-label attribute fields, stored by frame and exported
  in frames and seconds; server-side validation (blocking/warning, inline and
  `response:validate`) with ETags on item responses; versioned `project.json`
  (`GET/PUT /projects/{name}/schema`, `/schema/versions`) with impact preview,
  409 until confirmed, archive/map strategies and schema versions recorded on
  answers. Up to 10 custom grid columns per project (422 above), sourced from
  item fields, metadata, per-task/class counts, task/field agreement,
  aggregates over objects/events (including OCR text ratios) and prediction
  stats, materialised in `column_value` on every save inside the transaction
  and recomputed by a background job; `/images/page` gains `columns=`,
  `sort=col:<key>` and `filter=col.<key>__op=value` (consistent in
  `/images/counts`), with per-person visible sets in the saved grid view.
  Field agreement per type (exact choice, Jaccard multi, tolerance numbers and
  dates, ±k ratings, 1 − CER text) with weights per task and field, returned
  field-by-field and per task by Compare. Five built-in templates — *Driving
  scenes*, *Retail shelf audit*, *Medical study*, *Street multimodal* and
  *Count events in a video* (the pack-picks worked example) — plus save/copy
  as template and `GET/POST/DELETE /templates`; `POST /projects` takes
  `template`. Unified export extends `VISIOFIRM_JSONL` and `[parquet]` (now
  including video projects) with item fields, custom columns, metadata and
  timeline events/segments per item, plus `project.json` when present. SDK
  `visiofirm.schema` builders (`Number`, `Count`, `Choice`, `Multi`, `Text`,
  `Bool`, `Rating`, `Date`, `Event`, `Segment`, `Column.field/meta/count/
  agreement/aggregate/prediction`), `project.fields.add`, `project.columns`,
  `item.response/respond/meta`, `project.items(where={"col...": ...})`,
  `project.schema/set_schema/schema_versions/save_as_template/copy_schema_from`
  in synchronous and async clients; agent/MCP tools `get_schema`, `set_schema`
  (`dry_run`), `add_field`, `add_column`, `get_response`, `write_response`,
  `set_meta`, `query_items`, `list_templates`, `save_template`,
  `delete_template`, `create_project_from_template`, `export`; CLI
  `visiofirm templates|fields|columns|response`; migration
  `0018_schema_fields`. New guides: *Fields, metadata and custom columns*,
  *Templates*, *project.json reference*.
- **Tasks & fields UI**: the project settings' *Tasks & fields* page
  edits the versioned `project.json` in a Builder (tasks, item fields and
  each class's attributes/skeletons, with typed field dialogs, class/skeleton
  dialogs, agreement weights and `show_if`/`default_from`/`derive`) and a
  typed JSON tab, with `project.json` import/export, **Copy from project…**,
  **Save as template**, schema version history (read-only snapshot view) and a
  destructive-change impact preview offering *archive* or *map* through the
  API's 409 flow. A **Grid columns** table edits up to 10 custom columns
  (source picker for field, metadata, count, agreement, aggregate and
  prediction, format and flags) with an `N of 10` counter. The new-project
  page gains the template gallery (five built-ins + saved templates), a
  **Custom** entry and `project.json` import as a template. The image editor
  adds the **Fields** side-panel pane (editor columns, typed item fields,
  groups, `show_if`, hotkeys, metadata chips, inline errors), Tags chips in
  the bottom bar, a validation chip beside the save chip and blocking on
  Approve; the video editor adds event/segment timeline lanes and editors,
  <kbd>M</kbd>/<kbd>S</kbd>/<kbd>[</kbd>/<kbd>]</kbd>, the fields panel and
  validation on Save. The image browser adds custom columns to the picker's
  *Custom · N of 10* section, header-click sorting (`sort=col:<key>`) and
  typed header filters (range, choice chips, date range — date columns now
  compare ISO text for range ops) with removable filter chips and consistent
  counts. Compare adds per-task and per-field tables with weights. Playwright
  suite `e2e:fields` and a `date` column range filter API test.

- **Attributes on objects**: every class can ask for typed per-object values
  (`select`, `multi`, `bool`, `number`, `text`), with options, defaults,
  required flags, `track`/`frame` scope for video and `Alt+1`–`Alt+9` hotkeys
  for checkboxes. Values are stored as JSON on the annotation and validated on
  the server; the image editor's right panel shows the attribute form for
  the selected object; a missing required attribute blocks **Approve** with the
  field in view; a `text` attribute gives a free transcription on any object.
  A shared field engine (`visiofirm/core/fields/`, `static/ts/fields/`) serves
  attributes and later item fields.
- **Keypoints and skeletons**: a `keypoints` annotation type with a per-class
  skeleton template (named joints, edges, colours, left/right flip pairs; the
  COCO-17 person is built in as `coco17`), placed in template order with
  `O` occluded, `N` skip, `Tab` next and drag to edit; the panel lists the
  joints with V/O/N toggles, Mirror and copy/paste pose; optional YOLO-pose
  pre-annotation through the existing `[ultralytics]` extra.
- **Polylines and points**: `polyline` and `point` registry types, drawn and
  edited like the polygon tool and exported to COCO and CSV.
- **Exports and imports for the new vocabulary**: COCO carries `attributes`
  on annotations and `keypoints`/`skeleton` in categories, reads COCO
  keypoints and attributes; YOLO pose (`kpt_shape`, `flip_idx`) both ways;
  Pascal VOC `<attributes>`; CSV one column per attribute key; VisioFirm JSONL
  and Parquet carry object `attributes`.
- **API, SDK, MCP, CLI**: `GET`/`PUT /projects/{name}/classes/{class}/schema`,
  `attributes` and `keypoints` on annotation schemas, `attr.<key>=<value>`
  image filters; `project.class_schema(...)`, `Annotation.attributes`,
  `Keypoints`/`Polyline`/`Point` inputs in the sync and async SDK; MCP
  `set_attributes` and keypoints/attributes in `write_predictions` and
  `update_annotation`; `visiofirm schema CLASS [--set FILE]`; migration
  `0015_annotation_attributes`.
- **Image OCR**: a *Text recognition (OCR)* preset and a `text_region`
  annotation type (box, rotated box or polygon) carrying a transcription,
  language (BCP-47, with a project default), script, legibility (illegible
  exports as `###`), granularity and reading order; optional classes are entity
  types. The editor's Text lines panel lists the regions in reading order with
  an inline editor, confidence, a `< 0.80 only` filter, `Accept ≥ 0.90`, Enter
  to the next line and Alt+↑/↓ to reorder; the reading-order tool numbers
  regions by click; drawing a text box reads it at once. Full-text search in
  the grid filters (`?text=`) and the project's Text column; `GET
  /projects/{name}/text?q=` and `POST /projects/{name}/images/{file}/ocr`
  and `/reading-order`. Pre-annotation gains `mode: "ocr"` with local engines:
  RapidOCR (PP-OCRv5 ONNX, Apache-2.0) in a new `[ocr]` extra and the default,
  docTR through `[doctr]`, Tesseract when installed; neither EasyOCR nor
  Surya ships. Exports: COCO-Text v2, ICDAR 2013/2015, PAGE-XML, PaddleOCR
  labels and recognition crops, TXT, CSV, JSONL; imports: COCO-Text, ICDAR,
  PAGE-XML, PaddleOCR. Compare matches OCR regions by IoU and scores
  transcriptions by CER/WER, combining detection F1 with 1 − CER. SDK
  (`project.ocr()`, `image.text()`, `TextRegion`, `read_text`,
  `search_text`, `set_reading_order`), MCP tools (`read_text`, `ocr_region`,
  `search_text`, `set_reading_order`) and `visiofirm ocr`. Migration `0016`
  adds `annotation.text`, `reading_order`, `text_meta` (SQLite LIKE search;
  PostgreSQL trigram GIN index).
- **Several annotators per image**: in a shared project each member can
  annotate an image on their own pass, started blank, from the predictions or
  from the final annotation, and submit it. The editor's info strip has a tab
  for the final annotation, one for your own pass and one for each other
  person's, read-only. Blind mode, on by default and a project setting, hides
  the others' passes until you submit yours. Exports, versions and every tool
  still read the final annotation only.
- **Compare**: the submitted passes are matched object by object (agreed,
  label conflict, missing), scored with pairwise F1 into an agreement, with and
  without the AI's predictions, and a reviewer merges the result into the
  final annotation.
- **Comments**: a foldable right panel in the editor shows the image's details
  and its comment threads, with @mentions, replies and resolve.
- **Image browser columns**: pick, order and save the columns of the list
  (status, annotators, pre-annotator, agreement, objects, classes, comments,
  predictions, flags, reviewer and more), per person and per project; cards
  show the same fields, and the list header stays on screen. Cards per row can
  be fixed.
- API: `/projects/{name}/images/{file}/sets`, `/projects/{name}/sets/{id}`,
  `/projects/{name}/images/{file}/compare`, `/projects/{name}/images/{file}/comments`,
  `/projects/{name}/comments` and `/projects/{name}/grid-view`; events
  `annotation_set.submitted`, `comment.created` and `comment.resolved`. The
  Python SDK's `Project` and the assistant and MCP tools
  (`list_annotation_sets`, `compare_annotations`, `list_comments`,
  `add_comment`) follow.
- **Incidents**: unexpected errors from the server, background jobs, agents
  and browsers are grouped by where they happen into incidents, with their
  traceback, request, timing, project and the browser's last 20 actions.
  Tokens, passwords, credentials and e-mail addresses are removed before
  anything is stored. **Admin console > Incidents** lists and filters them,
  shows the detail, resolves, ignores and copies one as a redacted GitHub
  issue; a resolved incident reopens when it recurs on a newer release. Kept
  90 days and 50 events each, both settings.
- **Request ids**: every response has `X-Request-ID` (a proxy's own is kept),
  and every error answer carries `request_id`, plus `incident` for a `5xx`.
  SDK errors have `.request_id` and `.incident`; failed jobs carry
  `incident`, `request_id` and `error_code`.
- `visiofirm support-bundle`: a redacted zip of versions, settings, open
  incidents and logs for bug reports, also `GET /admin/support-bundle`.
- `visiofirm incidents list|show|resolve|ignore|reopen`, `client.admin.incidents()`,
  `/api/v1/admin/incidents`, `POST /api/v1/client-errors`, and the
  `list_incidents`, `get_incident` and `set_incident_status` agent and MCP
  tools.
- Optional exporters: `pip install 'visiofirm[sentry]'` with
  `VISIOFIRM_SENTRY_DSN`, and `pip install 'visiofirm[otel]'` with
  `OTEL_EXPORTER_OTLP_ENDPOINT`; `VISIOFIRM_TRACE_URL` links events to traces.
- **Python SDK v2** (`visiofirm.sdk`; `from visiofirm import Client` as
  before): answers are typed models; `project.images(where=..., order=...)`
  is a lazy page iterator with `first()`, `list(n)`, `len()` and slicing;
  `Client.from_env()` reads `VISIOFIRM_URL` and `VISIOFIRM_API_KEY` or the
  `visiofirm login` credentials; `export(fmt, to=path)` and
  `download_images(to=path)` stream to disk; `upload(..., upload_id=...)`
  resumes a cut-off upload; `with project.batch() as b:` writes many images
  per request; `Box` and `Polygon`; `progress=True` on uploads, exports and
  `Job.wait`; an `AsyncClient` on httpx. Reads and upload parts are retried
  with backoff on 502-504 and dropped connections; a write only when the
  connection could not be made.
  Errors carry `.code`, `.request_id` and `.incident`; `Stale` (a refused
  `If-Match`) and `Unreachable` are new. See the before/after in the
  [Python SDK guide](docs/guides/python-sdk.md#coming-from-16).
- API: `POST /projects/{name}/annotations/batch` saves annotations and
  predictions for up to 500 images in one request, checking every image and
  annotation before writing any. Every
  operation's id is its function name, and every route documents its 4xx
  error envelope in the OpenAPI schema.
- A parity test fails when an API route has no SDK method, an SDK method
  names no assistant tool (or why not), or the MCP guide and the tool
  catalogue disagree.
- **Save chip**: beside *Approve*, one control says whether the image in view
  is saved, has unsaved edits, is saving, was just saved, is waiting for the
  network or was refused, with *Retry*; a click lists the image's last saves.
  A save the network loses is queued and retried with backoff and when the
  browser comes back online; one the server refuses says why. A save is
  checked against the copy the page read (`If-Match`): when someone saved the
  image in between, it is refused and offers *Compare & merge*, which adds
  the objects they added beside your edits, or *Overwrite*. Leaving with unsaved edits
  asks first. Autosaved drafts, 3D box drafts, label-map strokes
  and the video editor's frames all go through it.
- **Activity tray**: pre-annotation, tracking, exports, downloads and imports
  run in cards, bottom right, with progress, counts (`30 / 48 images`), time
  left, *Hide* and *Cancel*, while the page stays usable. A job still running
  when the page loads gets its card back. A success goes by itself; a failure
  stays, says where and why, and offers *Retry*, the incident or request id
  with a copy button and, after the GPU runs out of memory, *Resume on CPU*.
- **Component kit** (`static/ts/ui`): select (combobox with type-ahead, a
  filter above eight options, groups, descriptions, disabled options that say
  why, chips for several values), checkbox and radio, tooltip (hover and
  keyboard focus, shortcut keys, a rich variant), confirm, prompt and alert
  dialogs, stepper, date range, colour picker and file drop. The image and
  video editors, the pre-annotation and export dialogs, the image browser and
  Compare use them throughout, and so does every other page: the dashboard,
  the new-project page, project settings, Settings (security, assistant,
  organisations), the workspace switcher, the assistant panel and the admin
  console, whose Incidents page picks its period on a calendar. A CI guard
  (`tools/check_native_ui.py`) fails on any browser-native dialog, select,
  `title=` tooltip or number, colour or date field. Every component is
  keyboard-operable and checked with axe.
- The message after a redirect (signed in, project deleted…) is a note in the
  activity tray instead of a toast of its own.
- Jobs report `started_at`, `eta_s` and `counts` (`done`, `total`, `items`);
  a failed job's `error_code` is `cuda_oom` when the GPU ran out of memory.
  The SDK's `Job.events()` yields each change (`async for` on an
  `AsyncJob`); `visiofirm track` prints the frames done; the
  agent and MCP tool `wait_job` returns the counts and the error code.
- **Team workflow** in shared projects: images have a stage (new, in
  progress, submitted, in review, rework, done). Assign images from the image
  browser, to one person each or shared out, to annotate or to review. **My
  queue** and **Needs review** serve your assigned images first, then rework,
  then the pool; in a queue **Submit & next** and **Accept & next** move on.
  Opening an image claims it softly for ten minutes, renewed while it stays
  open: the others see *Ada is editing* and their queues pass it by, and it
  never blocks a save. **Skip** takes a reason, posted as a comment.
  Reviewers **Reject** with a category and a comment, filed as an issue, and
  the image goes to rework. Project settings, *Team workflow*: annotators per
  image, review off, sampled or every image, self-review, where skipped and
  rejected images go, a required reason to skip, and a per-person task
  limit. The image browser gains *Stage*, *Assignee*, *Editing* and *Issues*
  columns. See [Teams, queues and review](docs/guides/teams-and-review.md).
- **Issues**: a comment can be an issue, under a category (wrong class,
  missing object, extra object, inaccurate shape, other), pinned to a point of
  the image; the agents' review flags show and resolve among them.
- API: `/projects/{name}/assignments`, `/projects/{name}/queue`,
  `/projects/{name}/queue/next`, and `claim`, `release`, `skip` and `review`
  under `/projects/{name}/images/{file}/`; `?queue=` and `?stage=` on the image
  list; `kind` and `category` on comments; events `image.assigned`,
  `image.submitted`, `image.accepted`, `image.rejected`, `image.skipped`,
  `issue.created`, `issue.resolved` and `issue.reopened`, and
  `comment.reopened`. The SDK (`project.assign`,
  `project.queue().next()`, `image.skip`, `image.accept`, `image.reject`), the
  CLI (`visiofirm assign`, `visiofirm queue`) and the assistant and MCP tools
  (`assign_images`, `next_task`, `claim_image`, `skip_image`, `review_image`)
  follow.
- **Tasks and multi-task projects**: a project asks for one or more tasks,
  each with an annotation type (box, rotated box, polygon, image
  classification...), its own classes and its own exports. A **Multi-task**
  image project mixes boxes, rotated boxes, polygons and image classes on the
  same images. The editor has a task switcher above the image (<kbd>Alt</kbd>+1
  to 9), with the other tasks hidden, dimmed or in full; tools, classes,
  shortcuts and pre-annotation follow the active task. **Settings → Tasks &
  fields** adds, renames, orders, archives and deletes tasks.
- **Annotation-type registry**, a provisional plugin API: another package adds
  a type through the `visiofirm.annotation_types` entry point, and its objects
  are stored as geometry JSON without a migration.
- **VisioFirm JSONL** export, every task of every image in one file, and
  **VisioFirm Parquet** behind the new `parquet` extra
  (`pip install 'visiofirm[parquet]'`). A multi-task project exports a folder
  per task, each in its own format if you like.
- API: `/annotation-types` and `/projects/{name}/tasks`; `task_id` on every
  annotation, `task` and `geometry` on the ones written; `?task=` on the
  annotation, prediction, class and batch routes; `tasks` on project creation
  and exports. The SDK's `Client.annotation_types()` and `Project.tasks`,
  `task=` on its annotation and class methods and on `Box` and `Polygon`; the
  assistant and MCP tools `list_annotation_types`, `list_tasks` and
  `add_task`, and a `task` argument on the tools that read or write
  annotations; `visiofirm tasks` on the command line.

- `GET /projects/{name}/images/{filename}/camera` says with `has_depth` whether
  the image has a depth map yet.

- **An organisation's webhooks from code**: `client.org_webhooks("field-lab")`
  (sync and async), `visiofirm webhooks --org field-lab`, and an `org` argument
  on the agent and MCP tools `list_webhooks` and `list_webhook_deliveries`.

### Changed

- **Ctrl-C on a command that waits for a job** cancels the job; `--no-wait` is for leaving it to run. The command ends
  with 130, as before. On `visiofirm serve` Ctrl-C ends with 0, as on a worker, because that is how a server is stopped.
- **`visiofirm pull` stops at files you changed** and changes nothing; `--force` goes on and keeps them in a folder
  `visiofirm-kept-<time>`. `visiofirm support-bundle -o` refuses a file that exists, unless `--force` is given.
- `kill` ends a command with 143 and a closed terminal with 129, after the same clearing up as Ctrl-C. They end
  `visiofirm serve` and `visiofirm worker` with 0, as Ctrl-C does.
- `visiofirm --help` lists the commands in another order: by what they are for. `visiofirm db status` no longer
  upgrades the database: it says whether it is up to date.
- **A command that is used wrongly ends with 2**, and nothing is sent: words, options or `--yes` that are missing, two
  that exclude each other, no project named, a `KEY=value` that is not one, a JSON file that cannot be read, a setting
  that cannot be. These ended with 1, which now means only that it was tried and failed; 0 is still done.
- **Predictions for many images are stored faster**: a batch of 500 images takes
  about 1 ms an image on PostgreSQL instead of 17, as each run's counts are
  written once for all of them.
- **Incidents of the browser** are grouped by a file's folder as well as its name:
  an error known from an earlier version opens a new incident once.
- **The image editor rests when you do**: it drew the picture and every shape sixty
  times a second, for as long as it was open. Now it draws when something changed.
  Moving about a picture with 5,000 shapes, dragging one of them and painting a label
  map on a picture of 100 megapixels are smooth, and the next and the previous picture
  are read while you look at this one. The dashes round predictions no longer march.
- **Projects of 100,000 images**: sorting them by confidence, uncertainty, objects,
  comments or a column of your own, and filtering by open flags, answers in a
  fraction of the time. Migration `0029_image_list_indexes` makes the indexes,
  which takes a moment for each million annotations.
- **Analytics** of such a project are there in about two thirds of the time.
- **A project just imported on PostgreSQL**: its counts, its class balance, its images in order of confidence,
  uncertainty, objects or comments, an evaluation, and accepting, relabelling or deleting many objects could take
  minutes until PostgreSQL had counted its tables again. They are quick at once.
- **Pages open faster**: the scripts and styles of a page are bundled, sent
  compressed and kept by the browser until the next upgrade. The 3D view, the
  tours and the charts load when you first open them. A page left open during an
  upgrade says when it needs a reload, and a reload with unsaved work asks first.
- **For plugins**: `/static/js/…` is gone. A page of a plugin that extends
  `base.html` has everything it had; to load a script or a style of ours, name it
  in the template, `{{ script("dashboard") }}` or `{{ style("settings") }}`, after
  `visiofirm.templating.install(templates)`. The names are in `tools/build.mjs`.
  The files under `/static/css` and `/static/img` stay. Of `/static/vendor` only
  Swagger UI does: the icons and the Inter font come with `{{ style("base") }}`,
  which `base.html` has, and Plotly, three.js and driver.js are bundled into the
  scripts that use them. `/static/dist/LICENSES.txt` has the licences of all of it.
- **Upgrading a server behind nginx: remove two lines.** Earlier versions of
  `deploy/nginx.conf` and of the guide had `expires 1h;` and
  `add_header Cache-Control "public, must-revalidate";` in `location /static/`.
  VisioFirm now says itself how long a file is kept; left there, the two lines
  make browsers use old files for up to an hour after an upgrade, and ask again
  for those they could keep.
- Errors met in the browser are filed under the names of the TypeScript sources,
  so one that is still there after the upgrade opens a new incident once.
- The handlers that answer errors over HTTP (`install_error_handlers`,
  `answer_unexpected`, `error_response`, `request_id_of`) are in
  `visiofirm.api.errors`; `visiofirm.errors` keeps the exceptions.
- Sign-in and access rights are in the package `visiofirm.accounts`, for code
  that imports them: `sessions`, `tokens`, `passkeys`, `passwords`, `twofactor`,
  `security`, `invitations` and `auth_client`, which were directly under
  `visiofirm`, `administrators`, which was `visiofirm.admin`, and `user`, which
  was `visiofirm.models.user`. `open_project`,
  `authorise_project`, `may_work_on` and `project_root` moved from
  `visiofirm.api.deps` to `visiofirm.accounts.access`. `visiofirm.login` stays, and so does
  `from visiofirm.auth_client import login`.
- Each module of `visiofirm.db` is about one thing, for code that imports them.
  `visiofirm.db.tables` gives every table, those of `visiofirm.db.platform_tables`
  included. `visiofirm.db.accounts` is `visiofirm.db.organisations` (`Role`,
  organisations, members and who owns a project, through
  `get_organisation_store()`) and `visiofirm.db.users` (accounts, through
  `get_account_store()`), which takes a `password_hash`: `UserUpdate`, with a
  password, is in `visiofirm.accounts.user`. `visiofirm.settings_store` is
  `visiofirm.db.settings`. `visiofirm.db.connection`, which opened the files of installs from
  before 1.4, is `visiofirm.db.legacy_files`.
  The records that were in `visiofirm.db.repository` are in `visiofirm.db.records`: `ProjectInfo`,
  `ImageFilter`, `ImageRow`, `ImageStatus`, `ImageCounts`, `ProjectTotals`, `ProjectStatistics`,
  `DepthRecord`, `TrackFrameRow`, `TextRow`, `SetOwner` and `AnnotationSetRecord`.
  `AccountStore.update_user` takes the fields it changes as
  keywords, not a `UserUpdate`. In `visiofirm.api.deps`, `Accounts` is `Organisations`.
- The task a `ProjectRepository` is bound to is `repo.bound_task`, no longer `repo.scope`, for
  exporters, which receive this object, and other code. `ProjectRepository(..., scope=task)`
  is gone: `repo.for_task(task)` binds one.
- For annotation types, exporters and other code that import them: how a pose or a point is read and
  boxed (`points_of` of `visiofirm.annotypes.keypoints`, `point_of` of `.point`, `derived_bbox` and
  `normalise_point` of `.extended`) is in `visiofirm.annotypes.coordinates`, and `oks` is in
  `visiofirm.annotypes.agreement`, with `field_score`, which was in `visiofirm.services.field_agreement`.
  `visiofirm.services.agreement` keeps its names. `visiofirm.schema.store` is gone: `load_meta`
  and `dump_meta` are `load_values` and `dump_values` of `visiofirm.core.fields`;
  `stored_document_fields`, and `build_document` and `record_change` of
  `visiofirm.schema.service`, are in `visiofirm.db.project_schema`. The last two take a connection and
  `repo.project_scope` instead of the repository. The rest of `visiofirm.schema.service` is in
  `visiofirm.services.project_schema`: `read_schema` and `list_versions` in `.reading`, `apply_schema` in
  `.applying`, `compute_impact` in `.impact` and `validate_document` in `.checking`, which takes the document,
  the media and `scope=repo.project_scope`, and checks a template's document too, without a scope
  (`validate_template_document` is gone). `visiofirm.schema.builders` is gone: `from visiofirm.schema import
  Choice, Column, Event...`, as the guides have it. `create_column`, `update_column` and `delete_column` of
  `visiofirm.services.columns` store the schema's new version themselves, for `user_id=`: call no
  `record_change` after them. `set_class_schema` of `visiofirm.services.class_schema` gives that version
  too, beside what it stored.
- For code that exports:
  - every format, with the types and media it fits, is listed in `visiofirm.annotypes.formats`, from which
    VisioFirm's own types have their `exporters`. A plugin's `exporters`, a type that subclasses one of ours, and
    `export_formats(kind, media)` of `visiofirm.annotypes` work as before. `GET /annotation-types` lists the formats
    in another order, and no longer `video` for the CVAT XML of polylines and points, which no video has;
  - what wrote the formats is a package, `visiofirm.services.exports`, with a module per format. Its functions
    take what `read_contents` or `read_videos` read, and the archive to write into:

    | Was in `visiofirm.utils` | Is in `visiofirm.services.exports` |
    |---|---|
    | `export_utils.generate_coco_export`, `video_export_utils.generate_coco_video_export` | `coco.write_images`, `write_videos` |
    | `export_utils.generate_yolo_export`, `generate_pascal_voc_export` | `yolo.write_images`, `voc.write_images` |
    | `export_utils.generate_csv_export`, `generate_classification_labels` (as CSV; its texts and JSON are gone) | `csv.write_images` |
    | `export_utils.generate_mask_export`, `generate_label_map_export` | `masks.write_images`, `label_maps.write_images` |
    | `video_export_utils.generate_mask_sequence_export`, `generate_mask_video_export`, `generate_mot_export` | `masks.write_sequence`, `write_mask_videos`, `mot.write_videos` |
    | `video_export_utils.get_videos_and_frames`, `VideoExport`, `annotations_of` | `video_frames`; the last is `read_videos` |
    | `video_export_utils.extract_frame_image` | `visiofirm.services.media.frame_image` |
    | `export_utils.split_images`, `SPLIT_SEED` | `splits` |
    | `export_files` | `archive`, and `pictures` for `with_pictures` and `pictures_listed_last` |
    | `export_text` | `text` |
    | `export_unified` | `project_records`, `project_file` and, for `UNIFIED_FORMATS`, `table` |
    | `export_3d` | `scenes`, with `write_kitti` and `write_nuscenes` |
    | the writers of `formats.cvat`, `.dota`, `.labelme`, `.labelstudio` | `cvat`, `dota`, `labelme`, `labelstudio` |
    | the writers of `ocr_formats` | `coco_text`, `icdar`, `page_xml`, `paddleocr`, `txt`, `csv.write_texts`, `jsonl.write_texts` |
- For code that runs models: the modules of `visiofirm.inference` answer in one shape per kind of model
  (`Detector`, `Segmenter`, `SemanticModel`, `TextReader`, `Tracker`), and runs borrow a model from a store that loads it
  once for all who use it and gives its memory back.

  | Was | Is |
  |---|---|
  | `visiofirm.utils.VFPreAnnotator.ImageProcessor`, `process_image` | `visiofirm.inference.detection.load_detector`, `Detector.detect`, which gives `Found` objects |
  | `visiofirm.inference.detection.GroundingDinoDetector`, `RTDetrDetector`; `Detection` | `visiofirm.inference.grounding_dino.GroundingDino`, `.rtdetr.RTDetr`; `.detection.Found` |
  | `inference.detection.MODEL_IDS`, `CLASSES_PER_CAPTION` | gone: the names are in `inference.registry.DETECTORS`; `inference.grounding_dino.CLASSES_PER_CAPTION` |
  | `inference.clip.LabelScore` | gone: `label` answers with the class and its score |
  | `visiofirm.inference.segmentation.Sam2Segmenter` | `visiofirm.inference.sam2.Sam2Segmenter` |
  | `visiofirm.inference.load`, `inference.registry.load`, `Segmenter` | `visiofirm.inference.segmentation.load_segmenter`, `Segmenter` |
  | `visiofirm.inference.registry.describe()`, `ocr_engines()` | `SEGMENTERS`, `OCR_ENGINES` |
  | `visiofirm.inference.available`, `resolve`, `BackendSpec` | `SEGMENTERS`, `resolve`, `BackendSpec` of `visiofirm.inference.registry` |
  | `visiofirm.inference.semantic.load`, `TransformersSemantic`, `UltralyticsSemantic`, `MAX_SIDE` | `load_semantic`, `inference.scene_models.SceneModel`, `YoloSemantic`, `inference.scene_models.MAX_SIDE` |
  | `DevicePolicy.release` | a model's `close` |
  | `visiofirm.inference.ocr.OcrEngine`, `TextBox`, `reading_order` | `visiofirm.inference.ocr.reading`: `TextReader`, `TextBox`, `reading_order`, and `read_text` for a region |
  | `inference.ocr.rapidocr_language`, `tesseract_language`, `REGION_MARGIN`, `shutdown` | the same of `inference.ocr.rapid`, `.tesseract`, `.reading`; `shutdown` is gone |
  | `inference.ocr.RapidOcrEngine`, `DocTrEngine`, `TesseractEngine`, `load_engine` | `inference.ocr.rapid`, `.doctr`, `.tesseract`, `.engines` |
  | `visiofirm.services.preannotate.run_preannotation`, `start_preannotation`, `run_parameters`, `pending_images`, `scoped_images` | `visiofirm.services.preannotate.running` |
  | `services.preannotate.processor_kwargs`, `processor_mode`, `PROCESSOR_MODE`, `run_model` | `services.preannotate.choosing.choose`, which gives a `Choice` |
  | `services.preannotate.to_annotations`, `from_class_map` | `services.preannotate.results.from_objects`, `from_class_map` |
  | `services.preannotate.mask_to_polygon` | `visiofirm.services.outlines.mask_to_polygon` |
  | `visiofirm.services.detect.prompting`, `Prompting` | `visiofirm.services.preannotate.prompting` |
  | `services.detect.PROCESSORS`, `KEEP_FOR` | gone; `visiofirm.inference.loaded.KEEP_FOR` |
  | `visiofirm.services.ocr.run_ocr_preannotation`; `task_defaults` | `visiofirm.services.preannotate.text.run_ocr`; gone |
  | `visiofirm.services.depth`: `estimate_for_image`, `estimate_project`, `depth_path`, `load_cached`, `stored_intrinsics`, `intrinsics_for_image` | `visiofirm.services.depth.maps` |
  | `services.depth.Cloud`, `cloud_for_image`, `cloud_rotation`, `pack`; `colourise`, `preview_png` | `services.depth.clouds`; `.colours` |
  | `visiofirm.inference.moge.estimate`, `REPOSITORIES`; `Prediction` | `visiofirm.inference.moge.estimating.MoGe`, `REPOSITORIES`; a `DepthMap` |
  | `visiofirm.inference.moge.LEGACY_REPOSITORIES`, `release` | `visiofirm.inference.moge.estimating.LEGACY_REPOSITORIES`; `visiofirm.inference.loaded.release_all`, for every model |
  | `services.depth.lift_rect`, `lift_mask`, `lift_object`; `fit_box`, `projected_bounds`, `fit_to_silhouette` | `services.depth.lifting`; `.fitting` |
  | the constants of `services.depth`: `DEPTH_DIRECTORY`; `CAMERA_UP`; `TURBO_ANCHORS`, `NO_ESTIMATE`; those of the fitting | `services.depth.maps`; `.clouds`; `.colours`; `.fitting` |
  | `visiofirm.utils.downloader`, and `visiofirm.utils.get_or_download_model`; `visiofirm.utils.class_names` | `visiofirm.inference.weights`; `visiofirm.inference.class_names` |
  | `visiofirm.services.scenes`: `missing_modules`, `require_support`, `require_scene`, `require_photographs` | `visiofirm.services.scenes.support` |
  | `services.scenes.SceneData`, `read_scene`; `turned`, `estimated_up`, `rotation_for`, `levelled_on`, `ROTATIONS` | `services.scenes.reading`; `.levelling` |
  | `services.scenes.SceneHeader`, `converted_path`, `failure_path`, `write_scene`, `is_current`, `read_header`, `read_positions`, `read_preview` | `services.scenes.stored` |
  | `services.scenes.TopView`, `top_view`, `draw_boxes`, `write_thumbnail`; `convert`, `set_up`, `schedule`, `job_key`, `current_path`, `scene_points` | `services.scenes.views`; `.converting` |
  | the constants of `services.scenes`: `SCENE_DIRECTORY`, `PREVIEW_POINTS`, `LARGE_COORDINATE`; `DEFAULT_UP`, `FLIP`, `UP_...` | `services.scenes.stored`; `.levelling` |
  | `services.scenes.COLOUR_NAMES`, `INTENSITY_NAMES`; `BACKGROUND`; `REQUIRED_MODULES` | `services.scenes.reading`; `.views`; `.support` |
  | `visiofirm.api.v1.media.THUMBNAIL_SIDE` | `visiofirm.storage.THUMBNAIL_SIDE` |
  | `visiofirm.services.scene_fit` | `visiofirm.services.scenes.fitting` |
  | `visiofirm.tracker.TrackSettings`, `TrackMethod`, `TrackKind`, `available_methods`; `Keyframes`, `Tracks`; `OutputType` | `visiofirm.inference.tracking.methods`; `.kinds`; `.sam2` |
  | `visiofirm.tracker.OPENCV_TRACKERS`, `CvTracker`, `MIN_TRACKED_SIDE`; `match`; `interpolate`, `lerp` | `visiofirm.inference.tracking.opencv`; `.pairing`; `.interpolation` |
  | `visiofirm.tracker.track_opencv`, `track_flow`, `track_sam2`, `track_pose` | `OpenCvTracker`, `FlowTracker`, `Sam2Tracker`, `PoseTracker` of `visiofirm.inference.tracking`, whose `follow` takes the frames |
  | `visiofirm.tracker.run_tracking`, `store`, `TrackOutcome` | `visiofirm.services.tracking.running` |
  | `visiofirm.services.video_tracks.ensure_keyframe_tracks` | `visiofirm.services.tracking.linking` |
  | `visiofirm.tracker.associate_poses`, `visiofirm.pose_matching.associate_poses` | `visiofirm.inference.tracking.poses` |
- For code that imports: what reads files of annotations is a package, `visiofirm.services.imports`, with a module
  per format. A reader gives objects and the reasons for what it left out, and stores nothing; only `store` does.

  | Was | Is in `visiofirm.services.imports` |
  |---|---|
  | `visiofirm.services.importing.import_annotations` | `project.import_annotations`, without `matcher` |
  | `services.importing.unpack_archive`, `measure` | `archive.unpack_archive`, `pictures.measure` |
  | `services.importing.ANNOTATION_SUFFIXES`, `ARCHIVE_SUFFIXES`, `LABEL_FOLDERS`, `is_label_png` | `files` |
  | `visiofirm.utils.NameMatcher`, `utils.file_utils.NameMatcher` | `names.NameMatcher` |
  | `utils.CocoAnnotationParser`, `utils.file_utils.CocoAnnotationParser` | `coco.read_file`, which gives a `CocoFile` |
  | `utils.file_utils.coco_box`, `coco_polygon`, `coco_geometry_problem` | `coco.box_of`, `polygon_of`, `geometry_problem` |
  | `utils.YoloAnnotationParser`, `utils.file_utils.load_yolo_names` | `yolo.read_names` |
  | `utils.is_valid_image` | `pictures.measure`, which leaves out what is no picture |
  | `utils.file_utils.load_json`, the reasons such as `NO_CLASS` | `values.json_of`, `report` |
  | `utils.formats.detect_json_format`, `looks_like_dota_line` | `recognise.json_format`, `dota.is_row` |
  | `utils.formats.apply_attributes`, `parse_attributes`, `attr_from_text` | `attributes.with_values`, `of_element`, `from_text` |
  | the readers of `utils.formats` and `utils.ocr_formats` | `cvat`, `dota`, `labelme`, `labelstudio`, `coco_text`, `icdar`, `page_xml`, `paddleocr` |

  An import names every file by its path in the upload (`labelTxt/P0001.txt`, where it was `P0001.txt` for some formats).
- For code that adds, reads or deletes pictures and videos: it is a package, `visiofirm.services.media`.
  `VFImageRemover` is imported as before, from `visiofirm` or `visiofirm.imageremover`.

  | Was | Is in `visiofirm.services.media` |
  |---|---|
  | `visiofirm.services.images`, `.new_media`, `.image_deletion` | `placing`, `incoming`, `deletion` |
  | `visiofirm.utils.videoutils` | `probing` |
  | `visiofirm.utils.frame_times`, `.frame_image`, `.frames_in_file` | `frame_times` (what reads the file: `video_file`), `frame_image`, `frames_in_file` |

- For code that does what a route of the API does: it is in `visiofirm.services`, which the assistant's tools use
  too, and `visiofirm.api` has only what is HTTP.

  | Was | Is |
  |---|---|
  | `visiofirm.api.v1.uploads.UploadArea`, `UPLOAD_ID`, `CHUNKED_NAME`, `STALE_AFTER_SECONDS`, `accepted_suffixes`, `sweep_stale_uploads` | `visiofirm.services.uploads` |
  | `visiofirm.api.v1.imports.ingest`, `take_in` | `visiofirm.services.imports.upload` |
  | `visiofirm.api.v1.projects.create_project`, `visiofirm.api.v1.sample.create_sample_project` | `visiofirm.services.project_creation.create_project(body, user, jobs)`, `visiofirm.services.sample_project.create_sample_project(body, user, jobs)` |
  | `visiofirm.api.v1.batch.save_batch`; `visiofirm.api.v1.annotations.ids_by_name` | `visiofirm.services.annotating.batch`: `save_batch(repo, body)`, `ids_by_name` |
  | `visiofirm.api.v1.media.remove_images`, `images_named` | `visiofirm.services.media.deletion` |
  | `visiofirm.api.v1.exports.build_export` | `visiofirm.services.exports.building` |
  | `visiofirm.api.v1.webhooks.organisation_id`, `accessible`, `subscriptions`, `delivery_log`, `owner_of` | `visiofirm.services.webhooks.access` |
  | the functions of `visiofirm.api.v1.orgs` | `visiofirm.services.organisations` |
  | the rename, merge and delete of a class, and the undo of an agent's session, in `visiofirm.api.v1.assist` | `visiofirm.services.annotating.class_changes`: `rename_class`, `merge_classes`, `delete_class`; `visiofirm.api.v1.agent.undo_agent` |
  | `visiofirm.api.v1.meta.devices`, `models`, `visiofirm.api.v1.depth.depth_catalogue` | `visiofirm.services.server_info.devices`, `models`, `depth_models` |
  | `visiofirm.domain.ProjectTask` | `visiofirm.annotypes.ProjectTask` |
  | `visiofirm.services.columns.slug_key` | `visiofirm.schema.column_builders.column_key` |
  | `visiofirm.config.get_cache_folder` | gone: `get_settings().cache_dir` |

  - `rename_class`, `merge_classes` and `delete_class` send the event themselves: send none after them.
    `repo.classes.rename` sends none.
  - `add_member` of `visiofirm.db.organisations` refuses a second member in a personal workspace. Ask
    `Organisation.require_shared()` before an account is made for one.
- For code that filters images, reads custom columns or prediction runs, or adds images:
  - `ImageFilter.rules` is a rule of `visiofirm.db.filters`, which
    `visiofirm.services.filter_rules.image_rules(repo, tree)` makes of a filter tree, and
    `ImageFilter.columns` holds the rules of `column_rules(repo, filters)`;
  - `parse_column_expression` moved from `visiofirm.services.filters` to `visiofirm.services.column_filters`;
  - `conditions`, `resolve_sort`, `SortSpec`, `cursor_value` and `cursor_typed` moved from
    `visiofirm.services.filters` to `visiofirm.db.filters.conditions` and `.sorting`; the first two take a
    connection and `repo.project_scope`. `NUMERIC_COLUMNS` is `NUMERIC_FORMATS` of
    `visiofirm.db.columns.definitions`;
  - `repo.page_cursor(row, order)` is `visiofirm.db.filters.sorting.cursor_of(row, order)`;
  - `repo.add_images(entries)` is `visiofirm.services.media.placing.add_images(repo, placed, entries)`, in
    `with placing(repo) as placed:`, which takes the files that `placed` has put there away again if it fails;
  - `values_for_images(repo, ids, keys)` and `values_for_videos` of `visiofirm.services.columns` are
    `visiofirm.db.columns.stored.stored_values(repo.project_scope, "image", ids, keys)`, or `"video"`;
  - `list_columns(repo)` of `visiofirm.services.columns` is
    `visiofirm.db.columns.definitions.list_columns(repo.project_scope)`;
  - `materialise_items_conn` of `visiofirm.services.columns` is `visiofirm.db.columns.stored.refresh_items`;
  - `sync_columns_conn` of `visiofirm.services.columns` is `sync_columns` of `visiofirm.db.project_schema`;
  - `get_run(repo, run_id)` and `require_run` of `visiofirm.services.runs` are
    `visiofirm.db.runs.get_run(repo.project_scope, run_id)`;
  - `create_run_conn` and `adjust_run_counts_conn` of `visiofirm.services.runs` are `add_run` and
    `add_to_counts` of `visiofirm.db.runs`, and `known_run_ids` is its `run_exists`;
  - `visiofirm.accounts.tokens.forget_project_conn` is `visiofirm.db.tokens.forget_project`.
- For code that uses a `ProjectRepository`: what a project says of itself, its tasks, its classes, its images, their
  list in the image browser, their depth maps, annotations, predictions, each person's annotation sets,
  transcribed text, videos, their tracks and how far the project is are `repo.project`, `repo.tasks`, `repo.classes`,
  `repo.images`, `repo.browser`, `repo.depth`, `repo.annotations`, `repo.predictions`, `repo.sets`, `repo.text`,
  `repo.videos`, `repo.tracks` and `repo.statistics`. The old names are gone:

  | Before | Now |
  |---|---|
  | `repo.info()`, `repo.name` | `repo.project.info()`, `repo.project.info().name` |
  | `repo.set_details(...)` | `repo.project.update(...)` |
  | `repo.set_annotation_style(style)` | `repo.project.set_style(style)` |
  | `repo.labeling_guide()`, `repo.set_labeling_guide(...)` | `repo.project.guide()`, `repo.project.set_guide(...)` |
  | `repo.tasks()` | `repo.tasks.all()` |
  | `repo.task` | `repo.tasks.current()` |
  | `repo.task_named(key)` | `repo.tasks.named(key)` |
  | `repo.task_usage(key)` | `repo.tasks.usage(key)` |
  | `repo.add_task(...)`, `update_task`, `archive_task`, `remove_task` | `repo.tasks.add(...)`, `update`, `archive`, `remove` |
  | `repo.classes()` | `repo.classes.names()` |
  | `repo.classes_by_task()` | `repo.classes.names_by_task()` |
  | `repo.class_schemas()` | `repo.classes.schemas()` |
  | `repo.class_schemas_by_task()` | `repo.classes.schemas_by_task()` |
  | `repo.class_schema(name)`, `set_class_schema(...)` | `repo.classes.schema(name)`, `set_schema(...)` |
  | `repo.reconcile_class_attributes(...)` | `repo.classes.reconcile(...)` |
  | `repo.class_usage(name)`, `class_holders(names)` | `repo.classes.usage(name)`, `holders(names)` |
  | `repo.add_classes(names)` | `repo.classes.add(names)` |
  | `repo.rename_class(old, new)` | `repo.classes.rename(old, new)` |
  | `repo.merge_classes(sources, target)` | `repo.classes.merge(sources, target)` |
  | `repo.delete_class(name, ...)` | `repo.classes.delete(name, ...)` |
  | `repo.reorder_classes(names)` | `repo.classes.reorder(names)` |
  | `repo.images()`, `images_by_path()`, `annotated_images()` | `repo.images.all()`, `by_path()`, `annotated()` |
  | `repo.require_image(repo.image_path(filename))` | `repo.images.named(filename)` |
  | `repo.require_image(path)`, `image_by_path(path)` | `repo.images.at(path)`, `find(path)` |
  | `repo.require_image_by_id(image_id)` | `repo.images.get(image_id)` |
  | `repo.image_path(filename)` | `repo.images.path(filename)` |
  | `repo.image_ids_named(filenames)`, `filenames(ids)` | `repo.images.ids_named(filenames)`, `filenames(ids)` |
  | `repo.insert_images(entries)` | `repo.images.add(entries)`, which gives the paths it added, not how many |
  | `repo.image_splits()` | `repo.images.splits()` |
  | `repo.is_reviewed(image_id)`, `image_reviewed(image_id)` | `repo.images.is_reviewed(image_id)` |
  | `repo.set_reviewed(...)`, `set_agreement(...)` | `repo.images.set_reviewed(...)`, `set_agreement(...)` |
  | `repo.image_page(filter, ...)`, `rows_by_id(ids)` | `repo.browser.page(filter, ...)`, `rows(ids)` |
  | `repo.image_ids(filter)`, `count_images(filter)` | `repo.browser.ids(filter)`, `count(filter)` |
  | `repo.image_counts()`, `image_position(...)` | `repo.browser.counts()`, `position(...)` |
  | `repo.image_statuses()`, `query_images(annotated=True, ...)` | `repo.browser.statuses()`, `statuses(ImageFilter(annotated=True, ...))` |
  | `repo.depth_record(image_id)`, `images_without_depth()` | `repo.depth.get(image_id)`, `missing()` |
  | `repo.save_depth(image_id, ...)` | `repo.depth.save(DepthRecord(image_id=image_id, ...))` |
  | `repo.annotations(image_id)`, `annotations_by_image(ids)` | `repo.annotations.of_image(image_id)`, `by_image(ids)` |
  | `repo.replace_annotations(image_id, ...)` | `repo.annotations.replace(image_id, ...)` |
  | `repo.annotation_by_id(id)`, `update_annotation(...)`, `delete_annotation(id)` | `repo.annotations.get(id)`, `update(...)`, `delete(id)` |
  | `repo.annotations_matching(labels=[...], ...)` | `repo.annotations.matching(AnnotationScope(labels=[...], ...))` |
  | `repo.delete_annotation_ids(ids)`, `relabel_annotation_ids(ids, label)` | `repo.annotations.delete_many(ids)`, `relabel(ids, label)` |
  | `repo.update_annotation_attributes(...)` | `repo.annotations.set_attributes(...)` |
  | `repo.image_rows(...)`, `restore_image_rows(...)` | `repo.annotations.rows(...)`, `restore(...)` |
  | `repo.count_deletable(...)`, `deletable_images(...)`, `delete_annotations(...)` | `repo.annotations.matching(AnnotationScope(...), kind=...)`, and `delete_many(ids)` of those, which gives how many went |
  | `repo.add_predictions(...)`, `replace_predictions(...)` | `repo.predictions.put({image_id: annotations})`, and with `replace=True` |
  | `repo.predictions_matching(...)`, `predicted_images(...)` | `repo.predictions.matching(AnnotationScope(...))`, whose rows have an `image_id` |
  | `repo.accept_predictions(...)`, `discard_predictions(...)` | `repo.predictions.accept(AnnotationScope(...))`, `discard(...)` |
  | `repo.annotation_sets(image_id)`, `annotation_set(id)` | `repo.sets.of_image(image_id)`, `get(id)` |
  | `repo.create_annotation_set(...)`, `replace_set_annotations(...)`, `delete_annotation_set(id)` | `repo.sets.create(...)`, `replace(...)`, `delete(id)` |
  | `repo.set_annotations(id)`, `sets_annotations(image_id)` | `repo.sets.objects(id)`, `objects_of_image(image_id)` |
  | `repo.search_text(...)`, `count_text(...)`, `set_reading_order(...)` | `repo.text.search(...)`, `count(...)`, `set_order(...)` |
  | `repo.videos()`, `videos_with_annotations()` | `repo.videos.all()`, `annotated()` |
  | `repo.add_video(record)`, `require_video(id)` | `repo.videos.add(record)`, `get(id)` |
  | `repo.video_id_of_image(image_id)` | `repo.videos.of_image(image_id)` |
  | `repo.register_frames(...)`, `frame_image_id(...)` | `repo.videos.register_frames(...)`, `frame_image_id(...)` |
  | `repo.frames(video_id)`, `annotated_frames(video_id)` | `repo.videos.frames(video_id)`, `annotated_frames(video_id)` |
  | `repo.video_annotations(video_id)` | `repo.videos.annotations(video_id)` |
  | `repo.tracks(video_id)`, `track(id)`, `create_track(...)` | `repo.tracks.of_video(video_id)`, `get(id)`, `create(...)` |
  | `repo.track_frame_rows(id)` | `repo.tracks.frame_rows(id)` |
  | `repo.update_track(...)`, `merge_tracks(...)`, `set_annotation_track(...)` | `repo.tracks.relabel(...)` and `set_attributes(...)`, `merge(...)`, `link(...)` |
  | `repo.totals()`, `repo.statistics()` | `repo.statistics.totals()`, `repo.statistics.summary()` |

  `AnnotationScope`, which also says what to clear, is in `visiofirm.db.annotation_scope`.
- `ExportJob.repo` is an `ExportSource` of `visiofirm.annotypes`, and no longer always a `ProjectRepository`: the
  project as it is, or a version of it, with `project`, `setup_type`, `tasks`, `classes`, `images`,
  `annotations`, `is_version()` and `for_task()`. What no version holds, such as videos, tracks, `project_id` and `project_scope`, is on
  `job.repo.live`, the project of today. `SnapshotRepository` of `visiofirm.services.versioning` is `Snapshot` of
  `visiofirm.services.versions.snapshots`, no `ProjectRepository`.
- For code that reads or makes versions, saves annotations or reads the answers of items:
  `visiofirm.services.versioning`, `.versioning_policy`, `.version_blobs`, `.version_tasks`, `.merged`, `.snapshots`
  and `.tracks_back` are the package `visiofirm.services.versions`; `visiofirm.services.annotating`, `.responses`,
  `.journal` and `.history` are packages too, or on the repository. The functions are what they were, but where
  the table says so:

  | Before | Now |
  |---|---|
  | `versioning.MAIN`, `EMPTY_REF`, `get_ref`, `head`, `resolve`, `create_tag`, `delete_ref`, `set_protected` | the same of `services.versions.refs` |
  | `versioning.refs(repo, kind)`, `counts(repo)` | `versions.refs.list_refs(repo, kind)`, `count_refs(repo)` |
  | `versioning.Commit`, `Ref` | `visiofirm.core.versions.Commit`, `Ref` |
  | `versioning.get_commit(repo, sha)` | `repo.commits.get(sha)` |
  | `versioning.read`, `manifest_of`, `annotations_at`, `uncommitted` | the same of `services.versions.reading` |
  | `versioning.commit` | `versions.committing.commit` |
  | `versioning.create_branch`, `write_branch` | the same of `services.versions.branches` |
  | `versioning.log`, `merge_base` | the same of `services.versions.lineage`; `ancestors` is gone |
  | `versioning.diff`, `diff_items(old, new)` | `versions.comparing.diff`, `changes_between(old, new).as_dict()` |
  | `versioning.plan_merge`, `merge` | the same of `services.versions.merging` |
  | `versioning.snapshot` | `versions.snapshots.snapshot` |
  | `versioning_policy.require_branch_write` and the rest | `services.versions.policy` |
  | `version_blobs.canonical`, `to_annotations`, `blob_hash` | the same of `visiofirm.core.versions` |
  | `version_blobs.load_blobs(project_id, hashes)`, `store_blobs(project_id, contents)` | `repo.blobs.load(hashes)`, `store(contents)` |
  | `version_tasks.image_key` | `versions.contents.image_key` |
  | `annotating.holding`, `parse`, `patch_annotation` | `annotating.locking.holding`, `.parsing.parse`, `.single.patch_annotation` |
  | `annotating.save_annotations`, `save_frame` | the same of `services.annotating.saving` |
  | `annotating.store_annotations` | `services.annotating.saving.store_each`, for many images |
  | `annotating.put_predictions`, `store_predictions`, `accept`, `trust`, `discard` | the same of `services.annotating.proposals` |
  | `annotating.delete_many`, `relabel_many`, `clear` | the same of `services.annotating.many` |
  | `annotating.merge_classes`, `delete_class` | the same of `services.annotating.class_changes` |
  | `annotating.undo_session` | `annotating.undoing.undo_session` |
  | `annotating.record_decisions(repo, items, ...)` | `repo.predictions.record_decisions(items, ...)` |
  | `annotating.flag`, `resolve_flag` | the same of `services.annotating.flagging` |
  | `annotating.flags(repo, ...)`, `get_flag(repo, id)` | `repo.flags.all(...)`, `get(id)` |
  | `journal.append_entries` | `visiofirm.db.agent_journal.append_entries` |
  | `history.record(repo, ...)`, `record_many(repo, ...)` | `repo.saves.record(...)`, `record_many(...)` |
  | `responses.get_response`, `validate_response`, `save_response` | `responses.answers.get_response`, `validate_response`, `responses.storing.save_response` |
  | `responses.patch_meta`, `bulk_meta`, `apply_upload_metadata` | the same of `services.responses.metadata` |
  | `responses.is_meta_file`, `parse_metadata_file` | the same of `services.responses.sidecars` |
  | `analytics.project_analytics`, `analytics_csv`, `log_time` | `services.analytics.report.project_analytics`, `.table.analytics_csv`, `.time_spent.log_time` |
  | `evaluation.compute(repo, run_id, task=..., ...)` | `services.evaluation.report.compute(repo, run_id, EvaluationRequest(...))` |
  | `field_agreement.pair_scores(...)`, `weighted_overall`, `event_agreement`, `segment_agreement`, `timeline_agreement`, `compare_timeline`, and `schemas.TimelineComparison` | gone: no page, route or tool used them |
  | `evaluation.evaluate_and_store`, `get_evaluation`, `list_evaluations` | the same of `services.evaluation.stored` |
  | `webhooks.queue_delivery`, `event_payload` | the same of `services.webhooks.queueing` |
  | `webhooks.validate_url`, `shown_url`, `list_webhooks` and the others for one webhook | the same of `services.webhooks.endpoints` |
  | `webhooks.start`, `stop` | the same of `services.webhooks.running` |
  | `webhooks.sign_payload`, `webhooks.EVENTS` | `services.webhooks.signing.sign_payload`, `.catalogue.EVENTS` |
  | `observability.incidents.record_exception`, `Where` | `observability.incidents.recording.record_exception`, `.places.Where` |
  | `audit.entries`, `AuditEntry` | the same of `visiofirm.db.audit` |
  | `observability.incidents.list_incidents`, `get_incident`, `open_count` | the same of `observability.incidents.reading`; `visiofirm.db.incident_lists.open_count` |
  | `jobs.InProcessJobs`, `create_job_backend`, `JobRegistry` | `services.local_jobs.InProcessJobs`, `services.job_backends.create_job_backend`; `JobRegistry` is gone |
  | `jobs.JOB_FAILED`; `out_of_gpu_memory` | `services.job_running.JOB_FAILED`; `visiofirm.inference.failures.out_of_gpu_memory` |
  | `queue.run_worker` | `visiofirm.services.worker.run_worker` |
  | `cli.remote._project_and_remote(args)`, `_remote`, `_clone_config` | `visiofirm.cli.server.place_of(args)`, `signed_in`, `clone_here` |
  | `cli.remote.Remote`, `CloneConfig`, `remote_of`, `handle` | the same of `visiofirm.cli.server` |
  | `cli.remote.common`, `words`, `assignments`, `read_json` | the same of `visiofirm.cli.arguments` |
  | `cli.remote.report`, `print_json`, `report_job` | the same of `visiofirm.cli.answers` |

  What the table does not name was for VisioFirm itself, and may change again. The event `branch.written` has the
  image's file name in its target, `fix:a.png`, where it had the full path on the server.

  `is_missing` of `visiofirm.core.fields` is gone: `missing_required` says which fields are to be filled.

  `insert_task` and `insert_preset_task` moved from `visiofirm.db.repository` to `visiofirm.db.tasks`, and
  `holds_work` moved there from `visiofirm.services.annotation_tasks`. `repo.object_counts` and
  `repo.annotation_sets_by_id` are gone: only the log of saves used them.
- The API's models are in the package `visiofirm.schemas`, a module per feature
  (`visiofirm.schemas.projects`, `.annotations`, `.workflow`...). Every model is
  still importable from `visiofirm.schemas`; the modules `visiofirm.schemas_agent`,
  `schemas_analytics`, `schemas_batch`, `schemas_incidents`, `schemas_runs`,
  `schemas_schema` (now `visiofirm.schemas.labels`) and `schemas_webhooks` are gone.
  `dump_values` and `load_values` are imported from `visiofirm.core.fields`,
  where they are defined.
- The modules that everything else builds on are in the package `visiofirm.core`, for code that imports them:
  `actor` and `secretbox`, and of the beta `days`, `fields`, `keys`, `netguard` and `skeletons`, which were
  directly under `visiofirm`. The old paths are gone.
- `visiofirm.errortracker`, whose `VFSessionTracker` wrote each run of the server to a JSON file, is gone:
  errors are incidents (`visiofirm.observability.incidents`), and the rest is in the log.
- `etag_of_rows` moved from `visiofirm.services.annotating` to `visiofirm.services.etags`. In
  `visiofirm.services.versioning`, `manifest_of(repo, sha)` is what `commit_manifest(repo, sha)` was, and
  `manifest_of(repo, None)` what `working_manifest(repo)` was. Of the beta, `home_task` is gone there, as each
  commit keeps its own; `column_conditions` of `visiofirm.services.filters` is `column_rules` of
  `visiofirm.services.filter_rules`; `compute_column` of `visiofirm.services.columns` is `column_value_of` of
  `visiofirm.db.columns.values`; `new_run_id` and `task_id_of` of `visiofirm.services.runs` are gone, as
  `add_run` of `visiofirm.db.runs` gives the new run's id.
- Of the beta's `visiofirm.services`: `append_entries` and `journalled` moved from `.annotating` to `.journal`, and
  `delete_scope(repo, ...)` of `.annotating` is `clear(repo, AnnotationScope(...))` there. Gone, as only the application
  itself needed them, are `working_contents` of `.versioning`, `parse_header` of `.scenes` (`read_header(path)` reads
  a converted scene's), `track_frame_attributes` of `.video_tracks` (`repo.tracks.frame_rows(id)` has them, as JSON)
  and `response_label` of `.webhooks` (`httpx.codes.get_reason_phrase(code)`). `RevalidatedStaticFiles` of the
  beta's `visiofirm.create_app` is `PackageFiles` of `visiofirm.assets`.
- What the services still asked the database themselves is asked in `visiofirm.db`, for code that imports it:

  | Was | Is |
  |---|---|
  | `check`, `resolve`, `shared_defaults`, `stored`, `view`, `MAX_KEYS` of `visiofirm.shortcuts` | the same of `visiofirm.services.shortcuts`; the actions stay |
  | `Embedder` of `visiofirm.services.similarity` | `ClipEmbedder` of `visiofirm.inference.clip`; an `Embedder` is anything with its two methods |
  | `sync_tasks` of the beta's `visiofirm.services.project_schema.storing` | `sync_tasks(conn, scope, ...)` of `visiofirm.db.schema_tasks` |
  | `map_values` of the beta's `visiofirm.services.project_schema.mapping` | the same of `visiofirm.db.schema_values` |

  A project's comments are `repo.comments`, and its picture vectors `repo.embeddings`.
- Python code that nothing called is gone: `Annotation.as_accepted` and
  `Annotation.to_payload`, `Polygon.as_pairs` and `Box3D.volume` in
  `visiofirm.domain`, and `flip_map` in `visiofirm.core.skeletons`.
- The `export` and `export_dataset` tools are one: `export_dataset` takes a
  format per task, videos and the unified formats, and answers to both names.
- The `delete_template` tool asks for confirmation, as other deletions do.
- A token limited to some projects can no longer create or manage an
  organisation, read its members or administer the server, and the lists of
  projects, organisations, jobs, tokens, templates and conversations leave out
  what lies beyond its projects.
- An upload belongs to the account that started it (or, if it was started before
  this version, to the first that goes on with it); nobody else can open it, an
  administrator included.
- A read-only token is refused every change, where some routes only checked who
  was asking: uploads, comments, preferences, shortcuts, the image browser's columns, saved
  templates, cancelling a job, model endpoints, signing a browser out, renaming
  a passkey, disconnecting an agent and deleting a conversation. It may still
  revoke itself.
- Inviting an address that is already a member answers `409` instead of changing
  that member's role.
- `visiofirm discard` without a filter, and `visiofirm bulk discard_predictions
  --all`, need `--yes`. `--no-wait` prints the job's id alone.
- The SDK runs on httpx instead of requests. Answers still read as the 1.6
  dicts (`image["filename"]`) with a `DeprecationWarning` through 2.x, until 3.0;
  `json.dumps(answer)` needs `answer.model_dump()` now. Video frame numbers
  are ints (`frames[12]`; `frames["12"]` warns). The guide moved to
  `docs/guides/python-sdk.md`.

- scipy is a base requirement.
- Database migrations 0010 (annotation sets), 0011 (image comments), 0012
  (incidents), 0013 (team workflow: image stages, claims, issue comments),
  0014 (annotation tasks), 0015 (annotation attributes), 0016 (OCR), 0017 (video
  tracks), 0018 (schema fields), 0019 (prediction runs), 0020 (analytics), 0021
  (webhooks) and 0022 (keyboard).
  Existing images that were reviewed or carry annotations start *done*.
- The image browser's *Flags* column is now *Issues*, counting open issues
  and flags together.
- Logs are written to `logs/visiofirm.jsonl` (JSON lines, rotated at 10 MB,
  ten files) at `VISIOFIRM_LOG_LEVEL`, instead of one `VisioFirm_session_*.json`
  per run. A failed job's message no longer contains the raw exception.
- Pre-annotation stops when the GPU runs out of memory, instead of skipping
  every image after it.
- The editor's green banner, the video editor's toasts, `alert()` and
  `confirm()`, and the overlay that froze the page during an export are gone.
- **Plugins with an object storage** need the method `fetch_to(path, target)` in
  place of `fetch(path)`, and `delete_many(paths)` in place of `delete(path)`: VisioFirm Enterprise 2.0.0 or later. The
  server does not start with one that lacks them, and says which plugin it is. `registry.open_storage` opens the storage,
  for commands and scripts too.
- The project types are now **presets**: a project with one task of the
  matching type. Migration 0014 gives every existing project that task and
  files its classes and annotations under it. A preset's exports and version
  digests are unchanged, byte for byte; its annotations gain `task_id`.
- Refused exports say "*setup type* projects cannot export as *format*" for
  video formats too, with the supported list.

### Fixed

- **Docker names an address that opens**: the last line at the start was `http://0.0.0.0:8000`, which Safari refuses. `http://localhost:8000`
  now stands there, once the server answers, and `visiofirm serve` opens the browser at that moment instead of after 1.5 seconds.
- **A copied data folder deletes no pictures of the original**: the database names files by their whole path, so an image deleted in a
  copy was removed from the folder it was copied from. Only files in the project's own folder are removed now.
- **On Windows**: `visiofirm clone`, `pull`, `config set` and `support-bundle` failed with "Bad file descriptor". What a stopped server
  left half done in a project was put right only a day later if the first start could not, and each deleted project left a small file behind.
  An upload discarded while it was put together ended in an internal error, and what was left of it was anybody's. `visiofirm serve` took
  the port of a server that was running. A sign-in with a username outside the system's code page was not stored. An archive with a name that
  Windows does not take ended in an internal error, and an import named files with `\`.
- **Pre-annotation when a model cannot run**: missing weights, a package that is not installed and a full graphics
  card, a Mac's too, end the job with that reason, where every picture was skipped one after the other or 3D boxes
  were left out without a word. A picture on which an OCR engine fails is skipped, where it ended the job.
  The message names the model and what helps, and no path on the server; the cause is in the incident.
- **A run that left pictures out says so when it ends**: how many and why, in the job's `detail`, in the message on
  the page and in `skipped_reasons` of its result (`failed_reasons` for depth maps). It read "completed" and nothing
  more. A run that left out every picture it had to do now fails (`all_left_out`), so the page shows an error, the
  SDK's `wait()` raises and the commands end with 1. The similarity index does the same. Tracking says on which frame a video ended before its last.
- **A model that cannot do the task is refused before the first picture**: one without joints for keypoints, a weight
  that values no pixels for semantic segmentation or depth, and any model but CLIP for a classification, where CLIP
  ran in its place.
- **Models and memory**: two jobs that use the same model load it once, and a detector, an OCR engine or a
  segmentation model gives its memory back when the job ends or another model is chosen, on a Mac too.
- **YOLO models run on the device asked for**: they ignored it, so a Mac's graphics card was not used and
  *Resume on CPU* changed nothing. A YOLO weight made for another task, such as `yolo26n-cls.pt` for boxes, is
  refused at once, and so is `mode: clip` on a task that is not a classification.
- **Depth maps**: a depth model gives its memory back at the end of a batch, or three minutes after the last picture;
  it stayed until the server stopped. YOLO26's depth heads get a picture's red and blue the right way round.
- **Tracking** says that a SAM 2.1 or pose model cannot be loaded, where it ended on an unexpected error. Tracking by
  pose runs on the device asked for or on `VISIOFIRM_DEVICE`, and refuses a weight that finds no poses.
- **Tracking a box that goes beyond the picture** starts from the part inside it. The MIL tracker took gigabytes for
  one, which could end the server. A box with no part inside is refused, by its class and frame.
- **A class with a comma in its name**, such as "traffic light, red", is asked for as one class.
- **A picture that cannot be read** gives an answer that says so, 400, in click-to-segment, `detect` and OCR.
- **`VFProjects.delete_project`** deletes the project, where it removed the folder only: the project stayed in the
  list and its name could not be used again. One whose folder is gone can be deleted too. A name of which no folder can
  be made, such as `..` or one without Latin letters, deleted the folder of every project; now it deletes nothing.
- **Deleting a project**, from Python, the page or the API, takes its exact name: `../Cars`, `Cars/` or `my cars` is no
  other way to write `Cars`. Only the project's own folder goes; from Python, of a link only the link, and what it leads to
  stays. `VFProjects.delete_project` raises an error, and leaves everything as it is, for a folder that no
  project has, and when the project's files are in another folder than the one given. So do the page and the API for a
  project without images whose folder holds files that may be somebody else's. When the folder cannot be removed, the reason is
  said, and `project.deleted` is sent, for the project is gone.
- **Two projects whose names differ only by case, or by how an accent is written**, are one folder on macOS and Windows, and
  deleting one took the other's pictures. A new project cannot get such a name any more, on any system. Those that exist can
  still be used; `visiofirm db status` names them, and where they share a folder it stays with the
  other: one is deleted once it has no images and videos.
- **Projects made from Python**: a name that a project in another folder has gets a number, where the second ended in
  a database error. To know the names, `ensure_unique_project_name` opens the database, and makes or
  upgrades it first. `.tar.gz`, `.tar.bz2` and `.tar.xz` are unpacked, where `extract_archive` left a `.tar.gz` as it was
  without a word, and another kind of archive is refused. Nothing in a tar is written outside the folder: a name that
  starts with `/` is placed below it, a link to another file of the archive is a copy of that file, and an entry that leads
  outside is left out and named. An archive with a file and a folder of one name is refused with a reason.
- **An export of a project with a slash in its title** ended in an error, or was written to another folder. What a file's name
  cannot contain is an underscore in the archive's name.
- **Two templates of one name saved at the same moment** each get a key; the second ended in a server error.
- **A Redis that does not answer** holds up nobody's saves when a job stores its results on SQLite. The job asks for
  30 seconds, then it fails and says that the job queue did not answer.
- **Incidents and support bundles** hide more addresses that a chat takes messages by: those of Teams' workflows, of Slack for
  government, with a port or a version in them, and in JSON. A picture named `a@2x.png` or `cam1@front.jpg` is no longer taken for an e-mail address, and a support bundle
  with a long text in it is made in seconds, not minutes.
- **`VFPreAnnotator.stop()`** ends in the status `stopped`, not `failed`.
- **`visiofirm pull` deleted everything in the clone's folder that was not in the export**: notes, trained weights,
  corrected labels, pictures not pushed yet. It now touches only the files that the clone or a pull put there. A clone
  made before has no list of them: its first `pull` deletes nothing, and keeps aside what it would overwrite.
- **`visiofirm config set` rewrote visiofirm.env**: comments, blank lines and the order were lost, a value with `#` or
  quotes was read back as another, a link became a file and a read-only file was replaced. It now changes only the
  lines of its keys, however they are written, and refuses what the file cannot hold.
- A `clone` or `pull` that is killed is put right by the next one. `push` that is stopped says how many images it sent.
- **An address is shown without who signs in there and without its query**, in the terminal, the log, incidents and
  the support bundle: `redis://***@cache/0?***`. A password with a `/` or an `@` in it, one in a query, and the one in
  a server's address after "Cannot reach" were shown. Where it cannot be told from the rest, only `redis://***` is.
- Two `visiofirm config set` at the same moment both take effect.
- A terminal that cannot show `✓` no longer makes a command fail that did its work. Colour codes are written only
  where the stream itself is a terminal, and an empty `NO_COLOR` counts as not set.
- **`visiofirm projects delete` removes only a project's own folder**: given a path, such as `/photos/Cars`, it removed
  that folder from the disk, and the project Cars with it. It now takes a project's exact name, says which folder and
  how many images go before it asks, and without a terminal needs `--yes`. Anything else ends with 2.
- **`visiofirm columns --remove ..` and `tasks --remove ..`** deleted the whole project, as `columns/..` in an address
  is the project. Such keys are refused.
- What an interrupted call has to say, such as the id of the upload it was in, is printed after Ctrl-C.
- **A setting that cannot be used is named in a line**, with what is wrong with it and where it was read, the
  environment or a file, and every command ends with 2; `--help` and `--version` warn of it and answer. It was a
  traceback, also of `visiofirm config set`, which now puts it right, one setting at a time. A server started with
  uvicorn or Docker refuses to start with the same line at the end of its log. A `VISIOFIRM_DATABASE_URL` that is no
  address is found at the start too.
- **No password in the terminal or the log**: `visiofirm config set` and `config show` printed the database's and the
  queue's, and `config set` the signing key; a wrong setting was quoted with its value.
- **A command that is stopped leaves nothing half done**: a `clone` that does not get there is removed, so the next is
  not told that the folder is not empty; a `pull` puts the new files in place once it has all of them, and the old ones
  stay if it cannot; `login` revokes the token it could not store; `uploads send` says how to carry on; a support
  bundle and the settings file are complete or not there, and the latter is never readable by others for a moment;
  `projects delete` and `users passwd`, once begun, are finished first.
- **A command that fails says so in a line on standard error**, never with a traceback: a file that may not be written,
  a damaged sign-in or clone file, a question that nobody is there to answer (2), an error nobody foresaw. With
  `VISIOFIRM_LOG_LEVEL=DEBUG` in the environment the traceback is shown too. `visiofirm runs | head` ends quietly.
  A `document --apply` or `fields --remove` that answers would be lost by says which, and that `--confirm` goes ahead.
- **`visiofirm track` of a video that is not there and `visiofirm ocr --region` with words in it** printed a traceback,
  and `visiofirm tag --delete` without a name looked for a tag called None. Each now says what is wrong.
- **An upgrade that is broken off** on SQLite, by a crash or a power cut, leaves the database as it was and can
  simply be started again. Before, the next start could fail with "table ... already exists".
- **Servers that start at the same moment** wait for the one that makes or upgrades the database, on SQLite and on
  PostgreSQL. Before, the others could fail to start.
- **Deleting many images** no longer takes longer the more images there are: 1,000 of 50,000 take 0.2 s in the
  database instead of 21 on PostgreSQL and 41 on SQLite. Migration `0031_deletion_indexes` makes the indexes, which
  takes one or two seconds for each five million rows.
- **An assignment that is refused changes nothing**: the images' earlier tasks were gone. The same goes for a
  rejection and a skip, and two people who assign the same images at once wait for each other.
- **Something deleted while you work with it**, an image, a task, a column or the project, gives an answer that says
  so, 404 or 409, and no longer an error of the server. An image is saved although one of its columns was just deleted.
- **A video, or its project, deleted while its frames are registered** or one of them is saved is a 404, where it was
  now and then an internal error. Saving a frame that is there already writes nothing for the frame itself any more.
- **A CVAT file for `phone.mp4`** went to `phone.mov` when a project had both. The full name counts first; if only
  the name without its ending fits, and more than one video has it, nothing is placed and the import says so.
- **A project that was deleted while files were still coming in** could leave an empty folder, and its name was then
  taken for good. Such a folder goes, unless something is in it.
- **A video that is cut short**, by a copy that broke off, was added with the pictures it still had and no word on
  the others. The import says so now, for MP4, MOV, MKV, WebM and AVI, whose files tell how long they are.
- **A video that was trimmed without encoding it again** still holds pictures before its beginning that are not
  played. They were counted as frames at its end that have no picture, or called damaged. They are left out now.
- **A server that was killed while it created a project** or added files left files in the project's folder that no
  record named, and a folder without a project kept its name taken. The next start now puts such files back into
  their upload, to be imported again, finishes taking back a creation that had failed, and lists the frames of a video
  that had none yet. A project whose creation was broken off stays, with what was already in it. What earlier versions
  left is named by `visiofirm db status`, and by `visiofirm status` outside a clone; it is never deleted.
- **A file that could not go back** into its upload when an import failed, for instance on a full disk, was
  deleted. It stays in the project's folder and goes back at the next start.
- **`VFProjects.new_project` and `process_local_data_path`** left the copies of pictures that could not be
  read, or added, in the project's folder.
- **The times of the pictures of a video from before** are measured once, when an export or an import first needs
  them, and kept in the database (`video.picture_times`), where every server process read the file for them again.
  The upgrade measures nothing; no frame gets another number or another picture by it.
- **A video whose beginning is damaged** had each frame's picture taken from later in the video by trackers, exports and the
  assistant, as they counted from the first picture that could be read; so its labels were on other pictures than
  on the page. They count from where the file begins, name the frames that are damaged, and an import says which
  part of a video cannot be shown, also where the rate varies.
- **Videos whose frame rate varies**, as many phones record: a video added from now on has one frame for
  each picture, its true count of frames and its mean rate. Videos added before keep their numbering, and
  what was drawn on them stays on the pictures it was drawn on; exports, tracking and the assistant now take
  those pictures too, where they could take one some frames away. An export numbers every picture by its place
  in the file, as CVAT and other programs count them, so that an import shows each box where it was drawn; of a
  track with objects on two old frames of one picture it has that of the later, and `missing_files.txt` says how
  many were left out. To get one frame for each picture, add the video again; its labels do not come along, but
  the boxes, polygons and skeletons do with an export to CVAT XML that is imported there.
  `GET .../videos/{id}/frames` tells with `seek_to` where to go in a video for a frame's picture.
  On a video of varying rate added before, the editor can show another picture for a few frames than 1.6.1 did,
  mostly just before a long pause: Chromium showed the next picture there, while exports and tracking took the one
  that is shown now. Boxes drawn on those frames are where they were; look at them, and move them if need be.
- **Boxes past the end of a video** whose count of frames was a guess, as of a Matroska file that does not start
  at 0: an export names their frames in `missing_files.txt`, and an import from CVAT XML says how many it left
  out. A video added from now on has the count of the pictures in its file.
- **Fields shown by another field** (`show_if`): a required one that is hidden no longer keeps an object from being
  approved, a default shows the fields listed before it too, and an emptied date of an object is no value.
- **Bulk actions**: an image deleted while the job runs is left out and not counted, where flagging or tagging
  stopped with an unexpected error; a tag is checked against the fields of that moment, and one that does not
  fit is refused with the reason.
- **What the assistant saves on a video's frame** has its origin, and is undone with the rest of its session.
- **A model's events and segments keep their run** when the answers of their video are saved again, where each save in
  the page made a run of its own (`model:manual`) and took them away from the model's, whose counts fell to 0. An event
  or segment sent through the API may name its `run_id`. Runs made that way before stay in the list, most with no predictions.
- **Files of metadata** that are not UTF-8, or have a cell too long to read, are refused by name, where the
  upload stopped with an unexpected error; so is JSON nested more than 100 deep. JSON with a byte
  order mark is read.
- **Webhooks**: when a webhook that hears of a save is deleted at the same moment, the other webhooks are told of the save
  all the same. A receiver's answer with a NUL character in it is kept in the log of deliveries, an address with
  something else than an IPv6 address in its brackets is refused with a word on why, and a fault of the server while it
  sends is an incident and no longer an error of the receiver. A packed answer is not unpacked: a small one could fill
  the memory.
- **Incidents**: an unexpected error is recorded also when its text or its context has a NUL or half a character, or when
  the person or the project it happened to is gone by then; only what is gone is left out. One in a plugin that listens
  to events is recorded too. The secret of a webhook (`whsec_...`) and the token in the address of a chat are taken out,
  and a long word, such as a picture quoted in an error, no longer holds the server for minutes. Known incidents of
  failed jobs are listed once more after the upgrade: the function in which they are recognised has another name.
- **Administration**: one administrator who can sign in is always left, also when two disable or remove each other at the
  same moment, and when the list is set as a whole. A search of the audit
  trail or of the incidents takes `%` and `_` as they are. On PostgreSQL an agent whose token was never used is listed
  after those that were.
- **Background jobs with Redis**: a job that waited half an hour for a worker, or ran for as long without a word, was
  started a second time, and one whose worker had ended waited until another worker started, or for ever. Now each
  process says every 15 seconds that it is alive. A job whose process has been silent for 5 minutes goes back to the
  queue, up to three runs, and is marked as failed otherwise (`job_lost`), with an incident. What such a
  process would still store, should it only have been asleep, is not stored. Jobs that an earlier version left running
  are taken up or marked as failed after 30 minutes, and block their target no longer; the guide to upgrading says in
  which order to update workers on another machine. A worker waits for Redis when it goes away during a job, too. A job
  shows as running from its start, not from its first progress; two requests at the same moment
  start one job; the password in the address of Redis is not printed; and a fault in a plugin's `job_router` is an
  incident.
- **The class balance** of a project is counted at one moment: an image deleted meanwhile made it fail.
- **Tracking poses** in a video: a pose is matched by the joints that both frames show and by the box around it. Joints
  that a keyframe or the model leaves out no longer lose a person, and one or two joints that happen to be near no
  longer decide whose pose it is where people cross.
- **Evaluating a run**:
  - The average precision takes the most confident prediction of an object as the right one, as COCO does. It took
    the one that overlapped most, so that a second, less sure prediction could count against the first: AP and mAP are
    now within a few thousandths of those of pycocotools, and mostly higher than before.
  - Two near misses no longer stand in the way of a match: with several objects close to each other, some that overlap
    enough were counted as missed. This goes for people's agreement in *Compare* and in the analytics too; one
    that is stored stays as it is until the image's annotations change or *Compare* is opened on it.
  - A run and its baseline are measured against the annotations of one moment, whatever people save meanwhile.
  - A pose is measured by the joints that its Final annotation has labelled, as COCO does. A joint that nobody had
    labelled was compared with a place in the corner, so that a pose with some of them was not found. One without
    any labelled joint is not to be found. Two people's poses are compared by the joints that both
    labelled, in either order alike; with less than half of the joints of the one who labelled fewer in common, they
    do not match.
  - Evaluations that are stored keep their figures. Evaluate a run again before you compare it with a new one: the
    page, the API and the SDK say which were measured in an earlier way (`outdated`, `result.method`), and the page
    offers to measure them again where their predictions are all still stored (`repeatable`).
- **A `#` in the name of an image, or of the folder that the data is in**, no longer makes a video's frame of it: the
  image is downloaded, pre-annotated, in the similarity index and in the assistant's list, gets its metadata from a file,
  and the SDK takes its answers.
- **Versions**: a commit is not found by `%` or `_`, a tag or branch that is protected at the moment another
  person deletes it stays or is gone for both, and the log has a commit that waited for another after it.
- **Tracks**: an undo or a merge of a version brings back a track that was merged away since, where it
  stopped with an unexpected error; an object whose track has another class by now comes back without it
  (`objects_without_track`), and one that came back has lost the values set on it
  (`tracks_without_values`): the assistant's note says both. Two values set at once on the frames of a track are both kept, and a track
  takes another class together with the values on its frames. A frame with an object of another class than
  its track, which older versions could store, can be saved again. A class that a `project.json`
  drops takes only the tracks of its own task.
- **A track without objects goes**, whichever way its last object went: deleted by `DELETE /annotations`,
  `POST /annotations/delete` or one at a time, put on another track, replaced by a save, a merge or another tracking
  run, or a suggestion turned down. It stayed in the list, empty, unless its frames were saved many at once. Undo of an
  assistant's session brings it back with its values. A draft of one frame, which is what the page saves, keeps it.
- **An import of annotations that is cut off**, by the server's end or a full disk, leaves whole pictures: some with
  their new objects, history and stage, counted by the import's run, and the others as they were. The run counted all
  of them before, the pictures had no history, and videos had tracks without objects. Import the same files again
  to have the rest. Others can save while a large import is stored, on SQLite too. A picture or a video
  that a colleague deletes meanwhile is left out, and an import into a project that is deleted is refused with a 404,
  where either ended with an unexpected error or as a success without the files. An import that ends after its dialog was
  left is told as a warning when files were skipped, with the first reason, where it was a success. Objects of a class
  that is renamed meanwhile get its new name; a picture with one of a class that is deleted or merged meanwhile keeps the work
  it has, and is named. A track without a recorded maker is deleted when an import replaces its last object, unless a
  person saved that object: each import left its tracks behind, empty.
- **The preview of an upload** called Label Studio, LabelMe and `classes.json` files "not a COCO file", though the
  import reads them, and said nothing of CVAT XML and DOTA files. It names what they are, one line per format.
- **Files of annotations that are broken, or in another encoding**: UTF-16, as Windows programs save text, is read, and
  XML in the encoding that it names; of other text the import says that characters were replaced. JSON, YAML or XML
  that is too deep, numbers of hundreds of digits, and coordinates that are no number or a billion pixels away
  ended an import with an unexpected error or were stored. The file or the object is refused with the reason. So is
  whatever else a file has that no reader expects: it never stops the import of the others. A `data.yaml` with aliases
  (`*name`) that stand for more than a million characters is refused. So is an archive that is encrypted or damaged.
- **Names in archives**: a member called `C:/x` or `C:\x` is not unpacked, whatever the system, and it is named, as one
  whose path leads out of the archive.
- **Whose labels a file has**: the exact name counts first; one in another case (`IMG_1.txt` for `img_1.jpg`) where only one
  picture fits it. Where the labels of two pictures would come to one, such as `train/a.txt` and `val/a.txt`, or `a.png` and
  `a.jpg` where the project has one of them, neither is taken and the import names them; they were mixed.
- **Turned boxes of CVAT** (`rotation`) were stored upright. They are the polygon of their corners in tasks of polygons, rotated
  boxes in Oriented Bounding Box projects, which read CVAT XML now, and in tasks of boxes the box around them; the
  import says how many.
- **Classes of YOLO files without a `data.yaml`**: Label Studio's `classes.txt` and CVAT's `obj.names` give their order. They were
  passed over and the numbers taken for the project's order, so that classes could be exchanged. If they differ from
  each other or from a `data.yaml`, no YOLO label is imported, and the import says so. Nor is one where such a file, or the
  `classes.json` of label maps, cannot be read and no other gives the order: the project's order was taken for it.
- **Other files that are read**: ICDAR 2013 as it is distributed, with commas and the text in quotes; DOTA files that have only their
  headers are no longer called malformed. Label PNGs give objects the defaults of their attributes. A project of
  videos says which files of annotations it does not read.
- **VisioFirm JSONL and Parquet lost the values of a whole track**: an object of a video has them in its `attributes`, with
  its own values of the frame, as in COCO video and CVAT.
- **VisioFirm JSONL and Parquet lost the track of an object**: each object of a video that is on a track has its
  `track_id`, the number the other video formats write.
- **A long export behind nginx ended in a 504**: `deploy/nginx.conf` waited 300 seconds for the first byte, and an
  export is built before it. It waits an hour at the addresses of an export and of an archive of images; copy the
  `location` into your own file.
- **The formats in the menus**: the bulk menu of the image browser offered 3D and video formats to every project,
  which their export then refused, and never CVAT XML, DOTA, LabelMe, Label Studio or the text formats. It and the
  video page's export dialog offer what the project can be exported to; a video project that marks events beside its
  boxes gets VisioFirm JSONL, the one that carries both. The image page's export dialog offers a plugin's formats too,
  and that of videos always has VisioFirm JSONL.
- **`MASK` of a Bounding Box project** was a black picture per image. It is the boxes, filled.
- **Texts read from files**:
  - a text without a class of the project, as every one of ICDAR and PaddleOCR, was given the class `text` even where the
    project has none of that name. It gets `text` where that is a class, else the project's only class, else its first;
    with several classes the import says how many were given it;
  - PAGE-XML: the language was never read; a region without a place in the reading order got one that another has, and
    goes behind the others now; a class with a semicolon in its name was cut there. **The export writes `%`, `;`, `{` and `}`
    in a class's name as `%25`, `%3B`, `%7B` and `%7D`** in the region's `custom`;
  - PaddleOCR: a text with a line separator (U+2028, U+0085) broke its line, and the whole picture was not read;
  - COCO-Text, PAGE-XML and PaddleOCR say what was wrong, a picture that the project has not or a bad shape, where
    it was "malformed annotation", or nothing for a part of a PAGE-XML file.
- **COCO files**:
  - a picture named with its folder (`val/plain.png`), or in another case, is found for every annotation type, no longer
    for masks alone. Where the file has several pictures of that name in other folders, their annotations are left out
    and named, as a project has one picture of a name: they went to one picture before, for masks;
  - the attributes of masks are read. They were written and never came back;
  - of an outline in several parts the largest is kept, no longer the first, and the import says how many were left out.
- **Label Studio exports**: the picture's address is written escaped (`a%20%26%20b.png`), as Label Studio reads it. A name with
  `&`, `+`, `#` or `%` was cut there, and its labels were lost on the way back; older exports are read too. An empty file
  is named as a Label Studio file without a task, no longer as broken COCO.
- **MOT: frames count from 1**, as in the MOT challenge and as its tools expect. They counted from 0: anything of yours that
  adds one to the numbers must stop doing so. The pictures of `extract_frames` keep their names, which count from 0.
- **Mask sequences number objects**: every object of a video has a number of its own, the same in all frames of its track. They were
  counted class by class, so that objects of two classes had the same number, and one object another number in each
  frame. A video with more than 255 of them has PNGs of 16 bits.
- **CVAT XML of videos**: a value that was cleared in a frame is written as an empty `<attribute>`, and read as cleared, where it
  came back from the frame before. An import says when a file has tracks and none could be used.
- **Files that were not used are named**: YOLO and ICDAR label files and label PNGs of which nothing could be imported, as they are broken,
  of another size, of classes the project has not or of no picture in it, were in the server's log alone. They are
  told in one line for all, since such a dataset has a file per picture.
- **Text exports of projects with an object storage**: PaddleOCR's crops were missing where the server had no copy of the
  picture; COCO-Text listed the texts of pictures that are gone, without the pictures.
- **A plain box in a task of polygons**, which the API and the SDK can store, was in no YOLO file and no mask, and in COCO without an
  outline; it came back from no format. It is written as its four corners where a format wants an outline
  (YOLO, COCO, the masks), in COCO with `"shape": "box"` beside them; CVAT, Label Studio, LabelMe and COCO give it back as the
  box it was. So rectangles in such files of others are imported into tasks of polygons too, and no longer left out.
  In COCO of a video, an outline among boxes has its `segmentation`, as in pictures.
- **Pictures that differ only in their suffix**, such as `plain.png` and `plain.jpg`, wrote the same label file in YOLO, Pascal VOC,
  masks, DOTA, LabelMe, KITTI, ICDAR, PAGE-XML and TXT, and one's labels were lost. **The later one is `plain_jpg.jpg`
  in these archives, with `plain_jpg.txt`**; `picture_names.txt` in the archive says so, and the import reads it. PaddleOCR's
  crops are named the same way. A label file of others that fits two pictures of the project is refused
  with both names, where one was taken.
- **A run's counts follow its classes**: `by_class` kept the old name of a renamed or merged class.
- **In a video the boxes belong to the picture you see**: while a frame decodes, the
  canvas keeps the picture before it with its own boxes, and nothing is drawn on a
  frame that is not there yet; a longer wait is said. Matroska files, whose times are in
  whole milliseconds, played with every third box one frame off. A video whose
  pictures the browser cannot show, or that breaks off, says so, with *Retry*.
- **A shape in hand when a video's frame changes** is not left unfinished: a note says what
  was dropped, and a drag of a shape or of the timeline ends there, also when another video is
  opened. Undo ends a drag first.
- **A click in a video is not an edit**: clicking a tracked box made it yours, and a click with
  the rectangle tool could leave a box of two pixels. A corner dragged past the opposite one
  goes on as that corner, and an unfinished polygon can be corrected without a track being
  made for it.
- **A video's events and segments** can be changed after they were saved by themselves:
  the change was lost. *Delete* takes the one you were asked about.
- **Track** says why when the server does not answer, where it did nothing.
- **In a 3D scene** a fitted box has the class of the click, not the one picked while it was
  fitted, and a box held in a side view stays in its scene. The 3D view and long videos use
  less of the processor, and the view gives its graphics memory back when it is left.
- **Unsaved project settings are not lost**: leaving the page asks first, and what you
  change while a save runs stays. The class card shows the classes of the open task, not
  of another one.
- **An answer that comes late stays where it belongs**: in the image browser, the import
  dialog, the webhooks, the admin console and the assistant. Buttons there send once,
  however often they are clicked, and a list that cannot be read says so and can be tried again.
- **An import tried again goes to its own project**, whichever import dialog is open by then.
- **Editing a field changes only what you touch**: a "show only when" with several values, a
  description, an option or a type that the dialog does not show stays as it was.
- **Enter in a class's name asks before two classes are merged.** It merged them at once.
- **Deleting a task or changing who sees a project keeps the page open**, with what you typed.
  Archiving, transferring and deleting a project say first that unsaved changes will be lost.
- **Copy buttons work on plain http too**.
- **A mask added during a brush stroke** wipes nothing of the stroke, and a corner dragged
  past an edge at the picture's rim leaves the box inside the picture.
- **A deletion never takes more than was named**: `DELETE /annotations` with
  `start_frame` or `end_frame` but no `video_id`, or only one of the two, deleted
  the whole video or project. It now answers 422 (`incomplete_scope`), as do
  frames without their video in every other way in, and a query parameter that a
  request which stores, accepts or deletes annotations or a class does not know, or
  that is sent twice where one is taken: `DELETE /annotations?class=car` deleted everything. An empty `image` is not found.
  A bulk action that gives both `images` and a `filter` or `queue` is refused;
  the SDK refuses `origin` and `run_id` beside the keywords of 1.4, and an
  agent's destructive tools refuse an argument they do not know. In `origin`,
  only `*` is a wildcard: `_` and `%` stand for themselves.
- **Predictions stay in their project**: they are refused for an image or with a
  run of another project, and a change by ids stays in the task it is asked for.
- **A batch of images is stored together**: `POST /annotations/batch`, and the SDK's and the assistant's batches, took
  some 30 statements an image. 500 images take 1.4 s instead of 5.9 s on PostgreSQL, 0.2 s instead of 1.0 s on SQLite.
  Each image has the same events as before; all their `annotations.saved` come before the first `image.submitted`.
- **Accepting suggestions means the same everywhere**: without a `min_confidence` the assistant's `accept_predictions` and the
  bulk action of `/images/bulk` took every suggestion, where the API, the SDK, the command line and the page take those
  from 0.5 up. Now all do; the tool's preview names the threshold. Send `min_confidence: 0` for all of them. Suggestions
  that are named by their ids are still taken however unsure, and a bulk discard still takes every one.
- **Deleting is the same everywhere**: `DELETE /annotations` left no decision about the suggestions it took away,
  Undo of an assistant's session did not bring back what it deleted, and it withdrew an image's approval while its
  stage stayed *done*. It now does what `POST /annotations/delete` and the assistant's tool do.
- **Two people changing a project's schema at once**: two changes of its columns at the same moment each get
  their version, where one got an error and its values were not worked out; a class, field or column that
  someone adds while a `project.json` is being stored stays, and values are not written over what someone
  saves meanwhile. `GET /projects/{name}/schema` has an `ETag`, and `PUT` takes it as `If-Match`: a document
  read before someone else's change is refused with `412 stale`, not stored over it (`if_match=` in the SDK and
  for the assistant, `--if-match` for `visiofirm document`). `project.fields.add()` and `.remove()` send
  it, and read the schema again when it changed. **Settings → Tasks & fields** does too: it puts your unsaved
  changes and theirs together, to look over and save again. Where both changed the same thing it asks which
  stays, and what you changed of a class or task that is gone by then is shown, to copy. The attributes and
  skeleton of one class (`/classes/{class}/schema`, `project.class_schema()`, `set_attributes`, `visiofirm
  schema --set` and the dialog in the settings) work the same way, with the same tag.
- **Two people on the settings page's forms**: saving one sends only what you changed in it, so a description
  or a threshold that a colleague stored since you opened the page stays. Two changes of different settings at
  the same moment both stand, also through `PATCH /projects/{name}/settings`.
- **An answer saved while the fields change** is checked against the fields it is stored under: an option
  taken away at that moment is no longer stored.
- **`If-Match` behind a proxy that marks tags as weak** (`W/"20"`), as some do when they compress, is no
  longer refused. `visiofirm schema CLASS --if-match N` without `--set` says that it changes nothing.
- **Two people saving at once**: of two saves with the same `If-Match` one is
  stored and the other gets 412, also for the answers to an image's fields, and the
  `ETag` a save returns is that of what it stored. Two first answers no longer
  end in an error, two saves of one person's set no longer keep both, and a set, a
  track or an answer saved during a change of classes is no longer refused with 409.
- **A track keeps what each frame sets on it**: of two frames saved at once with
  different attributes of one track, one was lost. An object saved while its
  track gets another class, or is merged into another track, is refused: it kept
  the old class, and its frame could not be saved again, or it lost its track.
- **Nothing is half stored**: accepting, discarding, relabelling, deleting and
  clearing keep their decisions and the history in one step with the change, and
  the predictions of a new model run, import or track replace the old ones in
  one step: if it fails, the old ones are still there.
- **A task just added is listed with its classes**, also on the project's page.
- **An object of a class that is gone is refused**: a save by a person, single or
  batch, with a class that the task does not have, such as one deleted meanwhile,
  answers 400 and names it, and the editor says *Not saved*. Predictions and
  imports are taken as before, and a class the image already carries, also in
  its predictions or someone's own set, may stay.
- **Spaces around a class name are dropped** when objects are sent. A class that
  is stored with them keeps its name.
- **Only scores from 0 to 1 are stored**: objects a model gives NaN or 7 are left
  out, and the result of a pre-annotation run counts them (`left_out`).
- **A mask sent without a box gets one**, and **a polygon without area**, all its
  points on one line, is refused, or skipped by an import. One already stored may
  stay, and no longer fails the image's page, a list or an export.
- **What older versions stored can be read and saved**: a score outside 0 to 1 is
  shown as 0 or 1 instead of failing the page, and an object with a blank class
  does not keep the others from being saved.
- **An export of a version leaves out columns that count labels** (JSONL and
  Parquet): they had today's numbers.
- **The canvas and what is around it**: the picture takes the room a folded panel leaves,
  also before the window was resized once. The name of a shape under the pointer does not
  stay after the shape is gone. Predictions the filter hides are gone from a label map too.
- **Pasting where it does not fit**: a shape goes only into a task that has shapes of its
  type and its class, and a note says which does not fit. It was added all the same.
- **A side of a box dragged onto the opposite one** stays a pixel long. The box had no
  size then, and the image could not be saved.
- **A mask sent through the API without `bbox`** shows in the editor, and is kept when its
  class is painted on.
- **An export has every picture, or says which it lacks**: with media in a
  plugin's object storage, pictures that a server had not opened were left out of
  exports and image downloads, and only the log said so. They are fetched now, as
  are videos, point clouds and the files of tracking, pre-annotation, OCR and the
  similarity index; what an export, a run over many images or a thumbnail
  fetched is removed again. Uploaded videos reach the storage too. An outage
  fails the export or the run with the reason (503) instead of counting every image as bad. A file
  that is gone is named in `missing_files.txt` in the archive, the header
  `X-Missing-Files`, the activity tray, the `missing` of a bulk export and of
  `export_dataset`, the SDK's `MissingFilesWarning` and `visiofirm clone`.
  Exports are built on disk, no longer in memory. See
  [Exporting](docs/guides/exporting.md#files-that-are-gone).
- **An upload never takes the place of a file that only the storage has**: a name
  is free only when no record of the project has it, whichever way the file comes
  in. Such an upload used to be accepted, put its pixels under the old labels and
  replaced the original in the storage. When two servers take one name at once,
  the second is refused.
  An answer with such names says once what to do if the project's file was
  lost; `POST /projects/{name}/images` and the SDK's `upload` give a reason for
  every file they refuse.
- **An upload that the storage cuts off** keeps and announces the images that got
  in, and names the rest. An import can be repeated with the same upload and takes
  exactly those. An image that somebody annotated meanwhile stays. An import of an
  upload with no files in it is an error, no longer a success with zero images.
- **In the image editor**:
  - A joint dragged and then given another visibility in the object pane stays
    where it was dragged to.
  - *Export* works again after the split is turned off with shares that do not add
    up, and without a format it goes back to the formats.
  - Drawing in a task without classes says so. The shape it made could not be saved.
  - Pressing on a 3D box on its photograph, or on one of its handles, no longer
    counts as an edit.
  - A click selects a turned box where it is drawn, no longer where it would be
    if turned the other way.
  - A box turned with Alt and a drag is saved, and can be undone.
  - A box's corner can be dragged past the opposite one.
  - A box, polygon or pose being drawn when you go to another image or task is no
    longer put there: it is dropped, and a note says so. A brush stroke is saved on
    the image it was painted on.
  - A one-click shape is of the task and class it was clicked for, also when
    another is picked before the answer comes.
  - A shape copied on another page, or before a reload, keeps its size when pasted:
    the copied JSON has the size of its image, as `imageSize`.
  - A 2D shape pasted in a 3D scene, or something that is no shape, gives a note.
  - An image that opens on *Retry* is the one marked in the strip.
- An answer that arrives after you moved on no longer lands on what you look at
  now: the charts and numbers of another project's overview, the depth, camera or
  comparison of the image before, a section of the admin console, a saved
  evaluation, a conversation with the assistant, a list of organisations.
- In the admin console, an incident that loads late no longer takes the focus out
  of the field you are in.
- **A copy lost in the 3D view**: a key pressed after Ctrl+D before the screen had caught up, as with a large scan on a
  slow computer, threw the copy away and moved the box it was made of.
- **Work lost in the 3D view of a photograph**: opened for another image, it
  held the boxes of the one before until its points had loaded, and an edit
  meanwhile replaced the new image's boxes with them. It opens once its own
  points and boxes are in.
- **Work lost in the video editor**: a box pasted while a video loads, or drawn
  on one that did not load, replaced all the annotations of its first frame.
- The view you pick for a photograph, Depth or 3D, stays when you move to
  another image. One without a depth map shows the photograph and estimates
  nothing. A click on the open image's own thumbnail keeps Depth too.
- Approving an image and opening another one at once no longer drops the approval
  without a word: a note says that the image was not approved.
  The note names the image that was left, not the one in view, and leaves out
  one that was approved already.
- **A review skipped by approving twice**: where people may review their own
  work, a second *Approve* while the first was on its way, a *Retry* after an
  answer that got lost, or a second tab accepted the image it had just submitted.
  It stays waiting for review. The API takes the `stage` the image was read at
  with a save (`save_annotations` and `save_batch(..., stage=)` in the SDK, and
  the `save_annotations` tool of the assistant and MCP).
- An image accepted by a reviewer at the moment somebody else saves it no longer ends
  up done but not reviewed: the annotations and the stage are stored together.
- *Next task* pressed twice gives back the task it does not open; it stayed
  claimed for others until the claim ran out.
- Leaving 3D for a photograph that does not load shows the picture there is,
  and 3D opens again. `has_depth` of an image's camera is false once the file of
  its depth map is gone.
- In the project settings, a class name being typed is no longer wiped by a list
  that loads late.
- Item fields take no answers until those of the image in view have loaded:
  set earlier, they were saved to the image before.
- **Retry** of a comment, a skip or a rejection sends it as it was written, to
  its own image. **Skip** and **Reject** act on the image in view while the next
  task loads, and approving no longer moves you on from an image you opened since.
- A tour of the editor could skip its first steps on a slow machine set to reduce
  motion.
- **A hanging object storage** no longer keeps the rest of the server from
  answering: drawing an image, one-click segmentation, detection and depth fetch
  it as the editor's pictures are, and agent tools have threads of their own. A
  missing file is a 404 there; it was a 500. Estimating depth again, or a 3D box
  from it, needs the picture too, even where a depth map is stored already.
- **An idle worker reported an outage**: with redis-py 8, `visiofirm worker` logged
  "Redis unreachable while claiming" every few seconds while it waited for a job.
- **Plugins in a worker**: `visiofirm worker` runs the start and shutdown hooks
  of plugins, as the server does, so that an object storage or a schedule works
  there without a setting of its own; `app.state.worker` tells the two apart.
  What a job changes on a worker is now in the audit trail too. Plugins queue
  webhook deliveries with `visiofirm.services.webhooks.queue_delivery`.
- **Saved addresses that move**: a webhook or an LLM endpoint whose name led
  outside when it was saved is no longer called once it leads to this machine
  or a private network; saving the address again allows it. Addresses that were
  local from the start, such as Ollama's, keep working. Migration
  `0028_saved_addresses`; plugins send through `visiofirm.core.netguard.client`,
  which checks every connection, redirects included. `100.64.0.0/10` now counts
  as a private network.
- **The server installs nothing on its own**: Ultralytics could run pip in the
  running server when a file was no picture; VisioFirm now switches that off
  (`YOLO_AUTOINSTALL`). With Ultralytics loaded such a file also stopped the
  similarity index and gave a server error for its thumbnail. The index now
  skips it, and its job says how many and which (`unreadable`,
  `unreadable_images`).
- **Pictures from object storage**: with a plugin that keeps the media in a
  bucket, the editors also get the pictures and videos that this server has
  never opened; they answered 404. While the bucket does not answer, the
  answer is a 503 `storage_unavailable` instead of "File not found".
- **An export of a version has that version's classes**: with a `ref`, every
  format used today's classes and tasks, so after a rename YOLO left objects out
  and COCO gave them a category that does not exist. A commit now keeps its tasks
  and classes; an older commit has today's classes with the numbers they have, then
  those that only its objects name. No export leaves out an object whose class it
  does not know: it adds the class. Merging a branch and undoing an assistant's
  session bring such classes back to the project too.
- **A version after a task of its project was deleted**: its objects were read,
  compared and merged as another task's, or on SQLite as those of a task added
  later, which got the deleted one's id. They keep the task they had. Migration
  `0026_commit_home` stores it for the commits made before; one that a beta made
  before it deleted a task is named in the log, and reading it is refused when
  the task of its objects is not known. An undo is refused when it would bring
  back objects of a deleted task. A merge into `main` tells how many objects it
  left out because their task is deleted or archived (`objects_left_out`).
- **A commit on a branch keeps the branch's tasks and classes**: it stored
  those `main` had at that moment. A merge adds the branch's new classes after
  `main`'s, in the branch's order.
- **A branch read or written during a commit**: work saved on it could be missing
  from what was read, or be lost from the branch. A version is read as it was
  at one moment, and a branch is written, committed and merged one at a time.
- **Work saved during a merge or an undo**: on PostgreSQL, a merge into `main`
  and the undo of an assistant's session replaced what someone saved on the same
  image at that moment. They wait for each other, and the merge or the undo then
  sees that work.
- **Two people at the same moment**: two first commits, or two tags or branches
  of one name, ended in a server error or moved the first one's. The second is
  told that the other was first (409).
- **The same export twice is the same dataset**: images were shuffled anew each
  time, so an image could change split and files changed order.
- **An LLM endpoint saved without a change**: `PATCH /agent/providers/{id}` with
  an empty body answers with the endpoint, no longer with a server error.
- **Any key in an annotation style**: a key the server does not know keeps its
  value when the project's settings are saved, even one named like a method of
  the model (`json`, `copy`).
- **Names in exports**: a comma, quote or line break in a class or file name
  stays in its CSV column, and `&` or `<` in a project, file or class name no
  longer breaks Pascal VOC XML.
- **Rows and XML whatever the names**: DOTA and KITTI write a name of several
  words as one underscored field, so its objects are no longer lost on import,
  and Pascal VOC, PAGE-XML and CVAT leave out the control characters that made
  a file unreadable.
- **COCO `area`** of a polygon or a rotated box, in image, video and COCO-Text
  exports, is what the ring encloses, no longer that of the rectangle around
  it, so objects fall in the right small, medium or large bucket.
- **Messages to a busy assistant**: a message or an approval sent while a turn
  is running is refused without staying in the conversation, and a turn that
  cannot start no longer leaves its conversation stuck as running. An approval
  is answered once, and *Stop* frees a conversation whose server was stopped
  while it was working. A new message cancels the calls an earlier turn left
  behind instead of running them, and tells the model that they may have run.
  The panel gives back the text of a message that could not be sent, and an
  approval that could not be sent can be given again.
- **An approval is for one call**: with a model endpoint that repeats the ids of
  its tool calls or gives none, approving one call no longer lets a later one
  run without asking.
- **Organisation names**: two that differ past 64 characters, in accents or in
  punctuation, or are written in another script, are no longer refused as the
  same one; only the same name, whatever its case, is.
- **Model downloads**: a model that cannot be downloaded gives a clear error.
- **Values PostgreSQL cannot store**, such as a NUL character in a
  transcription, are refused with a 400 that says what to remove, no longer
  reported as a server error. In an attribute, an item field or metadata such
  a value was accepted, and then broke every filter on the project; it is now
  refused on both databases, an import leaves it out and says so, and migration
  `0025_readable_json` removes the characters from what was stored before.
- **Forms no longer covered**: *Comment* and *Issue* stay in sight beside the
  assistant's button, and only the page's own header sticks to the top, so an
  organisation's header no longer hides the form under it.
- **Class names**: RT-DETR, YOLO and imports know the names COCO and Pascal VOC
  give the same class (`motorbike`, `aeroplane`, `sofa`, `tvmonitor`), so
  detections of a project's `motorcycle`, `airplane`, `couch` or `tv` are no
  longer dropped. An exact name always wins, and two classes of a file or a
  model never become one: the other is skipped. RT-DETR no longer
  stores a hot dog as `dog`.
- **OCR of a region** reads boxes drawn tight around a line: the engine sees a
  margin around them, and the box stays as drawn.
- **A busy SQLite database** no longer answers 500: reading never waits for
  another change, and a write that waited ten seconds answers 503
  (`database_busy`) with `Retry-After`. The pages send it again by themselves,
  so an edit is kept and tables do not stay blank.
- **Project settings**: after a class was added, renamed or removed on the Classes
  card, saving *Tasks & fields* offered to delete the new class, and the dialog
  this opened swallowed the next click, such as on *Make private*. The card's
  changes now reach the builder, which keeps its own unsaved edits.
- **Editor**: the Skip and Reject panels open in front of the image strip; the
  strip ends where the list does; the reading-order tool picks the line clicked,
  not the one whose rotation handle lies over it; the 3D panel shows all its
  fields and the depth model's name on a narrow screen.
- A tool asked with `confirm: "false"` went ahead: only `true` confirms now, and
  any argument that is true or false refuses anything else.
- A dry run could promise what the call then refused, such as removing an
  organisation's last owner; it now makes the same checks.
- A webhook's id told people who may not see it which project or organisation it
  belongs to. Those who may not change a webhook see only the scheme and host of
  its address, as chat services put a token in the path, and no longer the
  receiver's answers; a receiver that echoes the request no longer puts the
  signature in the log.
- The first saves after a server start, if several came at once, could be refused
  with *Unknown annotation type*.
- Webhooks: a success was sent again when the database was locked as it was
  recorded; a lock also paused every delivery for half a minute. Four receivers
  that hang held up the other webhooks for minutes: webhooks now take turns. On
  SQLite, the answer of a webhook deleted meanwhile could be recorded for the next
  one made.
- Webhooks and model endpoints refuse a cloud metadata address however it is
  written, the IPv6 one included. Each request, retries included, connects to
  the address that was checked, so a host name that changes its address in
  between no longer gets around it; nor can it lead an ordinary user's model
  endpoint into the local network. Public addresses reached through NAT64
  (`64:ff9b::/96`) are allowed, and a bare `::1` in `NO_PROXY` is honoured.
- Two owners removing each other at the same moment could leave an organisation
  without one.
- The `commit` tool wrote to a protected `main` for people the API refuses.
- A download that was cancelled, timed out or stopped by its progress callback
  left its `.part` file behind.
- A setting left out of a change was put back to its default. Changing the
  sign-up mode alone turned the two-step sign-in rule off, adding a member again
  without a role made a viewer an editor, one workflow rule reset the others
  (review included), and one incident setting reset the other. What is left out
  now stays, in REST, the SDK, the CLI and the agent tools; the same goes for the
  annotation layout and the image browser's. `visiofirm admin signup` takes
  `--no-require-two-factor` to turn the rule off.
- An organisation's last owner could be made an editor or a viewer, which left
  it with nobody to manage it.
- The `wait_job` tool told anyone with a job's id what that job was doing; it now
  answers for your own jobs only, like `cancel_job`.
- An SDK answer that counts as empty, such as a class list without classes, was
  false in an `if`.
- The API's description of an error (`ErrorResponse`) left out `request_id` and
  `incident`.
- **The editors' saves**: the image editor compares the annotation itself with
  what was saved, so an undo followed by a new edit is no longer taken for
  saved. Each annotation of an image keeps its own undo steps and unsaved
  edits, the next image is shown once it has loaded (or says why it could not
  be, with *Retry*), and the video editor keeps the frames of a save that is
  still on its way when you change video.
- **Saves that overlap**: a frame saved again while its first save is on its way
  is sent again, a frame the server refuses no longer holds the others back, and
  what you draw while a video or a submitted annotation is read again stays. A
  save sends the image as it was when you saved it. Text the OCR model reads
  after its box was saved counts as an unsaved edit.
- **Read-only tabs**: no way to edit (the class search, the palette, SAM, paste,
  the panels) changes or saves anything while someone else's annotation or the
  comparison is shown.
- A class merged or deleted in one task of a multi-task project is in the image's
  history with the objects of every task.
- **Small windows**: at 1280x720 every tool of both editors is in view, the
  annotation tabs have a row of their own, and a strip that scrolls shows it.
- **Accessibility of every page**: the menu, the project cards and their menus,
  and opening an image from the grid work from the keyboard; dialogs keep the
  focus inside, close on Esc and give it back; every switch says which choice
  is on; secondary text is darker. `npm run e2e -- a11y` opens each page and
  main dialog, checks it with axe and for cut, covered or native controls, and goes
  through the main flows without a mouse.
- **Layout at 1280x720**: the 3D box panel and the attribute bar keep clear of the
  tool rail, the task switcher and Compare's *Approve* are whole, the image
  list's headers stand over their columns, and a long form's buttons stay in
  view. Images that cannot be loaded say so, with *Retry*, and an empty project
  says it is empty.
- The editor no longer shifts up by a few pixels when something in it takes the
  focus, and an archived project's editor shows its bottom bar whole.
- **A deleted project leaves nothing behind**: its settings, the people's views of
  its images and the limits of tokens naming it stayed, so a new project could
  start with them, and a token limited to a deleted project opened any later one
  of the same name. They now go with it, an id is never given twice, and
  migration `0024_deleted_projects` clears what is left from before: a token
  older than the project it is limited to loses that project, so make a new one
  if it was meant to have it.
- *Approve* pressed while the item's fields were still being saved no longer says
  that they changed since you read them: their saves go one after the other.
- **Pages load nothing from another host**: the icons (Font Awesome 6.5.2), the
  Inter font and the API reference's Swagger UI come with the package, each with
  its licence, so every page works without internet and no third party learns who
  opens one. `/api/v1/docs` no longer sends the schema's address to Swagger's
  validator, and `/api/v1/redoc`, which always loaded from its maker, leads there.
- A 3D scene's thumbnail asked for during its conversion is an empty pixel with
  `202 Accepted` instead of `404 Not found`, and the grid shows the picture once
  it is drawn, without a reload. Closing the import dialog after an import no
  longer asks for an upload the server has already taken.
- **3D scenes**: the viewer draws the scene only when something in it changes.
  With a box in the scene it was drawn again with every frame, which kept the
  graphics card (or, without one, every processor core) busy.
- Two changes of one person's preferences made at the same time are both kept.
- So are two changes of the metadata of one image or video, one by one or many together.
- The tool rail of a classification project works with the mouse too (zoom, reset,
  save, previous and next), and Esc lets go of a video outline of one or
  two points.
- **Importing COCO and other annotation files**: a dataset can hold files
  that are not annotations for this project. COCO's `captions_*.json` (no
  `category_id` or geometry), an annotation with a malformed box or polygon,
  and a `.json` or YAML file that is unrecognised or malformed no longer fail
  the upload preview (`GET /uploads/{id}/annotations`) or the import: unusable
  entries are skipped, the rest of the file and the dataset still import, and
  the server logs one summary warning per file with how many entries were
  skipped and why. The preview's `AnnotationSummary` gains `ignored_files`
  (filename, reason, skipped and total entry counts), shown under *Skipped
  annotations* on the new-project page and returned by the SDK's
  `inspect_upload`; wholly ignored annotation files are also listed in the
  project's skipped files after import. This covers semantic label maps
  (`classes.json`, malformed masks) and YOLO configs without names too.

- **Batch writes are one transaction**: `POST /projects/{name}/annotations/batch`
  stores every image of the request or none, and its events are sent only once
  it is stored. Before, a failure part way left the first images written. The
  work on a label map's pixels comes before the transaction, so a large batch
  does not hold up other people's saves on SQLite.
- **Two writers changing the same images** take them in the same order, so on
  PostgreSQL they wait for each other instead of ending in a deadlock. A write
  that has to give way there all the same answers 409, nothing stored, not 500.
- **Bulk actions** store whole batches of 200 images. A cancelled or failed job
  reports, and announces, exactly what it did; deleting images removes their
  thumbnails, depth maps and converted scenes too.
- **Bulk exports no longer pile up**: a built archive is removed after a day,
  and a project keeps its newest five. An export still being built or
  downloaded is never removed, and one that is refused leaves nothing behind.
- **Dates compare as moments** in column filters, `field` rules and column
  sorts, on SQLite and PostgreSQL alike, where they compared as text and
  `23:30-05:00` came before `20:00Z`. A bare date is its whole day in UTC, and
  `updated` *after* a date no longer includes that date. An offset from UTC of
  16 hours or more, which PostgreSQL cannot read, is refused when it is saved.
- **Versions keep label maps**: a commit of a Semantic Segmentation project
  recorded each class's bounds but not its pixels, so a change inside them
  went unseen and a tag could not be exported. Versions committed before this
  cannot give back pixels they never had, and say so; commit again to have one
  that can. Merging a branch is one transaction as well.
- **DOTA's difficult mark** travels through a class's true/false attribute
  `difficult`, in both directions; it was dropped on import and written as 0.
  Without that attribute the import's result says how many marks were dropped.
- **Pages sorted by name** in a video project came round again and again when
  followed by cursor, and class balance cut an example image's name at a `#`.
- Comparing versions (`GET /versions/diff`) stores nothing: each look at a label
  map with uncommitted changes kept a copy of it for good.
- **Large projects**: listing, exporting or bulk-editing more images than a
  database takes parameters (32,766 on SQLite, 65,535 on PostgreSQL) failed,
  and so did a video of that many frames. Recomputing custom columns works in
  batches (100,000 images in seconds rather than minutes), class balance is
  counted by the database, project lists and image pages no longer ask for each
  project's statistics or each reviewer one by one, and reads that take long
  no longer hold up other requests.
- Merging a branch into `main` refreshes the custom columns of the images it
  changed, and the class balance of a video project with several tasks counts
  one task's frames only.
- Counts in custom columns could stay at their old values when annotations were
  saved while the columns were being recomputed.
- **Windows**: comments showed the image's full path instead of its name, text
  read by Tesseract lost its accents, and a bug report or support bundle could
  keep part of a user name that has a space in it, or the cache folder's path.
- The async SDK reads and writes files on a thread, so a large upload or
  download no longer holds up everything else on the event loop.
- Two model runs on one image, or two changes of a project's custom columns, at the same moment no longer
  spoil each other: a run's counts lost images on SQLite, and on PostgreSQL a column could be reported as
  changed after somebody deleted it.
- **A filter rule with an empty list no longer matches every image.** `in []` matches nothing, and
  `not_in []` and `ne []` everything, for every key that takes a list, also inside `or` and `not`. On
  tags, status and some others such a rule asked nothing or failed: a bulk delete with
  `{"key": "status", "op": "in", "value": []}`, through the API, the SDK, the assistant or the command
  line, removed every image of the project.
- A class renamed, merged or deleted while somebody saves to an image no longer leaves objects with its old name,
  and a task somebody is just saving to is not deleted with that work. Two changes of a project's tasks, classes,
  class attributes or layout at the same moment are both kept.
- Renaming or deleting a class of a task of moments or time spans no longer changes the tracks of a class
  with the same name in the video's shape task, and taking the last attribute from such a class works.
- A change of a class in a new task no longer changes or deletes the tracks of an archived one, and a task that
  has only tracks can be archived but not deleted, as any task that holds work.
- A merge into `"bus "` labelled objects with a class nobody had. Class names lose the spaces around them wherever
  they come in, and a blank one is refused. An object that an undo or a merged branch brings back keeps its
  label as it was saved, and its class is called the same.
- The layout of a class stays when one task renames or deletes the class and another still has it.
- Renaming, merging or refitting a class that many images have is faster, and people who save meanwhile wait less.
  Custom columns of more than 200 images follow in a job right after such a change; if that job fails, is
  cancelled or goes down with its server, a running server does it again within about five minutes.
- An image deleted while its class is merged is left out, instead of one of the two being refused.
- **Filter rules that answered with the wrong images**, also in bulk actions:
  - `confidence` with `ne` or `not_in` finds the images where no prediction has that confidence. It
    included those whose only prediction has it, and left others out.
  - A `col` rule compares with each value of a list whole. `ne ["good", "bad"]` matched every image, and
    `in ["good, x"]` was split at its comma. A single text in a rule is no longer split either: give a
    list. The parameters `col.<key>=a,b` and `col.<key>__in=a,b` are split as before.
  - A `col` rule with `exists` and no value finds the images that have one, as `field` does. Without a
    value, every other operator is refused; `ne` matched every image.
  - `flagged` with `ne` finds the opposite of `eq`.
  - An operator that a key does not take is refused, with a message that names those it does:
    `status gt` was read as `in`, `attribute lt` as `eq`, `similarity ne` as `eq`. The guide to the image
    browser lists the operators of each key.
  - `ne`, `not_in` and `not` find exactly the images that the positive rule does not, for every key.
    `split ne train` left out the images without a split, `reviewer ne` those nobody reviewed, and rules on
    agreement and metadata those without a value. A saved view or a bulk action with such a rule now takes
    them too.
  - A list for a custom column in the SDK's or the assistant's `where`, such as
    `{"col.mood__ne": ["good", "bad"]}`, is compared value by value; `ne` matched every image. An operator
    that takes one value refuses a list.
  - On a video project, the assistant's `query_items` compares columns as on images. A range of dates and
    `has` on a column of several choices found nothing.
  - The page and its bulk actions send a column's filter the same way, so they take the same images, and a
    choice with a comma in its name can be picked.
  - "nan" and infinity are refused where a number is needed.
  - A file whose assembly was cut short, as the server was stopped, is assembled when it is asked for again.
    Asked for again with another checksum, or when the file is gone, it is refused.
  - Deleting a project takes no body, and is refused with one: it was meant for something in the project.
  - A number too large for the database was answered as an unexpected error and filed as an incident. In an
    address it is now a 404, as any id that nothing has; in a query or a body a 422.
  - The filter builder offers an item field only the operators its type takes.
  - A `not` group without a rule in it is refused; it matched every image. `and` and `or` without rules
    still filter nothing.

- **The Python SDK on a bad day**: waiting for a job or a 3D scene ends when its `timeout` is over, not up to a
  `poll` later. A large file no longer stays in memory while it is uploaded. A task cancelled while its
  files are being opened closes them, and one cancelled twice leaves no `.part` file. A refused download
  whose connection drops raises `Unreachable`, not an error of httpx. A write that found no free
  connection was never sent, so it is tried again. `create_project` and `import_files` stopped while they
  upload (Ctrl-C, a cancelled task) remove what they had sent; where that cannot be done at once, or the
  upload can be gone on with, the exception names its id.
- **The Python SDK deletes only what it is told to**: `project.columns.remove("..")`, `tasks.remove("..")` and
  `delete_class("..")` deleted the whole project, as `..` in an address is the folder above. A name that is
  empty, `.`, `..` or (but for a tag) has a slash in it, or reads so to a proxy (`..;`, `..\..`), raises
  `ValidationFailed`, and nothing is sent. So does a path given to `request` that would lead to another address.
- **A download of the Python SDK is the archive, or an error**: a redirect, a sign-in page or half an archive was
  saved as `cars.zip`, over the good one. The file is now put in place only when it is a whole archive, and
  two downloads to one place no longer mix. Such an answer to any other call raises `Unreachable`, which
  says so, where it was an error of pydantic or none.
- **No key in an error**: an `api_key` with a line end, as one read from a file has, was printed in the exception
  and tried again as if the network had failed. The spaces around a key are left out; one that a header cannot
  carry is refused without being shown. Nor are stored tokens and a password in the server's address.
- **The Python SDK waits as it is asked**: `Retry-After` may be a date, and `error.retry_after` says how long
  after too many attempts. A credentials file that is a link stays one.
- **What of the Python SDK can be pickled** comes back as it was: annotations, and answers that are only data. An
  image, a video, a run, a track, a queue or an incident read through a client is tied to its connection: that
  and the client itself refuse, and say what to pickle instead. So does the answer that holds a new token: no
  access token gets into a pickle.
- **The tokens `visiofirm login` stores** are written to a file that is its owner's alone from the start. It
  was restricted only after the token was in it.
- **The Python package says its types** (`py.typed`): editors complete `Client`, `AsyncClient` and
  `VFProjects`, down to the fields of an answer, and mypy checks a script that uses them, `where={"col.<key>": ...}` included. `webhooks.events()`
  and `webhooks.deliveries()` read as an error before.

### Known issues

This is a beta. These faults are known.

- **Evaluating a video run** also reads the predictions nobody has accepted yet,
  in tasks annotated on the timeline. Accept or discard them first.
- **A new comment, invitation or other addition** that meets a SQLite database
  held by another change for over ten seconds is refused, and has to be sent
  again by hand. For several people at once, use PostgreSQL.

## 1.6.1

### Changed

- **One slider everywhere**: every slider in VisioFirm (brush size and
  opacity, the predictions confidence filter, the pre-annotation threshold,
  export split ratios, frame rate, display preferences, 3D point size) is
  drawn the same in every browser, with a filled track and its value beside it.
- **Semantic segmentation**:
  - The brush size is relative to the image, from 1 pixel to a tenth of its
    longer side, with fine steps at small sizes. Ctrl+scroll resizes the brush.
  - Opacity runs from fully transparent to fully opaque.
  - The tool strip is tidied into brush settings and view settings.
  - The eraser clears only the class picked in the class list, so masks that
    touch or overlap it stay. Picking a class makes its pixels pulse, and they
    stay highlighted while the eraser is in hand.
- **Shift and drag pans** the image and video canvases, with a hand cursor,
  whatever tool is in hand.
- Ctrl+scroll, pinch and Ctrl with +, - or 0 no longer zoom the page; the
  browser's menu still does.

## 1.6.0

### Added

- **3D scenes**: annotate point clouds and meshes (PLY, PCD, LAS/LAZ, STL, OBJ,
  GLB) with 3D boxes. The viewer is levelled on the scene's floor without
  touching the file's coordinates; boxes are placed with "Add a shape",
  selected by click and fitted in the Top, Side and Front views with
  oriented-box handles and a rotate button. Exports to KITTI and nuScenes.
- **A new project page** (`/projects/new`) replacing the creation dialog: a
  searchable catalogue of project types by domain, with a preview of each.
- **Workspaces**: a switcher in the top bar (personal, each organisation, or
  all), workspace emblems, and invitations by email or link with a role and
  an expiry.
- **Admin console** (`/admin`) for install administrators: overview, usage,
  users, organisations, projects, access and sign-up policy, agents, system
  and audit log. The same reach from the API (`/api/v1/admin`), the SDK
  (`client.admin`), MCP and the CLI (`visiofirm admin`), with clear refusals
  for anyone who is not an administrator.
- **Semantic segmentation** projects: a class for every pixel. Paint the label
  map with a brush, an eraser, a fill bucket, a polygon fill or one SAM click,
  with "unlabelled only" to keep what is labelled; each stroke is one undo
  step and one draft save. Redo (<kbd>Ctrl</kbd>+<kbd>Y</kbd>) in every editor.
- Pre-annotation for semantic projects with UperNet ConvNeXt-T and
  SegFormer-B0 through `transformers`, and the YOLO26 `-sem` weights with the
  `ultralytics` extra; model classes are matched to the project's by name.
  Open-vocabulary detectors paint their masks into the map.
- Label PNG (Pascal VOC style, with `classes.json`) and COCO-Stuff RLE export
  and import; `GET`/`PUT .../images/{file}/mask`, `Project.label_map` and
  `Project.set_label_map` in the SDK, and `segment(mask=True)`.
- The agent's `get_annotations` reports a semantic image's labelled fraction,
  and `segment` paints a class on it.
