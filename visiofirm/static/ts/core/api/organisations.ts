/** Organisations, their members and invitations. */
import type { Invitation, InvitationCreated, Member, Organisation, Role } from '../types.js';
import { request } from '../http.js';
import { org, segment } from './paths.js';

export const orgs = {
    list: () => request<Organisation[]>('GET', '/orgs'),
    create: (name: string) => request<Organisation>('POST', '/orgs', { json: { name } }),
    members: (slug: string) => request<Member[]>('GET', `${org(slug)}/members`),
    setMember: (slug: string, username: string, role: Role) =>
        request<Member>('PUT', `${org(slug)}/members`, { json: { username, role } }),
    removeMember: (slug: string, username: string) =>
        request<null>('DELETE', `${org(slug)}/members/${segment(username)}`),
    invitations: (slug: string) => request<Invitation[]>('GET', `${org(slug)}/invitations`),
    invite: (slug: string, email: string | null, role: Role, expiresInDays: number) =>
        request<InvitationCreated>('POST', `${org(slug)}/invitations`, {
            json: { email, role, expires_in_days: expiresInDays },
        }),
    cancelInvitation: (slug: string, id: number) => request<null>('DELETE', `${org(slug)}/invitations/${id}`),
    setLogo(slug: string, file: File) {
        const form = new FormData();
        form.append('file', file);
        return request<Organisation>('PUT', `${org(slug)}/logo`, { form });
    },
    removeLogo: (slug: string) => request<Organisation>('DELETE', `${org(slug)}/logo`),
};
