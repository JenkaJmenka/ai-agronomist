/** Marks a channel whose descriptor an operator declared (`declared_by = 'operator'`). */
export function OperatorBadge() {
  return (
    <span
      data-testid="operator-badge"
      className="inline-flex h-5 items-center rounded-full border border-accent px-2 text-xs font-medium text-accent"
    >
      set by operator
    </span>
  );
}
