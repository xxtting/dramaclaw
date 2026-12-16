// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
/**
 * 一键续跑面板的契约测试。
 *
 * 这个面板替用户串起四条链路，最容易出错的不是渲染，而是「点了开始之后到底
 * 发了什么请求」。这里把请求体钉住：选中的步骤、重画开关、并发数必须原样
 * 传给后端，否则后端会按错误的步骤集去跑。
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { I18nextProvider, initReactI18next } from "react-i18next";
import i18next from "i18next";
import { http, HttpResponse } from "msw";
import ky from "ky";
import type { ReactNode } from "react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { server } from "@/__mocks__/msw/server";

vi.mock("@/lib/api", () => ({
  api: ky.create({ baseUrl: "http://localhost:3000/" }),
  uploadApi: ky.create({ baseUrl: "http://localhost:3000/" }),
}));

import { AssetAutoRunPanel } from "@/components/assets/asset-autorun-panel";
import { zhTranslation } from "../../helpers/i18n-fixtures";

let startBodies: unknown[] = [];

const i18n = i18next.createInstance();

function Wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return (
    <QueryClientProvider client={client}>
      <I18nextProvider i18n={i18n}>{children}</I18nextProvider>
    </QueryClientProvider>
  );
}

beforeAll(async () => {
  await i18n.use(initReactI18next).init({
    lng: "zh",
    resources: { zh: { translation: zhTranslation } },
    interpolation: { escapeValue: false },
  });
});

beforeEach(() => {
  startBodies = [];
  server.resetHandlers();
  server.use(
    http.get("http://localhost:3000/api/v1/projects/demo/assets/auto-run", () =>
      HttpResponse.json({ ok: true, data: null }),
    ),
    http.post(
      "http://localhost:3000/api/v1/projects/demo/assets/auto-run",
      async ({ request }) => {
        startBodies.push(await request.json());
        return HttpResponse.json({
          ok: true,
          run_id: "run-1",
          data: {
            runId: "run-1",
            projectId: "proj_demo",
            status: "running",
            progress: 0.1,
            error: "",
            cancelRequested: false,
            createdAt: 1,
            updatedAt: 1,
            steps: [],
          },
        });
      },
    ),
  );
});

describe("AssetAutoRunPanel", () => {
  it("列出四个步骤并按默认全选启动", async () => {
    const user = userEvent.setup();
    render(
      <Wrapper>
        <AssetAutoRunPanel project="demo" open onOpenChange={() => {}} />
      </Wrapper>,
    );

    await waitFor(() =>
      expect(screen.getAllByText("自动获取角色").length).toBeGreaterThan(0),
    );
    expect(screen.getAllByText("生成角色图片").length).toBeGreaterThan(0);
    expect(screen.getAllByText("生成角色四视图").length).toBeGreaterThan(0);
    expect(screen.getAllByText("自动构建场景").length).toBeGreaterThan(0);
    expect(screen.getAllByText("根据剧本获取道具").length).toBeGreaterThan(0);

    await user.click(screen.getByRole("button", { name: /开始续跑/ }));

    await waitFor(() => expect(startBodies).toHaveLength(1));
    const body = startBodies[0] as {
      steps: string[];
      regenerateCharacterImages: boolean;
      imageConcurrency: number;
    };
    expect(body.steps).toEqual([
      "characters",
      "character_images",
      "character_turnarounds",
      "scenes",
      "props",
    ]);
    expect(body.regenerateCharacterImages).toBe(false);
    expect(body.imageConcurrency).toBe(2);
  });

  it("取消勾选的步骤不会发往后端", async () => {
    const user = userEvent.setup();
    render(
      <Wrapper>
        <AssetAutoRunPanel project="demo" open onOpenChange={() => {}} />
      </Wrapper>,
    );

    await waitFor(() =>
      expect(screen.getAllByText("自动获取角色").length).toBeGreaterThan(0),
    );

    // 取消「生成角色图片」这一项。
    await user.click(screen.getAllByRole("button", { name: "生成角色图片" })[0]);

    await user.click(screen.getByRole("button", { name: /开始续跑/ }));

    await waitFor(() => expect(startBodies).toHaveLength(1));
    const body = startBodies[0] as { steps: string[] };
    expect(body.steps).toEqual([
      "characters",
      "character_turnarounds",
      "scenes",
      "props",
    ]);
    expect(body.steps).not.toContain("character_images");
  });

  it("勾选重画后把开关传给后端", async () => {
    const user = userEvent.setup();
    render(
      <Wrapper>
        <AssetAutoRunPanel project="demo" open onOpenChange={() => {}} />
      </Wrapper>,
    );

    await waitFor(() =>
      expect(screen.getAllByText("自动获取角色").length).toBeGreaterThan(0),
    );

    await user.click(screen.getByText("已有肖像的角色也重新生成"));
    await user.click(screen.getByRole("button", { name: /开始续跑/ }));

    await waitFor(() => expect(startBodies).toHaveLength(1));
    const body = startBodies[0] as { regenerateCharacterImages: boolean };
    expect(body.regenerateCharacterImages).toBe(true);
  });
});
