// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Plus } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useSettingsStore } from "@/stores/settingsStore";
import {
  buildComfyUIWorkflowRoutes,
  readComfyUIModelName,
  readComfyUIRouteMeta,
  readComfyUIWorkflows,
} from "@/lib/comfyui-workflow-config";
import type { ComfyUiWorkflowTemplate } from "@/lib/comfyui-templates";

export interface ComfyUiTemplateCardProps {
  /** 可选的工作流模板。 */
  templates: ComfyUiWorkflowTemplate[];
  className?: string;
}

/**
 * ComfyUI 工作流模板入口。
 *
 * 选一个模板一键写进 ComfyUI 渠道：建渠道、填默认地址、写入工作流路由。
 * 模板里的模型名可能与本机 ComfyUI 实际装的文件不同，加载后可用
 * 「引用 ComfyUI 模型」拉取清单、点模型直接替换掉对应节点。
 */
export function ComfyUiTemplateCard({
  templates,
  className,
}: ComfyUiTemplateCardProps) {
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

  const [selectedId, setSelectedId] = useState(templates[0]?.id ?? "");
  const selected = useMemo(
    () => templates.find((item) => item.id === selectedId) ?? templates[0],
    [templates, selectedId],
  );

  const handleLoad = () => {
    if (!selected) return;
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
    const currentRouteMeta = readComfyUIRouteMeta(currentSettings);
    const model = currentModel || selected.model;
    // 已有的工作流优先，不被模板覆盖
    const workflows = { ...selected.workflows, ...currentWorkflows };
    // 模板带来的路由模型名与媒体类型；用户改过的路由信息优先保留
    const templateRouteMeta = Object.fromEntries(
      Object.keys(selected.workflows).map((id) => [
        id,
        {
          modelName: selected.model,
          ...(selected.mediaType ? { mediaType: selected.mediaType } : {}),
        },
      ]),
    );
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
          workflow_routes: buildComfyUIWorkflowRoutes(workflows, {
            ...templateRouteMeta,
            ...currentRouteMeta,
          }),
        },
      },
    });
  };

  if (!selected) return null;

  return (
    <div
      className={
        className ??
        "mt-3 flex flex-wrap items-center justify-between gap-3 rounded-md border border-border/70 px-3 py-2.5"
      }
    >
      <div className="min-w-0 flex-1">
        <p className="text-xs text-muted-foreground">
          {t("settings.modelConfig.quick.comfyTemplateHint")}
        </p>
        <p className="mt-0.5 text-[11px] text-muted-foreground/80">
          {selected.hint}
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <Select
          value={selected.id}
          onValueChange={(value) => {
            if (value) setSelectedId(value);
          }}
        >
          <SelectTrigger
            size="sm"
            className="h-8 min-w-40 text-[11px]"
            aria-label={t("settings.modelConfig.quick.comfyTemplateSelect")}
          >
            <SelectValue>{selected.label}</SelectValue>
          </SelectTrigger>
          <SelectContent alignItemWithTrigger={false}>
            {templates.map((template) => (
              <SelectItem key={template.id} value={template.id}>
                {template.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="h-8 shrink-0 whitespace-nowrap px-2 text-[11px]"
          onClick={handleLoad}
        >
          <Plus className="size-3.5" />
          {t("settings.modelConfig.quick.loadComfyTemplate")}
        </Button>
      </div>
    </div>
  );
}
