"use client";

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { TwoStepConfirm } from "@/components/ui/TwoStepConfirm";
import type { ChannelVocabulary, SiteChannel } from "@/features/coverage/api/coverage";
import { FIELD_CLASS, FieldSelect } from "@/features/coverage/components/FieldSelect";
import { QuantitySelect } from "@/features/coverage/components/QuantitySelect";
import {
  applyQuantity,
  applyRole,
  type Descriptor,
  initialDescriptor,
} from "@/features/coverage/lib/descriptor";
import { plainMappingError } from "@/features/coverage/lib/mapping-errors";
import {
  displayKey,
  isLocationValid,
  quantityOptions,
  UNKNOWN_UNIT,
  unitOptions,
} from "@/features/coverage/lib/vocabulary";

/** What an overriding save receives: the edited descriptor (nulls as the API wants them). */
export interface DescriptorSave {
  readonly operator_id: string;
  readonly role: string;
  readonly quantity: string | null;
  readonly unit: string | null;
  readonly location: string | null;
}

interface ProposalEditFormProps {
  /** The channel row with the prefill already applied. */
  readonly channel: SiteChannel;
  readonly vocabulary: ChannelVocabulary;
  readonly onSave: (input: DescriptorSave) => Promise<unknown>;
  /** The operator id already typed in the suggestions section, if any. */
  readonly initialOperatorId?: string;
}

const LABEL = "block text-xs font-semibold uppercase tracking-wide text-text-muted";

/**
 * Descriptor fields for confirming an AI suggestion with the operator's edits.
 * The save goes through `onSave` (the proposals endpoint), never the declaration endpoint.
 */
export function ProposalEditForm({
  channel,
  vocabulary,
  onSave,
  initialOperatorId,
}: ProposalEditFormProps) {
  const [fields, setFields] = useState<Descriptor>(() => initialDescriptor(vocabulary, channel));
  const [operatorId, setOperatorId] = useState(initialOperatorId ?? "");
  const mutation = useMutation<unknown, Error, DescriptorSave>({ mutationFn: onSave });

  const { role, quantity, unit, location } = fields;
  const unclassified = role === "unclassified";
  const locationOk = unclassified || isLocationValid(vocabulary.location_pattern, location.trim());
  const quantityOk = quantityOptions(vocabulary, role).some((o) => o.value === quantity);
  const hasOperator = operatorId.trim().length > 0;
  // Confirming "unclassified" would declare nothing: a role is required here.
  const canSave = hasOperator && !unclassified && locationOk && quantityOk;

  function submit() {
    if (!canSave) return;
    mutation.mutate({
      operator_id: operatorId.trim(),
      role,
      quantity: quantity !== "" ? quantity : null,
      unit: unit !== UNKNOWN_UNIT ? unit : null,
      location: location.trim() !== "" ? location.trim() : null,
    });
  }

  return (
    <div className="space-y-4" data-testid="proposal-edit-form">
      <p className="text-sm text-text-muted">
        Prefilled from the AI suggestion. Check each field; nothing changes until you confirm.
      </p>
      <FieldSelect
        label="Role"
        testId="edit-role"
        value={role}
        options={vocabulary.roles.map((r) => ({ value: r, label: displayKey(r) }))}
        onChange={(next) => setFields(applyRole(vocabulary, fields, next))}
      />
      {unclassified ? (
        <p className="text-xs text-sev-critical" data-testid="edit-role-error">
          Choose a role to confirm.
        </p>
      ) : null}
      <QuantitySelect
        vocabulary={vocabulary}
        role={role}
        value={quantity}
        onChange={(next) => setFields(applyQuantity(vocabulary, fields, next))}
      />
      {!quantityOk ? (
        <p className="text-xs text-sev-critical" data-testid="edit-quantity-error">
          Choose a quantity for this role to save.
        </p>
      ) : null}
      <FieldSelect
        label="Unit"
        testId="edit-unit"
        value={unit}
        options={unitOptions(vocabulary, quantity)}
        onChange={(next) => setFields({ ...fields, unit: next })}
      />
      <label className={LABEL}>
        Location
        <input
          type="text"
          data-testid="edit-location"
          className={FIELD_CLASS}
          value={location}
          disabled={unclassified}
          placeholder="compartment:1, circuit:A or meteo"
          aria-invalid={!locationOk}
          onChange={(e) => setFields({ ...fields, location: e.target.value })}
        />
      </label>
      {!locationOk ? (
        <p className="text-xs text-sev-critical" data-testid="edit-location-error">
          Use compartment:&lt;id&gt;, circuit:&lt;id&gt; or meteo, or leave it empty.
        </p>
      ) : null}
      <label className={LABEL}>
        Operator id (required)
        <input
          type="text"
          data-testid="edit-operator"
          className={FIELD_CLASS}
          value={operatorId}
          required
          maxLength={255}
          onChange={(e) => setOperatorId(e.target.value)}
        />
      </label>

      <TwoStepConfirm
        testId="proposal-save"
        triggerLabel="Confirm with these fields"
        triggerVariant="primary"
        confirmLabel="Confirm"
        warning="Apply this descriptor to the channel? The per-site checks use it from their next run."
        disabled={!canSave}
        isBusy={mutation.isPending}
        onConfirm={submit}
      />

      {mutation.isError ? (
        <p role="alert" className="text-sm text-sev-critical" data-testid="proposal-save-error">
          {plainMappingError(mutation.error.message)}
        </p>
      ) : null}
    </div>
  );
}
