// SPDX-License-Identifier: Elastic-2.0
// Copyright (c) 2026 ClaymoreLab

/**
 * MiniMax H3 —— 4-step SLA 工作流。
 *
 * 来自 ComfyUI 前端工作流 `01_reference_4step_sla.json`，由
 * `scripts/convert_comfyui_workflow.py` 转成 API Format。转换必须借助
 * ComfyUI 的 `/object_info`：widgets_values 只记录位置，把值对上输入名
 * 需要每个节点类型的输入定义。
 *
 * 与标准三套模板的区别：调度只有 4 步，并接了 H3SLAAttention 的稀疏
 * 注意力（sparsity_ratio 0.9、block_size 64），显存与耗时都低不少，
 * 适合先快速出片，再按需要换回高质量工作流。
 *
 * 用到的模型：
 *   unet_name  minimax_h3_fused_refdelta_r1024_turbo8_mystic07_int8_convrot
 *   clip_name  qwen3vl_32b_minimax_h3_nvfp4_awq
 *   vae_name   minimax_h3_video_vae_int8_convrot / minimax_h3_audio_vae_fp32
 */

export const MINIMAX_H3_SLA_4STEP_WORKFLOW: Record<
  string,
  Record<string, unknown>
> = {
  "1": {
    class_type: "PrimitiveStringMultiline",
    inputs: {
      value: "PASTE YOUR PROMPT HERE. Use the MiniMax-H3 prompt contract (integrated_multimodal_description / overall_soundscape / non_diegetic_music). The previews in this repo were made with a ten-shot subway prompt posted by a community member; it is not redistributed here.",
    },
  },
  "92": {
    class_type: "SaveVideo",
    inputs: {
      filename_prefix: "video/01_reference_4step_sla",
      format: "auto",
      codec: "auto",
      video: ["130", 0],
    },
  },
  "115": {
    class_type: "ResolutionSelector",
    inputs: {
      aspect_ratio: "16:9 (Widescreen)",
      megapixels: 0.7,
      multiple: 32,
    },
  },
  "116": {
    class_type: "ComfyMathExpression",
    inputs: {
      expression: "a",
    },
  },
  "119": {
    class_type: "VAELoader",
    inputs: {
      vae_name: "minimax_h3_video_vae_int8_convrot.safetensors",
    },
  },
  "120": {
    class_type: "VAELoader",
    inputs: {
      vae_name: "minimax_h3_audio_vae_fp32.safetensors",
    },
  },
  "121": {
    class_type: "VAEDecodeAudio",
    inputs: {
      samples: ["125", 0],
      vae: ["120", 0],
    },
  },
  "122": {
    class_type: "VAEDecode",
    inputs: {
      samples: ["125", 0],
      vae: ["119", 0],
    },
  },
  "124": {
    class_type: "BasicScheduler",
    inputs: {
      scheduler: "simple",
      steps: 4,
      denoise: 1.0,
      model: ["142", 0],
    },
  },
  "125": {
    class_type: "SamplerCustomAdvanced",
    inputs: {
      noise: ["129", 0],
      guider: ["126", 0],
      sampler: ["135", 0],
      sigmas: ["124", 0],
      latent_image: ["131", 1],
    },
  },
  "126": {
    class_type: "BasicGuider",
    inputs: {
      model: ["142", 0],
      conditioning: ["131", 0],
    },
  },
  "127": {
    class_type: "UNETLoader",
    inputs: {
      unet_name: "minimax_h3_fused_refdelta_r1024_turbo8_mystic07_int8_convrot.safetensors",
      weight_dtype: "default",
    },
  },
  "128": {
    class_type: "CLIPLoader",
    inputs: {
      clip_name: "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
      type: "minimax",
      device: "default",
    },
  },
  "129": {
    class_type: "RandomNoise",
    inputs: {
      noise_seed: 42,
    },
  },
  "130": {
    class_type: "CreateVideo",
    inputs: {
      fps: 24,
      bit_depth: 8,
      color_space: "sRGB",
      images: ["122", 0],
      audio: ["121", 0],
    },
  },
  "131": {
    class_type: "MiniMaxH3ImageToVideo",
    inputs: {
      clip: ["128", 0],
      vae: ["119", 0],
      prompt: ["1", 0],
      width: ["115", 0],
      height: ["115", 1],
      length: ["132", 1],
    },
  },
  "132": {
    class_type: "ComfyMathExpression",
    inputs: {
      expression: "max(5, round(a * 24)) + (5 - (max(5, round(a * 24)) % 17)) % 17",
      "values.a": ["133", 0],
    },
  },
  "133": {
    class_type: "PrimitiveFloat",
    inputs: {
      value: 10.0,
    },
  },
  "135": {
    class_type: "KSamplerSelect",
    inputs: {
      sampler_name: "res_multistep",
    },
  },
  "142": {
    class_type: "MiniMaxH3SigmaShift",
    inputs: {
      shift_video: 12.0,
      shift_audio: 3.0,
      model: ["900", 0],
    },
  },
  "900": {
    class_type: "H3SLAAttention",
    inputs: {
      sparsity_ratio: 0.9,
      block_size: "64",
      min_seq_len: 8192,
      dense_last_steps: 0,
      protect_audio: true,
      enabled: true,
      model: ["127", 0],
    },
  },
};
