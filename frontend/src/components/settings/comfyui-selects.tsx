// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { Combobox } from "@base-ui/react/combobox";
import { ChevronDown, Loader2 } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Input } from "@/components/ui/input";
import { useComfyUiModels } from "@/lib/queries/model-gateway";
import { cn } from "@/lib/utils";

interface BaseSelectProps {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
}

function SelectFrame({
  value,
  onChange,
  placeholder,
  disabled,
  className,
  loading,
  items,
  emptyLabel,
  manualHint,
  renderItem,
  onOpenChange,
}: BaseSelectProps & {
  loading?: boolean;
  items: readonly string[];
  emptyLabel?: string;
  manualHint?: string;
  renderItem?: (item: string) => React.ReactNode;
  /** 下拉展开/收起时回调。 */
  onOpenChange?: (open: boolean) => void;
}) {
  const { t } = useTranslation();
  const known = items.includes(value);
  return (
    <Combobox.Root
      modal={false}
      items={items as string[]}
      value={known ? value : null}
      inputValue={value}
      onInputValueChange={(next, details) => {
        // 自由输入的内容必须活下来，不能被关闭时的重置吞掉
        if (details.reason === "input-clear") {
          details.cancel();
          return;
        }
        onChange(next);
      }}
      onValueChange={(next) => {
        if (next !== null) onChange(next);
      }}
      onOpenChange={onOpenChange}
      disabled={disabled}
    >
      <div className="relative min-w-0 flex-1">
        <Combobox.Input
          aria-label={placeholder}
          placeholder={placeholder}
          render={
            <Input
              className={cn(
                "h-8 rounded-md border-input/80 pr-8 focus-visible:border-ring/70 focus-visible:ring-1 focus-visible:ring-ring/30",
                className,
              )}
            />
          }
        />
        <Combobox.Trigger
          aria-label={t("settings.modelConfig.featureModels.comfySelectOpen")}
          disabled={disabled}
          className="absolute inset-y-0 right-0 flex w-8 items-center justify-center rounded-r-md text-muted-foreground outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:opacity-40"
        >
          {loading ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <ChevronDown className="size-3.5" />
          )}
        </Combobox.Trigger>
      </div>
      <Combobox.Portal>
        <Combobox.Positioner sideOffset={4} align="start" className="z-50">
          <Combobox.Popup className="w-(--anchor-width) min-w-48 overflow-hidden rounded-md border border-border bg-popover text-popover-foreground shadow-md">
            {manualHint ? (
              <div className="border-b border-border px-3 py-2 text-[11px] text-muted-foreground">
                {manualHint}
              </div>
            ) : null}
            <Combobox.Empty
              className="px-3 py-3 text-xs text-muted-foreground"
              role="status"
            >
              {emptyLabel ??
                t("settings.modelConfig.featureModels.comfySelectEmpty")}
            </Combobox.Empty>
            <Combobox.List className="max-h-56 overflow-y-auto p-1">
              {(item: string) => (
                <Combobox.Item
                  key={item}
                  value={item}
                  title={item}
                  className="cursor-default truncate rounded px-2 py-1.5 text-xs outline-none data-highlighted:bg-accent data-highlighted:text-accent-foreground"
                >
                  {renderItem ? renderItem(item) : item}
                </Combobox.Item>
              )}
            </Combobox.List>
          </Combobox.Popup>
        </Combobox.Positioner>
      </Combobox.Portal>
    </Combobox.Root>
  );
}

/**
 * ComfyUI 渠道的「模型名称」下拉。
 *
 * 这个名字是 DramaClaw / 虾驿侧用来路由的标识：它会被写进 NewAPI 渠道的
 * 模型列表，也会被写进每条 workflow route 的 `match.models`，网关据此把
 * 请求分发到对应的工作流。
 *
 * 候选来自 ComfyUI 实例的真实模型清单（展开时拉一次），外加模板给的默认名、
 * 已配置的工作流 id 与当前值。ComfyUI 的模型在它自己的 models/ 目录里，
 * 不拉就看不到，只能手打文件名——这正是要避免的。
 */
export function ComfyUiModelNameSelect({
  value,
  onChange,
  baseUrl,
  extraNames,
  placeholder,
  disabled,
  className,
}: BaseSelectProps & {
  /** ComfyUI 实例地址，用于拉取模型清单。 */
  baseUrl?: string;
  /** 额外的候选项（模板模型名、工作流 id 等）。 */
  extraNames?: readonly string[];
}) {
  const { t } = useTranslation();
  const query = useComfyUiModels(baseUrl);
  const fetched = query.data?.data.models ?? [];

  const items = Array.from(
    new Set([
      ...(extraNames ?? []),
      ...fetched.map((model) => model.id),
      ...(value.trim() ? [value.trim()] : []),
    ]),
  ).filter(Boolean);

  return (
    <SelectFrame
      value={value}
      onChange={onChange}
      placeholder={placeholder}
      disabled={disabled}
      className={className}
      loading={query.isFetching}
      items={items}
      emptyLabel={t("settings.modelConfig.featureModels.comfyModelSelectEmpty")}
      manualHint={t("settings.modelConfig.featureModels.comfyModelSelectHint")}
      onOpenChange={(open) => {
        // 展开时拉一次本机 ComfyUI 的模型清单；与「引用 COMFYUI 模型」
        // 面板共用同一份 react-query 缓存，不会重复请求。
        // 地址留空时后端会回退到该渠道自己保存的地址，所以不能因为
        // 没有 baseUrl 就不拉。
        if (open && !query.data && !query.isFetching) {
          void query.refetch();
        }
      }}
    />
  );
}

/**
 * ComfyUI 工作流的「Workflow ID」下拉。
 *
 * 候选来自该渠道已配置的其它工作流 id，以及内置模板提供的工作流 id；
 * 仍然可以自由输入新名字。
 */
export function ComfyUiWorkflowIdSelect({
  value,
  onChange,
  candidateIds,
  placeholder,
  disabled,
  className,
}: BaseSelectProps & {
  /** 可选的工作流 id。 */
  candidateIds?: readonly string[];
}) {
  const { t } = useTranslation();
  const items = Array.from(
    new Set([
      ...(candidateIds ?? []),
      ...(value.trim() ? [value.trim()] : []),
    ]),
  ).filter(Boolean);

  return (
    <SelectFrame
      value={value}
      onChange={onChange}
      placeholder={placeholder}
      disabled={disabled}
      className={className}
      items={items}
      emptyLabel={t("settings.modelConfig.featureModels.comfyWorkflowSelectEmpty")}
      manualHint={t("settings.modelConfig.featureModels.comfyWorkflowSelectHint")}
    />
  );
}
