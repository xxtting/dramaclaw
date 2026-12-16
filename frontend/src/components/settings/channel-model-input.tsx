// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { Combobox } from "@base-ui/react/combobox";
import { ChevronDown, Loader2, RefreshCw } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  mergeModelSources,
  type ModelSource,
  type UpstreamModelsOutcome,
} from "@/lib/channel-model-sources";
import {
  useChannelModels,
  useComfyUiModels,
  useUpstreamModels,
  type ChannelModelsInput,
} from "@/lib/queries/model-gateway";
import { useSettingsStore } from "@/stores/settingsStore";
import { cn } from "@/lib/utils";

interface ChannelModelInputProps extends ChannelModelsInput {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
}

/**
 * 上游模型名的来源说明。
 *
 * 两条路并行拉取，候选合并去重：
 *   - NewAPI 渠道（`fetch_models`）：覆盖各渠道类型的专用协议，但要求渠道
 *     已经同步进 NewAPI；
 *   - 直连上游（`/v1/models`）：用已保存的渠道凭证直接请求上游，不要求先
 *     同步 NewAPI 渠道，并且失败原因可诊断。
 *
 * ComfyUI 走第三路：从 ComfyUI 实例拉它自己 models/ 目录里的清单。地址从
 * store 里已保存的 ComfyUI 渠道取；取不到时后端会回退到该渠道自己保存的
 * 地址，所以这里不能因为没有地址就不拉。
 */
function useModelSources(input: ChannelModelsInput) {
  const isComfy = input.provider === "comfyui";
  const channelQuery = useChannelModels(input);
  const upstreamQuery = useUpstreamModels(input);
  const comfyBaseUrl = useSettingsStore(
    (s) => s.featureModelConfig.providerChannels.comfyui?.baseUrl ?? "",
  );
  const comfyQuery = useComfyUiModels(isComfy ? comfyBaseUrl : undefined);

  const channelModels = channelQuery.data?.data.models ?? [];
  const upstreamOutcome: UpstreamModelsOutcome | undefined = upstreamQuery.data
    ? {
        ok: upstreamQuery.data.ok,
        models: upstreamQuery.data.ok
          ? (upstreamQuery.data.data?.models ?? [])
          : undefined,
        error: upstreamQuery.data.error,
      }
    : undefined;
  const merged = mergeModelSources(
    channelModels,
    upstreamOutcome,
    channelQuery.isError,
  );

  const comfyModels = isComfy
    ? (comfyQuery.data?.data.models ?? []).map((model) => model.id)
    : [];

  const canFetch = isComfy
    ? true
    : Boolean(
        input.provider &&
          input.newApiBaseUrl &&
          input.provider !== "comfyui",
      );
  const isFetching =
    channelQuery.isFetching ||
    upstreamQuery.isFetching ||
    comfyQuery.isFetching;
  // 是否已经拉过，必须按 provider 分开判断：先在别的供应商拉过、再切到
  // ComfyUI 时，不能因为「拉过」就跳过 ComfyUI 那一路。
  const hasFetched = isComfy
    ? comfyQuery.data !== undefined
    : channelQuery.data !== undefined || upstreamQuery.data !== undefined;

  const fetchAll = () => {
    if (!canFetch) return;
    if (isComfy) {
      void comfyQuery.refetch();
      return;
    }
    void channelQuery.refetch();
    void upstreamQuery.refetch();
  };

  if (isComfy) {
    return {
      models: comfyModels,
      source: (comfyModels.length > 0 ? "comfyui" : "none") as ModelSource,
      errorCode: comfyQuery.isError ? "network_error" : undefined,
      canFetch,
      isFetching,
      hasFetched,
      fetchAll,
    };
  }

  return {
    models: merged.models,
    source: merged.source,
    errorCode: merged.errorCode,
    canFetch,
    isFetching,
    hasFetched,
    fetchAll,
  };
}

