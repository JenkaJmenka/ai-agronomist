"use client";

import { Button } from "@/components/ui/Button";
import { Chip } from "@/components/ui/Chip";
import { Skeleton } from "@/components/ui/Skeleton";
import { TwoStepConfirm } from "@/components/ui/TwoStepConfirm";
import { useModelVersions } from "@/features/operations/hooks/useModelVersions";

interface ModelRegistryPanelProps {
  readonly tenant: string;
}

function versionsLabel(count: number): string {
  return `${count} model version${count === 1 ? "" : "s"}`;
}

/**
 * Tenant model versions with activate / delete, plus a bulk "delete all
 * models" (ported from the Streamlit Operator Feedback page). Every delete
 * is two-step.
 */
export function ModelRegistryPanel({ tenant }: ModelRegistryPanelProps) {
  const {
    versions,
    activeVersion,
    isLoading,
    isError,
    error,
    activate,
    remove,
    removeAll,
    clearedCount,
    isMutating,
    mutationError,
  } = useModelVersions(tenant);

  if (isLoading) {
    return <Skeleton className="h-24 w-full" />;
  }
  if (isError) {
    return (
      <p role="alert" className="text-sm text-sev-critical">
        Could not load models: {error?.message}
      </p>
    );
  }
  const clearedNotice =
    clearedCount === null ? null : (
      <p role="status" data-testid="clear-models-result" className="text-sm text-sev-normal">
        Deleted {versionsLabel(clearedCount)} for {tenant}.
      </p>
    );

  if (versions.length === 0) {
    return (
      <div className="space-y-3">
        {clearedNotice}
        <p className="text-sm text-text-muted">
          No trained models for this tenant — the next cold-run upload will create one.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {activeVersion ? (
        <p className="text-sm">
          Active model: <span className="font-mono">{activeVersion.model_id}</span> (
          {activeVersion.model_type ?? "unknown"})
        </p>
      ) : (
        <p className="text-sm text-sev-warning">
          No active deployment — cold-run will use the global baseline.
        </p>
      )}

      <ul className="divide-y divide-border">
        {versions.map((version) => (
          <li
            key={version.model_id}
            className="flex flex-wrap items-center justify-between gap-3 py-2"
          >
            <div>
              <p className="text-sm">
                <span className="font-mono">{version.model_id}</span> ·{" "}
                {version.model_type ?? "unknown"}{" "}
                {version.is_active ? <Chip severity="normal">active</Chip> : null}
              </p>
              <p className="text-xs text-text-muted tabular-nums">
                Created {(version.created_at ?? "").slice(0, 19) || "—"}
              </p>
            </div>
            <div className="flex items-center gap-2">
              {!version.is_active ? (
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={isMutating}
                  onClick={() => activate(version.model_id)}
                  data-testid={`activate-${version.model_id}`}
                >
                  Activate
                </Button>
              ) : null}
              <TwoStepConfirm
                triggerLabel="Delete"
                confirmLabel="Confirm delete"
                warning={`Delete model ${version.model_id}? This cannot be undone.`}
                onConfirm={() => remove(version.model_id)}
                isBusy={isMutating}
                testId={`delete-${version.model_id}`}
              />
            </div>
          </li>
        ))}
      </ul>

      <div className="space-y-3 border-t border-border pt-4">
        <p className="text-sm text-sev-warning">
          Deletes every trained model version of this tenant at once, including the active one.
        </p>
        <TwoStepConfirm
          triggerLabel="Delete all models"
          confirmLabel="Yes, delete all models"
          warning={
            <>
              Permanently delete all {versionsLabel(versions.length)} for tenant{" "}
              <span className="font-mono">{tenant}</span>? A new model is trained only from a later
              upload. This cannot be undone.
            </>
          }
          onConfirm={removeAll}
          isBusy={isMutating}
          testId="clear-models"
        />
        {clearedNotice}
      </div>

      {mutationError ? (
        <p role="alert" className="text-sm text-sev-critical">
          Model operation failed: {mutationError.message}
        </p>
      ) : null}
    </div>
  );
}
