from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Literal

from langchain_core.callbacks import BaseCallbackHandler
from langfuse import Langfuse, propagate_attributes
from langfuse.langchain import CallbackHandler
from langfuse.types import TraceContext

from config import LANGFUSE_BASE_URL, LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, TRACING_ENABLED
from utils.logger import get_logger

logger = get_logger(__name__)

ObservationType = Literal["span", "tool", "retriever"]


class NoOpObservation:
    def update(self, **kwargs: Any) -> None:
        return None


class Tracing:
    def __init__(self, client: Langfuse | None = None, public_key: str | None = None) -> None:
        self.client = client
        self.public_key = public_key

    @property
    def enabled(self) -> bool:
        return self.client is not None

    @contextmanager
    def trace(
        self, name: str, input: Any, session_id: str, tags: list[str], seed: str | None = None
    ) -> Iterator[Any]:
        if self.client is None:
            yield NoOpObservation()
            return

        trace_context: TraceContext | None = (
            {"trace_id": Langfuse.create_trace_id(seed=seed)} if seed else None
        )
        with (
            self.client.start_as_current_observation(
                trace_context=trace_context, name=name, as_type="agent", input=input
            ) as root,
            propagate_attributes(session_id=session_id, tags=tags, trace_name=name),
        ):
            yield root

    @contextmanager
    def observation(
        self, name: str, as_type: ObservationType = "span", input: Any = None
    ) -> Iterator[Any]:
        if self.client is None:
            yield NoOpObservation()
            return

        with self.client.start_as_current_observation(
            name=name, as_type=as_type, input=input
        ) as span:
            yield span

    def callbacks(self) -> list[BaseCallbackHandler]:
        if self.client is None:
            return []
        return [CallbackHandler(public_key=self.public_key)]

    def flush(self) -> None:
        if self.client is not None:
            self.client.flush()


@lru_cache(maxsize=1)
def get_tracing() -> Tracing:
    if not TRACING_ENABLED:
        return Tracing()

    if not (LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY):
        logger.warning(
            "tracing: TRACING_ENABLED=true, mas LANGFUSE_PUBLIC_KEY ou LANGFUSE_SECRET_KEY "
            "não foram definidas; seguindo sem tracing"
        )
        return Tracing()

    client = Langfuse(
        public_key=LANGFUSE_PUBLIC_KEY,
        secret_key=LANGFUSE_SECRET_KEY,
        base_url=LANGFUSE_BASE_URL,
    )
    logger.info(f"tracing: enviando traces para {LANGFUSE_BASE_URL}")
    return Tracing(client, LANGFUSE_PUBLIC_KEY)
