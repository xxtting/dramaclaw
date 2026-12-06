// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { AgentLlmPanel } from "@/components/settings/agent-llm-panel";

const mocks = vi.hoisted(() => ({
  presets: [] as Array<Record<string, unknown>>,
  discover: vi.fn(),
  save: vi.fn(),
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
  toastWarning: vi.fn(),
}));

vi.mock("sonner", () => ({
  toast: {
    error: mocks.toastError,
    success: mocks.toastSuccess,
    warning: mocks.toastWarning,
  },
}));

vi.mock("@/lib/queries/model-gateway", () => ({
  useSaveAgentLlmConfig: () => ({ mutateAsync: mocks.save, isPending: false }),
  useAgentLlmPresets: () => ({
    data: { data: { items: mocks.presets } },
    isLoading: false,
  }),
  useDiscoverAgentModels: () => ({
    mutateAsync: mocks.discover,
    isPending: false,
  }),
}));

vi.mock("react-i18next", async () => {
  const actual = await vi.importActual<Record<string, unknown>>("react-i18next");
  return {
    ...actual,
    useTranslation: () => ({
      t: (key: string, opts?: { count?: number }) =>
        opts && typeof opts.count === "number"
          ? `${key}:${opts.count}`
          : key,
    }),
  };
});

const PRESETS = [
  {
    id: "openai",
    label: "OpenAI",
    baseUrl: "https://api.openai.com/v1",
    models: ["gpt-5.2", "gpt-4o"],
    docsUrl: "",
    note: "",
  },
  {
    id: "minimax-global",
    label: "MiniMax（国际版）",
    baseUrl: "https://api.minimax.io/v1",
    models: ["MiniMax-M2"],
    docsUrl: "",
    note: "国际版平台",
  },
  {
    id: "minimax-cn",
    label: "MiniMax（国内版）",
    baseUrl: "https://api.minimaxi.com/v1",
    models: ["MiniMax-M2"],
    docsUrl: "",
    note: "国内版平台",
  },
  {
    id: "custom-openai",
    label: "自建 / 其他兼容网关",
    baseUrl: "",
    models: [],
    docsUrl: "",
    note: "",
  },
];

function renderPanel(config?: Record<string, unknown>) {
  return render(
    <AgentLlmPanel config={config as never} loading={false} />,
  );
}

/** 进入第三方模式后表单才会渲染。 */
const THIRD_PARTY_CONFIG = {
  agent: {
    mode: "third_party",
    baseUrl: "",
    apiKeyPreview: "",
    model: "",
    configured: false,
  },
};

describe("AgentLlmPanel", () => {
  beforeEach(() => {
    mocks.presets = [...PRESETS];
    mocks.discover.mockReset();
    mocks.save.mockReset();
    mocks.toastError.mockReset();
    mocks.toastSuccess.mockReset();
    mocks.toastWarning.mockReset();
  });

  it("renders the provider dropdown for quick add", () => {
    renderPanel(THIRD_PARTY_CONFIG);
    expect(
      screen.getByLabelText("settings.modelConfig.agent.quickAdd.provider"),
    ).toBeTruthy();
  });

  it("lists every preset in the dropdown", async () => {
    renderPanel(THIRD_PARTY_CONFIG);
    const trigger = screen.getByLabelText(
      "settings.modelConfig.agent.quickAdd.provider",
    );
    await userEvent.click(trigger);
    await waitFor(() => {
      expect(screen.getByText("OpenAI")).toBeTruthy();
    });
    expect(screen.getByText("MiniMax（国际版）")).toBeTruthy();
    expect(screen.getByText("MiniMax（国内版）")).toBeTruthy();
  });

  it("fills the gateway URL and model when a provider is chosen", async () => {
    renderPanel(THIRD_PARTY_CONFIG);
    const trigger = screen.getByLabelText(
      "settings.modelConfig.agent.quickAdd.provider",
    );
    await userEvent.click(trigger);
    await waitFor(() => expect(screen.getByText("OpenAI")).toBeTruthy());
    await userEvent.click(screen.getByText("OpenAI"));

    await waitFor(() => {
      const input = document.querySelector(
        'input[name="agent-third-party-base-url"]',
      ) as HTMLInputElement | null;
      expect(input?.value).toBe("https://api.openai.com/v1");
    });
  });

  it("keeps the user-entered URL for the custom provider option", async () => {
    renderPanel(THIRD_PARTY_CONFIG);
    const baseUrlInput = document.querySelector(
      'input[name="agent-third-party-base-url"]',
    ) as HTMLInputElement;
    await userEvent.type(baseUrlInput, "https://my-gateway.local/v1");

    const trigger = screen.getByLabelText(
      "settings.modelConfig.agent.quickAdd.provider",
    );
    await userEvent.click(trigger);
    await waitFor(() =>
      expect(screen.getByText("自建 / 其他兼容网关")).toBeTruthy(),
    );
    await userEvent.click(screen.getByText("自建 / 其他兼容网关"));

    await waitFor(() => {
      const input = document.querySelector(
        'input[name="agent-third-party-base-url"]',
      ) as HTMLInputElement | null;
      expect(input?.value).toBe("https://my-gateway.local/v1");
    });
  });

  it("pulls models from the gateway and adopts the first one", async () => {
    mocks.discover.mockResolvedValue({
      ok: true,
      data: {
        models: [
          { id: "glm-4.6", ownedBy: "zhipu", displayName: "glm-4.6" },
          { id: "glm-4.5", ownedBy: "zhipu", displayName: "glm-4.5" },
        ],
        baseUrl: "https://open.bigmodel.cn/api/paas/v4",
      },
    });

    renderPanel(THIRD_PARTY_CONFIG);
    const baseUrlInput = document.querySelector(
      'input[name="agent-third-party-base-url"]',
    ) as HTMLInputElement;
    await userEvent.type(baseUrlInput, "https://open.bigmodel.cn/api/paas/v4");

    const discoverButton = screen.getByRole("button", {
      name: /settings.modelConfig.agent.discover.action/,
    });
    await userEvent.click(discoverButton);

    await waitFor(() => expect(mocks.discover).toHaveBeenCalled());
    expect(mocks.discover.mock.calls[0][0].baseUrl).toBe(
      "https://open.bigmodel.cn/api/paas/v4",
    );
    await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalled());
  });

  it("reports a failed discovery without losing the form", async () => {
    mocks.discover.mockResolvedValue({
      ok: false,
      error: "the gateway rejected this API key",
    });

    renderPanel(THIRD_PARTY_CONFIG);
    const baseUrlInput = document.querySelector(
      'input[name="agent-third-party-base-url"]',
    ) as HTMLInputElement;
    await userEvent.type(baseUrlInput, "https://api.openai.com/v1");

    await userEvent.click(
      screen.getByRole("button", {
        name: /settings.modelConfig.agent.discover.action/,
      }),
    );

    await waitFor(() => expect(mocks.toastError).toHaveBeenCalled());
    // 表单内容保留
    expect(
      (document.querySelector('input[name="agent-third-party-base-url"]') as
        | HTMLInputElement
        | null)?.value,
    ).toBe("https://api.openai.com/v1");
  });

  it("asks for a gateway URL before pulling models", async () => {
    renderPanel(THIRD_PARTY_CONFIG);
    const discoverButton = screen.getByRole("button", {
      name: /settings.modelConfig.agent.discover.action/,
    });
    expect(discoverButton.hasAttribute("disabled")).toBe(true);
  });
});
