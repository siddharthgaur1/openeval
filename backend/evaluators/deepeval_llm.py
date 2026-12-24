import litellm
from deepeval.models.base_model import DeepEvalBaseLLM

from core.rate_limits import wait_out_rate_limits
from core.tracing import llm_span, record_usage


class LiteLLMDeepEvalModel(DeepEvalBaseLLM):
    """Adapts any litellm-supported model (openai/anthropic/gemini/ollama/...) to
    DeepEval's model interface, so DeepEval metrics use the same judge_model the
    rest of the eval engine is configured with instead of requiring a separate
    OPENAI_API_KEY. This is DeepEval's documented pattern for non-OpenAI models.
    """

    def load_model(self):
        return self.name

    def generate(self, prompt: str, schema=None) -> str:
        with llm_span(self.name, "judge") as span:
            response = wait_out_rate_limits(
                lambda: litellm.completion(model=self.name, messages=[{"role": "user", "content": prompt}], temperature=0)
            )
            record_usage(span, response)
        return response.choices[0].message.content or ""

    async def a_generate(self, prompt: str, schema=None) -> str:
        with llm_span(self.name, "judge") as span:
            response = await litellm.acompletion(model=self.name, messages=[{"role": "user", "content": prompt}], temperature=0)
            record_usage(span, response)
        return response.choices[0].message.content or ""

    def get_model_name(self) -> str:
        return self.name
