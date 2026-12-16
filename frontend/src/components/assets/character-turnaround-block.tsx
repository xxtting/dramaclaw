// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import { Loader2, PanelsTopLeft, Sparkles } from "lucide-react";

import { Button } from "@/components/ui/button";
import { LightboxImage } from "@/components/lightbox-image";
import { useTaskController } from "@/hooks/use-task-controller";
import { useGenerateTurnaroundAsync } from "@/lib/queries/characters";
import { queryKeys } from "@/lib/query-keys";
import { resolveMediaUrl } from "@/lib/media-url";
import { backendErrorToastMessage } from "@/lib/api-errors";
import type { Character } from "@/types/character";

/**
 * 角色四视图区块。
 *
 * 四视图 = 全脸特写 + 正面全身 + 45° 三分全身 + 背面全身，一张图四个视角。
 * 它以角色的面部特写（Portrait）为身份锚点，所以没有肖像时按钮不可用 ——
 * 与其让用户等一轮再看到报错，不如当场说清楚缺什么。
 */
export function CharacterTurnaroundBlock({
  character,
  project,
  imageModel,
}: {
  character: Character;
  project: string;
  imageModel?: string;
}) {
  const { t } = useTranslation();
  const genTurnaround = useGenerateTurnaroundAsync(project, character.name);

  const scope = `character:${character.name}:turnaround`;
  const task = useTaskController({
    key: {
      taskType: "character_turnaround",
      project,
      episode: 0,
      scope,
    },
    invalidateKeys: [queryKeys.characters(project)],
    onError: () => toast.error(t("common.error")),
  });

  const hasPortrait = Boolean(character.portrait_url);
  const busy = genTurnaround.isPending || task.started;

  const handleGenerate = async () => {
    try {
      const res = await genTurnaround.mutateAsync({
        model: imageModel || undefined,
      });
      if (res.ok === false) {
        toast.error(res.error || t("common.error"));
        return;
      }
      task.start({ scope: res.scope, taskId: res.task_id });
      toast.success(t("characters.turnaround.generating"));
    } catch (err) {
      toast.error(backendErrorToastMessage(err, t));
    }
  };

  return (
    <div className="flex w-full flex-col items-start gap-2">
      {character.turnaround_url ? (
        <LightboxImage
          src={resolveMediaUrl(character.turnaround_url) ?? ""}
          alt={`${character.name} ${t("characters.turnaround.title")}`}
          className="w-full max-w-[420px] rounded-[8px]"
        />
      ) : (
        <div className="flex aspect-[4/3] w-full max-w-[420px] items-center justify-center rounded-[8px] border border-dashed border-border bg-background/40">
          <PanelsTopLeft className="size-8 text-muted-foreground/40" />
        </div>
      )}
      <div className="flex w-full max-w-[420px] flex-col gap-1.5">
        <Button
          size="sm"
          variant="outline"
          onClick={handleGenerate}
          disabled={busy || !hasPortrait}
          className="h-7 w-full gap-1 rounded-[8px] px-2 text-xs"
          title={
            hasPortrait
              ? undefined
              : t("characters.turnaround.needsPortrait")
          }
        >
          {busy ? (
            <Loader2 className="size-3 animate-spin" />
          ) : (
            <Sparkles className="size-3" />
          )}
          {character.turnaround_url
            ? t("characters.turnaround.regenerate")
            : t("characters.turnaround.generate")}
        </Button>
        <p className="text-xs leading-5 text-muted-foreground">
          {hasPortrait
            ? t("characters.turnaround.hint")
            : t("characters.turnaround.needsPortrait")}
        </p>
      </div>
    </div>
  );
}
