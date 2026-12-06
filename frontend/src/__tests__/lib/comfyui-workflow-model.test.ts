// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { describe, expect, it } from "vitest";

import {
  createLoaderNodeWithModel,
  insertModelIntoWorkflow,
  listWorkflowModelSlots,
} from "@/lib/comfyui-workflow-model";

const WORKFLOW = {
  "1": {
    class_type: "CheckpointLoaderSimple",
    inputs: { ckpt_name: "old.safetensors" },
  },
  "2": {
    class_type: "UNETLoader",
    inputs: { unet_name: "old-unet.safetensors", weight_dtype: "default" },
  },
  "3": {
    class_type: "KSampler",
    inputs: { seed: 123, steps: 20 },
  },
};

describe("listWorkflowModelSlots", () => {
  it("lists loader nodes only", () => {
    const slots = listWorkflowModelSlots(WORKFLOW);
    expect(slots.map((slot) => slot.nodeId).sort()).toEqual(["1", "2"]);
  });

  it("reports the parameter name and current value", () => {
    const slots = listWorkflowModelSlots(WORKFLOW);
    const checkpoint = slots.find((slot) => slot.nodeId === "1");
    expect(checkpoint?.param).toBe("ckpt_name");
    expect(checkpoint?.currentValue).toBe("old.safetensors");
  });

  it("ignores nodes without inputs", () => {
    const slots = listWorkflowModelSlots({
      "1": { class_type: "CheckpointLoaderSimple" },
    });
    expect(slots[0].currentValue).toBe("");
  });
});

describe("insertModelIntoWorkflow", () => {
  it("writes into the checkpoint node for the checkpoints folder", () => {
    const result = insertModelIntoWorkflow(
      WORKFLOW,
      "wan2.1.safetensors",
      "checkpoints",
    );
    const node = result.workflow["1"] as {
      inputs: Record<string, unknown>;
    };
    expect(node.inputs.ckpt_name).toBe("wan2.1.safetensors");
    // UNET 节点不应被误改
    const unet = result.workflow["2"] as { inputs: Record<string, unknown> };
    expect(unet.inputs.unet_name).toBe("old-unet.safetensors");
  });

  it("writes into the unet node for the unet folder", () => {
    const result = insertModelIntoWorkflow(WORKFLOW, "new-unet.safetensors", "unet");
    const unet = result.workflow["2"] as { inputs: Record<string, unknown> };
    expect(unet.inputs.unet_name).toBe("new-unet.safetensors");
    // 其它参数保持不变
    expect(unet.inputs.weight_dtype).toBe("default");
  });

  it("falls back to any loader when the folder is unknown", () => {
    const result = insertModelIntoWorkflow(WORKFLOW, "m.safetensors", "unknown");
    expect(result.updated.length).toBeGreaterThan(0);
    expect(result.updated[0].currentValue).toBe("m.safetensors");
  });

  it("does not mutate the original workflow", () => {
    const before = JSON.stringify(WORKFLOW);
    insertModelIntoWorkflow(WORKFLOW, "new.safetensors", "checkpoints");
    expect(JSON.stringify(WORKFLOW)).toBe(before);
  });

  it("creates a loader node when the workflow has none", () => {
    // 没有 loader 节点时不再报错——自动补一个，否则用户被卡死。
    const result = insertModelIntoWorkflow(
      { "1": { class_type: "KSampler", inputs: { seed: 1 } } },
      "m.safetensors",
      "checkpoints",
    );
    expect(result.created).toBe(true);
    expect(result.createdNodeId).toBe("2");
    expect(result.workflow["1"]).toEqual({
      class_type: "KSampler",
      inputs: { seed: 1 },
    });
  });

  it("rejects an empty model id", () => {
    const result = insertModelIntoWorkflow(WORKFLOW, "   ");
    expect(result.reason).toBe("empty-model");
    expect(result.workflow).toBe(WORKFLOW);
  });

  it("keeps other workflow nodes untouched", () => {
    const result = insertModelIntoWorkflow(WORKFLOW, "m.safetensors", "checkpoints");
    expect(result.workflow["3"]).toEqual(WORKFLOW["3"]);
  });
});

describe("automatic loader node creation", () => {
  it("creates a checkpoint loader for an empty workflow", () => {
    const result = insertModelIntoWorkflow({}, "model.safetensors", "checkpoints");
    expect(result.created).toBe(true);
    expect(result.createdNodeId).toBe("1");
    const node = result.workflow["1"] as {
      class_type: string;
      inputs: Record<string, unknown>;
    };
    expect(node.class_type).toBe("CheckpointLoaderSimple");
    expect(node.inputs.ckpt_name).toBe("model.safetensors");
  });

  it("picks the loader that matches the model folder", () => {
    const result = insertModelIntoWorkflow({}, "m.gguf", "unet_gguf");
    const node = result.workflow["1"] as {
      class_type: string;
      inputs: Record<string, unknown>;
    };
    expect(node.class_type).toBe("UNETLoader");
    expect(node.inputs.unet_name).toBe("m.gguf");
  });

  it("maps text_encoders to CLIPLoader", () => {
    const result = insertModelIntoWorkflow({}, "clip.safetensors", "text_encoders");
    const node = result.workflow["1"] as {
      class_type: string;
      inputs: Record<string, unknown>;
    };
    expect(node.class_type).toBe("CLIPLoader");
    expect(node.inputs.clip_name).toBe("clip.safetensors");
  });

  it("falls back to a checkpoint loader for an unknown folder", () => {
    const result = insertModelIntoWorkflow({}, "m.safetensors", "weird");
    const node = result.workflow["1"] as { class_type: string };
    expect(node.class_type).toBe("CheckpointLoaderSimple");
  });

  it("does not collide with existing node ids", () => {
    const result = insertModelIntoWorkflow(
      { "7": { class_type: "KSampler", inputs: {} } },
      "m.safetensors",
      "checkpoints",
    );
    expect(result.createdNodeId).toBe("8");
  });

  it("keeps existing nodes untouched", () => {
    const workflow = { "7": { class_type: "KSampler", inputs: { seed: 1 } } };
    const result = insertModelIntoWorkflow(workflow, "m.safetensors", "checkpoints");
    expect(result.workflow["7"]).toEqual(workflow["7"]);
  });

  it("still writes into an existing loader instead of creating one", () => {
    const result = insertModelIntoWorkflow(WORKFLOW, "new.safetensors", "checkpoints");
    expect(result.created).toBeUndefined();
    expect(result.updated.length).toBe(1);
  });

  it("createLoaderNodeWithModel is callable directly", () => {
    const result = createLoaderNodeWithModel({}, "x.safetensors", "vae");
    const node = result.workflow["1"] as {
      class_type: string;
      inputs: Record<string, unknown>;
    };
    expect(node.class_type).toBe("VAELoader");
    expect(node.inputs.vae_name).toBe("x.safetensors");
  });
});
