/**
 * The vocabulary the front-end shares with the server.
 *
 * These mirror the pydantic models in `visiofirm/schemas.py`. Two shapes exist
 * deliberately: `WireAnnotation` is what `/api/v1` sends and accepts, and
 * `Annotation` is what the canvas works in. `api.ts` is the only place that
 * converts between them.
 */
export {};
//# sourceMappingURL=types.js.map