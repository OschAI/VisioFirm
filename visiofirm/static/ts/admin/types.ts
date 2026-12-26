/** What the console's API answers. */
import type { SetupType } from '../core/types.js';

export interface Kpis {
    users: number; active_users: number; disabled_users: number; organisations: number;
    projects: number; archived_projects: number; images: number; annotations: number;
    pending_predictions: number; storage_bytes: number; free_bytes: number; open_incidents: number;
}
export interface UsageDay { day: string; people: number; accepted: number; rejected: number; seconds: number; accuracy: number | null }
export interface OrgUsage { org: string; name: string; people: number; accepted: number; rejected: number; seconds: number; accuracy: number | null }
export interface Usage { days: number; series: UsageDay[]; by_org: OrgUsage[]; note: string }
export interface StorageItem { name: string; org: string | null; bytes: number }
export interface TypeCount { key: SetupType; count: number }
export interface LiveJob { id: string; kind: string; state: string; progress: number; owner: string | null }
export interface ConnectedAgent { name: string; owner: string; last_used_at: string | null }
export interface Live {
    jobs: LiveJob[]; sessions: number; segmenter_loaded: boolean; weights: StorageItem[];
    agent_sessions: number; agents: ConnectedAgent[];
}
export interface AuditEntry {
    id: number; ts: string; username: string | null; actor: string; channel: string;
    action: string; target: string | null; details: Record<string, unknown>;
}
export interface Overview {
    kpis: Kpis; usage: Usage; storage_by_org: StorageItem[]; projects_by_type: TypeCount[];
    live: Live; attention: string[]; recent: AuditEntry[];
}
export interface AdminUser {
    id: number; username: string; email: string; name: string; created_at: string | null;
    last_seen_at: string | null; admin: boolean; disabled: boolean; two_factor: boolean;
    organisations: number; projects: number;
}
export interface AdminOrg {
    slug: string; name: string; personal: boolean; owners: string[]; members: number;
    projects: number; bytes: number; created_at: string;
}
export interface AdminProject {
    name: string; title: string; org: string; setup_type: SetupType; images: number; bytes: number;
    created_by: string | null; created_at: string; archived: boolean;
}
export interface Storage {
    total_bytes: number; free_bytes: number; projects_bytes: number; weights_bytes: number;
    database_bytes: number | null; by_org: StorageItem[]; by_project: StorageItem[];
}
export type SignupMode = 'open' | 'invite' | 'closed';
export interface Settings {
    agents_enabled: boolean; agents_may_administer: boolean; install_admins: number[];
    signup: { mode: SignupMode; require_two_factor: boolean };
}
export interface AdminToken {
    id: number; name: string; owner: string; scopes: string[]; last_used_at: string | null;
    expires_at: string | null; created_at: string;
}
export type IncidentSource = 'server' | 'browser' | 'job' | 'agent';
export type IncidentStatus = 'open' | 'resolved' | 'ignored';
export interface Incident {
    id: string; source: IncidentSource; status: IncidentStatus; title: string; message: string; culprit: string;
    release: string; first_seen: string; last_seen: string; count: number; people: number; daily: number[];
}
export interface Crumb { ts: string; kind: 'api' | 'action' | 'nav'; message: string; status: number | null; ms: number | null }
export interface IncidentEvent {
    id: number; ts: string; request_id: string | null; username: string | null; project: string | null;
    route: string | null; method: string | null; status: number | null; duration_ms: number | null;
    message: string; traceback: string; breadcrumbs: Crumb[]; context: Record<string, unknown>;
    user_agent: string | null; release: string; trace_id: string | null; trace_url: string | null;
}
export interface IncidentDetail extends Incident { latest: IncidentEvent | null }
export interface IncidentSummary {
    kpis: {
        open: number; new_today: number; events_24h: number; events_prev_24h: number; people_24h: number;
        active_users: number; browser_events_24h: number; browser_groups: number; job_events_24h: number;
        job_groups: number; requests_24h: number; server_errors_24h: number;
    };
    by_status: Record<IncidentStatus, number>; releases: string[]; projects: string[];
    exporters: { sentry: boolean; opentelemetry: boolean };
}
export interface IncidentSettings { retention_days: number; max_events: number }
export interface GithubIssue { title: string; body: string; url: string }
export type UserActionName = 'disable' | 'enable' | 'reset_two_factor' | 'make_admin' | 'remove_admin' | 'sign_out_everywhere';
