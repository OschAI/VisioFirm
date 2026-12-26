/** An item's field values. */
import type { ItemResponseOut, ItemResponseSave, ResponseValidation } from '../types.js';
import { ANSWER_MS, request } from '../http.js';
import { project } from './paths.js';

/** Item responses: item fields and, on video, timeline events and segments. */
export const responses = {
    get: (name: string, itemId: number, set = 0) =>
        request<ItemResponseOut>('GET', `${project(name)}/items/${itemId}/response`, { query: { set }, limit: ANSWER_MS }),
    save: (name: string, itemId: number, body: ItemResponseSave,
           { set = 0, draft = false, ifMatch = null }: { set?: number; draft?: boolean; ifMatch?: string | null } = {}) =>
        request<ItemResponseOut>('PUT', `${project(name)}/items/${itemId}/response`,
                                { query: { set, draft }, json: body, headers: ifMatch ? { 'If-Match': ifMatch } : {}, limit: ANSWER_MS }),
    validate: (name: string, itemId: number, body: ItemResponseSave, set = 0) =>
        request<ResponseValidation>('POST', `${project(name)}/items/${itemId}/response:validate`,
                                    { query: { set }, json: body, limit: ANSWER_MS }),
};
