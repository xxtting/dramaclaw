// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { jsonWithBackendError } from "@/lib/api-errors";
import { p } from "@/lib/api-path";
import { queryKeys } from "@/lib/query-keys";
import type { ErrorResponse, OkResponse } from "@/types/api";

/** 续跑步骤的稳定标识。与后端 novelvideo.asset_autorun.STEP_ORDER 保持一致。 */
export type AutoRunStepKey =
  | "characters"
  | "character_images"
  | "character_turnarounds"
  | "scenes"
  | "scene_images"
  | "props"
  | "prop_images";

export const AUTO_RUN_STEP_ORDER: AutoRunStepKey[] = [
  "characters",
  "character_images",
  "character_turnarounds",
  "scenes",
  "scene_images",
  "props",
  "prop_images",
];

/** 每个虾塘版面「自动生成」要跑的步骤；voices 不走编排器。 */
export const AUTO_GENERATE_STEPS: Record<
  "characters" | "scenes" | "props",
  AutoRunStepKey[]
> = {
  characters: ["character_images", "character_turnarounds"],
  scenes: ["scene_images"],
  props: ["prop_images"],
};

export type AutoRunStepStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "skipped";

export type AutoRunStatus = "pending" | "running" | "completed" | "failed" | "cancelled";

export interface AutoRunStep {
  key: AutoRunStepKey;
  title: string;
  status: AutoRunStepStatus;
  message: string;
  detail: string;
  progress: number;
  counts: Record<string, number>;
  error: string;
  startedAt: number | null;
  finishedAt: number | null;
}

export interface AutoRunState {
  runId: string;
  projectId: string;
  status: AutoRunStatus;
  progress: number;
  error: string;
  cancelRequested: boolean;
  createdAt: number;
  updatedAt: number;
  steps: AutoRunStep[];
}

export interface AutoRunOptions {
  steps?: AutoRunStepKey[];
  regenerateCharacterImages?: boolean;
  regenerateTurnarounds?: boolean;
  regenerateSceneImages?: boolean;
  regeneratePropImages?: boolean;
  imageConcurrency?: number;
  characterStyle?: string;
  characterImageModel?: string;
}

/**
 * 轮询续跑状态。
 *
 * 续跑是分钟级的长任务，用 SSE 推它的收益不大（步骤粒度本来就粗），
 * 但也不能像普通查询那样默认缓存 —— 状态一变就得让用户看到。所以
 * 关掉窗口聚焦时的自动重取，用固定间隔轮询。
 */
export function useAssetAutoRun(
  project: string,
  enabled = true,
): ReturnType<typeof useQuery<AutoRunState | null>> {
  return useQuery({
    queryKey: queryKeys.assetAutoRun(project),
    queryFn: ({ signal }) =>
      api
        .get(p`api/v1/projects/${project}/assets/auto-run`, { signal })
        .json<OkResponse<AutoRunState | null>>()
        .then((res) => res.data),
    enabled: enabled && !!project,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "running" || status === "pending" ? 1500 : false;
    },
    refetchOnWindowFocus: false,
  }) as ReturnType<typeof useQuery<AutoRunState | null>>;
}

export function useStartAssetAutoRun(project: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (options: AutoRunOptions = {}) =>
      jsonWithBackendError<
        OkResponse<AutoRunState> & { run_id: string } | ErrorResponse
      >(
        api.post(p`api/v1/projects/${project}/assets/auto-run`, {
          json: options,
          throwHttpErrors: false,
        }),
      ),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: queryKeys.assetAutoRun(project) });
      if (res && "data" in res && res.data) {
        qc.setQueryData(
          queryKeys.assetAutoRun(project),
          res.data as AutoRunState,
        );
      }
    },
  });
}

export function useCancelAssetAutoRun(project: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      jsonWithBackendError<
        OkResponse<{ cancelled: boolean; message: string }> | ErrorResponse
      >(
        api.post(p`api/v1/projects/${project}/assets/auto-run/cancel`, {
          json: {},
          throwHttpErrors: false,
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.assetAutoRun(project) });
    },
  });
}

/** 续跑结束后需要刷新的资产查询键。 */
export function invalidateAutoRunAssets(
  qc: ReturnType<typeof useQueryClient>,
  project: string,
): void {
  qc.invalidateQueries({ queryKey: queryKeys.characters(project) });
  qc.invalidateQueries({ queryKey: queryKeys.scenes(project) });
  qc.invalidateQueries({ queryKey: queryKeys.props(project) });
}
