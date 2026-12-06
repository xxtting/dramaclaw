// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { describe, expect, it } from "vitest";

import {
  buildComfyUIWorkflowRoutes,
  readComfyUIModelName,
  readComfyUIWorkflows,
} from "@/lib/comfyui-workflow-config";
import { HYBRID_COMFYUI_WORKFLOWS } from "@/lib/comfyui-templates";

describe("readComfyUIWorkflows", () => {
  it("reads workflow_routes", () => {
    const settings = {
      comfyui: {
        workflow_routes: [
          { id: "a", match: {}, workflow: { "1": { class_type: "X" } } },
          { id: "b", match: {}, workflow: { "2": { class_type: "Y" } } },
        ],
      },
    };
    expect(Object.keys(readComfyUIWorkflows(settings))).toEqual(["a", "b"]);
  });

  it("falls back to the legacy workflow_by_model shape", () => {
    const settings = {
      comfyui: {
        workflow_by_model: { legacy: { "1": { class_type: "X" } } },
      },
    };
    expect(Object.keys(readComfyUIWorkflows(settings))).toEqual(["legacy"]);
  });

  it("returns an empty map for missing settings", () => {
    expect(readComfyUIWorkflows({})).toEqual({});
    expect(readComfyUIWorkflows({ comfyui: null })).toEqual({});
  });

  it("skips malformed routes", () => {
    const settings = {
      comfyui: {
        workflow_routes: [
          { id: "", workflow: {} },
          { id: "ok", workflow: { "1": {} } },
          { id: "bad", workflow: "nope" },
        ],
      },
    };
    expect(Object.keys(readComfyUIWorkflows(settings))).toEqual(["ok"]);
  });
});

describe("readComfyUIModelName", () => {
  it("prefers model_name", () => {
    expect(
      readComfyUIModelName({ comfyui: { model_name: " MiniMax-H3-local " } }),
    ).toBe("MiniMax-H3-local");
  });

  it("reads the first route match model", () => {
    const settings = {
      comfyui: {
        workflow_routes: [{ id: "a", match: { models: ["from-route"] } }],
      },
    };
    expect(readComfyUIModelName(settings)).toBe("from-route");
  });

  it("returns an empty string when unset", () => {
    expect(readComfyUIModelName({})).toBe("");
  });
});

describe("buildComfyUIWorkflowRoutes", () => {
  it("wraps workflows into route objects", () => {
    const routes = buildComfyUIWorkflowRoutes({ a: { "1": {} } });
    expect(routes).toHaveLength(1);
    expect(routes[0].id).toBe("a");
    expect(routes[0].workflow).toEqual({ "1": {} });
  });
});

describe("HYBRID_COMFYUI_WORKFLOWS", () => {
  it("ships the three MiniMax H3 workflows", () => {
    expect(Object.keys(HYBRID_COMFYUI_WORKFLOWS.workflows)).toEqual([
      "minimax_h3_t2v",
      "minimax_h3_i2v",
      "minimax_h3_r2v",
    ]);
  });

  it("every workflow is a valid API Format graph", () => {
    for (const [id, workflow] of Object.entries(
      HYBRID_COMFYUI_WORKFLOWS.workflows,
    )) {
      const nodes = Object.values(workflow) as Record<string, unknown>[];
      expect(nodes.length, id).toBeGreaterThan(0);
      expect(
        nodes.some((node) => "class_type" in node),
        `${id} 应含 class_type`,
      ).toBe(true);
    }
  });

  it("the t2v and i2v workflows load UNET / CLIP / VAE models", () => {
    for (const id of ["minimax_h3_t2v", "minimax_h3_i2v"]) {
      const workflow = HYBRID_COMFYUI_WORKFLOWS.workflows[id];
      const classes = Object.values(workflow).map(
        (node) => (node as Record<string, unknown>).class_type,
      );
      expect(classes, id).toContain("UNETLoader");
      expect(classes, id).toContain("CLIPLoader");
      expect(classes, id).toContain("VAELoader");
    }
  });
});
