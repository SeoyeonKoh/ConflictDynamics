import pytest

from conflict_sim.agent.state import AgentState
from conflict_sim.models import Outcome, Received
from conflict_sim.nightly_design import build_condition


@pytest.mark.parametrize("stress", [0.0, 0.5, 0.99])
def test_neutral_valence_is_not_absence_of_arousal(stress):
    cfg = build_condition("D", 1401, "demo")
    s = AgentState(stress=stress)
    delta = s.apply_outcome(
        Outcome(
            session_id="x",
            public=True,
            received=[Received(speaker="HDS-005", valence=0.0, arousal=0.5)],
        ),
        cfg,
        1,
    )
    assert delta["HDS-005"] == 0
    assert stress < s.stress <= 1


@pytest.mark.parametrize("valence", [0.1, 0.5, 1.0])
def test_relation_direction_and_arousal_are_independent(valence):
    cfg = build_condition("D", 1401, "demo")
    states = []
    deltas = []
    for sign in [-1, 1]:
        s = AgentState(stress=0.2)
        d = s.apply_outcome(
            Outcome(
                session_id="x",
                public=True,
                received=[Received(speaker="HDS-005", valence=sign * valence, arousal=0.3)],
            ),
            cfg,
            1,
        )
        states.append(s)
        deltas.append(d["HDS-005"])
    assert deltas[0] == pytest.approx(-deltas[1])
    assert states[0].stress == states[1].stress


def test_repeated_pressure_saturates_without_creating_relationship_attribution():
    cfg = build_condition("D", 1401, "demo")
    s = AgentState()
    for t in range(100):
        s.end_tick([], cfg, pressure=0.5, workload=100)
        assert 0 <= s.stress <= 1
    assert s.stress > 0.9
    assert s.relations == {}  # Overload is not automatically another person's intent.
