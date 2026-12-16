"""Add the autoRun i18n block to every locale.

Keeping the six languages in sync by hand is how the others drift. This script
writes the same key tree into every locale file, with per-language text.
"""

from __future__ import annotations

import json
from pathlib import Path

LOCALES_DIR = Path(
    r"E:/dramaclaw-dev/dramaclaw-src/dramaclaw-main/frontend/public/locales"
)

BLOCKS: dict[str, dict] = {
    "zh": {
        "title": "一键续跑",
        "button": "一键续跑",
        "description": "按顺序自动补齐虾塘资产：先提取角色，再为所有角色生成图片，然后构建场景，最后按剧本获取道具。",
        "optionsTitle": "本次要执行",
        "options": {
            "regenerateImages": "已有肖像的角色也重新生成",
            "imageConcurrency": "角色图片并发",
        },
        "status": {
            "idle": "未开始",
            "pending": "排队中",
            "running": "运行中",
            "completed": "已完成",
            "failed": "已失败",
            "cancelled": "已取消",
        },
        "stepStatus": {
            "pending": "待执行",
            "running": "执行中",
            "completed": "已完成",
            "failed": "失败",
            "skipped": "已跳过",
        },
        "steps": {
            "characters": {
                "title": "自动获取角色",
                "hint": "从剧本与知识图谱提取角色",
            },
            "character_images": {
                "title": "生成角色图片",
                "hint": "为所有角色生成肖像",
            },
            "scenes": {
                "title": "自动构建场景",
                "hint": "补齐场景清单",
            },
            "props": {
                "title": "根据剧本获取道具",
                "hint": "逐集提取有情节意义的道具",
            },
        },
        "actions": {
            "start": "开始续跑",
            "rerun": "重新续跑",
            "cancel": "取消",
            "close": "关闭",
            "hide": "隐藏进度",
        },
        "toasts": {
            "started": "续跑任务已启动",
            "cancelling": "将在当前步骤完成后停止",
        },
    },
    "en": {
        "title": "One-click resume",
        "button": "One-click resume",
        "description": "Fill the pond assets in order: extract characters, generate a portrait for every character, build scenes, then pull props from the script.",
        "optionsTitle": "Steps to run",
        "options": {
            "regenerateImages": "Regenerate portraits that already exist",
            "imageConcurrency": "Portrait concurrency",
        },
        "status": {
            "idle": "Not started",
            "pending": "Queued",
            "running": "Running",
            "completed": "Completed",
            "failed": "Failed",
            "cancelled": "Cancelled",
        },
        "stepStatus": {
            "pending": "Waiting",
            "running": "Running",
            "completed": "Done",
            "failed": "Failed",
            "skipped": "Skipped",
        },
        "steps": {
            "characters": {
                "title": "Fetch characters",
                "hint": "Extract characters from script and graph",
            },
            "character_images": {
                "title": "Generate character images",
                "hint": "Create a portrait for every character",
            },
            "scenes": {
                "title": "Build scenes",
                "hint": "Complete the scene catalogue",
            },
            "props": {
                "title": "Fetch props from script",
                "hint": "Extract story-bearing props episode by episode",
            },
        },
        "actions": {
            "start": "Start",
            "rerun": "Run again",
            "cancel": "Cancel",
            "close": "Close",
            "hide": "Hide progress",
        },
        "toasts": {
            "started": "Resume run started",
            "cancelling": "It will stop after the current step finishes",
        },
    },
    "ko": {
        "title": "원클릭 이어하기",
        "button": "원클릭 이어하기",
        "description": "연못 자산을 순서대로 채웁니다: 캐릭터 추출, 전체 캐릭터 이미지 생성, 장면 구축, 마지막으로 대본에서 소품 추출.",
        "optionsTitle": "실행할 단계",
        "options": {
            "regenerateImages": "이미 있는 초상화도 다시 생성",
            "imageConcurrency": "이미지 동시 실행 수",
        },
        "status": {
            "idle": "시작 전",
            "pending": "대기 중",
            "running": "실행 중",
            "completed": "완료",
            "failed": "실패",
            "cancelled": "취소됨",
        },
        "stepStatus": {
            "pending": "대기",
            "running": "실행 중",
            "completed": "완료",
            "failed": "실패",
            "skipped": "건너뜀",
        },
        "steps": {
            "characters": {
                "title": "캐릭터 자동 추출",
                "hint": "대본과 지식 그래프에서 캐릭터 추출",
            },
            "character_images": {
                "title": "캐릭터 이미지 생성",
                "hint": "모든 캐릭터의 초상화 생성",
            },
            "scenes": {
                "title": "장면 자동 구축",
                "hint": "장면 목록 보완",
            },
            "props": {
                "title": "대본에서 소품 추출",
                "hint": "에피소드별 줄거리 소품 추출",
            },
        },
        "actions": {
            "start": "시작",
            "rerun": "다시 실행",
            "cancel": "취소",
            "close": "닫기",
            "hide": "진행 상황 숨기기",
        },
        "toasts": {
            "started": "이어하기 작업을 시작했습니다",
            "cancelling": "현재 단계가 끝난 뒤 중지됩니다",
        },
    },
    "pt": {
        "title": "Continuar com um clique",
        "button": "Continuar com um clique",
        "description": "Preenche os ativos do lago em ordem: extrai personagens, gera a imagem de cada personagem, constrói cenários e por fim busca adereços no roteiro.",
        "optionsTitle": "Etapas a executar",
        "options": {
            "regenerateImages": "Regerar retratos que já existem",
            "imageConcurrency": "Concorrência de imagens",
        },
        "status": {
            "idle": "Não iniciado",
            "pending": "Na fila",
            "running": "Executando",
            "completed": "Concluído",
            "failed": "Falhou",
            "cancelled": "Cancelado",
        },
        "stepStatus": {
            "pending": "Aguardando",
            "running": "Executando",
            "completed": "Concluído",
            "failed": "Falhou",
            "skipped": "Ignorada",
        },
        "steps": {
            "characters": {
                "title": "Obter personagens",
                "hint": "Extrair personagens do roteiro e do grafo",
            },
            "character_images": {
                "title": "Gerar imagens dos personagens",
                "hint": "Criar um retrato para cada personagem",
            },
            "scenes": {
                "title": "Construir cenários",
                "hint": "Completar o catálogo de cenários",
            },
            "props": {
                "title": "Obter adereços do roteiro",
                "hint": "Extrair adereços relevantes por episódio",
            },
        },
        "actions": {
            "start": "Iniciar",
            "rerun": "Executar novamente",
            "cancel": "Cancelar",
            "close": "Fechar",
            "hide": "Ocultar progresso",
        },
        "toasts": {
            "started": "Execução iniciada",
            "cancelling": "Vai parar após a etapa atual",
        },
    },
    "vi": {
        "title": "Chạy tiếp một chạm",
        "button": "Chạy tiếp một chạm",
        "description": "Lấp đầy tài sản theo thứ tự: trích xuất nhân vật, tạo ảnh cho mọi nhân vật, dựng bối cảnh, rồi lấy đạo cục từ kịch bản.",
        "optionsTitle": "Các bước cần chạy",
        "options": {
            "regenerateImages": "Tạo lại ảnh chân dung đã có",
            "imageConcurrency": "Số ảnh chạy đồng thời",
        },
        "status": {
            "idle": "Chưa bắt đầu",
            "pending": "Đang xếp hàng",
            "running": "Đang chạy",
            "completed": "Hoàn tất",
            "failed": "Thất bại",
            "cancelled": "Đã hủy",
        },
        "stepStatus": {
            "pending": "Chờ",
            "running": "Đang chạy",
            "completed": "Xong",
            "failed": "Lỗi",
            "skipped": "Bỏ qua",
        },
        "steps": {
            "characters": {
                "title": "Lấy nhân vật",
                "hint": "Trích xuất nhân vật từ kịch bản và đồ thị",
            },
            "character_images": {
                "title": "Tạo ảnh nhân vật",
                "hint": "Tạo ảnh chân dung cho mọi nhân vật",
            },
            "scenes": {
                "title": "Dựng bối cảnh",
                "hint": "Hoàn thiện danh mục bối cảnh",
            },
            "props": {
                "title": "Lấy đạo cục từ kịch bản",
                "hint": "Trích xuất đạo cục có ý nghĩa cốt truyện theo tập",
            },
        },
        "actions": {
            "start": "Bắt đầu",
            "rerun": "Chạy lại",
            "cancel": "Hủy",
            "close": "Đóng",
            "hide": "Ẩn tiến trình",
        },
        "toasts": {
            "started": "Đã bắt đầu chạy tiếp",
            "cancelling": "Sẽ dừng sau khi bước hiện tại hoàn tất",
        },
    },
    "my": {
        "title": "Satu klik sambung semula",
        "button": "Satu klik sambung semula",
        "description": "Lengkapkan aset tambak mengikut urutan: ekstrak watak, jana gambar untuk setiap watak, bina adegan, kemudian ambil props daripada skrip.",
        "optionsTitle": "Langkah yang akan dijalankan",
        "options": {
            "regenerateImages": "Jana semula potret yang sedia ada",
            "imageConcurrency": "Gambar serentak",
        },
        "status": {
            "idle": "Belum bermula",
            "pending": "Dalam barisan",
            "running": "Berjalan",
            "completed": "Selesai",
            "failed": "Gagal",
            "cancelled": "Dibatalkan",
        },
        "stepStatus": {
            "pending": "Menunggu",
            "running": "Berjalan",
            "completed": "Selesai",
            "failed": "Gagal",
            "skipped": "Dilangkau",
        },
        "steps": {
            "characters": {
                "title": "Dapatkan watak",
                "hint": "Ekstrak watak daripada skrip dan graf",
            },
            "character_images": {
                "title": "Jana gambar watak",
                "hint": "Cipta potret untuk setiap watak",
            },
            "scenes": {
                "title": "Bina adegan",
                "hint": "Lengkapkan senarai adegan",
            },
            "props": {
                "title": "Dapatkan props daripada skrip",
                "hint": "Ekstrak props bermakna episod demi episod",
            },
        },
        "actions": {
            "start": "Mula",
            "rerun": "Jalankan semula",
            "cancel": "Batal",
            "close": "Tutup",
            "hide": "Sembunyikan kemajuan",
        },
        "toasts": {
            "started": "Sambungan semula bermula",
            "cancelling": "Ia akan berhenti selepas langkah semasa selesai",
        },
    },
}


