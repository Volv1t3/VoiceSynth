"""Bake a cloned voice into the format Caramel-2 stores its own voices in.

EXPERIMENTAL. Caramel-2 has no cloning feature. It was distilled from VoxCPM2, and
each built-in voice in voices.safetensors is not a set of weights but a saved
attention cache (bk/bv for the main transformer, rk/rv for the residual one).
VoxCPM2 clones by placing

    [103 ref start] [reference audio patches] [104 ref end]

in front of the text. This module runs that same prefix through Caramel's own
weights and saves the resulting caches, giving a "voice" the stock engine accepts.

The maths is checked in tests/test_baker.py. How well the distilled weights
still generalise to a new speaker is only known by listening.
"""

import numpy as np

REF_START, REF_END = 103, 104


def prefix_caches(model, latents):
    """Attention caches for a reference clip. latents: (patches, patch_size, feat_dim)."""
    import mlx.core as mx

    dtype = model.base_lm.embed_tokens.weight.dtype
    markers = model.base_lm.embed_tokens(mx.array([[REF_START, REF_END]]))
    start, end = markers[:, :1], markers[:, 1:]
    speech = model.enc_to_lm_proj(model.feat_encoder(latents[None].astype(dtype)))
    hidden, base = model.base_lm(mx.concatenate([start, speech, end], axis=1), causal=True)
    # As in training: audio positions are quantized, marker positions are not.
    hidden = mx.concatenate([hidden[:, :1], model.fsq_layer(hidden[:, 1:-1]), hidden[:, -1:]], axis=1)
    blank = mx.zeros_like(start)
    fused = model.fusion_concat_proj(
        mx.concatenate([hidden, mx.concatenate([blank, speech, blank], axis=1)], axis=-1))
    _, residual = model.residual_lm(fused, causal=True)
    stack = lambda kvs, i: mx.stack([kv[i] for kv in kvs])
    return {"bk": stack(base, 0), "bv": stack(base, 1), "rk": stack(residual, 0), "rv": stack(residual, 1)}


def speaker_vector(latents: np.ndarray) -> np.ndarray:
    """Average latent of the voiced frames; Caramel compares takes against it."""
    flat = latents.reshape(-1, latents.shape[-1]).astype(np.float32)
    norms = np.linalg.norm(flat, axis=1)
    return flat[norms >= np.percentile(norms, 25)].mean(axis=0)


def spectral_match(a: np.ndarray, b: np.ndarray, rate: int) -> float:
    """Correlation of two log spectrograms, 1.0 being the same. Used to confirm that
    Caramel's decoder understands audio encoded by VoxCPM2's encoder."""
    from scipy import signal

    n = min(len(a), len(b))
    spec = lambda x: np.log(np.abs(signal.stft(x[:n], rate, nperseg=1024)[2])[2:160] + 1e-4)
    x, y = spec(a), spec(b)
    return float(np.corrcoef(x.ravel(), y.ravel())[0, 1])
