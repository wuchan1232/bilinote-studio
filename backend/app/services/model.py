

from app.db.model_dao import (
    insert_model,
    insert_models_batch,
    get_all_models,
    get_model_by_provider_and_name,
    delete_model,
    delete_models_batch,
    update_model,
    update_model_display_name,
)
from app.db.provider_dao import get_enabled_providers
from app.enums.exception import ProviderErrorEnum
from app.exceptions.provider import ProviderError
from app.gpt.gpt_factory import GPTFactory
from app.gpt.provider.OpenAI_compatible_provider import OpenAICompatibleProvider
from app.models.model_config import ModelConfig
from app.services.provider import ProviderService
from app.utils.logger import get_logger

logger=get_logger(__name__)
LIST_TIMEOUT_SECONDS = 30.0


def _list_models(gpt):
    """只请求一次 /models 并限时，结束后释放客户端。"""
    from app.services.ai_client import close_client
    client = getattr(gpt, 'client', None)
    try:
        # Responses / Anthropic / Gemini 适配器把真正的客户端放在 .client。
        inner = getattr(client, 'client', client)
        if callable(getattr(inner, 'with_options', None)):
            bounded = inner.with_options(max_retries=0, timeout=LIST_TIMEOUT_SECONDS)
            if inner is client:
                gpt.client = bounded
            else:
                client.models = bounded.models
        elif inner is not None:
            inner.timeout = LIST_TIMEOUT_SECONDS
        return gpt.list_models()
    finally:
        close_client(client)


def _list_error(exc, provider):
    from app.utils.ai_errors import error_details
    # 客户端会去掉 Key 首尾空白，上游回显的是去掉之后的值。
    key = str(provider.get("api_key") or "").strip()
    details = error_details(exc, provider.get("protocol") or "openai-chat", key)
    return details["detail"] or "获取模型列表失败"


