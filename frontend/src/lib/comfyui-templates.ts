// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab

/**
 * 内置的 ComfyUI 工作流模板。
 *
 * 目前是 MiniMax H3 的三套工作流（文生视频 / 首帧生视频 / 多参考生视频），
 * 结构与 Comfy Desktop 里跑 H3 的典型组合一致：UNETLoader + CLIPLoader +
 * VAELoader + KSampler。
 *
 * 模板里的模型名是按发布时的默认权重写死的，本机 ComfyUI 装的文件可能不同
 * —— 加载模板后用「引用 ComfyUI 模型」拉一次清单，点对应模型即可替换掉
 * 节点里的文件名。
 */
import { MINIMAX_H3_SLA_4STEP_WORKFLOW } from "./comfyui-template-sla";
import { QWEN_IMAGE_21_T2I_WORKFLOW } from "./comfyui-template-qwen-image";


function comfyNode(classType: string, inputs: Record<string, unknown>) {
  return { inputs, class_type: classType };
}

function minimaxH3Fl2vaWorkflow(firstFrame: boolean) {
  const generationInputs: Record<string, unknown> = {
    prompt: "",
    width: ["115", 0],
    height: ["115", 1],
    length: ["105:107", 1],
    clip: ["105:13", 0],
    vae: ["105:11", 0],
  };
  if (firstFrame) generationInputs.first_frame = ["114", 0];
  return {
    "92": comfyNode("SaveVideo", {
      filename_prefix: "video/MiniMax_H3",
      format: "auto",
      codec: "auto",
      video: ["105:91", 0],
    }),
    ...(firstFrame
      ? {
          "114": comfyNode("LoadImage", {
            image: "transparent_rgb_gaming_mouse.png",
          }),
          "119": comfyNode("ImageScaleToTotalPixels", {
            upscale_method: "nearest-exact",
            megapixels: 1,
            resolution_steps: 32,
          }),
          "120": comfyNode("GetImageSize", { image: ["119", 0] }),
        }
      : {}),
    "115": comfyNode("ResolutionSelector", {
      aspect_ratio: firstFrame ? "1:1 (Square)" : "16:9 (Widescreen)",
      megapixels: 0.4,
      multiple: 32,
    }),
    "105:11": comfyNode("VAELoader", {
      vae_name: "minimax_h3_video_vae_fp16.safetensors",
    }),
    "105:24": comfyNode("VAELoader", {
      vae_name: "minimax_h3_audio_vae_fp32.safetensors",
    }),
    "105:23": comfyNode("VAEDecodeAudio", {
      samples: ["105:14", 0],
      vae: ["105:24", 0],
    }),
    "105:10": comfyNode("VAEDecode", {
      samples: ["105:14", 0],
      vae: ["105:11", 0],
    }),
    "105:17": comfyNode("KSamplerSelect", { sampler_name: "res_multistep" }),
    "105:9": comfyNode("BasicScheduler", {
      scheduler: "simple",
      steps: 20,
      denoise: 1,
      model: ["105:6", 0],
    }),
    "105:14": comfyNode("SamplerCustomAdvanced", {
      noise: ["105:15", 0],
      guider: ["105:16", 0],
      sampler: ["105:17", 0],
      sigmas: ["105:9", 0],
      latent_image: ["105:104", 1],
    }),
    "105:16": comfyNode("BasicGuider", {
      model: ["105:6", 0],
      conditioning: ["105:104", 0],
    }),
    "105:6": comfyNode("UNETLoader", {
      unet_name: "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
      weight_dtype: "default",
    }),
    "105:13": comfyNode("CLIPLoader", {
      clip_name: "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
      type: "minimax",
      device: "default",
    }),
    "105:15": comfyNode("RandomNoise", {
      noise_seed: firstFrame ? 168866841893410 : 556589502035082,
    }),
    "105:91": comfyNode("CreateVideo", {
      fps: 24,
      bit_depth: 8,
      images: ["105:10", 0],
      audio: ["105:23", 0],
    }),
    "105:104": comfyNode("MiniMaxH3ImageToVideo", generationInputs),
    "105:107": comfyNode("ComfyMathExpression", {
      expression:
        "max(5, round(a * 24)) + (5 - (max(5, round(a * 24)) % 17)) % 17",
      "values.a": ["105:111", 0],
    }),
    "105:111": comfyNode("PrimitiveFloat", { value: 5 }),
  };
}

