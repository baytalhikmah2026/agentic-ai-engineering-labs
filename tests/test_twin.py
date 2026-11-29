import numpy as np
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from gymnasium.utils.env_checker import check_env

from sovereign_hq.sovereign.physical import PhysicalState
from sovereign_hq.sovereign.twin import (
    N_STATES,
    GateRules,
    PolicyRefused,
    ReeferTwinEnv,
    Scores,
    evaluate,
    load_signed_policy,
    rule_policy,
    save_policy,
    sign_policy,
    state_index,
    train,
    transfer_gate,
)


def test_the_twin_is_a_proper_gymnasium_world_that_changes_every_episode():
    check_env(ReeferTwinEnv(), skip_render_check=True)
    env = ReeferTwinEnv()
    _, first = env.reset(seed=1)
    _, second = env.reset(seed=2)
    assert first["params"] != second["params"]  # domain randomization
    _, nominal = ReeferTwinEnv(randomize=False).reset(seed=1)
    assert nominal["params"]["ambient"] == 35.0
    q = train(episodes=20, seed=3)
    assert q.shape == (N_STATES, 3) and np.abs(q).sum() > 0
    scores = evaluate(rule_policy, episodes=3, seed=99)
    assert 0 <= scores.worst <= scores.in_band <= 1


def test_only_gated_and_signed_weights_reach_the_truck(tmp_path):
    good = Scores(in_band=0.96, worst=0.88, switches_per_hour=9.0)
    rule = Scores(in_band=0.95, worst=0.85, switches_per_hour=12.0)
    assert transfer_gate(good, rule, GateRules()) == []
    jumpy = Scores(in_band=0.97, worst=0.9, switches_per_hour=31.0)
    assert transfer_gate(jumpy, rule, GateRules()) == ["31.0 switches per hour is too many"]
    q = np.zeros((N_STATES, 3))
    q[state_index(11.0, 1), 2] = 1.0  # at 11 °C in low mode: cool hard
    path = tmp_path / "policy.json"
    save_policy(path, q, {"episodes": 0})
    key = Ed25519PrivateKey.generate()
    with pytest.raises(PolicyRefused, match="no signature"):
        load_signed_policy(path, key.public_key())
    sign_policy(path, key)
    choose = load_signed_policy(path, key.public_key())
    state = PhysicalState(
        unit="RF-07",
        minute=5,
        temperature_c=11.0,
        door_open=False,
        supply_volts=24.0,
        compressor_amps=6.0,
        compressor_mode="low",
    )
    assert choose(state) == "high"
    path.write_text(path.read_text().replace("1.0", "0.5"), encoding="utf-8")
    with pytest.raises(PolicyRefused, match="changed after"):
        load_signed_policy(path, key.public_key())