class ModelService:

    @staticmethod
    def _build_model_config(provider: dict) -> ModelConfig:
        return ModelConfig(
            api_key=provider["api_key"],
            base_url=provider["base_url"],
            provider=provider["name"],
            model_name='',
            name=provider["name"],
            protocol=provider.get("protocol") or "openai-chat",
        )

    @staticmethod
    def get_model_list(provider_id: int, verbose: bool = False):
        provider = ProviderService.get_provider_by_id(provider_id)
        if not provider:
            return []

        try:
            config = ModelService._build_model_config(provider)
            gpt = GPTFactory().from_config(config)
            models = _list_models(gpt)
            if verbose:
                print(f"[{provider['name']}] 模型列表: {models}")
            return models
        except Exception as e:
            print(f"[{provider['name']}] 获取模型失败: {_list_error(e, provider)}")
            return []

    @staticmethod
    def get_all_models(verbose: bool = False):
        try:
            raw_models = get_all_models()
            if verbose:
                print(f"所有模型列表: {raw_models}")
            return ModelService._format_models(raw_models)
        except Exception as e:
            print(f"获取所有模型失败: {e}")
            return []
    @staticmethod
    def get_all_models_safe(verbose: bool = False):
        try:
            raw_models = get_all_models()
            if verbose:
                print(f"所有模型列表: {raw_models}")
            return ModelService._format_models(raw_models)
        except Exception as e:
            print(f"获取所有模型失败: {e}")
            return []
    @staticmethod
    def _format_models(raw_models: list) -> list:
        """
        格式化模型列表
        """
        formatted = []
        for model in raw_models:
            formatted.append({
                "id": model.get("id"),
                "provider_id": model.get("provider_id"),
                "model_name": model.get("model_name"),
                "display_name": model.get("display_name"),
                "created_at": model.get("created_at", None),  # 如果有created_at字段
            })
        return formatted
    @staticmethod
    def get_enabled_models_by_provider( provider_id: str|int,):
        from app.db.model_dao import get_models_by_provider

        all_models = get_models_by_provider(provider_id)
        enabled_models = all_models
        return enabled_models
    @staticmethod
    def get_all_models_by_id(provider_id: str, verbose: bool = False):
        """拉取某供应商的可选模型列表，用于设置页下拉。

        历史坑（issue #417）：旧实现对 get_model_list 的返回值直接取 `.data`，但
        get_model_list 在 /models 调用失败时会吞掉异常返回 `[]`，于是 `[].data`
        触发 AttributeError，又被这里的 except 吞成 `[]` —— 最终接口返回
        `{"code":0,"msg":"success","data":[]}`，把「DeepSeek /models 取不到」伪装成
        成功的空列表，用户完全看不到原因。

        现在：
          1. 直接捕获 /models 的真实异常（不再二次吞）；
          2. normalize_models 兼容 SyncPage / list / dict，绝不再 `.data` 崩；
          3. 动态拿不到（失败或空）时退回内置已知清单，保证下拉非空；
          4. 仍然为空且确有报错时，把报错带回去（前端可提示，不再假装成功）。
        """
        from app.services.model_fallback import (
            builtin_fallback_models,
            normalize_models,
            as_model_dicts,
        )

        provider = ProviderService.get_provider_by_id(provider_id)
        if not provider:
            logger.warning(f"[{provider_id}] 供应商不存在")
            return {"models": []}

        models: list = []
        error: str | None = None
        try:
            config = ModelService._build_model_config(provider)
            gpt = GPTFactory().from_config(config)
            models = normalize_models(_list_models(gpt))
            if verbose:
                print(f"[{provider['name']}] 动态模型列表: {models}")
        except Exception as e:
            error = _list_error(e, provider)
            logger.warning(f"[{provider['name']}] 动态获取模型失败，尝试回退内置清单: {error}")

        if not models:
            fallback = builtin_fallback_models(provider)
            if fallback:
                logger.info(f"[{provider['name']}] /models 为空，回退内置清单: {fallback}")
                models = as_model_dicts(fallback, owned_by=provider.get("name", ""))

        result = {"models": models}
        if not models and error:
            # 既没动态结果也没兜底清单：把真实报错带回去，别再伪装成功
            result["error"] = error
        else:
            logger.info(f"[{provider['name']}] 获取模型成功，共 {len(models)} 个")
        return result
    @staticmethod
    def connect_test(id: str, model: str | None = None, protocol: str | None = None) -> bool:
        """多协议统一连通性测试：支持 openai-chat / openai-responses / anthropic / gemini。"""
        provider = ProviderService.get_provider_by_id(id)
        if not provider:
            raise ProviderError(
                code=ProviderErrorEnum.NOT_FOUND.code,
                message=ProviderErrorEnum.NOT_FOUND.message,
            )
        if not provider.get('api_key'):
            raise ProviderError(
                code=ProviderErrorEnum.NOT_FOUND.code,
                message=ProviderErrorEnum.NOT_FOUND.message,
            )

        if not model:
            saved_models = ModelService.get_enabled_models_by_provider(provider["id"])
            if not saved_models:
                raise ProviderError(
                    code=ProviderErrorEnum.WRONG_PARAMETER.code,
                    message="请先为该供应商添加至少一个模型再测试连通性",
                )
            chat_models = [entry["model_name"] for entry in saved_models
                           if not entry["model_name"].lower().startswith("whisper-")]
            if not chat_models:
                raise ProviderError(
                    code=ProviderErrorEnum.WRONG_PARAMETER.code,
                    message="该供应商只保存了语音转写模型，请添加聊天模型后再测试聊天连接",
                )
            model = chat_models[0]

        if model.lower().startswith("whisper-"):
            raise ProviderError(
                code=ProviderErrorEnum.WRONG_PARAMETER.code,
                message="Whisper 是语音转写模型，不能用于聊天连接测试；请在转写配置中验证",
            )

        effective_protocol = (protocol or provider.get("protocol") or "openai-chat").strip() or "openai-chat"
        if effective_protocol == "openai-chat":
            try:
                ok = OpenAICompatibleProvider.test_connection(
                    api_key=provider.get('api_key'), base_url=provider.get('base_url'), model=model)
            except ValueError as exc:
                failure = ProviderError(code=ProviderErrorEnum.WRONG_PARAMETER.code, message=str(exc))
                failure.error_details = getattr(exc, 'details', None)
                raise failure from None
            if ok:
                return True
            raise ProviderError(
                code=ProviderErrorEnum.WRONG_PARAMETER.code,
                message=ProviderErrorEnum.WRONG_PARAMETER.message,
            )

        from app.services.ai_client import close_client, get_client
        from app.utils.ai_errors import error_details
        wrapper = None
        try:
            wrapper = get_client(provider["id"], model, protocol=effective_protocol)
            response = wrapper.client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": "Reply with OK"}],
                max_tokens=16,
            )
            choices = getattr(response, "choices", None) or []
            if choices:
                return True
            raise ValueError("上游未返回有效响应内容")
        except Exception as exc:
            details = error_details(exc, protocol=effective_protocol, api_key=provider.get("api_key"))
            failure = ProviderError(code=ProviderErrorEnum.WRONG_PARAMETER.code, message=details.get("detail") or str(exc))
            failure.error_details = details
            raise failure from None
        finally:
            if wrapper is not None:
                close_client(wrapper.client)

    @staticmethod
    def update_model_full(model_id: int, *, model_name: str | None = None, display_name: str | None = None, update_display_name: bool = False):
        return update_model(model_id, model_name=model_name, display_name=display_name, update_display_name=update_display_name)

    @staticmethod
    def add_models_batch(provider_id: str, items: list[dict]):
        provider = ProviderService.get_provider_by_id(provider_id)
        if not provider:
            raise ValueError(f"供应商不存在: {provider_id}")
        return insert_models_batch(provider_id, items)

    @staticmethod
    def delete_models_batch(model_ids: list[int]) -> int:
        return delete_models_batch(model_ids)



    @staticmethod
    def delete_model_by_id( model_id: int) -> bool:
        try:
            delete_model(model_id)
            return True
        except Exception as e:
            print(f"[{model_id}] <UNK>: {e}")
            return False
    @staticmethod
    def add_new_model(provider_id: int, model_name: str, display_name: str | None = None) -> bool:
        try:
            # 先查供应商是否存在
            provider = ProviderService.get_provider_by_id(provider_id)
            if not provider:
                print(f"供应商ID {provider_id} 不存在，无法添加模型")
                return False

            # 查询是否已存在同名模型
            existing = get_model_by_provider_and_name(provider_id, model_name)
            if existing:
                print(f"模型 {model_name} 已存在于供应商ID {provider_id} 下，跳过插入")
                return False

            # 插入模型
            insert_model(provider_id=provider_id, model_name=model_name,
                         display_name=display_name.strip() or None if display_name else None)
            print(f"模型 {model_name} 已成功添加到供应商ID {provider_id}")
            return True
        except Exception as e:
            print(f"添加模型失败: {e}")
            return False

    @staticmethod
    def set_display_name(model_id: int, display_name: str | None):
        return update_model_display_name(model_id, display_name)

if __name__ == '__main__':
    # 单个 Provider 测试
    print(ModelService.get_model_list(1, verbose=True))

    # 所有 Provider 模型测试
    # print(ModelService.get_all_models(verbose=True))
