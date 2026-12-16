// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import {
  AUTO_EXTRACT_SECTION,
  AUTO_GENERATE_SECTION_STEPS,
  AUTO_GENERATE_SECTIONS,
  AUTO_TURNAROUND_SECTION,
} from "@/lib/queries/asset-auto-generate";
import {
  AUTO_GENERATE_STEPS,
  AUTO_RUN_STEP_ORDER,
  type AutoRunStepKey,
} from "@/lib/queries/asset-autorun";

// vitest 在 frontend 目录下运行，public/ 与 dist/ 都相对它。
const ROOT = process.cwd();

describe("asset autorun step contract", () => {
  it("keeps the frontend step order aligned with the backend STEP_ORDER", () => {
    expect(AUTO_RUN_STEP_ORDER).toEqual([
      "characters",
      "character_images",
      "character_turnarounds",
      "scenes",
      "scene_images",
      "props",
      "prop_images",
    ]);
  });

  it("maps every asset tab to its own generation steps", () => {
    expect(AUTO_GENERATE_STEPS.characters).toEqual([
      "character_images",
      "character_turnarounds",
    ]);
    expect(AUTO_GENERATE_STEPS.scenes).toEqual(["scene_images"]);
    expect(AUTO_GENERATE_STEPS.props).toEqual(["prop_images"]);
  });

  it("only uses steps known to the orchestrator", () => {
    for (const steps of Object.values(AUTO_GENERATE_STEPS)) {
      for (const step of steps) {
        expect(AUTO_RUN_STEP_ORDER).toContain(step as AutoRunStepKey);
      }
    }
    // 道具「自动提取」跑的是 props 步骤（episode_prop_planner）。
    expect(AUTO_RUN_STEP_ORDER).toContain("props");
  });
});

describe("tab-level auto generate is independent from one-click autorun", () => {
  it("maps each tab to exactly one section", () => {
    expect(AUTO_GENERATE_SECTIONS).toEqual({
      characters: "characters",
      scenes: "scenes",
      props: "props",
    });
    expect(AUTO_EXTRACT_SECTION).toBe("props_extract");
    expect(AUTO_TURNAROUND_SECTION).toBe("character_turnarounds");
  });

  it("each section only runs the steps its own panel needs", () => {
    expect(AUTO_GENERATE_SECTION_STEPS).toEqual({
      characters: ["character_images", "character_turnarounds"],
      scenes: ["scene_images"],
      props: ["prop_images"],
      props_extract: ["props"],
      character_turnarounds: ["character_turnarounds"],
    });
    for (const [section, steps] of Object.entries(AUTO_GENERATE_SECTION_STEPS)) {
      for (const step of steps) {
        expect(AUTO_RUN_STEP_ORDER).toContain(step as AutoRunStepKey);
      }
      // 图片版面不掺入提取步骤，道具提取也不掺入别的版面图片步骤。
      if (section !== "props_extract") {
        expect(steps).not.toContain("props");
        expect(steps).not.toContain("characters");
      }
    }
  });

  it("the assets page no longer starts the one-click autorun for tab buttons", () => {
    const source = readFileSync(
      resolve(ROOT, "src/routes/_app/projects.$project/characters.lazy.tsx"),
      "utf-8",
    );
    expect(source).toContain("useStartAssetAutoGenerate");
    expect(source).not.toContain("useStartAssetAutoRun");
    expect(source).not.toContain("AUTO_GENERATE_STEPS");
    // 版面按钮不再打开续跑面板（一键续跑按钮直接传 onAutoRun 回调）。
    expect(source).not.toContain("launchAutoRun");
  });
});

describe("tab-level regenerate semantics", () => {
  it("labels the button as regenerate, not auto-generate", () => {
    const zh = JSON.parse(
      readFileSync(resolve(ROOT, "public/locales/zh/translation.json"), "utf-8"),
    );
    expect(zh.characters.autoGenerate.button).toBe("重新生成");
    expect(zh.characters.autoGenerate.toasts.started).toContain("重新生成");
    expect(zh.characters.autoGenerate.toasts.completed).toContain("重新生成");
  });

  it("uses a refresh icon and does not send regenerate flags from the client", () => {
    const source = readFileSync(
      resolve(ROOT, "src/routes/_app/projects.$project/characters.lazy.tsx"),
      "utf-8",
    );
    expect(source).toContain('<RefreshCw className="size-3.5" />');
    const querySource = readFileSync(
      resolve(ROOT, "src/lib/queries/asset-auto-generate.ts"),
      "utf-8",
    );
    expect(querySource).not.toContain("regenerateCharacterImages");
    expect(querySource).not.toContain("regenerateSceneImages");
    expect(querySource).not.toContain("regeneratePropImages");
  });

  it("exposes a dedicated one-click turnaround action on the characters tab", () => {
    const source = readFileSync(
      resolve(ROOT, "src/routes/_app/projects.$project/characters.lazy.tsx"),
      "utf-8",
    );
    expect(source).toContain("AUTO_TURNAROUND_SECTION");
    expect(source).toContain('<LayoutGrid className="size-3.5" />');
    expect(source).toContain("characters.autoTurnaround.button");
    expect(AUTO_GENERATE_SECTION_STEPS[AUTO_TURNAROUND_SECTION]).toEqual([
      "character_turnarounds",
    ]);
  });
});

describe("asset autogenerate i18n", () => {
  const languages = ["zh", "en", "ko", "my", "pt", "vi"];

  for (const base of ["public/locales", "dist/locales"]) {
    for (const lang of languages) {
      it(`${base}/${lang} has the tab-level button and step copy`, () => {
        const data = JSON.parse(
          readFileSync(resolve(ROOT, base, lang, "translation.json"), "utf-8"),
        );
        const characters = data.characters;
        expect(characters.autoGenerate.button).toBeTruthy();
        expect(characters.autoGenerate.toasts.started).toBeTruthy();
        expect(characters.autoGenerate.toasts.completed).toBeTruthy();
        expect(characters.autoGenerate.toasts.failed).toBeTruthy();
        expect(characters.autoExtractProps.button).toBeTruthy();
        expect(characters.autoExtractProps.toasts.started).toBeTruthy();
        expect(characters.autoExtractProps.toasts.completed).toBeTruthy();
        expect(characters.autoExtractProps.toasts.failed).toBeTruthy();
        expect(characters.autoTurnaround.button).toBeTruthy();
        expect(characters.autoTurnaround.toasts.started).toBeTruthy();
        expect(characters.autoTurnaround.toasts.completed).toBeTruthy();
        expect(characters.autoTurnaround.toasts.failed).toBeTruthy();
        expect(characters.autoRun.steps.scene_images.title).toBeTruthy();
        expect(characters.autoRun.steps.prop_images.title).toBeTruthy();
      });
    }
  }
});
