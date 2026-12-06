import { describe, expect, it } from "vitest";
import { matchMediaModelsToRoutes } from "@/lib/media-model-auto-match";
import { readComfyUIRouteMeta } from "@/lib/comfyui-workflow-config";

/**
 * 这里用的是线上真实的后端渠道配置形状（本地 ComfyUI 接入后）：
 * 路由的 match.models 用媒体模型 ID，网关据此把请求分发到对应工作流。
 */
const SAVED_COMFYUI_SETTINGS = {
  comfyui: {
    model_name: "MiniMax-H3-local",
    workflow_routes: [
      {
        id: "workflow-1",
        match: { models: ["MiniMax-H3-local"] },
        workflow: {},
      },
      {
        id: "minimax_h3_t2v",
        match: { models: ["MiniMax-H3-local"] },
        workflow: {},
      },
      {
        id: "LingShan-G2",
        match: { models: ["LingShan-G2"] },
        mediaType: "image",
        workflow: {},
      },
      {
        id: "LingShan-NB-2",
        match: { models: ["LingShan-NB-2"] },
        mediaType: "image",
        workflow: {},
      },
    ],
  },
};

const ROWS = [
  { model: "LingShan-G2", kind: "image" },
  { model: "LingShan-NB-2", kind: "image" },
  { model: "happyhorse-1.0", kind: "video" },
  { model: "seedance-2.0", kind: "video" },
];

describe("matchMediaModelsToRoutes", () => {
  it("matches media models by the route model name", () => {
    const routes = Object.values(readComfyUIRouteMeta(SAVED_COMFYUI_SETTINGS));
    const hits = matchMediaModelsToRoutes(ROWS, routes);
    expect(hits).toEqual([
      { model: "LingShan-G2", upstreamModel: "LingShan-G2" },
      { model: "LingShan-NB-2", upstreamModel: "LingShan-NB-2" },
    ]);
  });

  it("corrects an already configured row so the upstream name matches the route", () => {
    // 上游模型名必须与路由、NewAPI 渠道里的名字一致，否则网关匹配不到
    // 工作流。已经配过渠道的行也要校正。
    const routes = Object.values(readComfyUIRouteMeta(SAVED_COMFYUI_SETTINGS));
    const hits = matchMediaModelsToRoutes(
      ROWS,
      routes,
      new Set(["LingShan-G2", "LingShan-NB-2"]),
    );
    expect(hits.map((hit) => hit.upstreamModel)).toEqual([
      "LingShan-G2",
      "LingShan-NB-2",
    ]);
  });

  it("falls back to the media type for rows without a channel yet", () => {
    const routes = [
      { modelName: "qwen-image-2.1-local", mediaType: "image" },
    ];
    const hits = matchMediaModelsToRoutes(ROWS, routes);
    expect(hits).toEqual([
      { model: "LingShan-G2", upstreamModel: "qwen-image-2.1-local" },
      { model: "LingShan-NB-2", upstreamModel: "qwen-image-2.1-local" },
    ]);
  });

  it("never overrides a configured row with a type fallback", () => {
    const routes = [{ modelName: "qwen-image-2.1-local", mediaType: "image" }];
    const hits = matchMediaModelsToRoutes(
      ROWS,
      routes,
      new Set(["LingShan-G2"]),
    );
    expect(hits.map((hit) => hit.model)).toEqual(["LingShan-NB-2"]);
  });

  it("returns nothing when no route carries a model name", () => {
    expect(matchMediaModelsToRoutes(ROWS, [])).toEqual([]);
    expect(matchMediaModelsToRoutes(ROWS, [{ mediaType: "image" }])).toEqual([]);
  });
});
