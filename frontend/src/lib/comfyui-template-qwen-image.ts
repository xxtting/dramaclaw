// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab

/**
 * 本地 Qwen Image 2.1 文生图工作流（API Format）。
 *
 * 对应本机 ComfyUI 里已装好的三个文件：
 *   - unet_gguf/qwen-image-2.1-turbo-Q8_0.gguf
 *   - vae/qwen_image_2.1_vae_bf16.safetensors
 *   - text_encoders/qwen3vl_8b_int8_convrot.safetensors（Qwen Image 2.1 用
 *     Qwen3-VL 系权重做文本编码，CLIPLoader 的 type 要填 qwen_image）
 *
 * turbo 版按 8 步、cfg 1.0 跑（实测本机 1024x1024 约 53 秒出图）。
 * 节点名用的都是 ComfyUI 标准节点，网关按 text / seed / width / height
 * 注入参数时能直接命中。
 */

function comfyNode(classType: string, inputs: Record<string, unknown>) {
  return { inputs, class_type: classType };
}

export const QWEN_IMAGE_21_T2I_WORKFLOW: Record<string, Record<string, unknown>> = {
  "1": comfyNode("UnetLoaderGGUF", {
    unet_name: "qwen-image-2.1-turbo-Q8_0.gguf",
  }),
  "2": comfyNode("CLIPLoader", {
    clip_name: "qwen3vl_8b_int8_convrot.safetensors",
    type: "qwen_image",
  }),
  "3": comfyNode("VAELoader", {
    vae_name: "qwen_image_2.1_vae_bf16.safetensors",
  }),
  "4": comfyNode("EmptySD3LatentImage", {
    width: 1024,
    height: 1024,
    batch_size: 1,
  }),
  "5": comfyNode("CLIPTextEncode", {
    text: "",
    clip: ["2", 0],
  }),
  "6": comfyNode("CLIPTextEncode", {
    text: "",
    clip: ["2", 0],
  }),
  "7": comfyNode("KSampler", {
    model: ["1", 0],
    seed: 0,
    steps: 8,
    cfg: 1.0,
    sampler_name: "euler",
    scheduler: "simple",
    denoise: 1.0,
    positive: ["5", 0],
    negative: ["6", 0],
    latent_image: ["4", 0],
  }),
  "8": comfyNode("VAEDecode", {
    samples: ["7", 0],
    vae: ["3", 0],
  }),
  "9": comfyNode("SaveImage", {
    images: ["8", 0],
    filename_prefix: "DramaClaw/QwenImage21",
  }),
};
