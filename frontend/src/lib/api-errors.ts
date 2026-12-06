// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab
import type { TaskErrorTranslate } from '@/features/canvas/domain/taskErrorText';
import { HTTPError } from "ky";
import type { ErrorResponse } from "@/types/api";

import { mediaStorageErrorMessage } from '@/features/canvas/domain/taskErrorText';
export { humanizeTaskError, mediaStorageErrorMessage, providerErrorMessage, classifyGatewayError } from '@/features/canvas/domain/taskErrorText';
export type { GatewayErrorKind } from '@/features/canvas/domain/taskErrorText';

import { errorFromBackendBody, backendErrorToastMessage } from '@/features/canvas/domain/backendErrors';
export {
  ProjectQueueLimitError, BackendStatusError, InsufficientCreditsError,
  BillingRuleNotConfiguredError, errorFromBackendBody, backendErrorToastMessage,
} from '@/features/canvas/domain/backendErrors';

export const NOVEL_IMPORT_REQUIRED_CODE = "NOVEL_IMPORT_REQUIRED";

export function backendErrorCodeToastMessage(
  errorCode: string | null | undefined,
  fallback: string,
  t: TaskErrorTranslate,
): string | null {
  if (errorCode === NOVEL_IMPORT_REQUIRED_CODE) {
    return t("common.novelImportRequired", { defaultValue: fallback });
  }
  return errorCode ? mediaStorageErrorMessage(errorCode, t) : null;
}

/**
 * 排队接口成功时的 toast 文案。
 *
 * 后端给了 message_code 就按词条翻，没给的（还没迁移的接口）照旧回显 message
 * 里那句中文 —— 和进度/日志走同一套约定，接口可以一个一个迁。
 */
export function taskResponseToastMessage(
  response: {
    message?: string | null;
    message_code?: string | null;
    message_params?: Record<string, unknown> | null;
  },
  t: TaskErrorTranslate,
): string {
  const text = String(response.message ?? "");
  if (!response.message_code) return text;
  return t(response.message_code, { defaultValue: text, ...(response.message_params ?? {}) });
}

export function backendErrorResponseToastMessage(
  response: Pick<ErrorResponse, "code" | "error">,
  t: TaskErrorTranslate,
): string {
  return (
    backendErrorCodeToastMessage(response.code, response.error, t) ??
    backendErrorToastMessage(new Error(response.error), t)
  );
}

async function safeJsonFromResponse(response: Response): Promise<unknown> {
  try {
    return await response.clone().json();
  } catch {
    try {
      return await response.json();
    } catch {
      return null;
    }
  }
}

async function backendError(error: unknown): Promise<Error | null> {
  if (!(error instanceof HTTPError)) return null;
  // ky 2 会先把错误响应体解析到 error.data（此时 response 已读完），与 api/client 的 beforeError 一致。
  const data = (error as HTTPError & { data?: unknown }).data;
  const body = data !== undefined ? data : await safeJsonFromResponse(error.response);
  return errorFromBackendBody(error.response.status, body, error.message);
}

export async function jsonWithBackendError<T>(request: Promise<Response>): Promise<T> {
  try {
    const response = await request;
    const body = await response.json().catch(() => null);
    if (!response.ok) {
      const parsedError = errorFromBackendBody(response.status, body, response.statusText);
      if (parsedError) throw parsedError;
      throw new Error(response.statusText);
    }
    return body as T;
  } catch (error) {
    const parsedError = await backendError(error);
    if (parsedError) throw parsedError;
    throw error;
  }
}

// --- 通用响应错误解析（从 settings-dialog 提取，供各面板共用） ---

export async function getRequestErrorMessage(
  error: unknown,
  fallback: string,
): Promise<string> {
  const requestError = error as {
    data?: unknown;
    response?: Response;
    message?: unknown;
  } | null;
  // Ky 2 consumes the response body and exposes the parsed payload as error.data.
  const data = requestError?.data;
  if (typeof data === "string" && data.trim()) return data.trim();
  const dataMessage = getResponseErrorMessage(data, "");
  if (dataMessage) return dataMessage;

  const response = requestError?.response;
  if (response && !response.bodyUsed) {
    try {
      const text = (await response.clone().text()).trim();
      if (text) {
        try {
          return getResponseErrorMessage(JSON.parse(text), text);
        } catch {
          return text;
        }
      }
    } catch {
      // Cloning can throw synchronously; error reporting must still reach the toast.
    }
  }
  const message = requestError?.message;
  return typeof message === "string" && message.trim()
    ? message.trim()
    : fallback;
}

export function getResponseErrorMessage(response: unknown, fallback: string): string {
  if (response && typeof response === "object") {
    const data = response as {
      detail?: unknown;
      error?: unknown;
      message?: unknown;
    };
    for (const value of [data.detail, data.error, data.message]) {
      if (typeof value === "string" && value.trim()) return value.trim();
    }
    const payload = (data as { data?: unknown }).data;
    if (payload && typeof payload === "object") {
      const result = (payload as { result?: unknown }).result;
      if (result && typeof result === "object") {
        const error = (result as { error?: unknown }).error;
        if (typeof error === "string" && error.trim()) return error.trim();
      }
      const results = (payload as { results?: unknown }).results;
      if (Array.isArray(results)) {
        const failed = results.find(
          (item) =>
            item &&
            typeof item === "object" &&
            typeof (item as { error?: unknown }).error === "string" &&
            Boolean(((item as { error?: string }).error ?? "").trim()),
        ) as { error?: unknown } | undefined;
        if (typeof failed?.error === "string" && failed.error.trim()) {
          return failed.error.trim();
        }
      }
    }
    if (Array.isArray(data.detail)) {
      const first = data.detail.find(
        (item) => item && typeof item === "object",
      ) as { msg?: unknown } | undefined;
      if (typeof first?.msg === "string" && first.msg.trim())
        return first.msg.trim();
    }
  }
  return fallback;
}
