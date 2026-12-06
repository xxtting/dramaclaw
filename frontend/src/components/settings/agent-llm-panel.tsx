// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Eye, EyeOff, Loader2, RefreshCw, Wand2 } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  useAgentLlmPresets,
  useDiscoverAgentModels,
  useSaveAgentLlmConfig,
  type AgentLlmMode,
  type AgentLlmPreset,
  type ModelGatewayConfig,
} from "@/lib/queries/model-gateway";
import {
  getRequestErrorMessage,
  getResponseErrorMessage,
} from "@/lib/api-errors";
import { cn } from "@/lib/utils";

interface AgentLlmPanelProps {
  config: ModelGatewayConfig | undefined;
  loading: boolean;
}

/**
 * 「模型配置 → 第三方 → Agent 模型」面板。
 *
 * 相比原来的纯手填表单，这里提供两条更快的路径：
 *
 * 1. **快捷添加**：内置一批兼容 OpenAI Responses API 的大品牌，点一下自动
 *    填好网关地址，并给出该品牌常用模型。
 * 2. **拉取模型列表**：填好地址与 Key 后，直接向网关的 `/v1/models` 拉取
 *    可用模型，避免手敲模型名（网关不提供该接口时仍可手动输入）。
 */
export function AgentLlmPanel({ config, loading }: AgentLlmPanelProps) {
  const { t } = useTranslation();
  const saveAgent = useSaveAgentLlmConfig();
  const presetsQuery = useAgentLlmPresets();
  const discover = useDiscoverAgentModels();
  const saved = config?.agent;

  const [mode, setMode] = useState<AgentLlmMode>(saved?.mode ?? "inherit");
  const [baseUrl, setBaseUrl] = useState(saved?.baseUrl ?? "");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState(saved?.model ?? "");
  const [revealKey, setRevealKey] = useState(false);
  const [activePresetId, setActivePresetId] = useState<string>("");
  const [pickedModel, setPickedModel] = useState<string>("");
  const [discovered, setDiscovered] = useState<string[]>([]);

  useEffect(() => {
    if (!saved) return;
    setMode(saved.mode);
    setBaseUrl(saved.baseUrl);
    setModel(saved.model);
  }, [saved]);

  const presets = useMemo<AgentLlmPreset[]>(() => {
    const items = presetsQuery.data?.data?.items;
    return Array.isArray(items) ? items : [];
  }, [presetsQuery.data]);

  const endpointChanged = Boolean(
    saved?.baseUrl &&
      baseUrl.trim() &&
      baseUrl.trim().replace(/\/$/, "") !== saved.baseUrl.replace(/\/$/, ""),
  );
  const thirdPartyReady = Boolean(
    baseUrl.trim() &&
      model.trim() &&
      (apiKey.trim() || (saved?.apiKeyPreview && !endpointChanged)),
  );

  const applyPreset = (preset: AgentLlmPreset) => {
    setActivePresetId(preset.id);
    setDiscovered([]);
    setPickedModel("");
    // "自建 / 其他"没有预设地址，保留用户已填的内容，只清掉模型缓存
    if (preset.baseUrl) {
      setBaseUrl(preset.baseUrl);
    }
    // 预设带推荐模型时直接选中，省去用户翻下拉框
    if (preset.models.length > 0) {
      setModel(preset.models[0]);
    }
  };

  const handleDiscover = async () => {
    if (!baseUrl.trim()) {
      toast.error(t("settings.modelConfig.agent.discover.needsBaseUrl"));
      return;
    }
    try {
      const response = await discover.mutateAsync({
        baseUrl: baseUrl.trim(),
        ...(apiKey.trim() ? { apiKey: apiKey.trim() } : {}),
      });
      if (!response.ok) {
        toast.error(
          getResponseErrorMessage(
            response,
            t("settings.modelConfig.agent.discover.failed"),
          ),
        );
        return;
      }
      const models = (response.data?.models ?? [])
        .map((item) => item.id)
        .filter((id): id is string => Boolean(id));
      if (models.length === 0) {
        setDiscovered([]);
        toast.warning(t("settings.modelConfig.agent.discover.empty"));
        return;
      }
      setDiscovered(models);
      // 当前填的模型若不在列表里，自动切到第一个可用模型
      if (!models.includes(model.trim())) {
        setModel(models[0]);
        setPickedModel(models[0]);
      }
      toast.success(
        t("settings.modelConfig.agent.discover.success", { count: models.length }),
      );
    } catch (error) {
      toast.error(
        await getRequestErrorMessage(
          error,
          t("settings.modelConfig.agent.discover.failed"),
        ),
      );
    }
  };

  const handleSave = async () => {
    try {
      const response = await saveAgent.mutateAsync(
        mode === "inherit"
          ? { mode }
          : {
              mode,
              baseUrl: baseUrl.trim(),
              model: model.trim(),
              ...(apiKey.trim() ? { apiKey: apiKey.trim() } : {}),
            },
      );
      if (!response.ok) {
        toast.error(
          getResponseErrorMessage(response, t("settings.modelConfig.requestFailed")),
        );
        return;
      }
      setApiKey("");
      setRevealKey(false);
      toast.success(t("settings.modelConfig.agent.saved"));
    } catch (error) {
      toast.error(
        await getRequestErrorMessage(error, t("settings.modelConfig.requestFailed")),
      );
    }
  };

  // 下拉候选 = 拉取到的模型 + 预设推荐 + 当前已填（手填的也要能选回来）
  const modelOptions = useMemo(() => {
    const set = new Set<string>();
    discovered.forEach((id) => set.add(id));
    const preset = presets.find((item) => item.id === activePresetId);
    preset?.models.forEach((id) => set.add(id));
    if (model.trim()) set.add(model.trim());
    return Array.from(set);
  }, [discovered, presets, activePresetId, model]);

  return (
    <div className="mt-4 rounded-md border border-border/70 px-3 py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h4 className="text-xs font-medium text-foreground">
            {t("settings.modelConfig.agent.title")}
          </h4>
          <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
            {t("settings.modelConfig.agent.description")}
          </p>
        </div>
        <Tabs value={mode} onValueChange={(value) => setMode(value as AgentLlmMode)}>
          <TabsList>
            <TabsTrigger value="inherit">
              {t("settings.modelConfig.agent.inherit")}
            </TabsTrigger>
            <TabsTrigger value="third_party">
              {t("settings.modelConfig.agent.thirdParty")}
            </TabsTrigger>
          </TabsList>
        </Tabs>
      </div>

      {mode === "third_party" ? (
        <div className="mt-3 space-y-3">
          {/* 快捷添加：内置大品牌 */}
          <div className="rounded-md border border-border/70 bg-muted/20 p-2.5">
            <div className="flex items-center gap-1.5">
              <Wand2 className="size-3.5 text-muted-foreground" />
              <span className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
                {t("settings.modelConfig.agent.quickAdd.title")}
              </span>
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
              {t("settings.modelConfig.agent.quickAdd.description")}
            </p>
            <div className="mt-2 grid grid-cols-[120px_1fr] items-center gap-3">
              <Label className="justify-start text-[11px] font-normal tracking-wide text-muted-foreground uppercase">
                {t("settings.modelConfig.agent.quickAdd.provider")}
              </Label>
              <Select
                value={activePresetId}
                onValueChange={(value) => {
                  const preset = presets.find((item) => item.id === value);
                  if (preset) applyPreset(preset);
                }}
                disabled={presets.length === 0}
              >
                <SelectTrigger
                  size="sm"
                  className="h-9 w-full"
                  aria-label={t("settings.modelConfig.agent.quickAdd.provider")}
                >
                  <SelectValue
                    placeholder={t(
                      "settings.modelConfig.agent.quickAdd.selectPlaceholder",
                    )}
                  />
                </SelectTrigger>
                <SelectContent alignItemWithTrigger={false}>
                  {presets.map((preset) => (
                    <SelectItem key={preset.id} value={preset.id}>
                      <span className="flex flex-col items-start gap-0.5">
                        <span>{preset.label}</span>
                        {preset.baseUrl ? (
                          <span className="text-[10px] text-muted-foreground">
                            {preset.baseUrl}
                          </span>
                        ) : null}
                      </span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            {activePresetId && activePresetId !== "custom-openai" ? (
              <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                {presets.find((item) => item.id === activePresetId)?.note ||
                  t("settings.modelConfig.agent.quickAdd.filled")}
              </p>
            ) : null}
          </div>

          <div className="grid grid-cols-[120px_1fr] items-center gap-3">
            <Label className="justify-start text-[11px] font-normal tracking-wide text-muted-foreground uppercase">
              {t("settings.modelConfig.fields.gatewayBaseUrl")}
            </Label>
            <Input
              name="agent-third-party-base-url"
              value={baseUrl}
              onChange={(event) => {
                setBaseUrl(event.target.value);
                setActivePresetId("");
                setDiscovered([]);
                setPickedModel("");
              }}
              placeholder="https://api.example.com/v1"
              autoCapitalize="none"
              spellCheck={false}
              className="h-9"
            />
          </div>

          <div className="grid grid-cols-[120px_1fr] items-center gap-3">
            <Label className="justify-start text-[11px] font-normal tracking-wide text-muted-foreground uppercase">
              {t("settings.modelConfig.fields.apiKey")}
            </Label>
            <div className="relative">
              <Input
                name="agent-third-party-api-key"
                autoComplete="new-password"
                data-1p-ignore="true"
                data-lpignore="true"
                type={revealKey ? "text" : "password"}
                value={apiKey}
                onChange={(event) => {
                  setApiKey(event.target.value);
                  if (!event.target.value) setRevealKey(false);
                }}
                placeholder={
                  saved?.apiKeyPreview
                    ? t("settings.secretSavedPlaceholder", {
                        preview: saved.apiKeyPreview,
                      })
                    : "sk-..."
                }
                autoCapitalize="none"
                spellCheck={false}
                className={cn(
                  "h-9",
                  apiKey ? "pr-9" : saved?.apiKeyPreview ? "pr-16" : "",
                )}
              />
              {apiKey ? (
                <button
                  type="button"
                  onClick={() => setRevealKey((value) => !value)}
                  aria-label={
                    revealKey
                      ? t("settings.mediaStorage.hideSecret")
                      : t("settings.mediaStorage.showSecret")
                  }
                  className="absolute top-1/2 right-2 -translate-y-1/2 text-muted-foreground transition-colors hover:text-foreground"
                >
                  {revealKey ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                </button>
              ) : saved?.apiKeyPreview ? (
                <span className="absolute top-1/2 right-2 -translate-y-1/2 rounded bg-emerald-400/10 px-1.5 py-0.5 text-[10px] font-medium text-emerald-400">
                  {t("settings.secretSavedBadge")}
                </span>
              ) : null}
            </div>
          </div>

          <div className="grid grid-cols-[120px_1fr] items-center gap-3">
            <Label className="justify-start text-[11px] font-normal tracking-wide text-muted-foreground uppercase">
              {t("settings.modelConfig.agent.model")}
            </Label>
            <div className="flex items-center gap-2">
              <div className="flex min-w-0 flex-1 items-center gap-2">
                <Input
                  name="agent-third-party-model"
                  value={model}
                  onChange={(event) => setModel(event.target.value)}
                  placeholder={t("settings.modelConfig.agent.modelPlaceholder")}
                  autoCapitalize="none"
                  spellCheck={false}
                  className="h-9 min-w-0 flex-1"
                />
                {modelOptions.length > 0 ? (
                  <Select
                    value={pickedModel}
                    onValueChange={(value) => {
                      if (!value) return;
                      setPickedModel(value);
                      setModel(value);
                    }}
                  >
                    <SelectTrigger
                      size="sm"
                      className="h-9 w-[46px] shrink-0 px-0"
                      aria-label={t("settings.modelConfig.agent.model")}
                    >
                      <SelectValue
                        placeholder={t(
                          "settings.modelConfig.agent.modelPlaceholder",
                        )}
                      />
                    </SelectTrigger>
                    <SelectContent alignItemWithTrigger={false}>
                      {modelOptions.map((id) => (
                        <SelectItem key={id} value={id}>
                          {id}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                ) : null}
              </div>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-9 shrink-0"
                disabled={discover.isPending || !baseUrl.trim()}
                onClick={handleDiscover}
              >
                {discover.isPending ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <RefreshCw className="size-3.5" />
                )}
                {t("settings.modelConfig.agent.discover.action")}
              </Button>
            </div>
          </div>

          <p className="text-[11px] leading-relaxed text-muted-foreground">
            {t("settings.modelConfig.agent.thirdPartyHint")}
          </p>
        </div>
      ) : null}

      <div className="mt-3 flex justify-end">
        <Button
          type="button"
          size="sm"
          onClick={handleSave}
          disabled={
            loading ||
            saveAgent.isPending ||
            (mode === "third_party" && !thirdPartyReady)
          }
        >
          {saveAgent.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
          {t("settings.modelConfig.agent.save")}
        </Button>
      </div>
    </div>
  );
}
