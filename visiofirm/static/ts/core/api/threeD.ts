/** Depth maps, 3D boxes and 3D scenes. */
import type { Box3D, Camera, DepthInfo, DepthModel, JobStatus, SceneInfo, SceneUp, UpAxis } from '../types.js';
import { request, send } from '../http.js';
import { project, segment } from './paths.js';

export const depth = {
    models: (name: string) => request<DepthModel[]>('GET', `${project(name)}/depth/models`),
    estimate: (name: string, filename: string, body: Record<string, unknown> = {}) =>
        request<DepthInfo>('POST', `${project(name)}/images/${segment(filename)}/depth`,
                           { json: body }),
    get: (name: string, filename: string) =>
        request<DepthInfo>('GET', `${project(name)}/images/${segment(filename)}/depth`),
    /** Omit `hfov` to get the camera the depth backend inferred. */
    camera: (name: string, filename: string, hfov?: number) =>
        request<Camera>('GET', `${project(name)}/images/${segment(filename)}/camera`,
                        hfov === undefined ? {} : { query: { hfov } }),
    /** Stand a 3D box in a rectangle drawn on the photograph, or fit one to an outline. */
    lift: (name: string, filename: string, rect: Record<string, unknown>) =>
        request<Box3D>('POST', `${project(name)}/images/${segment(filename)}/box3d`,
                       { json: rect }),
    /** The packed point cloud. Binary, so it bypasses `request`'s JSON path. */
    cloud: async (
        name: string, filename: string,
        query: Record<string, string | number | boolean>,
    ) => {
        const response = await send(
            'GET', `${project(name)}/images/${segment(filename)}/pointcloud`, { query },
        );
        if (!response.ok) throw new Error(`Point cloud failed: ${response.status}`);
        return response.arrayBuffer();
    },
};

/** 3D scenes: their state, and boxes fitted to their points. */
export const scenes = {
    get: (name: string, filename: string) =>
        request<SceneInfo>('GET', `${project(name)}/scenes/${segment(filename)}`),
    convert: (name: string, filename: string, upAxis: UpAxis) =>
        request<JobStatus>('POST', `${project(name)}/scenes/${segment(filename)}/convert`,
                           { json: { up_axis: upAxis } }),
    /** Level the view on another up; the points and boxes keep their coordinates. */
    setUp: (name: string, filename: string, up: SceneUp) =>
        request<SceneInfo>('POST', `${project(name)}/scenes/${segment(filename)}/up`,
                           { json: { up } }),
    clickBox: (name: string, filename: string, point: [number, number, number]) =>
        request<Box3D>('POST', `${project(name)}/scenes/${segment(filename)}/click-box`,
                       { json: { point } }),
    fitBox: (name: string, filename: string, box: Box3D) =>
        request<Box3D>('POST', `${project(name)}/scenes/${segment(filename)}/fit-box`,
                       { json: box }),
    /** A converted scene's bytes, as they arrive: `data_url` from `get`. */
    stream: (dataUrl: string, signal: AbortSignal) => send('GET', dataUrl, { root: '', signal }),
};
