// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab

/**
 * 把 ComfyUI 实例上的模型引用写进工作流 JSON。
 *
 * ComfyUI 的 API Format 工作流里，模型文件名写在 loader 节点的 inputs 上
 * （CheckpointLoaderSimple 的 `ckpt_name`、UNETLoader 的 `unet_name`……）。
 * 用户从 Comfy Desktop 装了新 checkpoint 后，要手动翻 JSON 改文件名既慢
 * 又容易出错——这里直接从拉取到的清单里选一个，自动替换进去。
 */

/** loader 节点类名 -> 该节点存放模型文件的参数名。 */
export const COMFYUI_LOADER_PARAMS: Record<string, string> = {
  CheckpointLoaderSimple: "ckpt_name",
  CheckpointLoader: "ckpt_name",
  UNETLoader: "unet_name",
  DiffusionModelLoader: "model_name",
  VAELoader: "vae_name",
  LoraLoader: "lora_name",
  LoraLoaderModelOnly: "lora_name",
};

/** ComfyUI 模型目录 -> 优先匹配的 loader 节点类名。 */
export const COMFYUI_FOLDER_LOADERS: Record<string, string[]> = {
  checkpoints: ["CheckpointLoaderSimple", "CheckpointLoader"],
  unet: ["UNETLoader"],
  diffusion_models: ["DiffusionModelLoader"],
  vae: ["VAELoader"],
  loras: ["LoraLoader", "LoraLoaderModelOnly"],
};

export interface WorkflowModelSlot {
  nodeId: string;
  classType: string;
  param: string;
  currentValue: string;
}

export interface InsertModelResult {
  workflow: Record<string, unknown>;
  /** 实际改动的节点描述；为空表示没有可写入的位置。 */
  updated: WorkflowModelSlot[];
  /** 没有找到 loader 节点时的原因说明。 */
  reason?: string;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

/**
 * 列出工作流里所有可以写入模型的 loader 节点。
 */
export function listWorkflowModelSlots(
  workflow: Record<string, unknown>,
): WorkflowModelSlot[] {
  const slots: WorkflowModelSlot[] = [];
  for (const [nodeId, node] of Object.entries(workflow)) {
    if (!isPlainObject(node)) continue;
    const classType = typeof node.class_type === "string" ? node.class_type : "";
    const param = COMFYUI_LOADER_PARAMS[classType];
    if (!param) continue;
    const inputs = isPlainObject(node.inputs) ? node.inputs : undefined;
    const currentValue =
      inputs && typeof inputs[param] === "string" ? (inputs[param] as string) : "";
    slots.push({ nodeId, classType, param, currentValue });
  }
  return slots;
}

/**
 * 把模型名写入工作流的 loader 节点。
 *
 * 优先匹配 `folder` 对应的 loader（如 checkpoints → CheckpointLoaderSimple），
 * 找不到就退回任意一个 loader 节点——总比让用户手改 JSON 强。
 */
export function insertModelIntoWorkflow(
  workflow: Record<string, unknown>,
  modelId: string,
  folder?: string,
): InsertModelResult {
  const trimmed = (modelId || "").trim();
  if (!trimmed) {
    return { workflow, updated: [], reason: "empty-model" };
  }

  const slots = listWorkflowModelSlots(workflow);
  if (slots.length === 0) {
    return { workflow, updated: [], reason: "no-loader-node" };
  }

  const preferred = (folder || "").trim().toLowerCase();
  let targets = slots;
  if (preferred && COMFYUI_FOLDER_LOADERS[preferred]) {
    const wanted = COMFYUI_FOLDER_LOADERS[preferred];
    const matched = slots.filter((slot) => wanted.includes(slot.classType));
    if (matched.length > 0) targets = matched;
  }

  const next: Record<string, unknown> = { ...workflow };
  const updated: WorkflowModelSlot[] = [];
  for (const slot of targets) {
    const node = next[slot.nodeId];
    if (!isPlainObject(node)) continue;
    const inputs = isPlainObject(node.inputs) ? { ...node.inputs } : {};
    inputs[slot.param] = trimmed;
    next[slot.nodeId] = { ...node, inputs };
    updated.push({ ...slot, currentValue: trimmed });
  }

  return { workflow: next, updated };
}
