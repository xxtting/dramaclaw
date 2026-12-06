// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Loader2, RotateCw } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useComfyUiModels } from "@/lib/queries/model-gateway";
import {
  getRequestErrorMessage,
  getResponseErrorMessage,
} from "@/lib/api-errors";

interface ComfyUiModelPickerProps {
  /** ComfyUI 实例地址，例如 http://127.0.0.1:8188 */
  baseUrl: string;
  /** 选中的模型（通常是 checkpoint 文件名）。 */
  value: string;
  onChange: (value: string) => void;
  className?: string;
}

/**
 * 从 ComfyUI / Comfy Desktop 拉取可用模型。
 *
 * ComfyUI 的模型文件在它自己的 models/ 目录里，用户想直接引用已装好的
 * checkpoint，就得从实例把清单拉回来。这里只做只读探测。
 */
export function ComfyUiModelPicker({
  baseUrl,
  value,
  onChange,
  className,
}: ComfyUiModelPickerProps) {
  const { t } = useTranslation();
  const query = useComfyUiModels(baseUrl);

  const models = useMemo(
    () => query.data?.data?.models ?? [],
    [query.data],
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
      toast.success(
        t("settings.modelConfig.comfyui.fetchSuccess", { count }),
      );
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
    <div className={className}>
      <div className="flex items-center gap-2">
        <Select
          value={value}
          onValueChange={(next) => {
            if (next) onChange(next);
          }}
          disabled={models.length === 0}
        >
          <SelectTrigger
            size="sm"
            className="h-9 min-w-0 flex-1"
            aria-label={t("settings.modelConfig.comfyui.modelLabel")}
          >
            <SelectValue
              placeholder={t("settings.modelConfig.comfyui.modelPlaceholder")}
            />
          </SelectTrigger>
          <SelectContent alignItemWithTrigger={false}>
            {models.map((model) => (
              <SelectItem key={`${model.folder}:${model.id}`} value={model.id}>
                <span className="flex flex-col items-start gap-0.5">
                  <span className="truncate">{model.id}</span>
                  {model.folder ? (
                    <span className="text-[10px] text-muted-foreground">
                      {model.folder}
                    </span>
                  ) : null}
                </span>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="h-9 shrink-0 whitespace-nowrap px-2 text-[11px]"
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
        <p role="alert" className="mt-1 text-[11px] text-destructive">
          {t("settings.modelConfig.comfyui.fetchFailed")}
        </p>
      ) : null}
    </div>
  );
}
