/** Organisations, their members and invitations. */

export type Role = 'owner' | 'editor' | 'viewer';

export interface Organisation {
    slug: string;
    name: string;
    personal: boolean;
    role: Role;
    members: number;
    logo_url: string | null;
}

export interface Invitation {
    id: number;
    org: string;
    email: string | null;
    role: Role;
    created_at: string;
    expires_at: string;
}

export interface InvitationCreated {
    member: Member | null;
    invitation: Invitation | null;
    link: string | null;
}

export interface Member {
    username: string;
    email: string;
    role: Role;
}
