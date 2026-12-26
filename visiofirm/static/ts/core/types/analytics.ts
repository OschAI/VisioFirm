/** Who did what, and how long it took. */

/** One person's analytics row. */
export interface PersonAnalytics {
    user_id: number | null;
    username: string;
    name: string;
    initials: string | null;
    images: number;
    objects: number;
    time_seconds: number;
    time_per_image: number | null;
    reviews_accepted: number;
    reviews_rejected: number;
    review_accept_rate: number | null;
    predictions_accepted: number;
    predictions_rejected: number;
    accept_rate: number | null;
    agreement: number | null;
    accuracy: number | null;
}

export interface DayAnalytics {
    day: string;
    images: number;
    objects: number;
    time_seconds: number;
    reviewed: number;
    predictions_accepted: number;
    predictions_rejected: number;
}

export interface AnalyticsTotals {
    images: number;
    annotated_images: number;
    reviewed_images: number;
    objects: number;
    time_seconds: number;
    time_per_image: number | null;
    predictions_accepted: number;
    predictions_rejected: number;
    accept_rate: number | null;
    agreement: number | null;
}

export interface ProjectAnalytics {
    project: string;
    from_date: string;
    to_date: string;
    tz: string;
    totals: AnalyticsTotals;
    people: PersonAnalytics[];
    by_day: DayAnalytics[];
}

export interface TimeRecorded {
    image: string;
    recorded: number;
    total: number;
}
