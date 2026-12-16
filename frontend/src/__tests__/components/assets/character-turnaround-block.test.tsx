// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
/**
 * 角色四视图区块的契约测试。
 *
 * 关键约束：四视图以角色的面部特写作为身份锚点。没有肖像时不能让它发请求
 * ——排一个注定失败的任务，用户等一轮才看到报错。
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

const taskControllerMock = vi.hoisted(() => vi.fn());

vi.mock("@/hooks/use-task-controller", () => ({
  useTaskController: (opts: unknown) => taskControllerMock(opts),
}));

import { CharacterTurnaroundBlock } from "@/components/assets/character-turnaround-block";
import { zhTranslation } from "../../helpers/i18n-fixtures";
import type { Character } from "@/types/character";

const i18n = i18next.createInstance();

let requested: string[] = [];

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

function makeCharacter(overrides: Partial<Character> = {}): Character {
  return {
    name: "陆沉",
    portrait_url: "/static/portrait.png",
    ...overrides,
  } as Character;
}

beforeAll(async () => {
  await i18n.use(initReactI18next).init({
    lng: "zh",
    resources: { zh: { translation: zhTranslation } },
    interpolation: { escapeValue: false },
  });
});

beforeEach(() => {
  requested = [];
  taskControllerMock.mockReset();
  taskControllerMock.mockReturnValue({ started: false, start: vi.fn() });
  server.resetHandlers();
  server.use(
    http.post(
      "http://localhost:3000/api/v1/projects/demo/characters/*/turnaround-async",
      ({ request }) => {
        requested.push(request.url);
        return HttpResponse.json({
          ok: true,
          task_type: "character_turnaround",
          scope: "character:陆沉:turnaround",
          task_id: "t-1",
        });
      },
    ),
  );
});

describe("CharacterTurnaroundBlock", () => {
  it("有肖像时可生成四视图", async () => {
    const user = userEvent.setup();
    render(
      <Wrapper>
        <CharacterTurnaroundBlock
          character={makeCharacter()}
          project="demo"
          imageModel="comfyui_local_image"
        />
      </Wrapper>,
    );

    await user.click(screen.getByRole("button", { name: /生成四视图/ }));

    await waitFor(() => expect(requested).toHaveLength(1));
    expect(requested[0]).toContain("/turnaround-async");
  });

  it("没有肖像时按钮禁用且说明原因", async () => {
    render(
      <Wrapper>
        <CharacterTurnaroundBlock
          character={makeCharacter({ portrait_url: null })}
          project="demo"
        />
      </Wrapper>,
    );

    const button = screen.getByRole("button", { name: /生成四视图/ });
    expect(button).toBeDisabled();
    expect(
      screen.getAllByText(/需要先生成角色的面部特写/).length,
    ).toBeGreaterThan(0);
  });

  it("已有四视图时按钮变为重新生成", () => {
    render(
      <Wrapper>
        <CharacterTurnaroundBlock
          character={makeCharacter({
            turnaround_url: "/static/turnaround.png",
          })}
          project="demo"
        />
      </Wrapper>,
    );

    expect(
      screen.getByRole("button", { name: /重新生成四视图/ }),
    ).toBeInTheDocument();
  });
});
