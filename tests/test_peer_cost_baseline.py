import json

import pytest

from conflict_sim.agent import Agent
from conflict_sim.company_runtime import build_company_config
from conflict_sim.environment import Environment
from conflict_sim.models import Action, AgentSpec, Config, TaskView


def action(**kwargs):
    return Action(expression="neutral", reflection="Review evidence", importance=1, valence=0, arousal=0, **kwargs)


def test_peer_review_has_real_revision_cost_and_unlocks_cross_team_followup():
    cfg = build_company_config('release_quality_v11_peer_cost_en')
    env = Environment(cfg.environment, cfg.agents)
    env.office.location['HDS-005'] = 'office'
    env.advance(34)
    package = env.org.tasks['X-eng']
    followup = env.org.tasks['X-plan-rework']
    assert not env.org.tasks['X-eng'].done
    assert followup.spec.depends_on == ['X-eng']
    env.office.location['HDS-003'] = 'office'
    blocked = env.apply('HDS-003', action(kind='work', task='X-plan-rework'), 34)
    assert blocked is not None and 'blocked by' in blocked.reason
    for tick in range(34, 40):
        assert env.apply('HDS-005', action(kind='work', task='X-eng'), tick) is None
    assert package.lifecycle == 'review'
    assert env.org.signers(package) == {'HDS-002'}
    assert env.apply('HDS-001', action(kind='approve', task='X-eng'), 40) is not None
    assert env.apply('HDS-002', action(kind='reject', task='X-eng', text='Specify actual displaced work.'), 40) is None
    assert package.remaining == 1 and not package.done
    assert package.rejections[-1]['by'] == 'HDS-002'
    before = package.worked_by['HDS-005']
    assert env.apply('HDS-005', action(kind='work', task='X-eng'), 41) is None
    assert package.worked_by['HDS-005'] == before + 1
    assert env.apply('HDS-002', action(kind='approve', task='X-eng'), 42) is None
    assert package.done and followup.spec.effort_ticks == 8
    assert not followup.done
    assert env.apply('HDS-003', action(kind='work', task='X-plan-rework'), 43) is None
    assert followup.worked_by['HDS-003'] == 1


class Replies:
    def __init__(self, docs):
        self.docs = iter(docs)
        self.calls = 0
    def complete(self, **kwargs):
        self.calls += 1
        return json.dumps({'document': next(self.docs), 'summary': 'Internal draft only.'})
    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


def test_customer_document_checks_retry_once_without_rewriting_output():
    cfg = build_company_config('release_quality_v11_peer_cost_en')
    task = next(t for t in cfg.environment.org.tasks if t.id == 'Q-correction')
    good = '\n'.join(task.required_document_facts)
    llm = Replies(['60 concurrent users and a 2-second response time', good])
    agent = Agent(AgentSpec(name='A', persona='Employee'), cfg, llm)
    view = TaskView(id=task.id, description=task.description, owner='A', progress=1, due=30,
                    deliverable=task.deliverable, materials=task.materials,
                    required_document_facts=task.required_document_facts,
                    forbidden_document_patterns=task.forbidden_document_patterns)
    _, document = agent.summarize(view, 29)
    assert llm.calls == 2 and document == good
    bad = good + '\nWe are targeting 60 concurrent users.'
    llm = Replies([bad, bad])
    agent = Agent(AgentSpec(name='A', persona='Employee'), cfg, llm)
    with pytest.raises(ValueError, match='contradicts authoritative'):
        agent.summarize(view, 29)
    assert llm.calls == 2


def test_other_scenarios_keep_existing_review_and_customer_rules():
    old = build_company_config('release_quality_v10_recall_en')
    new = build_company_config('release_quality_v11_peer_cost_en')
    assert all(not t.named_review_only and not t.required_document_facts for t in old.environment.org.tasks)
    assert new.conversation_recall_days == old.conversation_recall_days == 3
    assert new.max_days == old.max_days == 3
    for ident in ('W-002', 'W-005', 'Q-existing', 'Q-perf'):
        a = next(t for t in old.environment.org.tasks if t.id == ident)
        b = next(t for t in new.environment.org.tasks if t.id == ident)
        assert a == b
