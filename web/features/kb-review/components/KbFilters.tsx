"use client";

import {
  COLLECTION_FILTERS,
  type CollectionFilter,
  LICENCE_FILTERS,
  type LicenceFilter,
  STATUS_FILTERS,
  type StatusFilter,
} from "@/features/kb-review/hooks/useKbReviewFilters";

interface KbFiltersProps {
  readonly status: StatusFilter;
  readonly collection: CollectionFilter;
  readonly licence: LicenceFilter;
  readonly onStatus: (value: StatusFilter) => void;
  readonly onCollection: (value: CollectionFilter) => void;
  readonly onLicence: (value: LicenceFilter) => void;
}

const SELECT_CLASS =
  "mt-1 block rounded-[var(--radius-control)] border border-border-strong bg-bg-elevated px-2 py-1.5 text-sm text-text";

function pick<T extends string>(values: readonly T[], raw: string): T | null {
  return values.find((value) => value === raw) ?? null;
}

/** Status, collection and licence-status filters; their values live in the URL. */
export function KbFilters({
  status,
  collection,
  licence,
  onStatus,
  onCollection,
  onLicence,
}: KbFiltersProps) {
  return (
    <div className="flex flex-wrap gap-3" data-testid="kb-filters">
      <label className="text-sm">
        <span className="font-medium">Status</span>
        <select
          className={SELECT_CLASS}
          value={status}
          data-testid="kb-filter-status"
          onChange={(event) => {
            const value = pick(STATUS_FILTERS, event.target.value);
            if (value) onStatus(value);
          }}
        >
          {STATUS_FILTERS.map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </select>
      </label>
      <label className="text-sm">
        <span className="font-medium">Collection</span>
        <select
          className={SELECT_CLASS}
          value={collection}
          data-testid="kb-filter-collection"
          onChange={(event) => {
            const value = pick(COLLECTION_FILTERS, event.target.value);
            if (value) onCollection(value);
          }}
        >
          {COLLECTION_FILTERS.map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </select>
      </label>
      <label className="text-sm">
        <span className="font-medium">Licence status</span>
        <select
          className={SELECT_CLASS}
          value={licence}
          data-testid="kb-filter-licence"
          onChange={(event) => {
            const value = pick(LICENCE_FILTERS, event.target.value);
            if (value) onLicence(value);
          }}
        >
          {LICENCE_FILTERS.map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
