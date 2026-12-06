// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import type { NewApiChannelType } from "@/lib/queries/model-gateway";

/**
 * ComfyUI 渠道的本地兜底元信息。
 *
 * 供应商渠道下拉的数据来自 NewAPI 网关的 `/api/channel/types`。本地 NewAPI
 * 还没初始化时该接口会超时，前端退回硬编码供应商列表——而 ComfyUI 是媒体
 * 渠道，不在那个列表里。用户恰恰常在"先配 ComfyUI、之后再初始化 NewAPI"
 * 的顺序下使用它，所以这里保证 ComfyUI 始终出现在下拉里。
 *
 * ComfyUI 与其它渠道的关键差异：**必须填 Base URL**（后端会拒绝空的
 * baseUrl），且不需要上游 Key。
 */
export const COMFYUI_CHANNEL_FALLBACK: NewApiChannelType = {
  type: 63,
  provider: "comfyui",
  name: "ComfyUI",
  description: "本地 ComfyUI / Comfy Desktop 工作流渠道",
  icon: "",
  defaultBaseUrl: "http://127.0.0.1:8188",
  status: 1,
  capabilities: ["image", "video"],
  requiresBaseUrl: true,
  supportsBaseUrlOverride: true,
};

export interface ProviderChannelOption {
  provider: string;
  name: string;
  type?: number;
  defaultBaseUrl: string;
  requiresBaseUrl: boolean;
}

/**
 * 构造「供应商渠道」下拉的选项列表。
 *
 * @param channelTypes NewAPI 网关返回的渠道类型；为空表示本地 NewAPI 未就绪
 * @param fallbackProviders 硬编码兜底的供应商列表
 * @param allowedProviders 允许的供应商（comfyOnly 时只留 comfyui）
 * @param excludedProviders 排除的供应商
 * @param channelTypeByProvider 已合并 ComfyUI 兜底的类型映射
 * @param labelFor 无元信息时的兜底显示名
 */
export function buildProviderChannelOptions({
  channelTypes,
  fallbackProviders,
  allowedProviders,
  excludedProviders,
  channelTypeByProvider,
  labelFor,
}: {
  channelTypes: readonly NewApiChannelType[];
  fallbackProviders: readonly string[];
  allowedProviders?: readonly string[];
  excludedProviders?: readonly string[];
  channelTypeByProvider: ReadonlyMap<string, NewApiChannelType>;
  labelFor: (provider: string) => string;
}): ProviderChannelOption[] {
  const allowed = (provider: string) =>
    (!allowedProviders || allowedProviders.includes(provider)) &&
    !(excludedProviders ?? []).includes(provider);

  const base: Array<{ provider: string }> =
    channelTypes.length > 0
      ? channelTypes
          .filter((item) => item.status === 1 && allowed(item.provider))
          .map((item) => ({ provider: item.provider }))
      : [
          ...fallbackProviders.filter(allowed).map((provider) => ({ provider })),
          // ComfyUI 不在硬编码供应商列表里，但本地 NewAPI 未就绪时它仍
          // 必须可选——否则用户无法配置 ComfyUI 渠道。
          ...(allowed(COMFYUI_CHANNEL_FALLBACK.provider)
            ? [{ provider: COMFYUI_CHANNEL_FALLBACK.provider }]
            : []),
        ];

  return base.map((item) => {
    const provider = item.provider;
    const meta = channelTypeByProvider.get(provider);
    const fallback =
      provider === COMFYUI_CHANNEL_FALLBACK.provider
        ? COMFYUI_CHANNEL_FALLBACK
        : undefined;
    return {
      provider,
      name: meta?.name || fallback?.name || labelFor(provider),
      type: meta?.type ?? fallback?.type,
      defaultBaseUrl: meta?.defaultBaseUrl ?? fallback?.defaultBaseUrl ?? "",
      requiresBaseUrl: meta?.requiresBaseUrl ?? fallback?.requiresBaseUrl ?? false,
    };
  });
}

/**
 * 构造渠道类型映射，并保证 ComfyUI 始终在内。
 */
export function buildChannelTypeMap(
  channelTypes: readonly NewApiChannelType[],
): Map<string, NewApiChannelType> {
  const map = new Map(channelTypes.map((item) => [item.provider, item]));
  if (!map.has(COMFYUI_CHANNEL_FALLBACK.provider)) {
    map.set(COMFYUI_CHANNEL_FALLBACK.provider, COMFYUI_CHANNEL_FALLBACK);
  }
  return map;
}