def main() -> None:
    for locale, block in BLOCKS.items():
        path = LOCALES_DIR / locale / "translation.json"
        raw = path.read_bytes()
        # 语言包用 CRLF 换行。整体重写会把整个文件改成 LF，产生几万行噪声 diff，
        # 所以这里只替换 characters 节点里 autoRun 那一段。
        crlf = b"\r\n" in raw
        text = raw.decode("utf-8")
        data = json.loads(text)
        characters = data.get("characters")
        if not isinstance(characters, dict):
            raise SystemExit(f"{locale}: characters 节点缺失")
        characters["autoRun"] = block

        # 找出 characters 对象的起止位置，只替换这一段。
        marker = '"characters": {'
        start = text.find(marker)
        if start < 0:
            raise SystemExit(f"{locale}: 未找到 characters 对象")
        # 逐字符配平花括号，找到 characters 节点的结束位置。
        depth = 0
        in_string = False
        escaped = False
        end = -1
        for index in range(start + len(marker) - 1, len(text)):
            char = text[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
                continue
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    end = index + 1
                    break
        if end < 0:
            raise SystemExit(f"{locale}: characters 对象未闭合")

        # 渲染成与文件现有层级一致的 "autoRun": { ... } 块。
        #
        # 缩进不能想当然：这些语言包里 characters 不在顶层（它挂在某个分组
        # 对象下），成员的缩进层级要按文件实际结构算，否则 diff 里会出现
        # 缩进错位的噪音。
        key_line = text[:start].rsplit("\n", 1)[-1]
        key_indent = len(key_line) - len(key_line.lstrip(" "))
        member_indent = " " * (key_indent + 2)
        # autoRun 的成员比 autoRun 键再缩进两格。json.dumps 自带的相对缩进
        # 是在这个基础上叠加的，所以基准值就是 member_indent。
        body_indent = member_indent

        rendered_block = json.dumps(block, ensure_ascii=False, indent=2)
        block_lines = rendered_block.split("\n")
        # 第一行是 "{"，最后一行是 "}"；取中间内容再各自缩进。
        inner = block_lines[1:-1]
        body = [body_indent + line if line.strip() else line for line in inner]
        rendered = (
            member_indent
            + '"autoRun": {'
            + "\n"
            + "\n".join(body)
            + "\n"
            + member_indent
            + "}"
        )
        if crlf:
            rendered = rendered.replace("\n", "\r\n")

        # 插到 characters 对象的最后一个成员之后（末尾的 } 之前）。
        insert_at = end - 1
        newline = "\r\n" if crlf else "\n"
        # prefix 末尾是最后一个成员的 "}"，suffix 开头是 characters 的收尾 "}"。
        # 收尾 "}" 前面的缩进要原样保留，否则 characters 的闭合括号会掉一级。
        tail_ws = text[:insert_at][len(text[:insert_at].rstrip()) :]
        prefix = text[:insert_at].rstrip()
        suffix = tail_ws + text[insert_at:]
        if prefix.endswith(","):
            raise SystemExit(f"{locale}: characters 末尾已有逗号，需人工确认")
        # suffix 自带换行（那是 characters 收尾括号原来的缩进上下文）。
        # 再补一个换行就会在中间多出一行空白。
        joiner = "" if suffix.startswith(("\n", "\r")) else newline
        rebuilt = (
            prefix
            + ","
            + newline
            + rendered
            + joiner
            + suffix
        )
        # 写回前先验一次 JSON，别把坏文件留在磁盘上。
        json.loads(rebuilt)
        path.write_bytes(rebuilt.encode("utf-8"))
        print(f"{locale}: autoRun 已写入")


if __name__ == "__main__":
    main()
