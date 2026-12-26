"""
LLM客户端封装
统一使用OpenAI格式调用
"""

import json
import re
from contextlib import contextmanager
from typing import Optional, Dict, Any, List
from openai import APIConnectionError, APIError, APITimeoutError, OpenAI

from ..config import Config
from ..chapter_usage import measure


@contextmanager
def _provider_errors():
    """Provider bodies may contain credentials. Keep only the category and HTTP status."""
    try:
        yield
    except (APITimeoutError, TimeoutError):
        raise TimeoutError('Model request timed out') from None
    except (APIConnectionError, ConnectionError):
        raise ConnectionError('Model API connection error') from None
    except APIError as exc:
        code = getattr(exc, 'status_code', None)
        if code in (408, 504, 524):
            raise TimeoutError(f'Model request timed out (HTTP {code})') from None
        suffix = f' (HTTP {code})' if type(code) is int else ''
        raise RuntimeError('Model request failed' + suffix) from None
    except Exception:
        raise RuntimeError('Model response unavailable') from None


class LLMClient:
    """LLM客户端"""
    
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        *, max_retries: Optional[int] = None,
    ):
        self.api_key = api_key or Config.LLM_API_KEY
        self.base_url = base_url or Config.LLM_BASE_URL
        self.model = model or Config.LLM_MODEL_NAME
        
        if not self.api_key:
            raise ValueError("LLM_API_KEY 未配置")
        
        self.client = OpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=Config.LLM_TIMEOUT_SECONDS,
            **({} if max_retries is None else {"max_retries": max_retries}),
        )
    
    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict] = None,
        stream: Optional[bool] = None,
    ) -> str:
        """
        发送聊天请求
        
        Args:
            messages: 消息列表
            temperature: 温度参数
            max_tokens: 最大输出token数；None 时使用 Config.LLM_MAX_TOKENS
            response_format: 响应格式（如JSON模式）
            stream: 是否使用流式响应；None 时按 Config.LLM_STREAM_OUTPUT
            
        Returns:
            模型响应文本
        """
        effective_max_tokens = max_tokens if max_tokens is not None else Config.LLM_MAX_TOKENS
        use_stream = Config.LLM_STREAM_OUTPUT if stream is None else bool(stream)
        kwargs = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": effective_max_tokens,
        }
        
        if response_format:
            kwargs["response_format"] = response_format
        
        truncated = False
        with measure(kwargs, use_stream) as observe, _provider_errors():
            if Config.LLM_DISABLE_THINKING and str(kwargs['model']).lower().startswith('deepseek-'):
                kwargs['extra_body'] = {'thinking': {'type': 'disabled'}}
            if use_stream:
                response_stream = self.client.chat.completions.create(**kwargs, stream=True)
                chunks: List[str] = []
                for chunk in response_stream:
                    observe(chunk)
                    choices = getattr(chunk, "choices", None) or []
                    if not choices:
                        continue
                    if getattr(choices[0], 'finish_reason', None) == 'length':
                        truncated = True  # Read the final usage-only chunk before failing.
                    delta = getattr(choices[0], "delta", None)
                    piece = getattr(delta, "content", None) if delta is not None else None
                    if isinstance(piece, list):
                        piece = "".join(
                            str(getattr(item, "text", item.get("text", "")) if isinstance(item, dict) else item)
                            for item in piece
                        )
                    if piece:
                        chunks.append(str(piece))
                content = "".join(chunks)
            else:
                response = self.client.chat.completions.create(**kwargs)
                observe(response)
                truncated = getattr(response.choices[0], 'finish_reason', None) == 'length'
                content = response.choices[0].message.content
        if truncated and response_format:
            raise ValueError('模型输出达到上限。请提高输出上限或缩短生成内容。')
        # 部分模型（如MiniMax M2.5）会在content中包含<think>思考内容，需要移除
        content = re.sub(r'<think>[\s\S]*?</think>', '', content or '').strip()
        return content
    
    def chat_json(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.3,
        max_tokens: Optional[int] = None,
        stream: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """
        发送聊天请求并返回JSON
        
        Args:
            messages: 消息列表
            temperature: 温度参数
            max_tokens: 最大输出token数；None 时使用 Config.LLM_MAX_TOKENS
            stream: 是否使用流式响应；长文本 JSON 可用来绕过上游代理读超时
            
        Returns:
            解析后的JSON对象
        """
        response = self.chat(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
            stream=stream,
        )
        # 清理markdown代码块标记
        cleaned_response = response.strip()
        cleaned_response = re.sub(r'^```(?:json)?\s*\n?', '', cleaned_response, flags=re.IGNORECASE)
        cleaned_response = re.sub(r'\n?```\s*$', '', cleaned_response)
        cleaned_response = cleaned_response.strip()

        try:
            return json.loads(cleaned_response)
        except json.JSONDecodeError:
            raise ValueError('LLM 返回的 JSON 格式无效') from None
