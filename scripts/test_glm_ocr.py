#!/usr/bin/env python3
"""
GLM-OCR 可靠性测试脚本
用途：测试本地 Ollama GLM-OCR 模型对截图的文字识别能力
"""
import base64
import json
import time
import urllib.request
import urllib.error
import sys
import os

# ─── 配置 ──────────────────────────────────────────
OLLAMA_BASE_URL = "http://localhost:11434"
MODEL = "glm-ocr"
TEST_IMAGE = r"C:\Users\lcl\Pictures\Screenshots\屏幕截图 2026-01-02 213423.png"


def check_ollama_running():
    """检查 Ollama 服务是否运行"""
    try:
        with urllib.request.urlopen(f"{OLLAMA_BASE_URL}/", timeout=5) as r:
            print(f"[OK] Ollama 服务正常运行 (HTTP {r.status})")
            return True
    except Exception as e:
        print(f"[FAIL] Ollama 服务未运行: {e}")
        return False


def check_model_available():
    """检查 glm-ocr 模型是否已加载"""
    try:
        with urllib.request.urlopen(f"{OLLAMA_BASE_URL}/api/tags", timeout=10) as r:
            data = json.loads(r.read())
            models = [m["name"] for m in data.get("models", [])]
            if any(MODEL in m for m in models):
                print(f"[OK] 模型 {MODEL} 已就绪")
                print(f"     当前可用模型: {', '.join(models)}")
                return True
            else:
                print(f"[FAIL] 模型 {MODEL} 未找到，当前模型: {models}")
                return False
    except Exception as e:
        print(f"[FAIL] 无法获取模型列表: {e}")
        return False


def run_ocr(image_path: str, prompt: str = "OCR the image.") -> dict:
    """
    使用 GLM-OCR 对图片进行 OCR
    使用 /api/chat 接口（Ollama 原生格式，比 /v1/ 更稳定）
    """
    with open(image_path, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode()

    file_size_kb = os.path.getsize(image_path) // 1024
    print(f"[INFO] 图片: {os.path.basename(image_path)} ({file_size_kb} KB)")

    payload = {
        "model": MODEL,
        "messages": [{
            "role": "user",
            "content": prompt,
            "images": [img_b64]
        }],
        "stream": False
    }

    req = urllib.request.Request(
        f"{OLLAMA_BASE_URL}/api/chat",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    t0 = time.time()
    print(f"[INFO] 正在调用 GLM-OCR，请稍候...")
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            result = json.loads(resp.read())
            elapsed = time.time() - t0

            content = result["message"]["content"]
            total_dur = result.get("total_duration", 0) / 1e9
            eval_dur = result.get("eval_duration", 0) / 1e9
            eval_count = result.get("eval_count", 0)

            return {
                "success": True,
                "content": content,
                "elapsed_s": elapsed,
                "total_duration_s": total_dur,
                "eval_duration_s": eval_dur,
                "eval_count": eval_count,
                "tokens_per_sec": eval_count / eval_dur if eval_dur > 0 else 0
            }
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        return {"success": False, "error": f"HTTP {e.code}: {body[:300]}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def main():
    print("=" * 60)
    print("  GLM-OCR 可靠性验证测试")
    print("=" * 60)

    # 第1步：检查服务
    print("\n[Step 1] 检查 Ollama 服务状态")
    if not check_ollama_running():
        print("请先启动 Ollama: ollama serve")
        sys.exit(1)

    # 第2步：检查模型
    print("\n[Step 2] 检查 GLM-OCR 模型")
    if not check_model_available():
        print("请先拉取模型: ollama pull glm-ocr")
        sys.exit(1)

    # 第3步：标准 OCR 测试
    print("\n[Step 3] 执行 OCR 识别（标准提示）")
    result1 = run_ocr(TEST_IMAGE, prompt="OCR the image.")

    if result1["success"]:
        print(f"\n{'─'*50}")
        print("OCR 识别结果（标准提示）：")
        print(f"{'─'*50}")
        print(result1["content"])
        print(f"\n[性能] 总耗时: {result1['elapsed_s']:.1f}s | "
              f"推理: {result1['eval_duration_s']:.1f}s | "
              f"速度: {result1['tokens_per_sec']:.1f} tokens/s")
    else:
        print(f"[FAIL] OCR 失败: {result1['error']}")

    # 第4步：详细描述测试
    print("\n[Step 4] 执行图片内容详细描述")
    result2 = run_ocr(
        TEST_IMAGE,
        prompt="请仔细识别并提取这张图片中所有的文字信息，包括标题、正文、数字、标签等。然后简要描述图片的整体结构和内容。"
    )

    if result2["success"]:
        print(f"\n{'─'*50}")
        print("OCR 识别结果（详细提示）：")
        print(f"{'─'*50}")
        print(result2["content"])
        print(f"\n[性能] 总耗时: {result2['elapsed_s']:.1f}s | "
              f"推理: {result2['eval_duration_s']:.1f}s | "
              f"速度: {result2['tokens_per_sec']:.1f} tokens/s")
    else:
        print(f"[FAIL] OCR 失败: {result2['error']}")

    # 总结
    print("\n" + "=" * 60)
    success_count = sum(1 for r in [result1, result2] if r["success"])
    print(f"  测试完成: {success_count}/2 通过")
    if success_count == 2:
        print("  [PASS] GLM-OCR 工作正常，可以集成到 nanozyme-agent")
    elif success_count > 0:
        print("  [WARN] 部分测试通过，建议升级 Ollama 至 v0.18.2 以获得最佳效果")
    else:
        print("  [FAIL] GLM-OCR 测试失败，需要检查配置")
    print("=" * 60)


if __name__ == "__main__":
    main()
