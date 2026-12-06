// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { describe, expect, it } from "vitest";

import {
  buildComfyUIWorkflowRoutes,
  readComfyUIModelName,
  readComfyUIRouteMeta,
  readComfyUIWorkflows,
  resolveComfyUIModelName,
} from "@/lib/comfyui-workflow-config";
import {
  COMFYUI_WORKFLOW_TEMPLATES,
  HYBRID_COMFYUI_WORKFLOWS,
} from "@/lib/comfyui-templates";
import { MINIMAX_H3_SLA_4STEP_WORKFLOW } from "@/lib/comfyui-template-sla";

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
describe("MINIMAX_H3_SLA_4STEP_WORKFLOW", () => {
  const workflow = MINIMAX_H3_SLA_4STEP_WORKFLOW;
  const nodes = Object.values(workflow) as Array<{
    class_type: string;
    inputs: Record<string, unknown>;
  }>;

  it("keeps all 21 nodes of the source workflow", () => {
    expect(Object.keys(workflow)).toHaveLength(21);
  });

  it("schedules exactly 4 steps", () => {
    const scheduler = nodes.find((node) => node.class_type === "BasicScheduler");
    expect(scheduler?.inputs).toMatchObject({ scheduler: "simple", steps: 4 });
  });

  it("wires the sparse attention node into the model chain", () => {
    const sla = nodes.find((node) => node.class_type === "H3SLAAttention");
    expect(sla?.inputs).toMatchObject({ sparsity_ratio: 0.9, block_size: "64" });
    const unetId = Object.keys(workflow).find(
      (key) => workflow[key].class_type === "UNETLoader",
    );
    expect(String((sla?.inputs?.model as unknown[])[0])).toBe(unetId);
  });

  it("points at the MiniMax H3 model files", () => {
    const names = nodes
      .filter((node) => node.class_type.endsWith("Loader"))
      .flatMap((node) =>
        Object.entries(node.inputs ?? {})
          .filter(([key]) => key.endsWith("_name"))
          .map(([, value]) => value),
      );
    expect(names).toContain(
      "minimax_h3_fused_refdelta_r1024_turbo8_mystic07_int8_convrot.safetensors",
    );
    expect(names).toContain("qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors");
    expect(names).toContain("minimax_h3_video_vae_int8_convrot.safetensors");
  });

  it("connects the sampler to noise, guider, sampler, sigmas and latents", () => {
    const sampler = nodes.find((node) => node.class_type === "SamplerCustomAdvanced");
    const inputs = sampler?.inputs as Record<string, unknown>;
    for (const key of ["noise", "guider", "sampler", "sigmas", "latent_image"]) {
      expect(Array.isArray(inputs?.[key]), key).toBe(true);
    }
  });

  it("every link points at an existing node", () => {
    for (const node of nodes) {
      for (const value of Object.values(node.inputs ?? {})) {
        if (!Array.isArray(value)) continue;
        const [originId] = value as [string | number];
        expect(workflow[String(originId)], `link -> ${originId}`).toBeDefined();
      }
    }
  });
});

describe("COMFYUI_WORKFLOW_TEMPLATES", () => {
  it("offers the standard and the 4-step SLA templates", () => {
    const ids = COMFYUI_WORKFLOW_TEMPLATES.map((item) => item.id);
    expect(ids).toContain("minimax-h3-standard");
    expect(ids).toContain("minimax-h3-sla-4step");
  });

  it("every template carries a model name and at least one workflow", () => {
    for (const template of COMFYUI_WORKFLOW_TEMPLATES) {
      expect(template.model).toBeTruthy();
      expect(Object.keys(template.workflows).length).toBeGreaterThan(0);
      expect(template.label).toBeTruthy();
      expect(template.hint).toBeTruthy();
    }
  });

  it("the SLA template ships the 4-step workflow", () => {
    const sla = COMFYUI_WORKFLOW_TEMPLATES.find(
      (item) => item.id === "minimax-h3-sla-4step",
    );
    expect(Object.keys(sla?.workflows ?? {})).toEqual(["minimax_h3_4step_sla"]);
  });
});

