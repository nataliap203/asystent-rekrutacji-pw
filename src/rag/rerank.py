"""Reranking: a cross-encoder scores (question, text) pairs and reorders retrieved parents."""

from collections.abc import Callable

Reranker = Callable[[str, list[str]], list[float]]
"""Scores texts against a question; a higher score means more relevant."""


def build_cross_encoder(model: str, max_length: int, batch_size: int) -> Reranker:
    """Loads a Hugging Face cross-encoder (e.g. `sdadas/polish-reranker-roberta-v3`).

    Args:
        model: Model name on the Hugging Face Hub or a local path.
        max_length: Maximum tokens of a (question, text) pair; longer pairs are truncated.
        batch_size: Pairs scored in one forward pass.

    Returns:
        A function scoring texts against a question.
    """
    import torch
    from sentence_transformers import CrossEncoder  # heavy (torch): imported only when used

    if torch.cuda.is_available():
        device = "cuda"
    elif torch.backends.mps.is_available():
        device = "mps"
    else:
        device = "cpu"
    encoder = CrossEncoder(
        model,
        trust_remote_code=True,
        max_length=max_length,
        device=device,
        model_kwargs={"dtype": torch.float32 if device == "cpu" else torch.bfloat16},
    )

    def rerank(question: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        scores = encoder.predict(
            [(question, text) for text in texts], batch_size=batch_size, show_progress_bar=False
        )
        return [float(score) for score in scores]

    return rerank
