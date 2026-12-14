# Changelog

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