describe("resolveComfyUIModelName", () => {
  const workflow = { "6": { class_type: "CLIPTextEncode", inputs: { text: "" } } };

  it("keeps the configured channel model name", () => {
    const settings = {
      comfyui: {
        model_name: "MiniMax-H3",
        workflow_routes: [{ id: "minimax_h3_t2v", match: {}, workflow }],
      },
    };
    expect(resolveComfyUIModelName(settings)).toBe("MiniMax-H3");
  });

  it("falls back to the first workflow id when the model name is missing", () => {
    // 后端要求一个 ComfyUI 渠道恰好一个模型名，留空会被 400 拦下，
    // 所以前后端都用第一个工作流 id 兜底。
    const settings = {
      comfyui: {
        workflow_routes: [{ id: "minimax_h3_t2v", match: {}, workflow }],
      },
    };
    expect(resolveComfyUIModelName(settings)).toBe("minimax_h3_t2v");
  });

  it("falls back to the first workflow id for the legacy workflow_by_model shape", () => {
    const settings = {
      comfyui: {
        workflow_by_model: { minimax_h3_i2v: workflow },
      },
    };
    expect(resolveComfyUIModelName(settings)).toBe("minimax_h3_i2v");
  });

  it("returns an empty string when there is nothing to fall back to", () => {
    expect(resolveComfyUIModelName({})).toBe("");
    expect(resolveComfyUIModelName({ comfyui: {} })).toBe("");
  });
});

describe("buildComfyUIWorkflowRoutes with route meta", () => {
  it("writes the route model name into match.models", () => {
    // 路由级模型名是网关分发的依据：媒体模型行填同一个名字才路由得到。
    const routes = buildComfyUIWorkflowRoutes(
      { a: { "1": {} }, b: { "1": {} } },
      { a: { modelName: "LingShan-G2" }, b: {} },
    );
    expect(routes[0].match).toEqual({ models: ["LingShan-G2"] });
    expect(routes[1].match).toEqual({});
  });

  it("keeps the media type on the route", () => {
    const routes = buildComfyUIWorkflowRoutes(
      { a: { "1": {} } },
      { a: { modelName: "qwen-image-2.1", mediaType: "image" } },
    );
    expect(routes[0].mediaType).toBe("image");
  });
});

describe("readComfyUIRouteMeta", () => {
  it("reads model names and media types back from routes", () => {
    const settings = {
      comfyui: {
        workflow_routes: [
          {
            id: "a",
            match: { models: ["LingShan-G2"] },
            mediaType: "image",
            workflow: {},
          },
          { id: "b", match: {}, workflow: {} },
        ],
      },
    };
    expect(readComfyUIRouteMeta(settings)).toEqual({
      a: { modelName: "LingShan-G2", mediaType: "image" },
      b: {},
    });
  });

  it("returns an empty map without workflow routes", () => {
    expect(readComfyUIRouteMeta({})).toEqual({});
    expect(readComfyUIRouteMeta({ comfyui: {} })).toEqual({});
  });
});

describe("COMFYUI_WORKFLOW_TEMPLATES media types", () => {
  it("every template declares the media type it produces", () => {
    // 媒体类型用于「自动匹配」：图片 / 视频 / 音频的媒体模型各找同类型的路由。
    for (const template of COMFYUI_WORKFLOW_TEMPLATES) {
      expect(["image", "video", "audio"]).toContain(template.mediaType);
    }
  });

  it("ships the local Qwen Image 2.1 workflow", () => {
    const qwen = COMFYUI_WORKFLOW_TEMPLATES.find(
      (item) => item.id === "qwen-image-21-local",
    );
    expect(qwen).toBeTruthy();
    expect(qwen?.mediaType).toBe("image");
    const workflow = (qwen?.workflows.qwen_image_21_t2i ?? {}) as Record<
      string,
      { class_type?: string; inputs?: Record<string, unknown> }
    >;
    const classes = Object.values(workflow).map((node) => node.class_type);
    expect(classes).toContain("UnetLoaderGGUF");
    expect(classes).toContain("CLIPLoader");
    expect(classes).toContain("KSampler");
    expect(classes).toContain("SaveImage");
    expect(workflow["1"]?.inputs?.unet_name).toBe(
      "qwen-image-2.1-turbo-Q8_0.gguf",
    );
  });
});