function minimaxH3ReferenceWorkflow() {
  return {
    "92": comfyNode("SaveVideo", {
      filename_prefix: "video/MiniMax_H3",
      format: "auto",
      codec: "auto",
      video: ["130", 0],
    }),
    "115": comfyNode("ResolutionSelector", {
      aspect_ratio: "16:9 (Widescreen)",
      megapixels: 0.4,
      multiple: 32,
    }),
    "119": comfyNode("VAELoader", {
      vae_name: "minimax_h3_video_vae_fp16.safetensors",
    }),
    "120": comfyNode("VAELoader", {
      vae_name: "minimax_h3_audio_vae_fp32.safetensors",
    }),
    "121": comfyNode("VAEDecodeAudio", {
      samples: ["125", 0],
      vae: ["120", 0],
    }),
    "122": comfyNode("VAEDecode", { samples: ["125", 0], vae: ["119", 0] }),
    "123": comfyNode("KSamplerSelect", { sampler_name: "res_multistep" }),
    "124": comfyNode("BasicScheduler", {
      scheduler: "simple",
      steps: 20,
      denoise: 1,
      model: ["127", 0],
    }),
    "125": comfyNode("SamplerCustomAdvanced", {
      noise: ["129", 0],
      guider: ["126", 0],
      sampler: ["123", 0],
      sigmas: ["124", 0],
      latent_image: ["136", 1],
    }),
    "126": comfyNode("BasicGuider", {
      model: ["127", 0],
      conditioning: ["136", 0],
    }),
    "127": comfyNode("UNETLoader", {
      unet_name: "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
      weight_dtype: "default",
    }),
    "128": comfyNode("CLIPLoader", {
      clip_name: "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
      type: "minimax",
      device: "default",
    }),
    "129": comfyNode("RandomNoise", { noise_seed: 157368968253448 }),
    "130": comfyNode("CreateVideo", {
      fps: 24,
      bit_depth: 8,
      images: ["122", 0],
      audio: ["121", 0],
    }),
    "131": comfyNode("ComfyMathExpression", {
      expression:
        "max(5, round(a * 24)) + (5 - (max(5, round(a * 24)) % 17)) % 17",
      "values.a": ["132", 0],
    }),
    "132": comfyNode("PrimitiveFloat", { value: 5 }),
    "136": comfyNode("MiniMaxH3ReferenceToVideo", {
      prompt: ["138", 0],
      width: ["115", 0],
      height: ["115", 1],
      length: ["131", 1],
      ref_image_size: "match",
      clip: ["128", 0],
      vae: ["119", 0],
      audio_vae: ["120", 0],
      "ref_images.ref_image_0": ["137", 0],
      "ref_images.ref_image_1": ["139", 0],
    }),
    "137": comfyNode("LoadImage", { image: "red_superboy_on_city_roof.png" }),
    "138": comfyNode("PrimitiveStringMultiline", { value: "" }),
    "139": comfyNode("LoadImage", { image: "mecha_dragon_lightning.png" }),
  };
}

export const HYBRID_COMFYUI_WORKFLOWS: {
  model: string;
  workflows: Record<string, Record<string, unknown>>;
} = {
  model: "MiniMax-H3-local",
  workflows: {
    minimax_h3_t2v: minimaxH3Fl2vaWorkflow(false),
    minimax_h3_i2v: minimaxH3Fl2vaWorkflow(true),
    minimax_h3_r2v: minimaxH3ReferenceWorkflow(),
  },
};

/** 一个可选的 ComfyUI 工作流模板。 */
export interface ComfyUiWorkflowTemplate {
  id: string;
  /** 界面显示名。 */
  label: string;
  /** 一句话说明这个模板的特点。 */
  hint: string;
  /** DramaClaw 侧的模型名（渠道的路由名）。 */
  model: string;
  /** 产出的媒体类型：image / video / audio；用于媒体模型的自动匹配。 */
  mediaType?: string;
  /** 工作流 id → API Format 工作流。 */
  workflows: Record<string, Record<string, unknown>>;
}

/**
 * 可选的工作流模板。
 *
 * 用户在「载入模板」时选一个；每个模板写进 ComfyUI 渠道的工作流路由。
 */
export const COMFYUI_WORKFLOW_TEMPLATES: ComfyUiWorkflowTemplate[] = [
  {
    id: "qwen-image-21-local",
    label: "Qwen Image 2.1 本地出图",
    hint: "本机 ComfyUI 的 Qwen Image 2.1 turbo（GGUF），文生图，1024×1024 约 53 秒。",
    model: "qwen-image-2.1-local",
    mediaType: "image",
    workflows: { qwen_image_21_t2i: QWEN_IMAGE_21_T2I_WORKFLOW },
  },
  {
    id: "minimax-h3-standard",
    label: "MiniMax H3 标准",
    hint: "文生视频 / 首帧生视频 / 多参考生视频三套完整工作流。",
    model: "MiniMax-H3-local",
    mediaType: "video",
    workflows: HYBRID_COMFYUI_WORKFLOWS.workflows,
  },
  {
    id: "minimax-h3-sla-4step",
    label: "MiniMax H3 4-step SLA",
    hint: "4 步调度 + 稀疏注意力，显存和耗时更低，适合快速出片。",
    model: "MiniMax-H3-local",
    mediaType: "video",
    workflows: { minimax_h3_4step_sla: MINIMAX_H3_SLA_4STEP_WORKFLOW },
  },
];
