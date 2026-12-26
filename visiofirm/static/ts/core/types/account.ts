/** The access tokens of the signed-in account. */

/** An access token of the account, without its secret. */
export interface Token {
    id: number;
    kind: string;
    name: string;
    scopes: string[];
    projects: string[] | null;
    client_id: string | null;
    expires_at: string | null;
    created_at: string;
    last_used_at: string | null;
    revoked: boolean;
}
