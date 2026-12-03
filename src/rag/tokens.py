"""Token counting and token-based text splitting with the embedding model's tokenizer."""

from tokenizers import Tokenizer

# Tokenizer of the same model that computes the embeddings (EMBED_MODEL=qwen3-embedding:0.6b).
TOKENIZER_NAME = "Qwen/Qwen3-Embedding-0.6B"
CHUNK_TOKENS = 512
OVERLAP_TOKENS = 75


def load_tokenizer() -> Tokenizer:
    """Loads the embedding model's tokenizer from the Hugging Face Hub (cached locally).

    Returns:
        The tokenizer named by `TOKENIZER_NAME`.
    """
    return Tokenizer.from_pretrained(TOKENIZER_NAME)


def count_tokens(text: str, tokenizer: Tokenizer) -> int:
    """Counts the tokens of a text, without special tokens.

    Args:
        text: Text to count.
        tokenizer: Tokenizer of the embedding model.

    Returns:
        The number of tokens.
    """
    return len(tokenizer.encode(text, add_special_tokens=False).ids)


def split_tokens(
    text: str, tokenizer: Tokenizer, size: int = CHUNK_TOKENS, overlap: int = OVERLAP_TOKENS
) -> list[str]:
    """Splits a text with a sliding window over its tokens.

    The parts are exact slices of the original text (cut by token offsets), not decoded tokens.

    Args:
        text: Text to split.
        tokenizer: Tokenizer of the embedding model.
        size: Maximum number of tokens in one part.
        overlap: Number of tokens shared by consecutive parts.

    Returns:
        The parts in order; empty if the text has no tokens.

    Raises:
        ValueError: If `overlap` is negative or not smaller than `size`.
    """
    if not 0 <= overlap < size:
        raise ValueError("Required: 0 <= overlap < size")

    # offsets[i] = (start, end) of the i-th token in the original text. Slicing the original
    # instead of decoding tokens makes each part an exact substring of the text.
    offsets = tokenizer.encode(text, add_special_tokens=False).offsets

    parts: list[str] = []
    for start in range(0, len(offsets), size - overlap):
        window = offsets[start : start + size]
        parts.append(text[window[0][0] : window[-1][1]])
        if start + size >= len(offsets):  # the rest would lie entirely within the overlap
            break
    return parts
