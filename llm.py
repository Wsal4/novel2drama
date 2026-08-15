# -*- coding: utf-8 -*-
"""OpenAI 兼容 LLM 调用（仅标准库，零第三方依赖）"""

import json
import urllib.error
import urllib.request


class LLMError(Exception):
    pass


def chat(base_url, api_key, model, messages, temperature=0.7, timeout=180):
    """调用 OpenAI 兼容 chat/completions 接口，返回回复文本"""
    url = base_url.rstrip("/") + "/chat/completions"
    payload = json.dumps(
        {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:500]
        raise LLMError("HTTP %d: %s" % (e.code, detail)) from e
    except Exception as e:  # noqa: BLE001
        raise LLMError(str(e)) from e

    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError):
        raise LLMError("响应格式异常: " + json.dumps(data, ensure_ascii=False)[:300]) from None
