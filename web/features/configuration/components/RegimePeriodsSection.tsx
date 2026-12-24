"use client";

import { parseAsString, useQueryState } from "nuqs";
import { type ReactNode, useState } from "react";

import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SidePanel } from "@/components/ui/SidePanel";
import { Skeleton } from "@/components/ui/Skeleton";
import type { RegimePeriodInput } from "@/features/configuration/api/regimePeriods";
import { RegimePeriodForm } from "@/features/configuration/components/RegimePeriodForm";
import { useRegimePeriods } from "@/features/configuration/hooks/useRegimePeriods";
import { formatPeriod, kindLabel } from "@/features/configuration/lib/regimePeriods";
import { useScope } from "@/lib/useScope";

/** URL key of the open period panel: `new`, or the id of the edited period. */
export const OPEN_PERIOD_KEY = "edit_period";
const NEW_PERIOD = "new";

/** Status line after a successful save; ADR-109 D4 (N2). */
const SAVED_TEXT =
  "Saved. The checks are being re-run in the background. If old alerts for these dates are still shown after a few minutes, open the period and save it again.";
/** Status line after a successful delete; the save advice does not apply (ADR-109 D4). */
const DELETED_TEXT = "Deleted. The checks are being re-run in the background.";

/**
 * Empty and no-crop periods of the greenhouse (ADR-107 D11). Loads and fails
 * on its own: a load error is shown inline, never thrown to the page.
 */
export function RegimePeriodsSection() {
  const { tenant, gh } = useScope();
  const { list, create, update, remove } = useRegimePeriods(tenant, gh);
  const [openId, setOpenId] = useQueryState(OPEN_PERIOD_KEY, parseAsString);
  const [outcome, setOutcome] = useState<"saved" | "deleted" | null>(null);

  const periods = list.data?.periods;
  const isNew = openId === NEW_PERIOD;
  const editing = !isNew && openId ? periods?.find((p) => p.id === openId) : undefined;
  const isBusy = create.isPending || update.isPending || remove.isPending;
  const mutationError = create.error ?? update.error ?? remove.error;

  function open(id: string) {
    create.reset();
    update.reset();
    remove.reset();
    setOutcome(null);
    void setOpenId(id);
  }

  function done(next: "saved" | "deleted") {
    return {
      onSuccess: () => {
        setOutcome(next);
        void setOpenId(null);
      },
    };
  }

  function submit(input: RegimePeriodInput) {
    if (editing) update.mutate({ id: editing.id, input }, done("saved"));
    else create.mutate(input, done("saved"));
  }

  let listBody: ReactNode;
  if (list.isError) {
    listBody = (
      <p role="alert" className="text-sm text-sev-critical" data-testid="regime-periods-error">
        Could not load the periods: {list.error.message}
      </p>
    );
  } else if (!periods) {
    listBody = (
      <div className="space-y-2" data-testid="regime-periods-loading">
        <Skeleton className="h-8 w-full" />
        <Skeleton className="h-8 w-full" />
      </div>
    );
  } else if (periods.length === 0) {
    listBody = (
      <p className="text-sm text-text-muted" data-testid="regime-periods-empty">
        No period is marked for this greenhouse.
      </p>
    );
  } else {
    listBody = (
      <ul className="divide-y divide-border" data-testid="regime-periods-list">
        {periods.map((period) => (
          <li
            key={period.id}
            className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm"
            data-testid={`regime-period-${period.id}`}
          >
            <span>
              <span className="font-medium">{kindLabel(period.kind)}</span>
              <span className="ml-2 tabular-nums text-text-muted">
                {formatPeriod(period.start_date, period.end_date)}
              </span>
            </span>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => open(period.id)}
              aria-label={`Edit period ${formatPeriod(period.start_date, period.end_date)}`}
              data-testid={`regime-period-edit-${period.id}`}
            >
              Edit
            </Button>
          </li>
        ))}
      </ul>
    );
  }

  let panelBody: ReactNode = null;
  if (isNew || editing) {
    panelBody = (
      <RegimePeriodForm
        key={editing?.id ?? NEW_PERIOD}
        initial={editing ?? null}
        onSubmit={submit}
        onDelete={editing ? () => remove.mutate(editing.id, done("deleted")) : undefined}
        isBusy={isBusy}
        error={mutationError ? mutationError.message : null}
      />
    );
  } else if (openId && !periods && !list.isError) {
    panelBody = <Skeleton className="h-40 w-full" />;
  } else if (openId) {
    panelBody = (
      <p className="text-sm text-text-muted" data-testid="regime-panel-missing">
        This period is not known for this greenhouse.
      </p>
    );
  }

  return (
    <div data-testid="regime-periods">
      <Card title="Empty or no-crop periods">
        <p className="mb-3 text-sm text-text-muted">
          Mark the dates when this greenhouse was empty or had no crop. The crop checks stay silent
          for them and they are not used to learn normal behaviour. Sensor checks stay on.
        </p>
        {outcome ? (
          <p role="status" className="mb-3 text-sm text-sev-ok" data-testid="regime-periods-saved">
            {outcome === "deleted" ? DELETED_TEXT : SAVED_TEXT}
          </p>
        ) : null}
        {listBody}
        <div className="mt-3">
          <Button variant="secondary" onClick={() => open(NEW_PERIOD)} data-testid="regime-add">
            Add period
          </Button>
        </div>
      </Card>
      {openId ? (
        <SidePanel
          title={isNew ? "Add period" : "Edit period"}
          titleId="regime-period-title"
          testId="regime-period-panel"
          closeTestId="regime-period-close"
          onClose={() => void setOpenId(null)}
        >
          {panelBody}
        </SidePanel>
      ) : null}
    </div>
  );
}
