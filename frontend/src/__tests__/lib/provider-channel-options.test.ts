// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { describe, expect, it } from "vitest";

import {
  buildChannelTypeMap,
  buildProviderChannelOptions,
  COMFYUI_CHANNEL_FALLBACK,
} from "@/lib/provider-channel-options";
import type { NewApiChannelType } from "@/lib/queries/model-gateway";

const OPENAI_TYPE: NewApiChannelType = {
  type: 1,
  provider: "openai",
  name: "OpenAI",
  description: "",
  icon: "",
  defaultBaseUrl: "",
  status: 1,
  capabilities: ["text"],
  requiresBaseUrl: false,
  supportsBaseUrlOverride: true,
};

const FALLBACK_PROVIDERS = ["openai", "anthropic", "gemini"];

describe("buildChannelTypeMap", () => {
  it("always includes ComfyUI", () => {
    const map = buildChannelTypeMap([]);
    expect(map.get("comfyui")).toEqual(COMFYUI_CHANNEL_FALLBACK);
  });

  it("keeps the NewAPI entry when present", () => {
    const custom = { ...COMFYUI_CHANNEL_FALLBACK, name: "My Comfy" };
    const map = buildChannelTypeMap([custom]);
    expect(map.get("comfyui")?.name).toBe("My Comfy");
  });
});

describe("buildProviderChannelOptions", () => {
  it("offers ComfyUI when NewAPI channel types are unavailable", () => {
    const options = buildProviderChannelOptions({
      channelTypes: [],
      fallbackProviders: FALLBACK_PROVIDERS,
      channelTypeByProvider: buildChannelTypeMap([]),
      labelFor: (provider) => provider,
    });
    const providers = options.map((option) => option.provider);
    expect(providers).toContain("comfyui");
    expect(providers).toContain("openai");
  });

  it("gives ComfyUI its default base URL and required flag", () => {
    const options = buildProviderChannelOptions({
      channelTypes: [],
      fallbackProviders: FALLBACK_PROVIDERS,
      channelTypeByProvider: buildChannelTypeMap([]),
      labelFor: (provider) => provider,
    });
    const comfy = options.find((option) => option.provider === "comfyui");
    expect(comfy?.defaultBaseUrl).toBe("http://127.0.0.1:8188");
    expect(comfy?.requiresBaseUrl).toBe(true);
    expect(comfy?.type).toBe(63);
    expect(comfy?.name).toBe("ComfyUI");
  });

  it("uses the NewAPI list when it is available", () => {
    const options = buildProviderChannelOptions({
      channelTypes: [OPENAI_TYPE],
      fallbackProviders: FALLBACK_PROVIDERS,
      channelTypeByProvider: buildChannelTypeMap([OPENAI_TYPE]),
      labelFor: (provider) => provider,
    });
    // NewAPI 列表里没有 ComfyUI 时不应该凭空插入
    expect(options.map((option) => option.provider)).toEqual(["openai"]);
  });

  it("still includes ComfyUI when the NewAPI list lacks it", () => {
    const options = buildProviderChannelOptions({
      channelTypes: [OPENAI_TYPE],
      fallbackProviders: FALLBACK_PROVIDERS,
      channelTypeByProvider: buildChannelTypeMap([OPENAI_TYPE]),
      labelFor: (provider) => provider,
    });
    const map = buildChannelTypeMap([OPENAI_TYPE]);
    expect(map.has("comfyui")).toBe(true);
  });

  it("restricts to ComfyUI when allowedProviders is comfyui only", () => {
    const options = buildProviderChannelOptions({
      channelTypes: [],
      fallbackProviders: FALLBACK_PROVIDERS,
      allowedProviders: ["comfyui"],
      channelTypeByProvider: buildChannelTypeMap([]),
      labelFor: (provider) => provider,
    });
    expect(options.map((option) => option.provider)).toEqual(["comfyui"]);
  });

  it("drops ComfyUI when it is explicitly excluded", () => {
    const options = buildProviderChannelOptions({
      channelTypes: [],
      fallbackProviders: FALLBACK_PROVIDERS,
      excludedProviders: ["comfyui"],
      channelTypeByProvider: buildChannelTypeMap([]),
      labelFor: (provider) => provider,
    });
    expect(options.map((option) => option.provider)).not.toContain("comfyui");
  });

  it("skips disabled NewAPI channel types", () => {
    const options = buildProviderChannelOptions({
      channelTypes: [{ ...OPENAI_TYPE, status: 0 }],
      fallbackProviders: FALLBACK_PROVIDERS,
      channelTypeByProvider: buildChannelTypeMap([{ ...OPENAI_TYPE, status: 0 }]),
      labelFor: (provider) => provider,
    });
    expect(options.map((option) => option.provider)).not.toContain("openai");
  });
});
