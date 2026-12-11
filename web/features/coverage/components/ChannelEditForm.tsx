"use client";

import { useState } from "react";

import type {
  ChannelVocabulary,
  DeclarationAction,
  SiteChannel,
} from "@/features/coverage/api/coverage";
import { DeclarationActions } from "@/features/coverage/components/DeclarationActions";
import { FIELD_CLASS, FieldSelect } from "@/features/coverage/components/FieldSelect";
import { QuantitySelect } from "@/features/coverage/components/QuantitySelect";
import { useChannelDeclaration } from "@/features/coverage/hooks/useCoverage";
import {
  applyQuantity,
  applyRole,
  type Descriptor,
  initialDescriptor,
} from "@/features/coverage/lib/descriptor";
import {
  displayKey,
  isLocationValid,
  quantityOptions,
  UNKNOWN_UNIT,
  unitOptions,
} from "@/features/coverage/lib/vocabulary";

export const SAVED_TEXT =
  "Saved. The per-site checks use it from their next run; today's upload rules do not change.";

interface ChannelEditFormProps {
  readonly channel: SiteChannel;
  readonly vocabulary: ChannelVocabulary;
  readonly tenant: string;
  readonly gh: string;
}

const LABEL = "block text-xs font-semibold uppercase tracking-wide text-text-muted";

/** Descriptor fields for one channel plus its declare / reset / confirm-removal actions. */
export function ChannelEditForm({ channel, vocabulary, tenant, gh }: ChannelEditFormProps) {
  const [fields, setFields] = useState<Descriptor>(() => initialDescriptor(vocabulary, channel));
  const [operatorId, setOperatorId] = useState("");
  const mutation = useChannelDeclaration(tenant, gh);

  const { role, quantity, unit, location } = fields;
  const unclassified = role === "unclassified";
  const locationOk = unclassified || isLocationValid(vocabulary.location_pattern, location.trim());
  const quantityOk = quantityOptions(vocabulary, role).some((o) => o.value === quantity);
  const hasOperator = operatorId.trim().length > 0;
  const canSave = hasOperator && locationOk && quantityOk;

  function submit(action: DeclarationAction) {
    // An armed confirm does not re-check the fields: gate here as well.
    if (action === "declare" ? !canSave : !hasOperator) return;
    const declare = action === "declare";
    mutation.mutate(
      {
        gh,
        tenant_id: tenant,
        channel_key: channel.channel_key,
        operator_id: operatorId.trim(),
        action,
        role: declare ? role : null,
        quantity: declare && quantity !== "" ? quantity : null,
        unit: declare && unit !== UNKNOWN_UNIT ? unit : null,
        location: declare && !unclassified && location.trim() !== "" ? location.trim() : null,
      },
      // The saved row is authoritative: after a reset it carries the automatic descriptor.
      { onSuccess: (saved) => setFields(initialDescriptor(vocabulary, saved)) },
    );
  }

  return (
    <div className="space-y-4" data-testid="channel-edit-form">
      <FieldSelect
        label="Role"
        testId="edit-role"
        value={role}
        options={vocabulary.roles.map((r) => ({ value: r, label: displayKey(r) }))}
        onChange={(next) => setFields(applyRole(vocabulary, fields, next))}
      />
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
      {!hasOperator ? (
        <p className="text-xs text-text-muted">Enter your operator id to save a change.</p>
      ) : null}

      <DeclarationActions
        channel={channel}
        canSave={canSave}
        hasOperator={hasOperator}
        isBusy={mutation.isPending}
        onAction={submit}
      />

      {mutation.isSuccess ? (
        <p role="status" className="text-sm text-sev-normal" data-testid="declaration-saved">
          {SAVED_TEXT}
        </p>
      ) : null}
      {mutation.isError ? (
        <p role="alert" className="text-sm text-sev-critical" data-testid="declaration-error">
          {mutation.error.message}
        </p>
      ) : null}
    </div>
  );
}
