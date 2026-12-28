"""A baked voice must put Caramel in the state VoxCPM2 reaches when it clones.

Both real implementations are built tiny, with the same random weights:
VoxCPM2 from mlx-audio, and Caramel from its own caramel.py.
"""

import json

import numpy as np
import pytest

from voicesynth_engine import baker, paths

mx = pytest.importorskip("mlx.core")
if not (paths.CARAMEL_DIR / "caramel.py").exists():
    pytest.skip("caramel-2 source not installed", allow_module_level=True)

H, HEADS, KV, HD, P, D = 32, 4, 2, 8, 4, 6
FACTORS = [1.0, 1.1, 1.3, 1.6]


@pytest.fixture(scope="module")
def twins(tmp_path_factory):
    import sys

    sys.path.insert(0, str(paths.CARAMEL_DIR))
    import caramel
    from mlx.utils import tree_flatten
    from mlx_audio.tts.models.voxcpm2 import config as vc
    from mlx_audio.tts.models.voxcpm2.voxcpm2 import Model

    mx.random.seed(3)
    lm = vc.LMConfig(hidden_size=H, num_hidden_layers=3, num_attention_heads=HEADS, num_key_value_heads=KV,
                     intermediate_size=48, vocab_size=128, rope_long_factor=FACTORS, rope_short_factor=FACTORS,
                     use_mup=False, kv_channels=HD)
    side = dict(hidden_dim=H, ffn_dim=48, num_heads=HEADS, num_layers=2, kv_channels=HD)
    vox = Model(vc.ModelArgs(
        lm_config=lm, encoder_config=vc.EncoderConfig(**side), dit_config=vc.DiTConfig(**side),
        audio_vae_config=vc.AudioVAEConfig(encoder_dim=4, latent_dim=D, decoder_dim=64),
        patch_size=P, feat_dim=D, scalar_quantization_latent_dim=8, residual_lm_num_layers=2))

    backbone = dict(hidden_size=H, intermediate_size=48, num_layers=3, num_heads=HEADS, num_kv_heads=KV, head_dim=HD,
                    rms_eps=1e-5, vocab_size=128, rope_theta=10000.0, max_pos=32768, rope_orig_max_pos=32768,
                    rope_short_factor=FACTORS, rope_long_factor=FACTORS, residual_layers=2, residual_no_rope=False)
    small = dict(hidden_size=H, intermediate_size=48, num_layers=2, num_heads=HEADS, head_dim=HD)
    cfg = dict(backbone=backbone, encoder=small, flow=small, feat_dim=D, patch_size=P, fsq_dim=8, fsq_scale=9,
               max_length=1024)
    car = caramel.CaramelAcousticModel(cfg)
    weights = {k: v for k, v in tree_flatten(vox.parameters())
               if not k.startswith("audio_vae.") and "rope" not in k and "inv_freq" not in k}
    path = tmp_path_factory.mktemp("w") / "model.safetensors"
    mx.save_safetensors(str(path), weights)
    car.load_checkpoint(path)  # strict: fails if the two architectures differ
    car.set_dtype(mx.float32)
    # The checkpoint loader rounds to bf16; reload VoxCPM2 with the same rounding.
    vox.update(__import__("mlx.utils", fromlist=["x"]).tree_unflatten(
        [(k, v.astype(mx.bfloat16).astype(mx.float32)) for k, v in weights.items()]))
    return vox, car, caramel, cfg


def vox_state(vox, latents, text):
    """VoxCPM2's own prefix, following Model.generate in reference-cloning mode."""
    ref_tokens, ref_feats, ref_t, ref_a = vox._make_ref_prefix(latents)
    n = len(text)
    tokens = mx.concatenate([ref_tokens, mx.array(text, dtype=mx.int32)])[None]
    feats = mx.concatenate([ref_feats, mx.zeros((n, P, D))])[None]
    t, a = (mx.concatenate([m, f(n)])[None, :, None] for m, f in ((ref_t, mx.ones), (ref_a, mx.zeros)))
    speech = vox.enc_to_lm_proj(vox.feat_encoder(feats))
    h, _ = vox.base_lm(t * vox.base_lm.embed_tokens(tokens) + a * speech)
    h = vox.fsq_layer(h) * a + h * t
    r, _ = vox.residual_lm(vox.fusion_concat_proj(mx.concatenate([h, a * speech], axis=-1)))
    return np.array(h[:, -1]), np.array(r[:, -1])


def caramel_state(car, caramel, cfg, latents, text):
    """Caramel's own _prepare_prefix, given a baked voice."""
    engine = caramel.CaramelEngine.__new__(caramel.CaramelEngine)
    engine.model, engine.patch_size, engine.feat_dim, engine.max_length = car, P, D, cfg["max_length"]
    engine.voices = {"new": baker.prefix_caches(car, latents)}
    engine.tokenizer = type("T", (), {"encode": lambda self, _: text[:-1]})()
    lm, res, *_ = engine._prepare_prefix("x", "new", "normal", "cosine125_180")
    return np.array(lm), np.array(res)


@pytest.mark.parametrize("patches", [1, 7, 40])
def test_baked_voice_matches_voxcpm2_cloning(twins, patches):
    vox, car, caramel, cfg = twins
    mx.random.seed(patches)
    latents = mx.random.normal((patches, P, D))
    text = [1, 9, 23, 77, 101]  # BOS, words, audio start
    expected, actual = vox_state(vox, latents, text), caramel_state(car, caramel, cfg, latents, text)
    for e, a in zip(expected, actual):
        np.testing.assert_allclose(a, e, atol=2e-4)
    other = caramel_state(car, caramel, cfg, mx.random.normal((patches, P, D)), text)
    assert np.abs(other[0] - actual[0]).max() > 1e-2, "the voice has no effect"


def test_baked_voice_has_the_layout_of_the_built_in_ones(twins):
    _, car, _, _ = twins
    v = baker.prefix_caches(car, mx.random.normal((5, P, D)))
    assert v["bk"].shape == (3, 1, KV, 5 + 2, HD) == v["bv"].shape  # layers, batch, heads, positions, dim
    assert v["rk"].shape == (2, 1, KV, 5 + 2, HD) == v["rv"].shape
    assert baker.speaker_vector(np.random.rand(5, P, D)).shape == (D,)


def test_spectral_match():
    rng = np.random.default_rng(0)
    x = rng.normal(size=48000) * np.repeat(rng.random(48), 1000)
    assert baker.spectral_match(x, x * 0.98, 48000) > 0.99
    assert baker.spectral_match(x, rng.normal(size=48000), 48000) < 0.5
