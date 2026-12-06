// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { describe, expect, it } from "vitest";

import {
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

  it("reports no loader node", () => {
    const result = insertModelIntoWorkflow(
      { "1": { class_type: "KSampler", inputs: { seed: 1 } } },
      "m.safetensors",
    );
    expect(result.updated).toHaveLength(0);
    expect(result.reason).toBe("no-loader-node");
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
