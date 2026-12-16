// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  ChevronRight,
  CircleDashed,
  Loader2,
  Package,
  PanelsTopLeft,
  Play,
  RefreshCw,
  Users,
  Image as ImageIcon,
  Map,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Checkbox } from "@/components/ui/checkbox";
import { Progress } from "@/components/ui/progress";
import { useDialogTransition } from "@/components/ui/useDialogTransition";
import {
  AUTO_RUN_STEP_ORDER,
  invalidateAutoRunAssets,
  useAssetAutoRun,
  useCancelAssetAutoRun,
  useStartAssetAutoRun,
  type AutoRunStep,
  type AutoRunStepKey,
} from "@/lib/queries/asset-autorun";
import { backendErrorResponseToastMessage } from "@/lib/api-errors";
import { cn } from "@/lib/utils";

const STEP_ICONS: Record<AutoRunStepKey, typeof Users> = {
  characters: Users,
  character_images: ImageIcon,
  character_turnarounds: PanelsTopLeft,
  scenes: Map,
  scene_images: ImageIcon,
  props: Package,
  prop_images: Package,
};

function StepIcon({ step }: { step: AutoRunStep }) {
  const Icon = STEP_ICONS[step.key] ?? CircleDashed;
  if (step.status === "completed" || step.status === "skipped") {
    return <CheckCircle2 className="size-4 shrink-0 text-emerald-500" />;
  }
  if (step.status === "failed") {
    return <XCircle className="size-4 shrink-0 text-destructive" />;
  }
  if (step.status === "running") {
    return <Loader2 className="size-4 shrink-0 animate-spin text-primary" />;
  }
  return (
    <Icon className="size-4 shrink-0 text-muted-foreground/70" />
  );
}

function stepTitle(step: AutoRunStep, t: (key: string) => string): string {
  const key = `characters.autoRun.steps.${step.key}.title`;
  const translated = t(key);
  // 后端也带了一份中文标题，但前端文案才是权威的；没配 i18n 时回退到后端值。
  return translated === key ? step.title : translated;
}

function stepStatusLabel(
  step: AutoRunStep,
  t: (key: string) => string,
): string {
  const key = `characters.autoRun.stepStatus.${step.status}`;
  const translated = t(key);
  return translated === key ? step.status : translated;
}

/**
 * 一键续跑面板。
 *
 * 面板内部要轮询任务状态、要发请求，所以只有在真正打开的时候才挂载：
 * 关着的时候既不该占着一条轮询，也就不该让所有渲染它的页面都背上
 * QueryClientProvider 的依赖。关闭时留一段过渡时间，让退出动画播完。
 */
export function AssetAutoRunPanel({
  project,
  open,
  onOpenChange,
}: {
  project: string;
  open: boolean;
  onOpenChange: (v: boolean) => void;
}) {
  const { shouldRender } = useDialogTransition(open);
  if (!shouldRender) return null;
  return (
    <AssetAutoRunPanelInner
      project={project}
      open={open}
      onOpenChange={onOpenChange}
    />
  );
}

