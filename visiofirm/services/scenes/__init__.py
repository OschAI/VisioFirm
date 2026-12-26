"""3D scenes: point clouds and meshes, converted once into what the browser draws.

A ``3D Scene`` project annotates imported 3D data directly. Each scene is an
``image`` row whose file is the original upload (PLY, PCD, LAS/LAZ, OBJ, glTF,
GLB or STL), so annotations, review and export work as they do for
photographs. The original is never sent to the browser: it is read once, on
the server, by the library made for its format, and written as a ``.vfs`` file
beside the project:

* a 112-byte header (:class:`visiofirm.core.clouds.SceneLayout`): counts, flags, the origin, the turn
  that levels the view, and the bounds;
* the **preview level**: :data:`PREVIEW_POINTS` points sampled uniformly at
  random, each as three float32 coordinates, then RGB bytes and an intensity
  byte when the source has them;
* the **rest** of the points, in the same layout;
* a mesh's triangles, as uint32 indices into the points in that order.

The browser draws the preview as soon as its bytes have arrived and the full
scene when the rest has, from one streamed response, and hands the arrays to
``Float32Array`` and ``Uint8Array`` without parsing anything.

A scene keeps its file's coordinates: its points, and every box drawn in it,
are in the file's own frame, so what is exported lands on the original data.
Only the view is turned. The header holds the rotation into a *levelled*
frame whose -y is up, VisioFirm's box frame (:class:`visiofirm.domain.Box3D`):
the viewer stands its camera on that up, and boxes are fitted in that frame
and turned back. Unless the importer names the axis, up is read off the scan
itself (:func:`estimated_up`): the floor and every tabletop share one normal,
and the floor is the densest plane at an end of it. A scan with no such floor
-- one object, a facade -- falls back on its format's convention
(:data:`DEFAULT_UP`). The guess can be changed or flipped later without
converting again: only the header changes (:func:`set_up`).

Points are stored as float32 offsets from an ``origin`` kept in float64, which
is zero unless the file is georeferenced: float32 has a resolution of half a
metre at four million metres.
"""
