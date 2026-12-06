"""
Testes para agents/llm.py.

O ponto sensível aqui é o `num_ctx`: sem ele o Ollama usa 4096 tokens e trunca
o prompt em silêncio -- o prompt de finalize com 4 tools já mede ~4000 tokens.
`num_gpu` também vinha sendo configurado em settings e nunca repassado.
"""

from agents.llm import get_llm
from config import LLM_TEMPERATURE, OLLAMA_MODEL, OLLAMA_NUM_CTX, OLLAMA_NUM_GPU


def test_get_llm_repassa_num_ctx_e_num_gpu():
    llm = get_llm()
    assert llm.num_ctx == OLLAMA_NUM_CTX
    assert llm.num_gpu == OLLAMA_NUM_GPU


def test_num_ctx_acima_do_padrao_do_ollama():
    """4096 é o padrão do Ollama e é onde o prompt começa a ser truncado."""
    assert OLLAMA_NUM_CTX > 4096


def test_settings_numericos_sao_int():
    """num_gpu chegava como str ao ChatOllama."""
    assert isinstance(OLLAMA_NUM_GPU, int)
    assert isinstance(OLLAMA_NUM_CTX, int)


def test_get_llm_mantem_modelo_e_temperatura():
    llm = get_llm()
    assert llm.model == OLLAMA_MODEL
    assert llm.temperature == LLM_TEMPERATURE


def test_get_llm_e_cacheado():
    assert get_llm() is get_llm()


def test_temperatura_da_escolha_de_tool_e_zero():
    """A mesma pergunta chegou a disparar 4 tools numa execução e 1 na
    seguinte; escolher tool é decisão, não redação."""
    from config import LLM_TOOL_TEMPERATURE

    assert LLM_TOOL_TEMPERATURE == 0.0


def test_cache_separa_instancias_por_temperatura():
    from config import LLM_TOOL_TEMPERATURE

    escolha = get_llm(LLM_TOOL_TEMPERATURE)
    analise = get_llm()

    assert escolha is not analise
    assert escolha.temperature == LLM_TOOL_TEMPERATURE
    assert analise.temperature == LLM_TEMPERATURE
    assert get_llm(LLM_TOOL_TEMPERATURE) is escolha  # segue cacheado
