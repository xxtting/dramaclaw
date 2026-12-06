"""把 ComfyUI 前端工作流（nodes/links/widgets_values）转成 API Format。

DramaClaw 的 ComfyUI 渠道只接受 API Format：

    {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": "a.safetensors"}}}

而 ComfyUI 导出的前端工作流是另一套结构（nodes / links / widgets_values）。
这个脚本做一次性的转换，供生成内置模板使用。

转换需要 ComfyUI 的节点输入定义（/object_info），因为 widgets_values 是
**位置相关**的——只有知道每个节点类型有哪些 widget 输入，才能把值对上名字。
"""

from __future__ import annotations

import json
import pathlib
import sys
from typing import Any

import httpx


def fetch_object_info(base_url: str) -> dict[str, Any]:
    with httpx.Client(timeout=30, trust_env=False) as client:
        response = client.get(f"{base_url}/object_info")
        response.raise_for_status()
        return response.json()


def widget_input_names(
    node_type: str, object_info: dict[str, Any], link_inputs: set[str]
) -> list[str]:
    """该节点类型里由 widgets_values 提供的输入名，按顺序。

    INPUT_TYPES 的顺序（required 在前，optional 在后）就是前端的控件顺序；
    其中出现在前端节点 inputs 数组里的那些是连线口，不占 widget 位。
    """
    definition = object_info.get(node_type)
    if not isinstance(definition, dict):
        return []
    spec = definition.get("input", {})
    if not isinstance(spec, dict):
        return []
    names: list[str] = []
    for section in ("required", "optional"):
        entries = spec.get(section, {})
        if not isinstance(entries, dict):
            continue
        for name in entries:
            if name in link_inputs:
                continue
            names.append(name)
    return names


def convert(
    workflow: dict[str, Any], object_info: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """返回 (API Format 工作流, 警告列表)。"""
    nodes = workflow.get("nodes")
    links = workflow.get("links")
    if not isinstance(nodes, list) or not isinstance(links, list):
        raise ValueError("not a ComfyUI frontend workflow")

    by_id: dict[int, dict[str, Any]] = {
        int(node["id"]): node for node in nodes if isinstance(node, dict) and "id" in node
    }

    # target_id -> {target_slot: [origin_id, origin_slot]}
    incoming: dict[int, dict[int, list[Any]]] = {}
    for link in links:
        if not isinstance(link, list) or len(link) < 4:
            continue
        _, origin_id, origin_slot, target_id = link[:4]
        target_slot = link[4] if len(link) > 4 else 0
        incoming.setdefault(int(target_id), {})[int(target_slot)] = [
            int(origin_id),
            int(origin_slot),
        ]

    warnings: list[str] = []
    result: dict[str, Any] = {}

    for node_id, node in by_id.items():
        node_type = str(node.get("type") or "")
        if not node_type:
            continue

        # 前端 inputs 数组里的是连线口名
        link_input_names = {
            str(entry.get("name"))
            for entry in node.get("inputs", [])
            if isinstance(entry, dict) and entry.get("name")
        }
        widget_names = widget_input_names(node_type, object_info, link_input_names)
        widgets = node.get("widgets_values")
        widgets = widgets if isinstance(widgets, list) else []

        inputs: dict[str, Any] = {}
        # widgets 按位置对应 widget 输入名
        for index, value in enumerate(widgets):
            if index >= len(widget_names):
                warnings.append(
                    f"节点 {node_id} ({node_type}) 有多余的 widget 值，已忽略"
                )
                break
            inputs[widget_names[index]] = value
        if len(widgets) < len(widget_names):
            missing = widget_names[len(widgets) :]
            warnings.append(
                f"节点 {node_id} ({node_type}) 缺少 widget 值: {', '.join(missing)}"
            )

        # 连线输入覆盖同名 widget
        for target_slot, source in incoming.get(node_id, {}).items():
            origin_node = by_id.get(source[0])
            if origin_node is None:
                warnings.append(f"节点 {node_id} 的连线指向不存在的节点 {source[0]}")
                continue
            # 目标槽位 -> 连线口名
            link_entries = node.get("inputs", [])
            name = None
            if isinstance(link_entries, list) and target_slot < len(link_entries):
                entry = link_entries[target_slot]
                if isinstance(entry, dict):
                    name = str(entry.get("name") or "")
            if not name:
                # 槽位对不上时按顺序兜底
                names = [
                    str(entry.get("name"))
                    for entry in link_entries
                    if isinstance(entry, dict) and entry.get("name")
                ]
                if target_slot < len(names):
                    name = names[target_slot]
            if name:
                inputs[name] = source

        result[str(node_id)] = {"class_type": node_type, "inputs": inputs}

    return result, warnings


def main() -> int:
    if len(sys.argv) < 4:
        print("usage: convert_comfyui_workflow.py <input.json> <base_url> <output.json>")
        return 2
    source = pathlib.Path(sys.argv[1])
    base_url = sys.argv[2].rstrip("/")
    target = pathlib.Path(sys.argv[3])

    workflow = json.loads(source.read_text(encoding="utf-8"))
    object_info = fetch_object_info(base_url)
    converted, warnings = convert(workflow, object_info)

    target.write_text(
        json.dumps(converted, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"转换完成: {len(converted)} 个节点 -> {target}")
    for warning in warnings:
        print(f"  ! {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
