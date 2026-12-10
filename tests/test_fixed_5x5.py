"""V11.9: five behavior groups only; no emotion analysis, old DB untouched."""
from classification_v10 import BEHAVIOR_GROUPS, TAXONOMY_VERSION, validate_ai_labels
from analysis_core import normalize_result, normalize_event
from analytics_v94 import overview
from gemini_engine import SCHEMA, GUIDANCE
import ollama_engine


def test_five_behavior_labels_only():
    assert len(BEHAVIOR_GROUPS) == 5
    assert {v[0] for v in BEHAVIOR_GROUPS.values()} == {'HV01','HV02','HV03','HV04','HV05'}
    assert 'HV01' in GUIDANCE and 'HV05' in GUIDANCE
    assert 'expression_code' not in GUIDANCE


def test_gemini_ollama_share_behavior_only_schema():
    props=SCHEMA['properties']['events']['items']['properties']
    assert set(props['category']['enum']) == set(BEHAVIOR_GROUPS)
    assert 'expression_code' not in props
    assert 'visible_expression' not in props
    assert ollama_engine.SCHEMA is SCHEMA
    assert ollama_engine.GUIDANCE is GUIDANCE
    assert 'expression_code' not in ollama_engine.CLASSIFICATION_SCHEMA['properties']['assignments']['items']['properties']


def test_normalization_strips_emotions_even_from_older_raw_data():
    raw={'start_time':1,'end_time':3,'behavior':'Đi bộ','category':'sport',
         'description':'Di chuyển rõ ràng', 'evidence':'Hai người đang bước đi',
         'expression_code':'BC02', 'visible_expression':'Mỉm cười'}
    event=normalize_event(raw,duration=6)
    assert event['behavior']=='Đi bộ' and event['behavior_group']=='HV01'
    assert event['evidence']==raw['evidence']
    assert not any('expression' in k for k in event)


def test_invalid_categories_cannot_expand_taxonomy():
    e=normalize_event({'behavior':'Không rõ','category':'tự tạo'})
    assert e['category']=='unknown' and e['behavior_group'] is None
    assert len(BEHAVIOR_GROUPS)==5


def test_results_include_only_behavior_stats():
    result=normalize_result({'events':[{'behavior':'Đọc sách','category':'work','expression_code':'BC02'}]})
    assert result['category_stats']['work']==1
    assert result['taxonomy_version']==TAXONOMY_VERSION
    assert not any('expression' in k for k in result)


def test_old_stored_behavior_events_still_count_without_rewriting():
    old={'id':'1','kind':'video','analysis':{'events':[{'behavior':'Chạy','category':'sport','expression_code':'BC01'}]}}
    new={'id':'2','kind':'video','analysis':normalize_result({'events':[{'behavior':'Đi bộ','category':'sport'}]})}
    stats=overview([old,new])
    assert stats['fixed_category_counts']['sport']==2
    assert stats['legacy_event_count']==1
    assert not any('expression' in k for k in stats)


def test_only_known_behavior_codes_are_accepted():
    valid={'events':[{'behavior':'Học bài','category':'work'}]}
    assert validate_ai_labels(valid) is valid
    invalid={'events':[{'behavior':'Học bài','category':'other'}]}
    import pytest
    with pytest.raises(ValueError):validate_ai_labels(invalid)
