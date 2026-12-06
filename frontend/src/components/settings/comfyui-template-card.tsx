// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { useTranslation } from "react-i18next";
import { Plus } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useSettingsStore } from "@/stores/settingsStore";
import {
  buildComfyUIWorkflowRoutes,
  readComfyUIModelName,
  readComfyUIWorkflows,
} from "@/lib/comfyui-workflow-config";

export interface ComfyUiTemplate {
  /** DramaClaw 侧的模型名（渠道的路由名）。 */
  model: string;
  /** 工作流 id → API Format 工作流。 */
  workflows: Record<string, Record<string, unknown>>;
}

/**
 * ComfyUI 工作流模板入口。
 *
 * 一键把内置模板（MiniMax H3 的 t2v / i2v / r2v 三套工作流）写进 ComfyUI
 * 渠道：建渠道、填默认地址、写入工作流路由。模板里的模型名可能与本机
 * ComfyUI 实际装的文件不同，加载后可用「引用 ComfyUI 模型」拉取清单、
 * 点模型直接替换掉对应节点。
 */
export function ComfyUiTemplateCard({
  template,
  className,
}: {
  template: ComfyUiTemplate;
  className?: string;
}) {
  const { t } = useTranslation();
  const providerChannels = useSettingsStore(
    (s) => s.featureModelConfig.providerChannels,
  );
  const addFeatureProviderChannel = useSettingsStore(
    (s) => s.addFeatureProviderChannel,
  );
  const updateFeatureProviderChannel = useSettingsStore(
    (s) => s.updateFeatureProviderChannel,
  );

  const handleLoad = () => {
    const current = providerChannels.comfyui;
    const currentSettings = current?.settings ?? {};
    const currentComfyUI =
      currentSettings.comfyui &&
      typeof currentSettings.comfyui === "object" &&
      !Array.isArray(currentSettings.comfyui)
        ? (currentSettings.comfyui as Record<string, unknown>)
        : {};
    const currentWorkflows = readComfyUIWorkflows(currentSettings);
    const currentModel = readComfyUIModelName(currentSettings);
    const model = currentModel || template.model;
    // 已有的工作流优先，不被模板覆盖
    const workflows = { ...template.workflows, ...currentWorkflows };
    const nextComfyUI = { ...currentComfyUI };
    delete nextComfyUI.workflow_by_model;
    delete nextComfyUI.workflow;
    addFeatureProviderChannel("comfyui");
    updateFeatureProviderChannel("comfyui", {
      baseUrl: current?.baseUrl || "http://127.0.0.1:8188",
      priority: current?.priority ?? 0,
      settings: {
        ...currentSettings,
        comfyui: {
          ...nextComfyUI,
          model_name: model,
          workflow_routes: buildComfyUIWorkflowRoutes(workflows),
        },
      },
    });
  };

  return (
    <div
      className={
        className ??
        "mt-3 flex items-center justify-between gap-3 rounded-md border border-border/70 px-3 py-2.5"
      }
    >
      <p className="text-xs text-muted-foreground">
        {t("settings.modelConfig.quick.comfyTemplateHint")}
      </p>
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="shrink-0"
        onClick={handleLoad}
      >
        <Plus className="size-3.5" />
        {t("settings.modelConfig.quick.loadComfyTemplate")}
      </Button>
    </div>
  );
}