export function ChannelModelInput(props: ChannelModelInputProps) {
  const { t } = useTranslation();
  const { models, canFetch, isFetching, hasFetched, fetchAll, errorCode, source } =
    useModelSources({
      provider: props.provider,
      newApiBaseUrl: props.newApiBaseUrl,
      database: props.database,
    });

  return (
    <Combobox.Root
      modal={false}
      items={models}
      value={models.includes(props.value) ? props.value : null}
      inputValue={props.value}
      onInputValueChange={(value, details) => {
        // Free-form model names must survive the combobox's dismiss reset.
        if (details.reason === "input-clear") {
          details.cancel();
          return;
        }
        props.onChange(value);
      }}
      onValueChange={(value) => { if (value !== null) props.onChange(value); }}
      onOpenChange={(open) => {
        if (open && canFetch && !hasFetched) fetchAll();
      }}
      disabled={props.disabled}
    >
      <div className="relative min-w-0 flex-1">
        <Combobox.Input
          aria-label={props.placeholder || t("settings.modelConfig.channelModels.inputLabel")}
          placeholder={props.placeholder}
          render={<Input className={cn(
            "h-8 rounded-md border-input/80 pr-8 focus-visible:border-ring/70 focus-visible:ring-1 focus-visible:ring-ring/30",
            props.className,
          )} />}
        />
        <Combobox.Trigger
          aria-label={t("settings.modelConfig.channelModels.select")}
          disabled={props.disabled || !canFetch}
          className="absolute inset-y-0 right-0 flex w-8 items-center justify-center rounded-r-md text-muted-foreground outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:opacity-40"
        >
          {isFetching ? <Loader2 className="size-3.5 animate-spin" /> : <ChevronDown className="size-3.5" />}
        </Combobox.Trigger>
      </div>
      <Combobox.Portal>
        <Combobox.Positioner sideOffset={4} align="start" className="z-50">
          <Combobox.Popup className="w-(--anchor-width) min-w-48 overflow-hidden rounded-md border border-border bg-popover text-popover-foreground shadow-md">
            <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-2">
              <span className="truncate text-[11px] text-muted-foreground">
                {t(`settings.modelConfig.channelModels.source.${source}`)}
              </span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-6 shrink-0 px-1.5 text-[11px]"
                disabled={!canFetch || isFetching}
                onClick={fetchAll}
              >
                {isFetching ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <RefreshCw className="size-3" />
                )}
                {t("settings.modelConfig.channelModels.fetchAgain")}
              </Button>
            </div>
            {errorCode ? (
              <p role="alert" className="border-b border-border px-3 py-2 text-[11px] text-destructive">
                {t(`settings.modelConfig.channelModels.errors.${errorCode}`)}
              </p>
            ) : null}
            <div className="border-b border-border px-3 py-2 text-[11px] text-muted-foreground">
              {t("settings.modelConfig.channelModels.manualHint")}
            </div>
            <Combobox.Empty className="px-3 py-3 text-xs text-muted-foreground" role={errorCode ? "alert" : "status"}>
              {isFetching
                ? t("settings.modelConfig.channelModels.loading")
                : errorCode
                  ? t("settings.modelConfig.channelModels.emptyFailed")
                  : t("settings.modelConfig.channelModels.empty")}
            </Combobox.Empty>
            <Combobox.List className="max-h-56 overflow-y-auto p-1">
              {(model: string) => (
                <Combobox.Item
                  key={model}
                  value={model}
                  title={model}
                  className="cursor-default truncate rounded px-2 py-1.5 text-xs outline-none data-highlighted:bg-accent data-highlighted:text-accent-foreground"
                >
                  {model}
                </Combobox.Item>
              )}
            </Combobox.List>
          </Combobox.Popup>
        </Combobox.Positioner>
      </Combobox.Portal>
    </Combobox.Root>
  );
}

export function ChannelModelsButton(props: ChannelModelsInput & { disabled?: boolean }) {
  const { t } = useTranslation();
  const { models, canFetch, isFetching, hasFetched, fetchAll, errorCode } = useModelSources(props);
  return (
    <div className="min-w-0">
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="h-9 whitespace-nowrap px-2 text-[11px]"
        disabled={props.disabled || isFetching || !canFetch}
        title={props.disabled ? t("settings.modelConfig.channelModels.syncFirst") : t("settings.modelConfig.channelModels.manualHint")}
        onClick={fetchAll}
      >
        {isFetching ? <Loader2 className="size-3.5 animate-spin" /> : <RefreshCw className="size-3.5" />}
        {t("settings.modelConfig.channelModels.fetch")}
        {hasFetched ? ` (${models.length})` : ""}
      </Button>
      {errorCode ? (
        <p role="alert" className="mt-1 max-w-56 text-[11px] text-destructive">
          {t(`settings.modelConfig.channelModels.errors.${errorCode}`)}
        </p>
      ) : null}
    </div>
  );
}
