"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  createRegimePeriod,
  deleteRegimePeriod,
  fetchRegimePeriods,
  type RegimePeriodInput,
  updateRegimePeriod,
} from "@/features/configuration/api/regimePeriods";

/** The regime periods of one greenhouse and the three changes; each change refetches the list. */
export function useRegimePeriods(tenant: string, gh: string) {
  const queryClient = useQueryClient();
  const queryKey = ["regime-periods", tenant, gh] as const;

  const list = useQuery({
    queryKey,
    queryFn: ({ signal }) => fetchRegimePeriods({ tenant, gh, signal }),
    staleTime: 0,
  });

  const invalidate = () => queryClient.invalidateQueries({ queryKey });

  const create = useMutation({
    mutationFn: (input: RegimePeriodInput) => createRegimePeriod({ tenant, gh, input }),
    onSuccess: invalidate,
  });

  const update = useMutation({
    mutationFn: (vars: { readonly id: string; readonly input: RegimePeriodInput }) =>
      updateRegimePeriod({ tenant, gh, ...vars }),
    onSuccess: invalidate,
  });

  const remove = useMutation({
    mutationFn: (id: string) => deleteRegimePeriod({ tenant, gh, id }),
    onSuccess: invalidate,
  });

  return { list, create, update, remove };
}
