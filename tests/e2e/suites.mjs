/**
 * Every browser suite and how long it takes, in seconds on a developer's
 * machine: what run.mjs shares out between its lanes. A suite with sessions
 * is run one session at a time, each on its own.
 */
export const SECONDS = {
    people: {
        'a project shared from its own page': 6, 'who may not invite': 4, 'an attribute in three answers': 4, 'the menu of the settings': 3,
        'the first picture and the palette, by the keys': 4,
    },
    session: 13, threed: 27, sharing: 7, assistant: 9, security: 9, ui: 8, settings: 9,
    workspaces: 9, semantic: 11, multiannot: 8, incidents: 6, feedback: 21, 'component-kit': 18, 'every-page': 12, assignment: 9, tasks: 10, ocr: 9, w5: 8,
    w5v: 17, fields: 12, 'schema-builder': 8, 'video-fields': 12, model: 11, analytics: 17, webhooks: 15, keyboard: 11,
    bundle: {
        'what a visit asks for': 9, 'where an error comes from': 2, 'a page from before an upgrade': 3, 'what the browser kept from before an upgrade': 4, 'a scene whose viewer is gone': 2,
        'a connection that is lost': 3, 'a page that arrives without its script': 1,
    },
    approvals: { 'approved twice': 5, 'left before it is approved': 3, 'answers that are not stored': 10, 'the next task of a queue': 3 },
    shapes: {
        'a turned box': 2, 'a click with the rectangle tool': 2, 'a corner dragged past the opposite one': 2, 'a copy on another page': 2, 'an image that opens when asked again': 3,
        'a joint, dragged and then hidden': 2, 'the Export button': 2, 'a 3D box pressed on its photograph': 2, 'a project without classes': 2,
        'a shape half drawn on the image before': 2, 'a brush stroke held to the next image': 2, 'a shape half drawn in the task before': 2,
        'one click, answered after another task is taken': 7, 'a paste of something else': 2, 'a box pasted where boxes turn': 2, 'a box dragged flat': 9, 'a small object, seen from near': 4,
        'a corner dragged to the rim of the picture': 2,
    },
    suggestions: {
        'one suggestion, by the buttons': 4, 'one suggestion, by the keys': 5, 'a suggestion that does not show': 3,
        'another picture begins with its first suggestion': 3, 'one suggested text': 3, 'one suggested class of an image': 4,
        'one suggested mask of a label map': 4, 'Save keeps the suggestions, Approve takes them': 4,
    },
    canvas: { 'nothing draws while nothing moves': 18, 'what has the canvas drawn again': 8, 'a mask changes where it is painted': 5,
        'with a thousand shapes': 7, 'the images beside the one in view': 5, 'walking fast through the images': 3 },
    redraw: { 'every change shows, a few shapes': 7, 'every change shows, hundreds of shapes': 13, 'a shape dragged, then clicked': 3, 'the view at rest after a pan': 3 },
    cloud: { 'drawn when something changes': 31, 'the memory of the GPU': 4, 'another class while a box is fitted': 3, 'a box held to the next scene': 7, 'a drag while the page moves': 9, 'a box let go in a side view': 8, 'a number still being typed': 4 },
    turned: { 'a box drawn on a turned jpg': 3, 'a box drawn on a turned png': 3, 'a box drawn on a turned webp': 3 },
    'label-maps': { 'painted after Approve': 9, 'a mask sent without its box': 3, 'a mask that comes during a stroke': 3 },
    late: {
        'another project\'s overview': 4, 'charts gone after an upgrade': 2, 'another image': 2, 'the view chosen stays': 4, 'the boxes of another image': 3,
        'a comment for another image': 2, 'another section of the console': 1, 'incidents, answered late': 2,
        'organisations, listed late': 1, 'the fields of another image': 3, 'the points of another scene': 6, 'the frames of another video': 2,
        'the classes card, while one is renamed': 1,
    },
    'time-zone': { 'read in Asia/Kolkata': 3, 'read in America/New_York': 3 },
    names: { 'a class named as the folder above': 5, 'a class named with a slash': 5 },
    'project-settings': {
        'a schema edited while it is saved': 1, 'a class changed on its card, a dialog open': 1, 'a schema read twice': 1, 'a schema that cannot be read': 1,
        'the schema typed as JSON': 1, 'a copy left while it loads': 2, 'a task that cannot be added': 1, 'leaving with something unsaved': 8,
        'unsaved text and the Danger zone': 2, 'an old version viewed over typed JSON': 1, 'a field changed keeps what was not touched': 2,
        'the Danger zone, while it waits': 2,
    },
    'project-classes': {
        'a locked class list': 1, 'a change of a locked class list asked for': 9, 'a class list locked since the page opened': 1, 'the classes of two tasks': 1,
        'two class edits at once': 2, 'a class renamed to another': 1, 'what is asked before a class goes': 2, 'a class typed while another is added': 1,
        'a class edit that fails': 2,
    },
    'image-browser': {
        'images asked for before another filter': 4, 'rows asked for before another filter': 3, 'images that cannot be asked for': 4,
        'a bulk action, another one chosen meanwhile': 8, 'predictions accepted again from the note': 2, 'dialogs in a narrow window': 3,
        'images like a text or an image': 3, 'the counts after an approval': 5, 'a job somebody else started for me': 4,
    },
    'admin-late': {
        'reports that cannot be read': 6, 'an admin token': 1, 'a search typed while its results come': 2,
        'copying on a page without https': 1, 'webhook subscriptions': 2,
    },
    'account-late': {
        'signing in, when it fails': 7, 'a token asked for twice': 1, 'an organisation and its invitations': 1, 'preferences that cannot be reset': 1,
        'the assistant, answered late': 2, 'a message while the last conversation is read': 1, 'the assistant\'s settings': 2,
    },
    lists: { 'every list says that it loads': 14, 'every list says that it failed': 16, 'from a new project to its export': 4, 'one row of tools, and one Tab stop of many': 10 },
    'project-late': {
        'an import left while it runs': 8, 'an import tried again from its note': 3, 'an import that failed twice, left': 3, 'files that did not go up, then others': 6,
        'classes typed while some are added': 3, 'an upload cancelled for another': 3, 'classes added, the dialog left': 3,
        'a new project while its lists fail': 2, 'a new project asked for twice': 2, 'analytics and runs that cannot be read': 2,
    },
    scenes: { 'one box and the camera': 29, 'one box, its views and its keys': 12, 'a scene nobody touches': 6 },
    'scene-boxes': { 'copied, deleted and taken back': 7, 'keys faster than the screen': 7, 'read again while it is saved': 6, 'another class for the box': 6, 'a box added and selected': 14, 'other scenes and files': 14 },
    'video-times': { 'a rate that varies': 8, 'playing on a busy page': 8, 'a video of before': 8,
        'pauses.mp4': 18, 'pauses.mp4 of before': 7, 'pauses.mov': 8, 'pauses.mov of before': 9, 'pauses.mkv': 9, 'pauses.mkv of before': 6,
        'a constant rate': 8, 'a file that starts above zero': 9, 'scrubbed, the presented pictures not told': 9 },
    video: {
        'frames and timeline': 3, 'boxes and keyframes': 3, 'interpolation and OpenCV': 5, 'SAM 2.1 on one object': 42,
        'SAM 2.1 again, on two objects': 67, 'videos and labels in the sidebar': 2,
    },
    'video-drawing': { 'drawn when something changes': 10, 'two hundred tracks over 5,000 frames': 17, 'every change shows': 7, 'boxes belong to the picture under them': 5, 'the first class is picked': 4 },
    'video-tracks': { 'split, merge and another class': 8, 'a split that is not stored': 5, 'a track is deleted, and each change is one request': 9, 'a change of a track, cut off': 6, 'the page is closed right after': 7, 'more frames than can be put back at once': 6, 'fifty tracks': 6 },
    'video-edits': {
        'a click with the rectangle tool': 2, 'a small object, seen from near': 2, 'a box dragged out over the tools': 2, 'a press that moves nothing': 2, 'a shape in hand when the frame changes': 2, 'a shape in hand when the video changes': 2,
        'a corner of a box past the opposite one': 2, 'undo during a drag, and before a track': 2, 'an unfinished polygon, by its corner': 2,
        'an attribute answered after another frame': 2, 'what the save chip says, where the header is narrow': 2, 'an event changed after a save': 8, 'Track when the server does not answer': 3,
    },
    'video-saves': { 'a class that is no longer there': 2, 'a server in trouble': 4, 'an event that is not stored': 10, 'an edge of a value moved half way': 2, 'an object whose track got another class': 3, 'a stored object whose class is gone': 2, 'an outline without area': 2, 'a required field left empty': 2 },
    'video-autosave': { 'a video saves itself': 10, 'an approved frame, and one of somebody else': 10, 'many frames, refused or offline': 15 },
    'video-conflicts': {
        'two pages on one video': 16, 'moved, deleted, and undone': 4, 'several frames at once, and another video': 7, 'nobody is asked about their own': 5,
        'nor about an outline or a pose': 6, 'what the assistant changed': 6, 'proposals that come meanwhile': 5,
    },
    'video-changes': {
        'a value, and a save meanwhile': 5, 'accepted, and a save meanwhile': 5, 'a range deleted': 22, 'a deletion that was not done': 4,
        'what goes by the frames, while a save waits': 5, 'a mark moved, points tracked and an export, while a save waits': 8, 'theirs, after an answer was lost': 6,
        'asked beside a frame that is refused': 5, 'a run that ends while a save is refused': 9,
    },
    'video-turns': {
        'read again while a box is saved': 5, 'two reads, and the tracks': 11, 'theirs, while the video is read or changed': 7, 'what waits for the server says so': 9,
        'a video left while it is read, and a change refused': 6,
    },
    'no-answer': { 'a video whose saves are not answered': 10, 'a picture whose saves are not answered': 3 },
    'two-people': { 'the shapes of a picture': 7, 'a video': 26, 'a picture': 7, 'text still being typed': 7, 'each one\'s own pass': 7, 'the label schema': 5, 'the attributes of a class': 5 },
    updated: { 'the server is another version by now': 6, 'servers of two versions answer in turn': 6 },
    'guide-first': { 'a guide that is not read yet': 5 },
    'signed-out': {
        'a picture saved after the session ended': 8, 'not now, and somebody else': 8, 'another picture, and the grid': 6, 'a video': 6,
        'forms': 6, 'found while typing': 5, 'a page asked for': 4, 'two people, a picture and an import': 10, 'two people, a track of a video': 8, 'two people, a 3D box': 7,
        'two people, the classes and the account': 9, 'back before the answer was here': 5,
    },
    colleague: {
        boxes: 8, 'a suggestion a colleague moved, or rejected': 6, 'a suggestion moved or renamed here': 10, 'answered once the picture was read again': 14, 'an undo after they saved': 6, 'answered once the video was read again': 12, 'the class of a picture': 6, 'a label map': 10, 'a frame of a video': 14,
    },
    'schema-together': {
        'JSON typed, and a save on another card': 4, 'both changed a task': 3, 'a class renamed meanwhile, in the builder': 2,
        'the class dialog, its class changed meanwhile': 10, 'a class renamed by oneself while its JSON is typed': 2,
        'a settings form that a colleague saves too': 3, 'a task renamed by two': 3,
    },
    'view-only': { 'a video': 3, 'a 3D scene': 4, 'a picture': 3, 'one who may only annotate': 4, 'what others drew on a picture': 12 },
    'video-by-server': {
        'playing while a picture loads': 5, 'played by the server': 6, 'a range played over and over': 6, 'a server that fails while it plays': 4, 'a range before a keyframe that the browser shows instead': 5, 'pictures that are not shown': 4,
        'a frame that is left before its picture comes': 4, 'another video opened before it is known that the server has the first': 5,
        'another video after it': 5, 'a file that does not come at once': 5,
    },
    'video-pictures': {
        'pictures stored after a keyframe and shown before it': 15, 'a video that the browser shows rightly': 9, 'a seek that shows another picture': 6, 'a picture that is there before it is told of': 7,
        'a file whose pictures the browser fails at': 9, 'a hole in the file': 9, 'a damaged beginning that the browser passes over': 7, 'a damaged beginning': 8,
        'no picture is presented at all': 5, 'a browser that does not tell its pictures': 3, 'played where the time in hand is not told': 4, 'keys pressed while a video opens': 25, 'a video that does not load again after an error': 9, 'a part of the file that is not here yet': 8,
        'a picture that comes once its frame was left': 5, 'a jump that never ends': 8, 'a jump that ends late': 13, 'pixels that are not square': 3,
    },
    'video-player': {
        'times in whole milliseconds': 2, 'played to the end': 5, 'halted and played at once': 3, 'the whole picture at first': 2, 'a picture presented before its seek is over': 2, 'a slow connection': 1, 'a frame whose picture is not here yet': 3, 'a video that cannot be shown': 4,
        'a video with a hole in it': 10, 'a first frame that is presented late': 4,
    },
    tour: {
        'a new account': 9, 'the offer, then a picture': 4, 'every step finds its control': 25, 'a video, a scene and a label map by hand': 10,
        'the keyboard, leaving and starting again': 2, 'a control moved elsewhere': 2, 'less motion, and a reader of a workspace': 3, 'a view that comes in slowly': 3,
        'what a click on a class does': 4, 'in a project of your own': 5,
    },
    a11y: {
        'signed out': 7, dashboard: 11, settings: 27, admin: 6, 'image grid': 13, 'image editor': 23,
        'video and 3D': 7, 'no project': 2, 'a failing server': 8, 'a slow server': 8, 'the keyboard alone': 3, assistant: 5,
    },
    drafts: { 'edits save themselves': 9, 'drafts and other people': 8, 'an approved picture': 8, 'a point taken back': 12, 'a point deleted': 6, 'handles with any tool, and an empty drag': 8 },
    saves: { 'edits around a save': 4, 'unsaved edits of each tab': 6, 'a video around a save': 5, 'video saves out of order': 11, 'image saves out of order': 15 },
    'keyboard-video': { 'classes, the palette and attributes': 7, 'a segment, by the palette': 2 },
    'keyboard-edges': {
        'other layouts': 3, 'keys of a video with several tasks': 2, 'what undo leaves selected': 9,
        'attribute mode beside drawing and predictions': 3, 'OCR, keypoints and tasks': 4, 'a side panel left folded': 4,
    },
    'read-only': {
        'read-only tabs': 3, 'nothing written, Bounding Box': 14, 'nothing written, Oriented Bounding Box': 14, 'nothing written, Segmentation': 14,
        'nothing written, Classification': 18, 'nothing written, Text Recognition (OCR)': 14, 'nothing written, keypoints': 14,
        'nothing written, polyline': 14, 'nothing written, point': 14,
    },
    'every-action': {
        'every action, boxes and outlines': 20, 'every action, classes, text and keypoints': 16, 'every action, lines and points': 14,
        'every action, label maps': 5, 'every action, photographs in 3D': 11, 'every action, scenes': 18, 'every action, videos': 9,
    },
    'small-window': { 'a small window': 13, 'a note in a small window': 7, 'a note while a dialog is open': 10 },
    panels: { 'the room of the picture': 9, 'sent back, with the reason': 9, 'the list of objects': 9, 'the picture in the address': 7, 'the keys of a Mac': 3 },
    ease: {
        'nothing cut off at 1024 px': 9, 'a new object is selected': 6, 'the picture stays put': 14, 'the 3D box panel': 7, 'the 3D box panel in a small window': 10,
        'lists and menus say how they are': 6, 'model runs and passes say how they are': 6, 'no dark flash while the editor loads': 3,
    },
    theme: { 'light, dark and as the computer': 6 },
    openers: { 'the dashboard and a new project': 26, 'the pages of a project': 20, 'the images': 8, 'the image editor': 15, 'the video editor': 28, 'the own settings': 16, 'the admin console': 15 },
    'own-files': { 'what an export holds': 7, 'an own ZIP put into a new project': 9 },
};
