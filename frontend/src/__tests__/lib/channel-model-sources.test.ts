// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { describe, expect, it } from "vitest";

import {
  mergeModelSources,
  NEWAPI_FALLBACK_ERROR,
} from "@/lib/channel-model-sources";

describe("mergeModelSources", () => {
  it("merges both sources without duplicates", () => {
    const result = mergeModelSources(
      ["gpt-image-1", "sora-2"],
      { ok: true, models: ["sora-2", "veo-3"] },
      false,
    );
    expect(result.models).toEqual(["gpt-image-1", "sora-2", "veo-3"]);
    expect(result.source).toBe("both");
    expect(result.errorCode).toBeUndefined();
  });

  it("keeps the upstream list when the NewAPI channel is not synced yet", () => {
    // 首次配置供应商时，NewAPI 里还没有 DC-<provider>，只有直连这一条路
    const result = mergeModelSources([], { ok: true, models: ["veo-3"] }, true);
    expect(result.models).toEqual(["veo-3"]);
    expect(result.source).toBe("upstream");
    // 上游成功了就不该再报 NewAPI 的失败
    expect(result.errorCode).toBeUndefined();
  });

  it("keeps the NewAPI list when the direct upstream is unsupported", () => {
    const result = mergeModelSources(
      ["kling-video"],
      { ok: false, error: "not_found" },
      false,
    );
    expect(result.models).toEqual(["kling-video"]);
    expect(result.source).toBe("newapi");
    // 已经拿到模型就不该再报错：kling / vidu 这类供应商本来就不支持
    // /v1/models，直连失败是常态，不是错误。
    expect(result.errorCode).toBeUndefined();
  });

  it("reports the upstream reason when both sources fail", () => {
    const result = mergeModelSources([], { ok: false, error: "timeout" }, true);
    expect(result.models).toEqual([]);
    expect(result.source).toBe("none");
    expect(result.errorCode).toBe("timeout");
  });

  it("falls back to a generic code when only the NewAPI side failed", () => {
    const result = mergeModelSources([], undefined, true);
    expect(result.errorCode).toBe(NEWAPI_FALLBACK_ERROR);
  });

  it("defaults a missing upstream error code", () => {
    const result = mergeModelSources([], { ok: false }, false);
    expect(result.errorCode).toBe("network_error");
  });

  it("reports nothing before any fetch happened", () => {
    const result = mergeModelSources([], undefined, false);
    expect(result.models).toEqual([]);
    expect(result.source).toBe("none");
    expect(result.errorCode).toBeUndefined();
  });
});
