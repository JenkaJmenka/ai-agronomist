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
  const [role, setRole] = useState(channel.role);
  const [quantity, setQuantity] = useState(channel.quantity ?? "");
  const [unit, setUnit] = useState(channel.unit ?? UNKNOWN_UNIT);
  const [location, setLocation] = useState(channel.location ?? "");
  const [operatorId, setOperatorId] = useState("");
  const mutation = useChannelDeclaration(tenant, gh);

  const units = unitOptions(vocabulary, quantity);
  const unclassified = role === "unclassified";
  const locationOk = unclassified || isLocationValid(vocabulary.location_pattern, location.trim());
  const quantityOk = quantityOptions(vocabulary, role).some((o) => o.value === quantity);
  const hasOperator = operatorId.trim().length > 0;

  function changeQuantity(next: string) {
    setQuantity(next);
    const nextUnits = unitOptions(vocabulary, next);
    if (!nextUnits.some((o) => o.value === unit)) setUnit(UNKNOWN_UNIT);
  }

  function changeRole(next: string) {
    setRole(next);
    const options = quantityOptions(vocabulary, next);
    if (!options.some((o) => o.value === quantity)) changeQuantity(options[0]?.value ?? "");
    if (next === "unclassified") setLocation("");
  }

  function submit(action: DeclarationAction) {
    const declare = action === "declare";
    mutation.mutate({
      gh,
      tenant_id: tenant,
      channel_key: channel.channel_key,
      operator_id: operatorId.trim(),
      action,
      role: declare ? role : null,
      quantity: declare && quantity !== "" ? quantity : null,
      unit: declare && unit !== UNKNOWN_UNIT ? unit : null,
      location: declare && !unclassified && location.trim() !== "" ? location.trim() : null,
    });
  }

  return (
    <div className="space-y-4" data-testid="channel-edit-form">
      <FieldSelect
        label="Role"
        testId="edit-role"
        value={role}
        options={vocabulary.roles.map((r) => ({ value: r, label: displayKey(r) }))}
        onChange={changeRole}
      />
      <QuantitySelect
        vocabulary={vocabulary}
        role={role}
        value={quantity}
        onChange={changeQuantity}
      />
      <FieldSelect
        label="Unit"
        testId="edit-unit"
        value={unit}
        options={units}
        onChange={setUnit}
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
          onChange={(e) => setLocation(e.target.value)}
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
        canSave={hasOperator && locationOk && quantityOk}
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
