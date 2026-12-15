"use client";

import { parseAsInteger, parseAsString, parseAsStringLiteral, useQueryStates } from "nuqs";

import {
  KB_COLLECTIONS,
  KB_LICENCE_STATUSES,
  KB_REVIEW_STATUSES,
  type KbCollection,
  type KbLicenceStatus,
  type KbReviewStatus,
} from "@/features/kb-review/api/kbReview";

export const STATUS_FILTERS = [...KB_REVIEW_STATUSES, "all"] as const;
export type StatusFilter = (typeof STATUS_FILTERS)[number];

export const COLLECTION_FILTERS = [...KB_COLLECTIONS, "all"] as const;
export type CollectionFilter = (typeof COLLECTION_FILTERS)[number];

export const LICENCE_FILTERS = [...KB_LICENCE_STATUSES, "all"] as const;
export type LicenceFilter = (typeof LICENCE_FILTERS)[number];

/** Rows per list call (the API default of section 15.3). */
export const KB_PAGE_SIZE = 50;

export interface KbReviewFilters {
  readonly status: StatusFilter;
  readonly collection: CollectionFilter;
  readonly licence: LicenceFilter;
  /** The open chunk's row id, or null. */
  readonly chunk: string | null;
  /** 1-based page number. */
  readonly page: number;
}

export interface KbReviewFilterActions {
  readonly setStatus: (value: StatusFilter) => void;
  readonly setCollection: (value: CollectionFilter) => void;
  readonly setLicence: (value: LicenceFilter) => void;
  readonly setChunk: (id: string | null) => void;
  readonly setPage: (page: number) => void;
}

/** Query-API values of the filters: `all` means "no filter". */
export function toQueryFilters(filters: KbReviewFilters): {
  status: KbReviewStatus | null;
  collection: KbCollection | null;
  licenceStatus: KbLicenceStatus | null;
} {
  return {
    status: filters.status === "all" ? null : filters.status,
    collection: filters.collection === "all" ? null : filters.collection,
    licenceStatus: filters.licence === "all" ? null : filters.licence,
  };
}

/** The review page's view state, all of it in the URL so that a reload reproduces it. */
export function useKbReviewFilters(): KbReviewFilters & KbReviewFilterActions {
  const [state, setState] = useQueryStates({
    status: parseAsStringLiteral(STATUS_FILTERS).withDefault("unreviewed"),
    collection: parseAsStringLiteral(COLLECTION_FILTERS).withDefault("all"),
    licence: parseAsStringLiteral(LICENCE_FILTERS).withDefault("all"),
    chunk: parseAsString,
    page: parseAsInteger.withDefault(1),
  });

  return {
    status: state.status,
    collection: state.collection,
    licence: state.licence,
    chunk: state.chunk,
    page: Math.max(1, state.page),
    // A filter change starts again at page 1.
    setStatus: (status) => void setState({ status, page: null }),
    setCollection: (collection) => void setState({ collection, page: null }),
    setLicence: (licence) => void setState({ licence, page: null }),
    setChunk: (chunk) => void setState({ chunk }),
    setPage: (page) => void setState({ page: page <= 1 ? null : page }),
  };
}
