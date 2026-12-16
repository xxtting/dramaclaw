// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { jsonWithBackendError } from "@/lib/api-errors";
import { p } from "@/lib/api-path";
import { queryKeys } from "@/lib/query-keys";
import type { ErrorResponse, OkResponse } from "@/types/api";

/**
 * 版面级「重新生成」：每个版面一个独立的 section，把该版面所有图片按当前
 * 配置重新出一遍（改完风格后重刷用）。后端按 section 强制打开 regenerate
 * 开关，因此不传 regenerate* 字段；前端只需给出版面。
 * 不进入项目级一键续跑编排（不写 auto-run 状态、不打开续跑面板）。
 * 与后端 SECTION_STEPS 保持一致。
 */
export type AutoGenerateSection =
  | "characters"
  | "scenes"
  | "props"
  | "props_extract"
  | "character_turnarounds";

export const AUTO_GENERATE_SECTIONS: Record<
  "characters" | "scenes" | "props",
  AutoGenerateSection
> = {
  characters: "characters",
  scenes: "scenes",
  props: "props",
};

/** 道具版面的「自动提取」也是独立动作，不与一键续跑共用编排状态。 */
export const AUTO_EXTRACT_SECTION: AutoGenerateSection = "props_extract";

/** 角色版面的「一键四视图」：只重刷四视图这一步，不碰肖像。 */
export const AUTO_TURNAROUND_SECTION: AutoGenerateSection =
  "character_turnarounds";

export const AUTO_GENERATE_SECTION_STEPS: Record<
  AutoGenerateSection,
  string[]
> = {
  characters: ["character_images", "character_turnarounds"],
  scenes: ["scene_images"],
  props: ["prop_images"],
  props_extract: ["props"],
  character_turnarounds: ["character_turnarounds"],
};

export interface AutoGenerateStep {
  key: string;
  title: string;
  status: "pending" | "running" | "completed" | "failed" | "skipped";
  message: string;
  detail: string;
  progress: number;
  counts: Record<string, number>;
  error: string;
  startedAt: number | null;
  finishedAt: number | null;
}

export interface AutoGenerateState {
  runId: string;
  projectId: string;
  section: AutoGenerateSection;
  title: string;
  status: "pending" | "running" | "completed" | "failed" | "cancelled";
  progress: number;
  error: string;
  cancelRequested: boolean;
  createdAt: number;
  updatedAt: number;
  steps: AutoGenerateStep[];
}

/** 重新生成是全量重刷；风格/图源由后端回落项目当前配置，无需前端传。 */
export interface AutoGenerateOptions {
  section: AutoGenerateSection;
  imageConcurrency?: number;
}

/** 轮询某个版面自己的运行状态；只在运行中时刷新。 */
export function useAssetAutoGenerateStatus(
  project: string,
  section: AutoGenerateSection | null,
  enabled = true,
): ReturnType<typeof useQuery<AutoGenerateState | null>> {
  return useQuery({
    queryKey: queryKeys.assetAutoGenerate(project, section ?? ""),
    queryFn: ({ signal }) =>
      api
        .get(p`api/v1/projects/${project}/assets/auto-generate`, {
          searchParams: section ? { section } : undefined,
          signal,
        })
        .json<OkResponse<AutoGenerateState | null>>()
        .then((res) => res.data),
    enabled: enabled && !!project && !!section,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "running" || status === "pending" ? 1500 : false;
    },
    refetchOnWindowFocus: false,
  }) as ReturnType<typeof useQuery<AutoGenerateState | null>>;
}

export function useStartAssetAutoGenerate(project: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (options: AutoGenerateOptions) =>
      jsonWithBackendError<OkResponse<AutoGenerateState> | ErrorResponse>(
        api.post(p`api/v1/projects/${project}/assets/auto-generate`, {
          json: options,
          throwHttpErrors: false,
        }),
      ),
    onSuccess: (res) => {
      if (res && "data" in res && res.data) {
        qc.setQueryData(
          queryKeys.assetAutoGenerate(project, res.data.section),
          res.data as AutoGenerateState,
        );
      }
    },
  });
}

export function useCancelAssetAutoGenerate(project: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (section: AutoGenerateSection) =>
      jsonWithBackendError<OkResponse<{ cancelled: boolean; message: string }> | ErrorResponse>(
        api.post(p`api/v1/projects/${project}/assets/auto-generate/cancel`, {
          json: { section },
          throwHttpErrors: false,
        }),
      ),
    onSuccess: (_res, section) => {
      qc.invalidateQueries({
        queryKey: queryKeys.assetAutoGenerate(project, section),
      });
    },
  });
}
