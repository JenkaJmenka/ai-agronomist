"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  type ChannelDeclarationInput,
  type ChannelVocabulary,
  fetchChannels,
  fetchDetectors,
  fetchVocabulary,
  putChannelDeclaration,
  type SiteChannel,
  type SiteDetector,
} from "@/features/coverage/api/coverage";

/**
 * Channel and detector status is not cached by the API either (a status
 * change must show as soon as it lands), so these queries are always stale.
 */
export function channelsQueryKey(tenant: string, gh: string) {
  return ["coverage", "channels", tenant, gh] as const;
}

export function useChannels(tenant: string, gh: string) {
  return useQuery<SiteChannel[], Error>({
    queryKey: channelsQueryKey(tenant, gh),
    queryFn: () => fetchChannels({ tenant, gh }),
    staleTime: 0,
  });
}

export function useDetectors(tenant: string, gh: string) {
  return useQuery<SiteDetector[], Error>({
    queryKey: ["coverage", "detectors", tenant, gh],
    queryFn: () => fetchDetectors({ tenant, gh }),
    staleTime: 0,
  });
}

export function useVocabulary(gh: string) {
  return useQuery<ChannelVocabulary, Error>({
    queryKey: ["coverage", "vocabulary", gh],
    queryFn: () => fetchVocabulary({ gh }),
    staleTime: 0,
  });
}

/** Declare / reset / confirm removal; refetches the channel list on success. */
export function useChannelDeclaration(tenant: string, gh: string) {
  const queryClient = useQueryClient();
  return useMutation<SiteChannel, Error, ChannelDeclarationInput>({
    mutationFn: putChannelDeclaration,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: channelsQueryKey(tenant, gh) }),
  });
}
