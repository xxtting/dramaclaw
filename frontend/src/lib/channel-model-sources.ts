// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab

/**
 * 上游模型名的多来源合并。
 *
 * 「图片 / 视频 / 音频生成模型」等场景要填「上游模型名」，候选有两个来源：
 *
 *   - NewAPI 渠道（`/api/channel/fetch_models/{id}`）：覆盖各渠道类型的专用
 *     协议（kling / vidu 这类），但要求渠道**已经同步进 NewAPI**；
 *   - 直连上游（`/v1/models`）：用已保存的渠道凭证直接请求上游，不要求先
 *     同步 NewAPI 渠道，并且失败原因可诊断。
 *
 * 两条路并行拉取，候选合并去重；哪一路失败就报哪一路的原因。
 */

/** 直连上游拉取的结果。失败时带可诊断的错误码。 */
export interface UpstreamModelsOutcome {
  ok: boolean;
  models?: readonly string[];
  /** timeout / unauthorized / not_found / network_error / base_url_required … */
  error?: string;
}

/** 模型名来源。 */
export type ModelSource = "both" | "newapi" | "upstream" | "comfyui" | "none";

export interface MergedModelSources {
  /** 合并去重后的候选模型名。 */
  models: string[];
  /** 实际用到了哪些来源。 */
  source: ModelSource;
  /** 失败原因码；两路都没失败时为空。 */
  errorCode?: string;
}

/** NewAPI 那路彻底失败时的兜底原因码。 */
export const NEWAPI_FALLBACK_ERROR = "gateway_failed";

/**
 * 合并两路模型清单。
 *
 * @param channelModels NewAPI 渠道那路拿到的模型
 * @param upstream 直连上游那路的结果；undefined 表示还没拉过
 * @param channelFailed NewAPI 那路是否失败
 */
export function mergeModelSources(
  channelModels: readonly string[],
  upstream: UpstreamModelsOutcome | undefined,
  channelFailed: boolean,
): MergedModelSources {
  const upstreamModels = upstream?.ok ? (upstream.models ?? []) : [];
  const models = Array.from(new Set([...channelModels, ...upstreamModels]));

  const source: ModelSource =
    channelModels.length > 0 && upstreamModels.length > 0
      ? "both"
      : channelModels.length > 0
        ? "newapi"
        : upstreamModels.length > 0
          ? "upstream"
          : "none";

  // 直连上游的失败原因更具体（超时 / key 不对 / 上游不支持 /models），
  // NewAPI 那路只有笼统的失败。只要拿到了模型就不该报错——比如 NewAPI 渠道
  // 还没同步、但直连上游成功时，用户已经能选到模型了。
  let errorCode: string | undefined;
  if (models.length === 0) {
    if (upstream && !upstream.ok) {
      errorCode = upstream.error || "network_error";
    } else if (channelFailed) {
      errorCode = NEWAPI_FALLBACK_ERROR;
    }
  }

  return { models, source, errorCode };
}
