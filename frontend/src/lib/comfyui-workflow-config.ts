// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab

/**
 * ComfyUI 渠道的工作流配置读写。
 *
 * ComfyUI 渠道的 settings 里有两种历史形态：
 *   - `comfyui.workflow_by_model`：早期按模型名索引
 *   - `comfyui.workflow_routes`：现在的形态，每个路由有 id / match / workflow
 *
 * 这里把两种形态的解析集中在一处，模板卡片与渠道编辑器共用。
 */

/** 读出渠道里已配置的工作流，键是工作流 id。 */
export function readComfyUIWorkflows(
  settings: Record<string, unknown>,
): Record<string, Record<string, unknown>> {
  const comfyui = settings.comfyui;
  if (!comfyui || typeof comfyui !== "object" || Array.isArray(comfyui))
    return {};
  const config = comfyui as Record<string, unknown>;
  const routes = config.workflow_routes;
  if (Array.isArray(routes)) {
    return Object.fromEntries(
      routes.flatMap((route) => {
        if (!route || typeof route !== "object" || Array.isArray(route))
          return [];
        const item = route as Record<string, unknown>;
        const id = typeof item.id === "string" ? item.id.trim() : "";
        const workflow = item.workflow;
        if (
          !id ||
          !workflow ||
          typeof workflow !== "object" ||
          Array.isArray(workflow)
        )
          return [];
        return [[id, workflow as Record<string, unknown>]];
      }),
    );
  }
  const workflows = config.workflow_by_model;
  if (!workflows || typeof workflows !== "object" || Array.isArray(workflows))
    return {};
  return Object.fromEntries(
    Object.entries(workflows as Record<string, unknown>).flatMap(
      ([id, workflow]) =>
        workflow && typeof workflow === "object" && !Array.isArray(workflow)
          ? [[id, workflow as Record<string, unknown>]]
          : [],
    ),
  );
}

/** 读出渠道侧配置的工作流路由名（DramaClaw 侧的模型名）。 */
export function readComfyUIModelName(settings: Record<string, unknown>): string {
  const comfyui = settings.comfyui;
  if (!comfyui || typeof comfyui !== "object" || Array.isArray(comfyui))
    return "";
  const config = comfyui as Record<string, unknown>;
  if (typeof config.model_name === "string" && config.model_name.trim()) {
    return config.model_name.trim();
  }
  if (Array.isArray(config.workflow_routes)) {
    for (const route of config.workflow_routes) {
      if (!route || typeof route !== "object" || Array.isArray(route)) continue;
      const match = (route as Record<string, unknown>).match;
      if (!match || typeof match !== "object" || Array.isArray(match)) continue;
      const models = (match as Record<string, unknown>).models;
      if (Array.isArray(models) && typeof models[0] === "string") {
        const model = models[0].trim();
        if (model) return model;
      }
    }
  }
  return "";
}

/** 一条 ComfyUI 工作流路由的额外信息。 */
export interface ComfyUiRouteMeta {
  /** 该路由对外暴露的模型名；网关按它把请求分发到这份工作流。 */
  modelName?: string;
  /** 媒体类型：image / video / audio / blockout。 */
  mediaType?: string;
}

/** 读出各条路由的额外信息，键是工作流 id。 */
export function readComfyUIRouteMeta(
  settings: Record<string, unknown>,
): Record<string, ComfyUiRouteMeta> {
  const comfyui = settings.comfyui;
  if (!comfyui || typeof comfyui !== "object" || Array.isArray(comfyui))
    return {};
  const routes = (comfyui as Record<string, unknown>).workflow_routes;
  if (!Array.isArray(routes)) return {};
  const meta: Record<string, ComfyUiRouteMeta> = {};
  for (const route of routes) {
    if (!route || typeof route !== "object" || Array.isArray(route)) continue;
    const item = route as Record<string, unknown>;
    const id = typeof item.id === "string" ? item.id.trim() : "";
    if (!id) continue;
    const match =
      item.match && typeof item.match === "object" && !Array.isArray(item.match)
        ? (item.match as Record<string, unknown>)
        : {};
    const models = Array.isArray(match.models) ? match.models : [];
    const modelName =
      typeof models[0] === "string" && models[0].trim() ? models[0].trim() : "";
    const mediaType =
      typeof item.mediaType === "string" && item.mediaType.trim()
        ? item.mediaType.trim()
        : "";
    meta[id] = {
      ...(modelName ? { modelName } : {}),
      ...(mediaType ? { mediaType } : {}),
    };
  }
  return meta;
}

/** 把「工作流 id → 工作流」映射转成 workflow_routes 形态。 */
export function buildComfyUIWorkflowRoutes(
  workflows: Record<string, Record<string, unknown>>,
  routeMeta?: Record<string, ComfyUiRouteMeta>,
): Record<string, unknown>[] {
  return Object.entries(workflows).map(([id, workflow]) => {
    const meta = routeMeta?.[id] ?? {};
    const match: Record<string, unknown> = {};
    if (meta.modelName) match.models = [meta.modelName];
    const route: Record<string, unknown> = { id, match, workflow };
    if (meta.mediaType) route.mediaType = meta.mediaType;
    return route;
  });
}

/**
 * 取出渠道实际要用的模型名（DramaClaw 侧的路由名）。
 *
 * 后端要求一个 ComfyUI 渠道恰好一个模型名——渠道级 `model_name` 与各路由
 * `match.models` 的并集。留空会直接被 400 拦下
 * （"a ComfyUI channel supports one model name"）。
 *
 * 模型名没填时用第一个工作流 id 兜底：模型名是路由名，用工作流 id 最自然。
 * 后端 `parse_comfyui_channel_workflows` 也做同样的兜底，两边保持一致，
 * 避免只升级一端就保存失败。
 */
export function resolveComfyUIModelName(
  settings: Record<string, unknown>,
): string {
  const model = readComfyUIModelName(settings);
  if (model) return model;
  const workflows = readComfyUIWorkflows(settings);
  return Object.keys(workflows).find((id) => id.trim()) ?? "";
}
