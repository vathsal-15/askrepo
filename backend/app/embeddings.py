import os

TEXT_SEARCH_ONLY = os.environ.get("ASKREPO_TEXT_SEARCH_ONLY") == "1"

MODEL_NAME = "BAAI/bge-small-en-v1.5"
DIM = 384
CACHE_DIR = "/app/.model_cache"

_model = None


def get_model():
    from fastembed import TextEmbedding

    global _model
    if _model is None:
        _model = TextEmbedding(model_name=MODEL_NAME, cache_dir=CACHE_DIR)
    return _model


def embed_texts(texts: list[str]) -> list[list[float]]:
    return [v.tolist() for v in get_model().embed(texts, batch_size=32)]


def embed_query(text: str) -> list[float]:
    return next(iter(get_model().query_embed([text]))).tolist()