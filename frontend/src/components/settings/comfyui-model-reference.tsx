// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Loader2, RotateCw, Wand2 } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { useComfyUiModels } from "@/lib/queries/model-gateway";
import {
  getRequestErrorMessage,
  getResponseErrorMessage,
} from "@/lib/api-errors";
import { listWorkflowModelSlots } from "@/lib/comfyui-workflow-model";
import { cn } from "@/lib/utils";

interface ComfyUiModelReferenceProps {
  /** ComfyUI 实例地址，例如 http://127.0.0.1:8188 */
  baseUrl: string;
  /** 当前工作流，用于提示有哪些 loader 节点可写入。 */
  workflow?: Record<string, unknown>;
  /** 选中模型时回调，参数为模型 id 与目录。 */
  onPick: (modelId: string, folder: string) => void;
}

/**
 * 从 ComfyUI / Comfy Desktop 拉取模型清单，供工作流直接引用。
 *
 * ComfyUI 的模型文件在它自己的 models/ 目录里。用户在 Comfy Desktop 装好
 * checkpoint 后，回到这里拉一次清单、点一下就能把模型名写进工作流的
 * loader 节点，不用手动翻 JSON 改文件名。
 */
export function ComfyUiModelReference({
  baseUrl,
  workflow,
  onPick,
}: ComfyUiModelReferenceProps) {
  const { t } = useTranslation();
  const query = useComfyUiModels(baseUrl);
  const [expanded, setExpanded] = useState(false);

  const models = useMemo(() => query.data?.data?.models ?? [], [query.data]);
  const slots = useMemo(
    () => (workflow ? listWorkflowModelSlots(workflow) : []),
    [workflow],
  );

  const handleFetch = async () => {
    try {
      const response = await query.refetch();
      const payload = response.data;
      if (payload && !payload.ok) {
        toast.error(
          getResponseErrorMessage(
            payload,
            t("settings.modelConfig.comfyui.fetchFailed"),
          ),
        );
        return;
      }
      const count = payload?.data?.models?.length ?? 0;
      if (count === 0) {
        toast.warning(t("settings.modelConfig.comfyui.fetchEmpty"));
        return;
      }
      setExpanded(true);
      toast.success(t("settings.modelConfig.comfyui.fetchSuccess", { count }));
    } catch (error) {
      toast.error(
        await getRequestErrorMessage(
          error,
          t("settings.modelConfig.comfyui.fetchFailed"),
        ),
      );
    }
  };

  return (
    <div className="mt-3 rounded-md border border-border/60 bg-muted/20 p-2.5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <Wand2 className="size-3.5 text-muted-foreground" />
            <span className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
              {t("settings.modelConfig.comfyui.reference.title")}
            </span>
          </div>
          <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
            {slots.length > 0
              ? t("settings.modelConfig.comfyui.reference.slots", {
                  count: slots.length,
                })
              : t("settings.modelConfig.comfyui.reference.noSlots")}
          </p>
          {slots.length === 0 ? (
            <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground/80">
              {t("settings.modelConfig.comfyui.reference.autoCreateHint")}
            </p>
          ) : null}
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="h-8 shrink-0 whitespace-nowrap px-2 text-[11px]"
          disabled={query.isFetching || !baseUrl.trim()}
          title={t("settings.modelConfig.comfyui.fetchHint")}
          onClick={() => void handleFetch()}
        >
          {query.isFetching ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <RotateCw className="size-3.5" />
          )}
          {t("settings.modelConfig.comfyui.fetch")}
          {query.data?.ok && models.length > 0 ? ` (${models.length})` : ""}
        </Button>
      </div>

      {query.isError ? (
        <p role="alert" className="mt-1.5 text-[11px] text-destructive">
          {t("settings.modelConfig.comfyui.fetchFailed")}
        </p>
      ) : null}

      {models.length > 0 ? (
        <div className="mt-2 max-h-48 overflow-y-auto rounded border border-border/60">
          {models.map((model) => (
            <button
              key={`${model.folder}:${model.id}`}
              type="button"
              onClick={() => onPick(model.id, model.folder)}
              className={cn(
                "flex w-full items-center justify-between gap-2 border-b border-border/40 px-2 py-1 text-left text-[11px] transition-colors last:border-b-0",
                "hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none",
              )}
            >
              <span className="truncate" title={model.id}>
                {model.id}
              </span>
              {model.folder ? (
                <span className="shrink-0 text-[10px] text-muted-foreground">
                  {model.folder}
                </span>
              ) : null}
            </button>
          ))}
        </div>
      ) : expanded && !query.isFetching ? (
        <p className="mt-2 text-[11px] text-muted-foreground">
          {t("settings.modelConfig.comfyui.fetchEmpty")}
        </p>
      ) : null}

      {!baseUrl.trim() ? (
        <p className="mt-1.5 text-[11px] text-muted-foreground">
          <Label className="justify-start text-[11px] font-normal text-muted-foreground">
            {t("settings.modelConfig.comfyui.needsAddress")}
          </Label>
        </p>
      ) : null}
    </div>
  );
}
