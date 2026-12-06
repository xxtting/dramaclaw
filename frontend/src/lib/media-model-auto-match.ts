/**
 * 媒体模型与 ComfyUI 工作流路由的自动匹配。
 *
 * DramaClaw 侧媒体模型的 ID 与网关侧路由的模型名必须一致，请求才能被
 * 分发到对应的工作流（NewAPI 渠道暴露的是媒体模型 ID，网关按路由的
 * match.models 选工作流，两边都得是同一个名字）。
 *
 * 匹配两级：
 *   1. 同名：路由模型名就是媒体模型 ID —— 最精确，即便已经配过渠道也会
 *      校正一次，保证上游模型名与路由、NewAPI 渠道里的名字一致；
 *   2. 同类型：路由标了媒体类型（image/video/audio）时按能力兜底，同一
 *      类型的媒体模型会共用这个上游模型，所以只补还没配渠道的行。
 */

/** 一条 ComfyUI 路由的模型信息。 */
export interface ComfyUiRouteModelInfo {
  /** 路由对外暴露的模型名（写入 route 的 match.models）。 */
  modelName?: string;
  /** 路由产出的媒体类型：image / video / audio。 */
  mediaType?: string;
}

/** 一行媒体模型（DramaClaw 侧）。 */
export interface MediaModelMatchRow {
  /** 媒体模型 ID，例如 LingShan-G2。 */
  model: string;
  /** 媒体类型：image / video / audio。 */
  kind: string;
}

/** 一次自动匹配的结果。 */
export interface MediaModelRouteMatch {
  /** 媒体模型 ID。 */
  model: string;
  /** 上游模型名（= 路由模型名 = 媒体模型 ID）。 */
  upstreamModel: string;
}

export function matchMediaModelsToRoutes(
  rows: readonly MediaModelMatchRow[],
  routeEntries: readonly ComfyUiRouteModelInfo[],
  alreadyConfigured: ReadonlySet<string> = new Set(),
): MediaModelRouteMatch[] {
  const usable = routeEntries.filter((meta) => Boolean(meta.modelName));
  const hits: MediaModelRouteMatch[] = [];
  for (const row of rows) {
    const exact = usable.find((meta) => meta.modelName === row.model);
    if (exact?.modelName) {
      hits.push({ model: row.model, upstreamModel: exact.modelName });
      continue;
    }
    if (alreadyConfigured.has(row.model)) continue;
    const byType = usable.find((meta) => meta.mediaType === row.kind);
    if (byType?.modelName) {
      hits.push({ model: row.model, upstreamModel: byType.modelName });
    }
  }
  return hits;
}