function AssetAutoRunPanelInner({
  project,
  open,
  onOpenChange,
}: {
  project: string;
  open: boolean;
  onOpenChange: (v: boolean) => void;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { data: state } = useAssetAutoRun(project, open);
  const startRun = useStartAssetAutoRun(project);
  const cancelRun = useCancelAssetAutoRun(project);

  const [selected, setSelected] = useState<AutoRunStepKey[]>([
    ...AUTO_RUN_STEP_ORDER,
  ]);
  const [regenerateImages, setRegenerateImages] = useState(false);
  const [regenerateTurnarounds, setRegenerateTurnarounds] = useState(false);
  const [imageConcurrency, setImageConcurrency] = useState(2);

  const running = state?.status === "running" || state?.status === "pending";
  const finished =
    state?.status === "completed" ||
    state?.status === "failed" ||
    state?.status === "cancelled";

  // 上一轮跑完后，把刚生成的资产刷新到界面上。
  const runId = state?.runId ?? "";
  useEffect(() => {
    if (!runId || !finished) return;
    invalidateAutoRunAssets(qc, project);
  }, [runId, finished, qc, project]);

  const toggleStep = (key: AutoRunStepKey) => {
    setSelected((prev) =>
      prev.includes(key)
        ? prev.filter((item) => item !== key)
        : [...prev, key].sort(
            (a, b) =>
              AUTO_RUN_STEP_ORDER.indexOf(a) - AUTO_RUN_STEP_ORDER.indexOf(b),
          ),
    );
  };

  const handleStart = async () => {
    try {
      const res = await startRun.mutateAsync({
        steps: selected,
        regenerateCharacterImages: regenerateImages,
        regenerateTurnarounds,
        imageConcurrency,
      });
      if (res && "ok" in res && res.ok === false) {
        toast.error(backendErrorResponseToastMessage(res, t));
        return;
      }
      toast.success(t("characters.autoRun.toasts.started"));
    } catch (error) {
      toast.error(String(error));
    }
  };

  const handleCancel = async () => {
    try {
      const res = await cancelRun.mutateAsync();
      if (res && "ok" in res && res.ok === false) {
        toast.error(backendErrorResponseToastMessage(res, t));
        return;
      }
      toast.info(t("characters.autoRun.toasts.cancelling"));
    } catch (error) {
      toast.error(String(error));
    }
  };

  const orderedSteps = useMemo(() => {
    if (!state?.steps?.length) return [];
    return [...state.steps].sort(
      (a, b) =>
        AUTO_RUN_STEP_ORDER.indexOf(a.key) - AUTO_RUN_STEP_ORDER.indexOf(b.key),
    );
  }, [state?.steps]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader className="gap-1.5">
          <DialogTitle className="text-lg font-medium tracking-tight">
            {t("characters.autoRun.title")}
          </DialogTitle>
          <DialogDescription className="text-sm text-muted-foreground">
            {t("characters.autoRun.description")}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          {/* 总进度 */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>
                {running
                  ? t("characters.autoRun.status.running")
                  : finished
                    ? t(`characters.autoRun.status.${state?.status}`)
                    : t("characters.autoRun.status.idle")}
              </span>
              <span>{Math.round((state?.progress ?? 0) * 100)}%</span>
            </div>
            <Progress value={(state?.progress ?? 0) * 100} className="h-1.5" />
          </div>

          {/* 步骤 */}
          {orderedSteps.length > 0 ? (
            <ol className="space-y-1.5">
              {orderedSteps.map((step) => (
                <li
                  key={step.key}
                  className={cn(
                    "rounded-[10px] border border-white/10 bg-white/[0.02] px-3 py-2.5",
                    step.status === "failed" &&
                      "border-destructive/40 bg-destructive/[0.06]",
                  )}
                >
                  <div className="flex items-center gap-2">
                    <StepIcon step={step} />
                    <span className="text-sm font-medium text-foreground">
                      {stepTitle(step, t)}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {stepStatusLabel(step, t)}
                    </span>
                    {step.status === "running" && (
                      <ChevronRight className="size-3.5 animate-pulse text-muted-foreground/60" />
                    )}
                  </div>
                  {(step.message || step.detail) && (
                    <p className="mt-1 pl-6 text-xs text-muted-foreground">
                      {step.message}
                      {step.detail && step.detail !== step.message
                        ? ` · ${step.detail}`
                        : ""}
                    </p>
                  )}
                  {step.error && (
                    <p className="mt-1 pl-6 text-xs text-destructive">
                      {step.error}
                    </p>
                  )}
                </li>
              ))}
            </ol>
          ) : (
            <ul className="space-y-1.5">
              {AUTO_RUN_STEP_ORDER.map((key) => (
                <li
                  key={key}
                  className="flex items-center gap-2 rounded-[10px] border border-white/10 bg-white/[0.02] px-3 py-2.5"
                >
                  <StepIcon step={{ key, status: "pending" } as AutoRunStep} />
                  <span className="text-sm text-foreground">
                    {t(`characters.autoRun.steps.${key}.title`)}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {t(`characters.autoRun.steps.${key}.hint`)}
                  </span>
                </li>
              ))}
            </ul>
          )}

          {/* 选项：仅在空闲时可选，跑起来后锁定，避免中途改参数造成语义混乱。 */}
          {!running && (
            <div className="space-y-2.5 rounded-[10px] border border-white/10 bg-white/[0.02] p-3">
              <p className="text-xs font-medium text-muted-foreground">
                {t("characters.autoRun.optionsTitle")}
              </p>
              <div className="flex flex-wrap gap-1.5">
                {AUTO_RUN_STEP_ORDER.map((key) => {
                  const active = selected.includes(key);
                  return (
                    <button
                      key={key}
                      type="button"
                      onClick={() => toggleStep(key)}
                      className={cn(
                        "rounded-[7px] border px-2 py-1 text-xs transition-colors",
                        active
                          ? "border-primary/50 bg-primary/15 text-primary-foreground"
                          : "border-white/10 bg-white/[0.03] text-muted-foreground hover:text-foreground",
                      )}
                    >
                      {t(`characters.autoRun.steps.${key}.title`)}
                    </button>
                  );
                })}
              </div>
              <label className="flex items-center gap-2 text-xs text-muted-foreground">
                <Checkbox
                  checked={regenerateImages}
                  onCheckedChange={(value) =>
                    setRegenerateImages(value === true)
                  }
                />
                {t("characters.autoRun.options.regenerateImages")}
              </label>
              <label className="flex items-center gap-2 text-xs text-muted-foreground">
                <Checkbox
                  checked={regenerateTurnarounds}
                  onCheckedChange={(value) =>
                    setRegenerateTurnarounds(value === true)
                  }
                />
                {t("characters.autoRun.options.regenerateTurnarounds")}
              </label>
              <div className="flex items-center gap-2 text-xs text-muted-foreground">
                <span>{t("characters.autoRun.options.imageConcurrency")}</span>
                <input
                  type="range"
                  min={1}
                  max={6}
                  step={1}
                  value={imageConcurrency}
                  onChange={(event) =>
                    setImageConcurrency(Number(event.target.value))
                  }
                  className="h-1 w-32 accent-primary"
                />
                <span className="tabular-nums text-foreground">
                  {imageConcurrency}
                </span>
              </div>
            </div>
          )}
        </div>

        <DialogFooter className="gap-2">
          {running ? (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={handleCancel}
                disabled={cancelRun.isPending || state?.cancelRequested}
              >
                {state?.cancelRequested ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : null}
                {t("characters.autoRun.actions.cancel")}
              </Button>
              <Button size="sm" onClick={() => onOpenChange(false)}>
                {t("characters.autoRun.actions.hide")}
              </Button>
            </>
          ) : (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => onOpenChange(false)}
              >
                {t("characters.autoRun.actions.close")}
              </Button>
              <Button
                size="sm"
                onClick={handleStart}
                disabled={startRun.isPending || selected.length === 0}
              >
                {startRun.isPending ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : finished ? (
                  <RefreshCw className="size-3.5" />
                ) : (
                  <Play className="size-3.5" />
                )}
                {finished
                  ? t("characters.autoRun.actions.rerun")
                  : t("characters.autoRun.actions.start")}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
